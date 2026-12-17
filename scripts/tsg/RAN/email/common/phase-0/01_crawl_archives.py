#!/usr/bin/env python3
"""
ETSI 3GPP 메일링 리스트 아카이브 목록 수집기

RAN1~5 + TSG_RAN(6단위)의 전체 아카이브(월/주차별) 목록을 수집하여 archives.jsonl로 저장.

Usage:
    python3 scripts/tsg/RAN/email/common/phase-0/01_crawl_archives.py --wg RAN2
    python3 scripts/tsg/RAN/email/common/phase-0/01_crawl_archives.py --wg ALL
    python3 scripts/tsg/RAN/email/common/phase-0/01_crawl_archives.py --wg RAN1,RAN3 --force
"""

import json
import time
import argparse
import requests
from contextlib import closing

from pathlib import Path
from datetime import datetime

BASE_URL = "https://list.etsi.org/scripts/wa.exe"

import sys
sys.path.insert(0, str(Path(__file__).parent))
from common import source_headers, WG_LIST_NAMES, is_nr_archive_code, source_path, archive_links

_PROJECT = next(p for p in Path(__file__).resolve().parents
                if (p / "scripts/common/common/email_message_index.py").is_file())
sys.path.insert(0, str(_PROJECT / "scripts/common/common"))
from email_message_index import load_archive_records  # noqa: E402
from atomic_io import write_text_atomic  # noqa: E402


def fetch_page(url):
    """URL fetch, 실패 시 None 반환"""
    try:
        with closing(requests.get(url, headers=source_headers(), timeout=30, allow_redirects=False)) as resp:
            resp.raise_for_status()
            if resp.status_code != 200:
                return None
            return resp.text
    except requests.RequestException as e:
        print(f"  ✗ fetch 실패: {url} → {e}")
        return None


def crawl_archives(wg_key):
    """특정 WG의 전체 아카이브 목록 수집

    반환값: 저장한 아카이브 수. 페이지를 받지 못했거나 아카이브 링크가 없으면 None 이다.
    0 으로 돌려주면 「아카이브가 0개다」와 구별되지 않아 호출부가 실패를 볼 수 없다.
    """
    list_name = WG_LIST_NAMES[wg_key]
    url = f"{BASE_URL}?A0={list_name}"
    out_path = source_path(wg_key) / "archives.jsonl"

    print(f"\n{'='*60}")
    print(f"[{wg_key}] 아카이브 목록 수집")
    print(f"  URL: {url}")
    print(f"  출력: {out_path}")
    print(f"{'='*60}")

    html = fetch_page(url)
    if not html:
        print(f"  ✗ [{wg_key}] 메인 페이지 fetch 실패")
        return None

    archives = []
    for code_part, label in archive_links(html, wg_key):
        # 절대 규칙 1: NR Study Item(1603A) 이전 archive 제외
        if not is_nr_archive_code(code_part):
            continue

        archives.append({
            "wg": wg_key,
            "archive_code": code_part,
            "label": label,
            "url": f"https://list.etsi.org/scripts/wa.exe?A1=ind{code_part}&L={list_name}",
            "crawled_at": datetime.now().isoformat()
        })

    if not archives:
        print(f"  ✗ [{wg_key}] 아카이브 링크를 찾지 못했습니다")
        return None

    out_path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(out_path, ''.join(json.dumps(record, ensure_ascii=False) + '\n'
                                        for record in archives))

    print(f"  ✓ [{wg_key}] {len(archives)}개 아카이브 저장 완료")
    time.sleep(1.0)
    return len(archives)


def main():
    parser = argparse.ArgumentParser(description='ETSI 메일링 리스트 아카이브 목록 수집')
    parser.add_argument('--wg', default='ALL',
                        help='수집할 WG (예: RAN2, RAN1,RAN3, ALL)')
    parser.add_argument('--force', action='store_true',
                        help='이미 존재하는 archives.jsonl도 재수집')
    args = parser.parse_args()

    if args.wg.upper() == 'ALL':
        targets = list(WG_LIST_NAMES.keys())
    else:
        targets = [w.strip().upper() for w in args.wg.split(',')]

    invalid = [w for w in targets if w not in WG_LIST_NAMES]
    if invalid:
        print(f"✗ 잘못된 WG 이름: {invalid}. 사용 가능: {list(WG_LIST_NAMES.keys())}")
        return 2

    print(f"대상 WG: {targets}")
    total = 0
    failed_wgs = []
    for wg in targets:
        out_path = source_path(wg) / "archives.jsonl"
        if out_path.exists() and not args.force:
            try:
                count = len(load_archive_records(out_path, require_url=True))
            except (OSError, ValueError) as exc:
                print(f'[{wg}] 기존 archive 목록을 확인하세요: {exc} (--force로 재수집)')
                failed_wgs.append(wg)
                continue
            print(f"\n[{wg}] archives.jsonl 이미 존재 ({count}개) → 스킵 (--force로 재수집)")
            total += count
            continue
        n = crawl_archives(wg)
        if n is None:
            failed_wgs.append(wg)
        else:
            total += n

    print(f"\n{'='*60}")
    print(f"끝: 총 {total}개 아카이브 수집")
    if failed_wgs:
        print(f"✗ 실패한 WG: {failed_wgs}")
    print(f"{'='*60}")
    return 1 if failed_wgs else 0


if __name__ == '__main__':
    sys.exit(main())
