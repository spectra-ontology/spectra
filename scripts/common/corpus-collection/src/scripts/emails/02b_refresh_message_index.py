#!/usr/bin/env python3
"""선택한 WG archive의 라이브 A1 목록을 로컬 인덱스와 대조한다.

기존 archive 인덱스를 보존하고 새로 확인한 항목을 추가한다. --recent와
only_codes 조건에 따라 조회 범위를 제한할 수 있다. A1 조회 실패와 조회 결과는
개별 처리 결과로 기록하며, 이 모듈 실행만으로 전체 본문 다운로드를 확인하지 않는다."""

import json
import os
import time
import threading
import argparse
import importlib.util
import requests

from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

import sys
sys.path.insert(0, str(Path(__file__).parent))
from common import WG_LIST_NAMES, source_headers, data_raw_path, log_path, write_atomic
from email_message_index import index_identities, load_archive_records

# 02의 파싱·필터 로직을 그대로 재사용 (모듈명이 숫자로 시작해 일반 import 불가)
_spec = importlib.util.spec_from_file_location(
    "crawl02", str(Path(__file__).parent / "02_crawl_messages.py"))
_m02 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_m02)
parse_messages = _m02.parse_messages
archive_code_to_sortkey = _m02.archive_code_to_sortkey
NR_START_ARCHIVES = _m02.NR_START_ARCHIVES

# Token Bucket (03과 동일 설정: 6.7 req/s, burst 10) — 단일 프로세스로 전 WG 처리
_bucket_lock = threading.Lock()
_bucket_tokens = 10.0
_bucket_last = time.monotonic()
BUCKET_RATE = 6.7
BUCKET_CAP = 10.0


def _acquire_token():
    global _bucket_tokens, _bucket_last
    while True:
        with _bucket_lock:
            now = time.monotonic()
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
    headers = source_headers()
    for attempt in range(max_retries):
        _acquire_token()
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
        except requests.RequestException:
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
    if (type(workers) is not int or workers < 1 or type(timeout) is not int or timeout <= 0
            or recent is not None and (type(recent) is not int or recent < 1)):
        raise ValueError('workers, timeout, recent는 양의 정수여야 합니다')
    archives_path = data_raw_path("emails", wg_key) / "archives.jsonl"
    index_path = data_raw_path("emails", wg_key) / "message_index.jsonl"
    log_dir = log_path("emails", wg_key)
    log_dir.mkdir(parents=True, exist_ok=True)

    if not archives_path.exists():
        print(f"  ✗ [{wg_key}] archives.jsonl 없음 → 01_crawl_archives.py 먼저 실행")
        return {"added": 0, "codes_touched": 0, "failed": ["archives.jsonl 없음"]}

    # archives 로드 + NR 시작점 필터 (02와 동일 기준)
    archives = load_archive_records(archives_path, require_url=True)
    start_archive = NR_START_ARCHIVES.get(wg_key)
    start_key = archive_code_to_sortkey(start_archive) if start_archive else 0
    if start_key:
        archives = [a for a in archives if archive_code_to_sortkey(a["archive_code"]) >= start_key]

    # 기존 인덱스 로드: (code,msg_id) 키 + 코드별 카운트
    identities = index_identities(index_path)
    existing_keys = {(code, msg_id) for code, ids in identities.items() for msg_id in ids}
    our_count = {code: len(ids) for code, ids in identities.items()}

    # --recent K: 최신 K개 코드만 대조 (기본: 전수). 신규 코드(인덱스에 없는 코드)는
    # recent 범위 밖이어도 항상 포함 — 누락 복구 보장.
    archives_sorted = sorted(archives, key=lambda a: archive_code_to_sortkey(a["archive_code"]))
    if only_codes:
        want = set(only_codes)
        if not want <= {a['archive_code'] for a in archives_sorted}:
            raise ValueError('선택한 archive_code가 대상 inventory에 없습니다')
        targets = [a for a in archives_sorted if a["archive_code"] in want]
    elif recent:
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
        return {"added": 0, "codes_touched": 0}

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
                if code != futures[fut]['archive_code']:
                    raise ValueError('요청한 archive와 반환된 신원이 다릅니다')
                done += 1
                if msgs is None:
                    failed_codes.append(code)
                    continue
                fetched_ids = set()
                if not isinstance(msgs, list):
                    raise ValueError(f'{code}: 메시지 목록 형식을 확인하세요')
                for msg in msgs:
                    if (not isinstance(msg, dict) or msg.get('archive_code') != code
                            or not isinstance(msg.get('msg_id'), str) or not msg['msg_id'].strip()
                            or msg['msg_id'] in fetched_ids):
                        raise ValueError(f'{code}: 반환된 메시지 신원을 확인하세요')
                    fetched_ids.add(msg['msg_id'])
                if identities.get(code, set()) - fetched_ids:
                    failed_codes.append(code)
                    continue
                additions = [msg for msg in msgs if (code, msg['msg_id']) not in seen_keys]
                offset = out_f.tell()
                try:
                    content = ''.join(json.dumps(msg, ensure_ascii=False) + '\n' for msg in additions)
                    out_f.write(('\n' if needs_separator and additions else '') + content)
                    out_f.flush()
                    os.fsync(out_f.fileno())
                except BaseException:
                    out_f.seek(offset)
                    out_f.truncate()
                    out_f.flush()
                    raise
                seen_keys.update((code, msg['msg_id']) for msg in additions)
                if additions:
                    needs_separator = False
                    new_per_code[code] = len(additions)
                added += len(additions)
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
        print(f"  ⚠ [{wg_key}] A1 실패 {len(failed_codes)}개: {failed_codes[:10]}")
        fp = log_dir / f"refresh_failed_codes_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        write_atomic(fp, "\n".join(failed_codes))

    return {"added": added, "codes_touched": len(new_per_code),
            "failed": failed_codes}


