#!/usr/bin/env python3
"""
ETSI 3GPP 메시지 인덱스 증분 갱신기 (02 보강)

02_crawl_messages.py는 완료 상태·원문 식별 검증 기록과 저장 신원이 일치하는 archive_code를 스킵한다. 새로 등장한
코드(신규 주차·복구된 _N 분할본)는 message_index.jsonl 에 없으므로 02 가 다음 실행에서
처리하지만, 한 번이라도 인덱싱한 코드(예: 진행 중인 이번 주)에 뒤늦게 추가된 메시지는
다시 보지 않는다.

이 스크립트는 archives.jsonl의 모든 NR 코드를 라이브 A1 페이지와 전수 대조하여
기존 message_index.jsonl에 없는 (archive_code, msg_id)만 append 한다.
기존 인덱스 라인은 유지하고 새 항목만 추가한다. 03 산출물(messages/*.json)은 수정하지 않는다.
`--recent` · `--codes` 없는 기본 실행은 NR 시작 코드 이후의 등록된 아카이브 전부를 대조한다.
A1 요청에 실패한 코드가 있으면 결과의 ok가 False다. `--recent K` 는 최신 K개 코드와 인덱스에 없는 신규 코드만, `--codes` 는
지정한 코드만 대조하므로 전수 비교가 아니다.

Usage:
    python3 scripts/tsg/RAN/email/common/phase-0/02b_refresh_message_index.py --wg RAN1
    python3 scripts/tsg/RAN/email/common/phase-0/02b_refresh_message_index.py --wg ALL --workers 15
    python3 scripts/tsg/RAN/email/common/phase-0/02b_refresh_message_index.py --wg ALL --recent 12
"""

import json
import os
import time
import threading
import argparse
import importlib.util
import requests

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import sys
sys.path.insert(0, str(Path(__file__).parent))
from common import WG_LIST_NAMES, source_headers, parse_archive_code, positive_int, source_path

# 02의 파싱·필터 로직을 그대로 재사용 (모듈명이 숫자로 시작해 일반 import 불가)
_spec = importlib.util.spec_from_file_location(
    "crawl02", str(Path(__file__).parent / "02_crawl_messages.py"))
_m02 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_m02)
parse_messages = _m02.parse_messages
archive_code_to_sortkey = _m02.archive_code_to_sortkey
NR_START_ARCHIVES = _m02.NR_START_ARCHIVES
load_archive_records = _m02.load_archive_records
index_identities = _m02.index_identities

# Token Bucket (03과 동일 설정: 6.7 req/s, burst 10) — 단일 프로세스로 전 WG 처리
_bucket_lock = threading.Lock()
_bucket_tokens = 10.0
_bucket_last = time.time()
BUCKET_RATE = 6.7
BUCKET_CAP = 10.0


def _acquire_token():
    global _bucket_tokens, _bucket_last
    while True:
        with _bucket_lock:
            now = time.time()
            _bucket_tokens = min(BUCKET_CAP, _bucket_tokens + (now - _bucket_last) * BUCKET_RATE)
            _bucket_last = now
            if _bucket_tokens >= 1.0:
                _bucket_tokens -= 1.0
                return
        time.sleep(0.05)


def fetch_a1(url, max_retries=3, timeout=60):
    """A1 페이지 fetch (token bucket + retry). text 반환, 실패 시 None.

    COVID 폭증기 주차(예: 2102A_1)는 A1 페이지가 6MB+·fetch 60초+ 걸린다.
    timeout 기본 60초 — 거대 페이지 재대조 시 --timeout 120 권장.
    """
    _acquire_token()
    headers = source_headers()
    for attempt in range(max_retries):
        try:
            resp = requests.get(url, headers=headers, timeout=timeout)
            resp.raise_for_status()
            return resp.text
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else 0
            if code == 429:
                time.sleep(60)
                continue
            if code == 503 and attempt < max_retries - 1:
                time.sleep(30 * (attempt + 1))
                continue
            return None
        except Exception:
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)
                continue
            return None
    return None


