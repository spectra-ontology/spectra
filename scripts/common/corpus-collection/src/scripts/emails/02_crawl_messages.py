#!/usr/bin/env python3
"""
ETSI 3GPP 메일링 리스트 메시지 인덱스 수집기

archives.jsonl을 읽어 각 아카이브 페이지의 메시지 목록(제목/발신자/날짜/링크)을
수집하여 message_index.jsonl로 저장.

Usage:
    python3 src/scripts/emails/02_crawl_messages.py --wg RAN2
    python3 src/scripts/emails/02_crawl_messages.py --wg ALL --workers 10
    python3 src/scripts/emails/02_crawl_messages.py --wg RAN2 --limit 5
    python3 src/scripts/emails/02_crawl_messages.py --wg RAN1 --start-archive 1604A
"""

import json
import time
import threading
import argparse
import requests
import os

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

# common.py 사용
import sys
sys.path.insert(0, str(Path(__file__).parent))
from common import source_headers, WG_LIST_NAMES, data_raw_path, log_path, load_archive_records, write_atomic

_PROJECT = next(p for p in Path(__file__).resolve().parents
                if (p / "scripts/common/common/email_message_index.py").is_file())
sys.path.insert(0, str(_PROJECT / "scripts/common/common"))
from email_message_index import (NR_START_ARCHIVES, archive_code_to_sortkey, parse_message_index,
                                 index_identities, archive_receipt)  # noqa: E402

# Rate limiting: 전체 요청 간격 제어
_rate_lock = threading.Lock()
_last_request_time = 0.0
RATE_LIMIT_SEC = 0.5  # 요청 간 최소 간격


def fetch_with_rate_limit(url, max_retries=3):
    """Rate limit 적용하여 URL fetch.

    429 는 60초 대기 후 다시 시도하되, 02b·03 과 같이 시도 횟수에 상한(max_retries)을 둔다.
    상한이 없으면 429 가 계속될 때 재귀 한도까지 대기가 쌓인다.
    """
    global _last_request_time
    headers = source_headers()
    for attempt in range(max_retries):
        with _rate_lock:
            elapsed = time.time() - _last_request_time
            if elapsed < RATE_LIMIT_SEC:
                time.sleep(RATE_LIMIT_SEC - elapsed)
            _last_request_time = time.time()

        try:
            resp = requests.get(url, headers=headers, timeout=30)
            resp.raise_for_status()
            return resp.text
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else 0
            if code == 429 and attempt < max_retries - 1:
                print(f"  ⚠ Too Many Requests, 60초 대기 후 재시도: {url}")
                time.sleep(60)
                continue
            print(f"  ✗ HTTP {code}: {url}")
            return None
        except Exception as e:
            print(f"  ✗ fetch 실패: {url} → {e}")
            return None
    return None


def parse_messages(html, wg_key, archive_code, archive_url):
    """공용 파서로 목록 구조와 선택한 메일링 리스트의 신원을 검사합니다."""
    return parse_message_index(html, list_name=WG_LIST_NAMES[wg_key], wg=wg_key,
                               archive_code=archive_code, archive_url=archive_url)


def crawl_archive(archive_record, wg_key):
    """아카이브 1개 처리: fetch → parse → 메시지 목록 반환"""
    archive_code = archive_record["archive_code"]
    url = archive_record["url"]

    html = fetch_with_rate_limit(url)
    if not html:
        print(f"  ✗ [{wg_key}] {archive_code}: fetch 실패")
        return archive_code, None

    try:
        messages = parse_messages(html, wg_key, archive_code, url)
    except ValueError as exc:
        print(f"  ✗ [{wg_key}] {archive_code}: {exc}")
        return archive_code, None
    print(f"  ✓ [{wg_key}] {archive_code}: {len(messages)}개 메시지")
    return archive_code, messages