def main():
    ap = argparse.ArgumentParser(description='ETSI 메시지 인덱스 증분 갱신 (02 보강)')
    ap.add_argument('--wg', default='ALL', help='RAN1 / RAN1,RAN2 / ALL')
    ap.add_argument('--workers', type=int, default=15)
    ap.add_argument('--recent', type=int, default=None,
                    help='최신 K개 코드만 대조 (신규 코드는 항상 포함). 미지정 시 전수')
    ap.add_argument('--timeout', type=int, default=60,
                    help='A1 fetch timeout(초). COVID 거대 페이지 재대조 시 120 권장')
    ap.add_argument('--codes', default=None,
                    help='특정 코드만 재대조(콤마 구분). COVID 거대 페이지처럼 동시성 '
                         '실패한 코드를 --workers 2 --timeout 150 으로 복구할 때')
    args = ap.parse_args()

    only_codes = None
    if args.codes:
        only_codes = [c.strip() for c in args.codes.split(',') if c.strip()]

    if args.wg.upper() == 'ALL':
        targets = list(WG_LIST_NAMES.keys())
    else:
        targets = [w.strip().upper() for w in args.wg.split(',')]
    invalid = [w for w in targets if w not in WG_LIST_NAMES]
    if invalid:
        ap.error(f"잘못된 WG 이름: {invalid}")

    if args.workers < 1 or args.timeout <= 0 or (args.recent is not None and args.recent < 1):
        ap.error("workers, timeout, recent는 양수여야 합니다")
    grand = 0
    failed = False
    for wg in targets:
        try:
            r = refresh_wg(wg, workers=args.workers, recent=args.recent,
                           timeout=args.timeout, only_codes=only_codes)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f'[{wg}] 실패: {exc}')
            failed = True
            continue
        grand += r["added"]
        failed = failed or bool(r.get("failed"))
    print(f"\n{'='*60}")
    print(f"전체 증분 갱신 완료: {grand}줄 추가")
    print(f"{'='*60}")
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
