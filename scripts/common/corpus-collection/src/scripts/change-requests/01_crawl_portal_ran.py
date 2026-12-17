#!/usr/bin/env python3
"""
3GPP Portal Change Request 통합 크롤러 - RAN (37/38-series) — POST 방식
=======================================================================

ASP.NET ViewState와 PostBack 필드를 수집해 스펙 번호로 POST 검색한다.

- 스펙 목록: data/data_raw/specs/spec_master_list.csv 의 37/38-series (동적 로드)
- 스펙별 검색, 3000건(서버 측 페이지 크기 상한) 초과 시 페이지네이션
  (Release 콤보는 RadTreeView ClientState 구조라 텍스트 POST가 무시됨 — 실측)
- 출력 스키마는 기존과 동일: {"Rel-15": [CR...], ...} (02_classify 호환)
- NR-only: target_release가 Rel-15 이상인 CR만 유지(상한 없음, NR_RELEASES 는 출력에 늘 두는 기본 키)
- 빈 결과 판정: 「N items in M pages」의 총계가 0이고 결과 행도 없으면 0건으로 처리한다.
  표지 총계를 읽지 못하거나 수집 행이 기대치의 MIN_COMPLETE_RATIO(0.99) 미만이면 실패한다.
  다중 페이지에서는 조회 실패한 페이지 분량을 기대치에서 빼고 검사한다.
  페이지 조회 실패가 있으면 수집 행과 기존 행을 합치고, 예외로 끝난 스펙은 기존 행을 유지한다.
  두 경우 모두 해당 스펙을 실패로 기록하고 종료 코드 1을 반환한다.
- 안전장치: 새 수집분이 기존 대비 95% 미만이면 truth를 덮어쓰지 않고
  logs/change-requests/tsg_ran/에 rejected 사본을 남기고 exit 1
  (truth 빈 파일 덮어쓰기 사고 재발 방지)

Usage:
    python3 src/scripts/change-requests/01_crawl_portal_ran.py
    python3 src/scripts/change-requests/01_crawl_portal_ran.py --spec 38.331

Output:
    data/data_raw/change-requests/portal_data_all_ran.json
"""
import csv
import json
import re
import sys
import time
import argparse
import requests
from bs4 import BeautifulSoup
from pathlib import Path
from datetime import datetime

BASE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'meetings'))
from ran_common import source_headers, write_text_atomic


BASE_URL = "https://portal.3gpp.org/ChangeRequests.aspx"

MASTER_LIST = BASE / "data/data_raw/specs/spec_master_list.csv"
OUTPUT_PATH = BASE / "data/data_raw/change-requests/portal_data_all_ran.json"
REJECT_DIR = BASE / "logs/change-requests/tsg_ran"

NR_RELEASES = ["Rel-15", "Rel-16", "Rel-17", "Rel-18", "Rel-19", "Rel-20"]

# 안전장치: 새 총량이 기존의 이 비율 미만이면 교체 거부
MIN_KEEP_RATIO = 0.95

# 스펙 하나의 완전성: 받은 행이 표지 총계(gap 제외)의 이 비율 미만이면 절단으로 올린다.
# 페이지네이션 최종 확인과 한 페이지 결과 확인이 같은 값을 쓴다.
MIN_COMPLETE_RATIO = 0.99


def load_ran_specs():
    """카탈로그에서 37/38-series 스펙 번호 로드 (RAN 전체, NR-only)"""
    with open(MASTER_LIST, encoding='utf-8') as f:
        specs = sorted({
            row['spec_number'] for row in csv.DictReader(f)
            if row['spec_number'].startswith(('37.', '38.'))
        })
    return specs


SEARCH_PREFIX = 'dnn$ctr600$ChangeRequestList$rpbCrSearch$i0$'


def _fill_search_fields(data, spec_number, tsg_status):
    data[SEARCH_PREFIX + 'txtSpecificationNumber'] = spec_number
    data[SEARCH_PREFIX + 'rcbTsgStatus'] = tsg_status
    data[SEARCH_PREFIX + 'HeaderTemplate$SelectPageSize'] = '3000'