def crawl_messages_for_wg(wg_key, workers=10, limit=None, start_archive=None,
                          all_archives=False):
    """특정 WG의 전체 메시지 인덱스 수집

    start_archive=None 은 「지정하지 않음」이라 WG별 NR 기본 시작 코드를 쓴다.
    all_archives=True 는 「시작 필터를 끈다」는 명시 선택이라 기본값으로 되돌리지 않는다.
    두 뜻을 같은 None 하나로 넘기면 --all 이 기본 필터에 다시 묶인다.
    """
    if all_archives and start_archive is not None:
        raise ValueError("all_archives 와 start_archive 는 함께 줄 수 없다")
    if workers < 1 or (limit is not None and limit < 1):
        raise ValueError('workers와 limit은 양수여야 합니다')
    if start_archive is not None and not archive_code_to_sortkey(start_archive):
        raise ValueError('시작 archive 코드를 확인하세요')
    archives_path = data_raw_path("emails", wg_key) / "archives.jsonl"
    index_path = data_raw_path("emails", wg_key) / "message_index.jsonl"
    log_dir = log_path("emails", wg_key)
    receipt_path = log_dir / '02_completed_archives.json'

    if not archives_path.exists():
        print(f"  ✗ [{wg_key}] archives.jsonl 없음 → 01_crawl_archives.py 먼저 실행")
        raise FileNotFoundError(archives_path)

    # 전체 아카이브 로드
    archives = load_archive_records(archives_path, require_url=True)

    # start_archive 기본값: WG별 NR 시작 코드
    if start_archive is None and not all_archives:
        start_archive = NR_START_ARCHIVES.get(wg_key)
    start_key = archive_code_to_sortkey(start_archive) if start_archive else 0

    # start_archive 이후 아카이브만 필터링
    if start_key:
        archives = [a for a in archives if archive_code_to_sortkey(a["archive_code"]) >= start_key]

    # 한 행의 존재는 archive 전체 수집의 증거가 아니다. 수집 완료 기록은 저장된 신원 집합과
    # 다운로드 URL이 모두 일치할 때만 재사용한다. 완료 기록이 없는 기존 index는 중복 없이 보충한다.
    identities = index_identities(index_path)
    completed = {}
    if receipt_path.exists():
        try:
            saved = json.loads(receipt_path.read_text(encoding='utf-8'))
            if isinstance(saved, dict) and saved.get('version') == 1 and isinstance(saved.get('archives'), dict):
                completed = saved['archives']
        except (OSError, ValueError):
            print(f'  ⚠ 완료 검증 기록을 읽지 못해 선택한 archive를 다시 확인합니다: {receipt_path}')
    processed_codes = {a['archive_code'] for a in archives
                       if completed.get(a['archive_code']) ==
                       archive_receipt(a['url'], identities.get(a['archive_code'], set()))}
    seen_keys = {(code, msg_id) for code, ids in identities.items() for msg_id in ids}

    pending = [a for a in archives if a["archive_code"] not in processed_codes]
    if limit:
        pending = pending[:limit]

    print(f"\n{'='*60}")
    print(f"[{wg_key}] 메시지 인덱스 수집")
    print(f"  시작 아카이브: {start_archive or '전체'}")
    print(f"  대상 아카이브: {len(archives)}, 처리 완료: {len(processed_codes)}, 대기: {len(pending)}")
    print(f"  workers: {workers}, rate limit: {RATE_LIMIT_SEC}초")
    print(f"{'='*60}")

    if not pending:
        print(f"  ✓ [{wg_key}] 모두 처리됨")
        return 0

    total_messages = 0
    failed_archives = []
    needs_separator = False
    if index_path.exists() and index_path.stat().st_size:
        with index_path.open('rb') as existing:
            existing.seek(-1, os.SEEK_END)
            needs_separator = existing.read(1) != b'\n'
    # JSONL append 모드로 저장 (resume 지원)
    with open(index_path, 'a', encoding='utf-8') as out_f:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(crawl_archive, a, wg_key): a for a in pending}
            for future in as_completed(futures):
                archive_code, messages = future.result()
                if archive_code != futures[future]['archive_code']:
                    raise ValueError('요청한 archive와 반환된 신원이 다릅니다')
                if messages is None:
                    failed_archives.append(archive_code)
                    continue
                # 전체 응답을 먼저 검증한 뒤 한 archive의 append를 발행한다.
                fetched_ids = set()
                if not isinstance(messages, list):
                    raise ValueError(f'{archive_code}: 메시지 목록 형식을 확인하세요')
                for msg in messages:
                    if (not isinstance(msg, dict) or msg.get('archive_code') != archive_code
                            or not isinstance(msg.get('msg_id'), str) or not msg['msg_id'].strip()
                            or msg['msg_id'] in fetched_ids):
                        raise ValueError(f'{archive_code}: 반환된 메시지 신원을 확인하세요')
                    fetched_ids.add(msg['msg_id'])
                if identities.get(archive_code, set()) - fetched_ids:
                    failed_archives.append(archive_code)
                    continue
                additions = []
                for msg in messages:
                    key = (msg.get("archive_code", ""), msg.get("msg_id", ""))
                    if key in seen_keys:
                        continue  # 중복 (archive_code,msg_id) 쓰지 않음
                    additions.append(msg)
                offset = out_f.tell()
                try:
                    content = ''.join(json.dumps(msg, ensure_ascii=False) + '\n' for msg in additions)
                    out_f.write(('\n' if needs_separator and additions else '') + content)
                    out_f.flush()
                    os.fsync(out_f.fileno())
                except BaseException:
                    # 정상적인 Python 중단·쓰기 오류에는 해당 archive의 부분 append를 되돌린다.
                    out_f.seek(offset)
                    out_f.truncate()
                    out_f.flush()
                    raise
                for msg in additions:
                    seen_keys.add((archive_code, msg['msg_id']))
                if additions:
                    needs_separator = False
                identities.setdefault(archive_code, set()).update(fetched_ids)
                total_messages += len(additions)
                completed[archive_code] = archive_receipt(futures[future]['url'], fetched_ids)
                write_atomic(receipt_path, json.dumps({'version': 1, 'archives': completed},
                                                     ensure_ascii=False, sort_keys=True))

    print(f"  ✓ [{wg_key}] 완료: {total_messages}개 메시지 인덱싱")
    if failed_archives:
        raise RuntimeError(f"아카이브 요청 실패: {failed_archives}")
    return total_messages