def refresh_wg(wg_key, workers=15, recent=None, timeout=60, only_codes=None):
    """WG 1개의 message_index를 라이브 A1 전수 대조로 증분 갱신.

    only_codes 지정 시 해당 코드만 재대조 (COVID 거대 페이지처럼 동시성·timeout
    문제로 실패한 코드를 workers=2·timeout=150 등으로 골라 복구할 때 사용).
    """
    if workers < 1 or timeout < 1 or (recent is not None and recent < 1):
        raise ValueError("workers, timeout, recent는 1 이상이어야 합니다")
    if only_codes is not None:
        if not only_codes:
            raise ValueError("only_codes에는 아카이브 코드를 하나 이상 지정해야 합니다")
        only_codes = [parse_archive_code(code) for code in only_codes]
    if recent is not None and only_codes is not None:
        raise ValueError("recent와 only_codes는 함께 지정할 수 없습니다")
    archives_path = source_path(wg_key) / "archives.jsonl"
    index_path = source_path(wg_key) / "message_index.jsonl"

    if not archives_path.exists():
        print(f"  ✗ [{wg_key}] archives.jsonl 없음 → 01_crawl_archives.py 먼저 실행")
        return {"added": 0, "codes_touched": 0, "ok": False}

    # archives 로드 + NR 시작점 필터 (02와 동일 기준)
    try:
        archives = load_archive_records(archives_path, require_url=True)
        identities = index_identities(index_path)
    except (OSError, ValueError) as exc:
        print(f"  ✗ [{wg_key}] 저장된 수집 신원을 확인하세요: {exc}")
        return {"added": 0, "codes_touched": 0, "ok": False}
    start_archive = NR_START_ARCHIVES.get(wg_key)
    start_key = archive_code_to_sortkey(start_archive) if start_archive else 0
    if start_key:
        archives = [a for a in archives if archive_code_to_sortkey(a["archive_code"]) >= start_key]

    # 기존 인덱스 로드: (code,msg_id) 키 + 코드별 카운트
    existing_keys = {(code, msg_id) for code, ids in identities.items() for msg_id in ids}
    our_count = {code: len(ids) for code, ids in identities.items()}

    # --recent K: 최신 K개 코드만 대조 (기본: 전수). 신규 코드(인덱스에 없는 코드)는
    # recent 범위 밖이어도 대조 대상에 포함한다.
    archives_sorted = sorted(archives, key=lambda a: archive_code_to_sortkey(a["archive_code"]))
    if only_codes is not None:
        want = set(only_codes)
        missing = want - {a["archive_code"] for a in archives_sorted}
        if missing:
            print(f"  ✗ [{wg_key}] 수집 범위에 없는 아카이브 코드: {', '.join(sorted(missing))}")
            return {"added": 0, "codes_touched": 0, "ok": False}
        targets = [a for a in archives_sorted if a["archive_code"] in want]
    elif recent is not None:
        tail = archives_sorted[-recent:]
        tail_codes = {a["archive_code"] for a in tail}
        targets = [a for a in archives_sorted
                   if a["archive_code"] in tail_codes or a["archive_code"] not in our_count]
    else:
        targets = archives_sorted

    print(f"\n{'='*60}")
    print(f"[{wg_key}] message_index 증분 갱신")
    print(f"  NR 시작: {start_archive}  대상 코드: {len(targets)}/{len(archives_sorted)}"
          f"  기존 라인: {sum(our_count.values())}")
    print(f"{'='*60}")

    if not targets:
        print(f"  ✓ [{wg_key}] 대조 대상 없음")
        return {"added": 0, "codes_touched": 0, "ok": True}

    def work(arc):
        html = fetch_a1(arc["url"], timeout=timeout)
        if html is None:
            return arc["archive_code"], None
        try:
            msgs = parse_messages(html, wg_key, arc["archive_code"], arc["url"])
        except ValueError as exc:
            print(f"  ✗ [{wg_key}] {arc['archive_code']}: {exc}")
            return arc["archive_code"], None
        return arc["archive_code"], msgs

    added = 0
    failed_codes = []
    new_per_code = {}
    seen_keys = set(existing_keys)
    needs_separator = False
    if index_path.exists() and index_path.stat().st_size:
        with index_path.open('rb') as existing:
            existing.seek(-1, os.SEEK_END)
            needs_separator = existing.read(1) != b'\n'

    with open(index_path, 'a', encoding='utf-8') as out_f:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = {ex.submit(work, a): a for a in targets}
            done = 0
            for fut in as_completed(futures):
                code, msgs = fut.result()
                done += 1
                if msgs is None:
                    failed_codes.append(code)
                    continue
                if code != futures[fut]['archive_code'] or not isinstance(msgs, list):
                    raise ValueError('요청한 archive와 반환된 메시지 목록을 확인하세요')
                fetched_ids = set()
                additions = []
                for msg in msgs:
                    if (not isinstance(msg, dict) or msg.get('archive_code') != code
                            or not isinstance(msg.get('msg_id'), str) or not msg['msg_id'].strip()
                            or msg['msg_id'] in fetched_ids):
                        raise ValueError(f'{code}: 반환된 메시지 신원을 확인하세요')
                    fetched_ids.add(msg['msg_id'])
                    key = (code, msg['msg_id'])
                    if key in seen_keys:
                        continue
                    additions.append(msg)
                content = ''.join(json.dumps(msg, ensure_ascii=False) + '\n' for msg in additions)
                offset = out_f.tell()
                try:
                    out_f.write(('\n' if needs_separator and additions else '') + content)
                    out_f.flush()
                    os.fsync(out_f.fileno())
                except BaseException:
                    out_f.seek(offset)
                    out_f.truncate()
                    out_f.flush()
                    raise
                if additions:
                    needs_separator = False
                    seen_keys.update((code, msg['msg_id']) for msg in additions)
                    added += len(additions)
                    new_per_code[code] = new_per_code.get(code, 0) + len(additions)
                if done % 100 == 0:
                    print(f"  [{wg_key}] 진행 {done}/{len(targets)}  추가 {added}")
            out_f.flush()

    if new_per_code:
        top = sorted(new_per_code.items(), key=lambda kv: -kv[1])[:12]
        print(f"  ✓ [{wg_key}] 신규 {added}줄 추가. 코드별(상위): " +
              ", ".join(f"{c}+{n}" for c, n in top))
    else:
        print(f"  ✓ [{wg_key}] 신규 없음 (이미 최신)")
    if failed_codes:
        # 이 목록을 그대로 --codes 에 넘겨 다시 대조한다.
        print(f"  ⚠ [{wg_key}] A1 실패 {len(failed_codes)}개: --wg {wg_key} --codes {','.join(sorted(failed_codes))}")

    return {"added": added, "codes_touched": len(new_per_code), "ok": not failed_codes}