def _parse_pager(soup):
    """표지에서 (총계, 페이지 수)를 읽고, 판독할 수 없으면 (None, None)을 반환한다."""
    pager = soup.find('div', {'class': 'rgWrap rgInfoPart'})
    m = re.search(r'(\d+)\s+items?\s+in\s+(\d+)\s+pages?', pager.get_text()) if pager else None
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def search_post(session, spec_number, tsg_status='approved'):
    """
    POST 방식으로 CR 검색. 매번 초기 페이지에서 hidden field를 수집해 검색.

    주의: ReleaseSearchControl$rcbReleases에 텍스트를 POST해도 서버가 무시한다
    (RadTreeView 체크박스 + ClientState 구조). release 필터 대신 페이지네이션 사용.

    Returns: (total_items, total_pages, soup). 표지를 읽지 못하면 앞의 둘은 None.
    """
    r = session.get(BASE_URL, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, 'html.parser')

    data = {}
    for inp in soup.find_all('input', {'type': 'hidden'}):
        name = inp.get('name', '')
        if name:
            data[name] = inp.get('value', '')

    _fill_search_fields(data, spec_number, tsg_status)
    data[SEARCH_PREFIX + 'btnSearch'] = 'Search'
    data['__EVENTTARGET'] = ''
    data['__EVENTARGUMENT'] = ''

    r2 = session.post(BASE_URL, data=data, timeout=180)
    r2.raise_for_status()
    soup2 = BeautifulSoup(r2.text, 'html.parser')

    total_items, total_pages = _parse_pager(soup2)
    return total_items, total_pages, soup2


def goto_page(session, soup, spec_number, page_num, tsg_status='approved'):
    """
    검색 결과 페이지에서 페이저 링크(__doPostBack 대상)를 파싱해 page_num으로 이동.
    결과 페이지의 hidden field(ViewState)를 그대로 갖고 가야 동작한다.

    Returns: 새 soup (이동 실패 시 None)
    """
    target = None
    for a in soup.find_all('a', href=re.compile(r'__doPostBack')):
        if a.get_text(strip=True) == str(page_num):
            m = re.search(r"__doPostBack\('([^']+)'", a['href'])
            if m:
                target = m.group(1)
                break
    if not target:
        return None

    data = {}
    for inp in soup.find_all('input', {'type': 'hidden'}):
        name = inp.get('name', '')
        if name:
            data[name] = inp.get('value', '')

    _fill_search_fields(data, spec_number, tsg_status)
    data['__EVENTTARGET'] = target
    data['__EVENTARGUMENT'] = ''

    r = session.post(BASE_URL, data=data, timeout=180)
    r.raise_for_status()
    return BeautifulSoup(r.text, 'html.parser')


def parse_cr_table(soup):
    """CR 테이블 파싱. 중복/빈 row 필터링 포함."""
    tables = soup.find_all('table', {'class': 'rgMasterTable'})
    data_table = None
    for table in tables:
        rows = table.find_all('tr', {'class': ['rgRow', 'rgAltRow']})
        if len(rows) > 0:
            data_table = table
            break

    if not data_table:
        return []

    rows = data_table.find_all('tr', {'class': ['rgRow', 'rgAltRow']})
    cr_list = []

    for row in rows:
        cells = row.find_all('td')
        if len(cells) < 18:
            continue

        spec = cells[2].get_text(strip=True)
        cr_num = cells[3].get_text(strip=True)
        if not spec or not cr_num:
            continue

        wg_tdoc_cell = cells[9]
        wg_tdoc_link = wg_tdoc_cell.find('a')
        tsg_tdoc_cell = cells[13]
        tsg_tdoc_link = tsg_tdoc_cell.find('a')

        cr_data = {
            'spec_number': spec,
            'cr_number': cr_num,
            'revision': cells[4].get_text(strip=True),
            'cr_category': cells[5].get_text(strip=True),
            'impacted_version': cells[6].get_text(strip=True),
            'target_release': cells[7].get_text(strip=True),
            'title': cells[8].get_text(strip=True),
            'wg_tdoc': wg_tdoc_cell.get_text(strip=True),
            'wg_tdoc_url': wg_tdoc_link['href'] if wg_tdoc_link and wg_tdoc_link.has_attr('href') else '',
            'wg_status': cells[10].get_text(strip=True),
            'wg_meeting': cells[11].get_text(strip=True),
            'wg_source': cells[12].get_text(strip=True),
            'tsg_tdoc': tsg_tdoc_cell.get_text(strip=True),
            'tsg_tdoc_url': tsg_tdoc_link['href'] if tsg_tdoc_link and tsg_tdoc_link.has_attr('href') else '',
            'tsg_ftp_url': '',
            'tsg_status': cells[14].get_text(strip=True),
            'tsg_meeting': cells[15].get_text(strip=True),
            'tsg_source': cells[16].get_text(strip=True),
            'new_version': cells[17].get_text(strip=True),
            'work_items': cells[18].get_text(strip=True) if len(cells) > 18 else '',
            'remarks': cells[19].get_text(strip=True) if len(cells) > 19 else ''
        }
        cr_list.append(cr_data)

    return cr_list