def main():
    parser = argparse.ArgumentParser(description='ETSI 메일 메시지 인덱스 수집')
    parser.add_argument('--wg', default='ALL',
                        help='수집할 WG (예: RAN2, RAN1,RAN3, ALL)')
    parser.add_argument('--workers', type=int, default=10,
                        help='병렬 workers 수 (기본: 10)')
    parser.add_argument('--limit', type=int, default=None,
                        help='테스트용: 아카이브 처리 개수 제한')
    start_group = parser.add_mutually_exclusive_group()
    start_group.add_argument('--start-archive', default=None,
                             help='수집 시작 아카이브 코드 (예: 1604A). 미지정 시 WG별 NR 기본값 사용')
    start_group.add_argument('--all', action='store_true',
                             help='시작 필터 없이 전체 수집')
    args = parser.parse_args()

    if args.wg.upper() == 'ALL':
        targets = list(WG_LIST_NAMES.keys())
    else:
        targets = [w.strip().upper() for w in args.wg.split(',')]

    invalid = [w for w in targets if w not in WG_LIST_NAMES]
    if invalid:
        parser.error(f"잘못된 WG 이름: {invalid}")

    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("workers와 limit은 양수여야 합니다")
    total = 0
    failed = False
    for wg in targets:
        try:
            total += crawl_messages_for_wg(wg, workers=args.workers, limit=args.limit,
                                           start_archive=args.start_archive,
                                           all_archives=args.all)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"[{wg}] 실패: {exc}")
            failed = True

    print(f"\n{'='*60}")
    print(f"전체 완료: {total}개 메시지 인덱싱")
    print(f"{'='*60}")
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