def main():
    ap = argparse.ArgumentParser(description='ETSI 메시지 인덱스 증분 갱신 (02 보강)')
    ap.add_argument('--wg', default='ALL', help='RAN1 / RAN1,RAN2 / ALL')
    ap.add_argument('--workers', type=positive_int, default=15)
    scope = ap.add_mutually_exclusive_group()
    scope.add_argument('--recent', type=positive_int, default=None,
                    help='최신 K개 코드만 대조 (신규 코드는 항상 포함). 미지정 시 전수')
    ap.add_argument('--timeout', type=positive_int, default=60,
                    help='A1 fetch timeout(초). COVID 거대 페이지 재대조 시 120 권장')
    scope.add_argument('--codes', default=None,
                    help='특정 코드만 재대조(콤마 구분). COVID 거대 페이지처럼 동시성 '
                         '실패한 코드를 --workers 2 --timeout 150 으로 복구할 때')
    args = ap.parse_args()

    only_codes = None
    if args.codes is not None:
        try:
            only_codes = [parse_archive_code(c) for c in args.codes.split(',')]
        except argparse.ArgumentTypeError as exc:
            ap.error(str(exc))

    if args.wg.upper() == 'ALL':
        targets = list(WG_LIST_NAMES.keys())
    else:
        targets = [w.strip().upper() for w in args.wg.split(',')]
    invalid = [w for w in targets if w not in WG_LIST_NAMES]
    if invalid:
        print(f"✗ 잘못된 WG 이름: {invalid}")
        return 2

    grand = 0
    failed_wgs = []
    for wg in targets:
        r = refresh_wg(wg, workers=args.workers, recent=args.recent,
                       timeout=args.timeout, only_codes=only_codes)
        grand += r["added"]
        # archives.jsonl 이 없거나 A1 을 받지 못한 코드가 있으면 그 코드의 새 메시지를 놓친다.
        if not r["ok"]:
            failed_wgs.append(wg)
    print(f"\n{'='*60}")
    print(f"전체 증분 갱신 끝: {grand}줄 추가")
    if failed_wgs:
        print(f"✗ 대조하지 못한 코드가 있는 WG: {failed_wgs}")
    print(f"{'='*60}")
    return 1 if failed_wgs else 0


if __name__ == '__main__':
    sys.exit(main())