def dedup_crs(cr_list):
    """(spec_number, cr_number, revision) 기준 중복 제거"""
    seen = set()
    unique = []
    for cr in cr_list:
        key = (cr['spec_number'], cr['cr_number'], cr['revision'])
        if key not in seen:
            seen.add(key)
            unique.append(cr)
    return unique


def crawl_spec(session, spec_number):
    """
    개별 스펙의 TSG-approved CR 크롤링.
    3000건 이하: 1회 검색. 초과: 페이지네이션 (페이지 크기 3000, 서버 측 상한).
    """
    print(f"    {spec_number}...", end=" ", flush=True)

    total_items, total_pages, soup = search_post(session, spec_number)

    if total_items is None:
        rows = parse_cr_table(soup)
        raise RuntimeError(f"{spec_number}: 표지 총계를 읽지 못함(행 {len(rows)}) — 확인되지 않은 결과")

    if total_items == 0:
        if parse_cr_table(soup):
            raise RuntimeError(f"{spec_number}: 표지 총계 0 인데 행이 있음 — 표지 판독 오류")
        print("0 CRs (표지 0)")
        return [], [], 0

    if total_pages == 1:
        rows = parse_cr_table(soup)
        if len(rows) < total_items * MIN_COMPLETE_RATIO:
            raise RuntimeError(
                f"{spec_number}: 한 페이지 수집 부족 ({len(rows)}/{total_items} rows) — 절단, 확인되지 않은 결과")
        crs = dedup_crs(rows)
        if len(crs) < total_items * MIN_COMPLETE_RATIO:
            raise RuntimeError(f"{spec_number}: 중복 제거 후 수집 부족 ({len(crs)}/{total_items})")
        if any(cr['spec_number'] != spec_number for cr in crs):
            raise RuntimeError(f"{spec_number}: 검색 결과에 다른 스펙이 포함됨")
        print(f"{len(crs)} CRs")
        return crs, [], total_items

    print(f"{total_items:,} items ({total_pages}p) → 페이지네이션")
    all_crs = parse_cr_table(soup)
    gap_pages = []
    gap_capacity = 0  # 절단 페이지에 들어 있어야 했던 행 수 합

    for page in range(2, total_pages + 1):
        # 절단 응답은 기대치의 1% 미만(실측 3~8 rows)인 반면, 페이지 경계 정렬 허수는
        # 수 행 수준(실측 94/101=93%)이라 50% 임계값으로 판별 (33.501 오탐 교훈).
        # 50% 이상인 어중간한 부족은 일단 수용 — 최종 완전성 체크(0.99)가 잡는다.
        if page < total_pages:
            expected_min = int(3000 * 0.5)
        else:
            expected_min = max(1, int((total_items - 3000 * (total_pages - 1)) * 0.5))
        rows = None
        for attempt in range(1, 4):
            time.sleep(3 if attempt == 1 else 20)
            nsoup = goto_page(session, soup, spec_number, page)
            if nsoup is None:
                print(f"      p{page}: 페이저 링크 없음 (시도 {attempt}/3)")
                continue
            got = parse_cr_table(nsoup)
            if len(got) >= expected_min:
                soup = nsoup
                rows = got
                break
            print(f"      p{page}: {len(got)} rows < 기대 {expected_min} — 절단 의심, 재시도 ({attempt}/3)")
        if rows is None:
            # 서버측 결정적 절단(p2 버그, 4페이지+ 결과) — 페이지를 건너뛰고 gap으로 보고.
            cap = 3000 if page < total_pages else total_items - 3000 * (total_pages - 1)
            gap_pages.append(page)
            gap_capacity += cap
            print(f"      p{page}: ✗ 3회 모두 절단 — 건너뜀 (gap, {cap}행 분량)")
            continue
        print(f"      p{page}: {len(rows)} rows")
        all_crs.extend(rows)

    expected_items = total_items - gap_capacity
    if len(all_crs) < expected_items * MIN_COMPLETE_RATIO:
        raise RuntimeError(
            f"{spec_number}: 페이지네이션 수집 부족 ({len(all_crs)}/{expected_items} rows, gap 제외 기준)")
    all_crs = dedup_crs(all_crs)
    if len(all_crs) < expected_items * MIN_COMPLETE_RATIO:
        raise RuntimeError(f"{spec_number}: 중복 제거 후 수집 부족 ({len(all_crs)}/{expected_items})")
    if any(cr['spec_number'] != spec_number for cr in all_crs):
        raise RuntimeError(f"{spec_number}: 검색 결과에 다른 스펙이 포함됨")
    print(f"      → 합계: {len(all_crs)} CRs" + (f" (gap p{gap_pages})" if gap_pages else ""))
    return all_crs, gap_pages, total_items


