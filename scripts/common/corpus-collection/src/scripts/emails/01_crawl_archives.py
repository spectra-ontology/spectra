#!/usr/bin/env python3
"""
ETSI 3GPP 메일링 리스트 아카이브 목록 수집기

등록된 RAN WG1~WG5와 TSG_RAN 메일링 리스트에서 NR 수집 시작일 이후의
아카이브(월/주차별) 목록을 수집하여 archives.jsonl로 저장한다.

Usage:
    python3 src/scripts/emails/01_crawl_archives.py --wg RAN2
    python3 src/scripts/emails/01_crawl_archives.py --wg ALL
    python3 src/scripts/emails/01_crawl_archives.py --wg RAN1,RAN3 --force
"""

import json
import time
import argparse
import requests
from bs4 import BeautifulSoup

from pathlib import Path
from datetime import datetime

BASE_URL = "https://list.etsi.org/scripts/wa.exe"

import sys
sys.path.insert(0, str(Path(__file__).parent))
from common import (source_headers, WG_LIST_NAMES, data_raw_path, write_atomic,
                    archive_code_year_month, load_archive_records)

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]

# 절대 규칙 1: NR Study Item 시작 (2016-03 = 1603A) 이후 archive만 수집
# Rel-15 정식 frozen은 2017-02이지만, NR 관련 논의는 2016 SI 단계부터 시작됨
# YYMM의 2자리 연도(YY)를 세기 보정한 YYYYMM(=201603)로 비교한다.
NR_CUTOFF_YYYYMM = 201603

def is_nr_archive_code(archive_code: str) -> bool:
    """archive_code가 NR 컷오프(1603A) 이후인지 판단.

    형식 YYMM[A-E] 및 분할본 YYMM[A-E]_N. 2자리 연도(YY)라 세기 보정 필수.
    예: 9911A=1999-11(컷오프 이전), 1603A=2016-03(컷오프),
    2108D_1=2021-08(분할본, 수집 대상). 공용 파서의 세기 경계를 따른다.
    """
    date = archive_code_year_month(archive_code)
    return bool(date) and date[0] * 100 + date[1] >= NR_CUTOFF_YYYYMM


def fetch_page(url):
    """URL fetch, 실패 시 None 반환"""
    headers = source_headers()
    try:
        resp = requests.get(url, headers=headers, timeout=30)
        resp.raise_for_status()
        return resp.text
    except Exception as e:
        print(f"  ✗ fetch 실패: {url} → {e}")
        return None


def crawl_archives(wg_key):
    """특정 WG의 전체 아카이브 목록 수집"""
    list_name = WG_LIST_NAMES[wg_key]
    url = f"{BASE_URL}?A0={list_name}"
    out_path = data_raw_path("emails", wg_key) / "archives.jsonl"

    print(f"\n{'='*60}")
    print(f"[{wg_key}] 아카이브 목록 수집")
    print(f"  URL: {url}")
    print(f"  출력: {out_path}")
    print(f"{'='*60}")

    html = fetch_page(url)
    if not html:
        print(f"  ✗ [{wg_key}] 메인 페이지 fetch 실패")
        return 0

    soup = BeautifulSoup(html, 'html.parser')

    archives = []
    seen = set()
    for a in soup.find_all('a', href=True):
        href = a['href']
        # ?A1=ind[YYMM][A-E]&L=... 패턴만 수집
        if 'A1=ind' not in href:
            continue
        # archive_code 추출 (예: ind2603D → 2603D)
        try:
            code_part = href.split('A1=ind')[1].split('&')[0]
        except IndexError:
            continue

        # 절대 규칙 1: NR Study Item(1603A) 이전 archive 제외
        if not is_nr_archive_code(code_part) or code_part in seen:
            continue
        seen.add(code_part)

        label = a.get_text(strip=True)

        archives.append({
            "wg": wg_key,
            "archive_code": code_part,
            "label": label,
            "url": f"https://list.etsi.org/scripts/wa.exe?A1=ind{code_part}&L={list_name}",
            "crawled_at": datetime.now().isoformat()
        })

    if not archives:
        print(f"  ✗ [{wg_key}] 아카이브 링크를 찾지 못했습니다")
        return 0

    out_path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(out_path, ''.join(json.dumps(record, ensure_ascii=False) + '\n'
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
        parser.error(f"잘못된 WG 이름: {invalid}")

    print(f"대상 WG: {targets}")
    total = 0
    failed = False
    for wg in targets:
        out_path = data_raw_path("emails", wg) / "archives.jsonl"
        if out_path.exists() and not args.force:
            try:
                count = len(load_archive_records(out_path, require_url=True))
            except (OSError, ValueError) as exc:
                print(f'[{wg}] 기존 archive 목록을 확인하세요: {exc} (--force로 재수집)')
                failed = True
                continue
            print(f"\n[{wg}] archives.jsonl 이미 존재 ({count}개) → 스킵 (--force로 재수집)")
            total += count
            continue
        count = crawl_archives(wg)
        total += count
        failed = failed or count == 0

    print(f"\n{'='*60}")
    print(f"완료: 총 {total}개 아카이브 수집")
    print(f"{'='*60}")
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