_REL_RE = re.compile(r'^Rel-(\d+)$')

def is_nr_release(rel):
    """Rel-15 이후 전부 NR 대상 (절대 규칙 1). 상한 하드코딩 금지 — Rel-21+ 자동 포함."""
    m = _REL_RE.match(rel or '')
    return bool(m) and int(m.group(1)) >= 15


def group_by_release(cr_list):
    """CR 리스트를 target_release 기준 {Rel-NN: [...]}로 묶음 (NR-only 필터)"""
    grouped = {rel: [] for rel in NR_RELEASES}  # 기본 키 유지 (스키마 안정성)
    skipped = 0
    for cr in cr_list:
        rel = cr['target_release']
        if is_nr_release(rel):
            grouped.setdefault(rel, []).append(cr)  # Rel-21+ 신규 키 자동 생성
        else:
            skipped += 1  # pre-NR (Rel-14 이하) 또는 release 미상
    # 빈 release 키는 제거하지 않음 (스키마 안정성)
    return grouped, skipped


def total_of(data):
    return sum(len(v) for v in data.values())


def main():
    parser = argparse.ArgumentParser(description='3GPP RAN CR 크롤러 (POST)')
    parser.add_argument('--spec', help='특정 스펙만 (예: 38.331)', default=None)
    args = parser.parse_args()

    print("=" * 70)
    print("3GPP Change Request 크롤러 (RAN 37/38-series) — POST")
    print("=" * 70)
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    specs = load_ran_specs()
    if not specs:
        print("✗ 카탈로그에 수집할 37/38-series 스펙이 없습니다")
        return 1
    if args.spec:
        specs = [s for s in specs if s == args.spec]
        if not specs:
            print(f"✗ {args.spec}: 카탈로그에 없는 스펙")
            sys.exit(1)
    print(f"Target: {len(specs)} specs (37/38-series), TSG-approved, {NR_RELEASES[0]} 이상")
    print("=" * 70)

    session = requests.Session()
    session.headers.update(source_headers())

    # 기존 truth 로드 (gap-merge·안전장치에 사용)
    old_data = {}
    if OUTPUT_PATH.exists():
        with open(OUTPUT_PATH, encoding='utf-8') as f:
            old_data = json.load(f)

    all_crs = []
    failed_specs = []
    for i, spec in enumerate(specs, 1):
        if i % 50 == 0:
            print(f"  --- progress {i}/{len(specs)} ---")
        try:
            crs, gap_pages, total_items = crawl_spec(session, spec)
            if gap_pages:
                failed_specs.append(spec)
                # gap-merge: 절단 페이지 분량을 기존 truth(NR-only)와 키 합집합으로 보강.
                # 신규 수집분 우선. truth는 NR 필터 후라 포탈 총량과 직접 비교 불가 — 보고만.
                old_rows = [cr for rows in old_data.values() for cr in rows
                            if cr['spec_number'] == spec]
                merged = {(c['spec_number'], c['cr_number'], c['revision']): c for c in old_rows}
                for c in crs:
                    merged[(c['spec_number'], c['cr_number'], c['revision'])] = c
                print(f"      gap-merge: 신규 {len(crs):,} ∪ 기존 {len(old_rows):,} → {len(merged):,} "
                      f"(포탈 총량 {total_items:,}, 전 release 기준)")
                crs = list(merged.values())
            all_crs.extend(crs)
        except Exception as e:
            print(f"    {spec}: ✗ {e}")
            failed_specs.append(spec)
            # 전체 크롤 모드에서 일시 오류(연결 중단 등)로 스펙이 통째로 사라지는 것 방지
            old_rows = [cr for rows in old_data.values() for cr in rows
                        if cr['spec_number'] == spec]
            if old_rows:
                print(f"      → 기존 {len(old_rows)}건 유지 (재크롤 권장)")
                all_crs.extend(old_rows)
        time.sleep(3)

    all_crs = dedup_crs(all_crs)
    new_data, skipped = group_by_release(all_crs)

    # --spec 모드: 해당 스펙만 교체 (0건이면 기존 보존)
    if args.spec:
        new_spec_crs = total_of(new_data)
        if new_spec_crs == 0:
            old_spec_crs = sum(
                1 for crs in old_data.values() for cr in crs
                if cr['spec_number'] == args.spec
            )
            if old_spec_crs > 0:
                print(f"\n✗ 안전장치: {args.spec} 신규 0건인데 기존 {old_spec_crs}건 존재 — 교체하지 않음")
                sys.exit(1)
        merged = {}
        for rel in sorted(set(old_data) | set(new_data)):
            kept = [cr for cr in old_data.get(rel, []) if cr['spec_number'] != args.spec]
            kept.extend(new_data.get(rel, []))
            merged[rel] = kept
        new_data = merged

    # 안전장치: 전체 모드에서 새 총량이 기존 대비 급감하면 교체 거부
    old_total, new_total = total_of(old_data), total_of(new_data)
    if not args.spec and old_total > 0 and new_total < old_total * MIN_KEEP_RATIO:
        REJECT_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        reject_path = REJECT_DIR / f"portal_ran_rejected_{ts}.json"
        write_text_atomic(reject_path, json.dumps(new_data, ensure_ascii=False, indent=2))
        print(f"\n✗ 안전장치 발동: 신규 {new_total:,} < 기존 {old_total:,} × {MIN_KEEP_RATIO}")
        print(f"  truth 미교체. 거부분 보관: {reject_path}")
        if failed_specs:
            print(f"  실패 스펙 {len(failed_specs)}개: {failed_specs[:10]}")
        sys.exit(1)

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(OUTPUT_PATH, json.dumps(new_data, ensure_ascii=False, indent=2))
    session.close()

    print("\n" + "=" * 70)
    print("크롤링 완료 - 통계")
    print("=" * 70)
    for rel in sorted(new_data):
        print(f"{rel}: {len(new_data[rel]):,} CRs")
    print(f"\nTotal: {new_total:,} CRs (기존 {old_total:,}, pre-NR 제외 {skipped:,})")
    if failed_specs:
        print(f"실패 스펙 {len(failed_specs)}개: {failed_specs}")
    print(f"✓ Output: {OUTPUT_PATH}")
    print("=" * 70)

    return 1 if failed_specs else 0


if __name__ == "__main__":
    sys.exit(main())
