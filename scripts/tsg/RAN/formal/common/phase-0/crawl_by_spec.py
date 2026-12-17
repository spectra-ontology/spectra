#!/usr/bin/env python3
"""
CR 목록 크롤러 (spec 별 검색)

3GPP Portal 의 CR 검색을 WG 매핑의 TS 마다, Release 마다 따로 돌려 TSG 에서 approved 된 CR 을
모은다. workitem 으로 검색하면 그 workitem 에 속한 CR 만 나오므로 spec 으로 검색한다.
출력은 Release 마다 `change-requests/{WG}/source/{Release}/metadata/cr_list.csv` 이다.

Usage:
    # 전체 Release (코드를 아는 Release 와 이미 있는 Rel-N 폴더, N ≥ 15, 상한 없음)
    python3 scripts/tsg/RAN/formal/common/phase-0/crawl_by_spec.py --wg RAN3

    # 일부 Release
    python3 scripts/tsg/RAN/formal/common/phase-0/crawl_by_spec.py --wg RAN2 --releases Rel-18 Rel-19

    # RELEASES 에 코드가 없는 Release 는 Portal Release 목록에서 확인한 코드를 함께 준다
    python3 scripts/tsg/RAN/formal/common/phase-0/crawl_by_spec.py --wg RAN5 --releases Rel-21 --release-code Rel-21=<코드>

    # dry-run (크롤링만, 저장 안 함)
    python3 scripts/tsg/RAN/formal/common/phase-0/crawl_by_spec.py --wg RAN2 --dry-run

    # 기존 CSV 가 없는 Release 를 처음 만든다(받은 결과를 사람이 확인한 뒤)
    python3 scripts/tsg/RAN/formal/common/phase-0/crawl_by_spec.py --wg RAN2 --releases Rel-19 --accept-first-seed

    # 기존 CSV 의 CR 이 Portal 에서 실제로 빠진 것을 확인했을 때, 그 키만 제거를 받아들인다
    python3 scripts/tsg/RAN/formal/common/phase-0/crawl_by_spec.py --wg RAN2 --releases Rel-19 --accept-removed removed.csv

완결 계약: spec 하나 · Release 하나의 검색마다 결과 표 위 표지의 「N items in M pages」 총계를 읽어,
받은 행이 총계보다 적으면(절단) 실패로 올린다. 표가 없는 HTTP 200, 데이터 행으로 표시된 행을 20칸으로
읽지 못한 경우, 행은 있는데 총계를 읽지 못한 경우도 실패다. 행이 없는 결과는 표지로 가른다. 표지가
총계 0 을 명시하면 확인된 0 이고, 표지가 없거나 총계가 0 보다 큰데 행이 없으면(절단) 미확인이다.
미확인 spec 이 하나라도 있으면 그 Release 를 기록하지 않는다. spec 마다 판정을 `LAST_SPEC_STATUS` 와
출력에 남긴다.

Release 범위: Rel-N(N ≥ 15) 전부이고 상한을 두지 않는다. Portal 검색에 쓰는 Release 코드는 Portal Release
목록에서 확인한 값만 쓰고 번호에서 추정하지 않는다. 코드를 모르는 Release 는 건너뛰지 않고 실패(보류)로 올린다.
bootstrap의 정상 빈 Release 수용은 별도 opt-in 경로다. 현재 공식 코드·정확한 검색조건·전 spec의
0건 표지를 독립 2회 확인하고, 각 회차에서 과거 Release의 양성 대조가 성공했음을 원문·URL·UTC·SHA가 담긴 기록으로 확인한다.
일반 CLI의 전 spec 0건 보호와 기존 비어 있지 않은 CSV의 키 손실 보호는 유지한다.
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlparse, parse_qs

import requests
from bs4 import BeautifulSoup


# === Configuration ===
PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())

BASE_URL = "https://portal.3gpp.org/ChangeRequests.aspx"

# Portal 요청 사이에 쉬는 초. 짧은 간격으로 수천 건을 보내면 IP 가 차단된다
# (docs/tsg/build/phase-0/README.md 「3GPP Portal IP 차단」). WG 는 하나씩 차례로 돌린다.
REQUEST_INTERVAL = 3

# 대상 Release 는 Rel-N(N ≥ 15) 전부이고 상한이 없다. 이름이 이 꼴이면 아래 코드 표에 없다는 이유로 막지 않는다.
NR_FIRST_RELEASE = 15
RELEASE_NAME = re.compile(r'^Rel-(\d+)$')

# Portal 검색의 Release 코드. Portal Release 목록에서 확인한 값만 둔다(대상 Release 목록이 아니다).
# 여기에 없는 Release 는 --release-code 로 확인한 코드를 받거나, 받을 때까지 보류(실패)한다.
RELEASES = {
    "Rel-15": "190",
    "Rel-16": "191",
    "Rel-17": "192",
    "Rel-18": "193",
    "Rel-19": "194",
}

# 실행에서 --release-code 로 받은 코드. RELEASES 와 함께 본다.
RELEASE_CODE_OVERRIDES: dict[str, str] = {}
VERIFIED_RELEASE_CODES: dict[str, str] = {}
LAST_RELEASE_DISCOVERY: dict = {}

# 결과 표 위 RadGrid 표지의 「N items in M pages」. 같은 Portal 을 읽던 corpus-collection
# 01_crawl_portal_ran.py 의 _parse_pager 와 같은 꼴이다.
PAGER_TOTAL = re.compile(r'(\d+)\s+items?\s+in\s+(\d+)\s+pages?')

# 데이터 행 표지. 이 class 가 붙은 행은 모두 CR 한 건이어야 한다.
DATA_ROW_CLASSES = {"rgRow", "rgAltRow"}

sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "common" / "common"))
from source_http import source_headers  # noqa: E402
import axis  # noqa: E402 — WG 경로는 axis.tree_path 로만 조립한다

# 마지막 fetch_release 의 spec 별 판정. Phase-11 처럼 모듈을 불러 쓰는 쪽이 실패 뒤에 읽는다.
LAST_SPEC_STATUS: dict[str, dict] = {}
LAST_PAGE_RECEIPT: dict = {}
LAST_RELEASE_PAGES: list[dict] = []
CSV_FIELDS = ['spec_number', 'cr_number', 'revision', 'cr_category', 'impacted_version', 'target_release', 'title',
              'wg_tdoc', 'wg_tdoc_url', 'wg_status', 'wg_meeting', 'wg_source', 'tsg_tdoc', 'tsg_tdoc_url',
              'tsg_ftp_url', 'tsg_status', 'tsg_meeting', 'tsg_source', 'new_version', 'work_items', 'remarks']


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def query_echo_verified(soup, url: str) -> bool:
    """공식 공유 URL·spec 입력·CR 열 이름이 실제 요청과 같은지 확인한다."""
    names = ('q', 'specnumber', 'release', 'tsgstatus', 'pageindex')
    requested = parse_qs(urlparse(url).query)
    links = soup.find_all('input', id=re.compile(r'_CrShareUrl_txtLink$'))
    specs = soup.find_all('input', id=re.compile(r'_txtSpecificationNumber$'))
    if len(links) != 1 or len(specs) != 1 or specs[0].get('value') != requested.get('specnumber', [None])[0]:
        return False
    shared = urlparse(links[0].get('value', ''))
    if shared.scheme + '://' + shared.netloc + shared.path != BASE_URL:
        return False
    echoed = parse_qs(shared.query)
    if any(requested.get(key) != echoed.get(key) for key in names):
        return False
    headers = [[th.get_text(' ', strip=True) for th in table.find_all('th')]
               for table in soup.find_all('table', class_='rgMasterTable')]
    return any(len(row) == 20 and row[2:5] == ['Spec #', 'CR #', 'Revision #']
               and row[7] == 'Target Release' and row[14] == 'CR status at TSG' for row in headers)


def save_page_receipt(response, url: str) -> dict:
    raw = response.content
    sha256 = hashlib.sha256(raw).hexdigest()
    directory = PROJECT_ROOT / 'logs/common/bootstrap/inputs/cr-http'
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'{sha256}.html'
    if path.exists() and path.read_bytes() != raw:
        raise ValueError('Portal HTTP content-address 충돌')
    if not path.exists():
        temporary = path.with_suffix('.tmp'); temporary.write_bytes(raw); os.replace(temporary, path)
    receipt = {'url': url, 'response_url': response.url, 'http_status': response.status_code,
               'retrieved_at': datetime.now(timezone.utc).isoformat(), 'sha256': sha256, 'size_bytes': len(raw),
               'raw_html': path.relative_to(PROJECT_ROOT).as_posix(),
               'tls_ca_bundle': os.environ.get('REQUESTS_CA_BUNDLE') or os.environ.get('CURL_CA_BUNDLE') or 'requests-default'}
    LAST_PAGE_RECEIPT.clear(); LAST_PAGE_RECEIPT.update(receipt)
    atomic_json(directory / (hashlib.sha256(url.encode()).hexdigest() + '-' + sha256 + '.json'), receipt)
    return receipt


def verify_page_receipt(receipt: dict, spec: str, release: str, *, empty: bool) -> None:
    path = PROJECT_ROOT / receipt['raw_html']
    url = build_url(spec, release_code(release))
    if (not path.resolve().is_relative_to(PROJECT_ROOT.resolve()) or path.is_symlink() or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != receipt.get('sha256')
            or path.stat().st_size != receipt.get('size_bytes') or receipt.get('http_status') != 200
            or receipt.get('url') != url or receipt.get('response_url') != url):
        raise ValueError('CR HTTP 원문·URL·상태·SHA 근거 불일치')
    soup = BeautifulSoup(path.read_text(encoding='utf-8'), 'html.parser')
    pager = soup.find('div', class_='rgInfoPart')
    match = PAGER_TOTAL.search(pager.get_text(' ', strip=True)) if pager else None
    if not match or not query_echo_verified(soup, url):
        raise ValueError('CR 요청조건·표 구조·pager 근거 불일치')
    total = int(match.group(1))
    if (empty and total != 0) or (not empty and total <= 0):
        raise ValueError('CR 빈 결과/긍정 control의 실제 pager가 다름')

# WG별 대상 Spec 목록. 매핑 JSON 이 없으면 멈춘다(코드 안의 대체 목록은 없다).
MAPPING_JSON = PROJECT_ROOT / "data" / "inventory" / "RAN" / "wg_spec_mapping.json"


def _load_wg_specs() -> dict[str, list[str]]:
    """JSON에서 WG별 TS 목록 로드. CR은 TS의 WG를 상속하므로 TS 목록 사용."""
    if not MAPPING_JSON.exists():
        print(f"[ERROR] WG-Spec 매핑 파일이 없습니다: {MAPPING_JSON}")
        print("  먼저 3GPP List_of_Specifications에서 매핑을 생성하세요.")
        raise SystemExit(1)
    with open(MAPPING_JSON) as f:
        mapping = json.load(f)
    return {wg: data["TS"] for wg, data in mapping.items() if data.get("TS")}


WG_SPECS = _load_wg_specs()


def build_url(spec_number: str, release_code: str, pageindex: int = 0) -> str:
    """spec 하나 · Release 하나의 검색 결과 한 페이지 URL."""
    params = {
        "q": "1",
        "specnumber": spec_number,
        "release": release_code,
        "tsgstatus": "2",  # approved only
        "pageindex": str(pageindex),
    }
    return f"{BASE_URL}?{urlencode(params)}"


def fetch_page(url: str) -> tuple[list[dict], int | None]:
    """한 페이지의 CR 목록과 표지 총계(읽지 못하면 None).

    요청 실패는 예외로 전달한다. 실패를 빈 목록으로 반환하면 페이지 수집을 조기에 종료할 수 있다.
    HTTP 200이어도 표가 없거나, 데이터 행 표지가 있는 행을 CR 한 건으로 읽지 못하면
    응답 구조 오류로 예외를 발생시킨다.
    """
    resp = requests.get(url, headers=source_headers(), timeout=30)
    receipt = save_page_receipt(resp, url)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, 'html.parser')

    # Portal 의 CR 표에는 id 가 없다. 가장 큰 표에서 td 가 20 칸인 행을 데이터 행으로 읽는다.
    tables = sorted(soup.find_all('table'), key=lambda t: len(t.find_all('tr')), reverse=True)
    if not tables:
        raise RuntimeError(f"표가 없는 HTTP 200 응답 — 오류 화면이나 구조 변경: {url}")
    pager = soup.find('div', class_='rgInfoPart')
    m = PAGER_TOTAL.search(pager.get_text(" ", strip=True)) if pager else None
    total = int(m.group(1)) if m else None

    big_table = tables[0]
    rows = big_table.find_all('tr')

    crs = []
    for row in rows:
        cells = row.find_all('td')
        marked = bool(DATA_ROW_CLASSES & set(row.get('class') or []))
        if len(cells) != 20:
            if marked:
                raise RuntimeError(f"데이터 행을 20칸으로 읽지 못함({len(cells)}칸) — 표 구조 변경: {url}")
            continue
        # 칼럼 매핑:
        # [0] 체크박스, [1] 아이콘, [2] spec, [3] cr_number, [4] revision,
        # [5] category, [6] version, [7] release, [8] title, [9] wg_tdoc,
        # [10] wg_status, [11] wg_meeting, [12] wg_source, [13] tsg_tdoc,
        # [14] tsg_status, [15] tsg_meeting, [16] tsg_source, [17] new_version,
        # [18] work_items, [19] remarks
        cr = {
            'spec_number': cells[2].get_text(strip=True),
            'cr_number': cells[3].get_text(strip=True),
            'revision': cells[4].get_text(strip=True),
            'cr_category': cells[5].get_text(strip=True),
            'impacted_version': cells[6].get_text(strip=True),
            'target_release': cells[7].get_text(strip=True),
            'title': cells[8].get_text(strip=True),
            'wg_tdoc': cells[9].get_text(strip=True),
            'wg_tdoc_url': '',
            'wg_status': cells[10].get_text(strip=True),
            'wg_meeting': cells[11].get_text(strip=True),
            'wg_source': cells[12].get_text(strip=True),
            'tsg_tdoc': cells[13].get_text(strip=True),
            'tsg_tdoc_url': '',
            'tsg_ftp_url': '',
            'tsg_status': cells[14].get_text(strip=True),
            'tsg_meeting': cells[15].get_text(strip=True),
            'tsg_source': cells[16].get_text(strip=True),
            'new_version': cells[17].get_text(strip=True),
            'work_items': cells[18].get_text(strip=True),
            'remarks': cells[19].get_text(strip=True),
        }
        # URL 추출
        for a in cells[9].find_all('a', href=True):
            cr['wg_tdoc_url'] = urljoin(BASE_URL, a['href'])
        for a in cells[13].find_all('a', href=True):
            cr['tsg_tdoc_url'] = urljoin(BASE_URL, a['href'])

        # 빈 spec_number는 건너뜀. 데이터 행 표지가 붙은 행이면 CR 을 잃는 것이므로 올린다.
        if not cr['spec_number']:
            if marked:
                raise RuntimeError(f"데이터 행에 spec 번호가 없음 — 표 구조 변경: {url}")
            continue

        crs.append(cr)
    receipt.update(rows=len(crs), pager_total=total, query_echo_verified=query_echo_verified(soup, url))
    LAST_PAGE_RECEIPT.update(receipt)
    LAST_RELEASE_PAGES.append(receipt)
    atomic_json(PROJECT_ROOT / 'logs/common/bootstrap/inputs/cr-http' /
                (hashlib.sha256(url.encode()).hexdigest() + '-' + receipt['sha256'] + '.json'), receipt)
    return crs, total


def crawl_spec_release_with_total(spec: str, release_name: str,
                                  release_code: str) -> tuple[list[dict], int | None]:
    """한 spec + 한 Release의 전체 CR 과 표지 총계(읽지 못하면 None)를 페이지네이션으로 수집.
    행을 받았으면 완결까지 확인한다.

    빈 페이지가 나오면 끝이다. 새 행이 하나도 없는 페이지(범위 밖 번호에 마지막 페이지를 다시
    돌려주는 경우)에서도 멈춘다 — 그러지 않으면 끝나지 않는다. 멈춘 자리가 정상 끝인지 절단인지는
    표지 총계로 가른다. 총계는 Portal 이 돌려준 행 수라 같은 키가 두 번 나온 행도 센다. 그래서
    중복 제거 전 받은 행 수가 총계보다 적으면 절단으로 올리고, 중복 제거 뒤 키 수가 총계보다 많으면
    총계를 잘못 읽은 것이므로 올린다. 행은 있는데 총계를 읽지 못했거나 페이지마다 총계가 다르면
    완결을 확인할 수 없으므로 올린다. 행이 하나도 없으면 빈 목록과 표지 총계를 돌려주고, 확인된 0
    인지는 fetch_release 가 표지로 가른다.
    """
    all_crs = []
    seen = set()
    expected = None
    page = 0
    while True:
        url = build_url(spec, release_code, page)
        time.sleep(REQUEST_INTERVAL)
        crs, total = fetch_page(url)
        if total is not None:
            if expected is not None and total != expected:
                raise RuntimeError(f"{spec} {release_name}: 페이지마다 총계가 다름 ({expected} → {total})")
            expected = total
        if not crs:
            break
        keys = {_cr_key(cr) for cr in crs}
        if keys <= seen:
            break
        seen |= keys
        all_crs.extend(crs)
        print(f"    page {page}: {len(crs)}건 (누적 {len(all_crs)})")
        page += 1
    if all_crs:
        if expected is None:
            raise RuntimeError(f"{spec} {release_name}: 행은 있으나 총계 표지를 읽지 못함 — 완결을 확인할 수 없다")
        if len(all_crs) < expected:
            raise RuntimeError(f"{spec} {release_name}: 받은 행 {len(all_crs)} 이 표지 총계 {expected} 보다 적음 — 절단")
        if len(seen) > expected:
            raise RuntimeError(f"{spec} {release_name}: 받은 CR {len(seen)} 이 표지 총계 {expected} 보다 많음 — 총계 판독 오류")
    return all_crs, expected


def _cr_key(cr: dict) -> tuple[str, str, str]:
    """CSV 행 하나를 가리키는 키. 같은 CR 이 여러 spec 검색에 걸려도 한 행으로 센다."""
    return (cr['spec_number'], cr['cr_number'], cr['revision'])


def _dedup(crs: list[dict]) -> list[dict]:
    """처음 나온 행을 남기고 같은 키의 행을 뺀다."""
    seen = set()
    unique = []
    for cr in crs:
        key = _cr_key(cr)
        if key not in seen:
            seen.add(key)
            unique.append(cr)
    return unique


def _source_dir(wg: str) -> Path:
    """WG 의 CR 원본 슬롯. Release 마다 `{Release}/metadata/cr_list.csv` 가 놓인다."""
    return axis.tree_path("corpus", wg=wg, doc_type="change-requests", slot="source", root=PROJECT_ROOT)


def is_target_release(release_name: str) -> bool:
    """Rel-N 꼴이고 N ≥ 15 이면 대상이다. 상한은 없다."""
    m = RELEASE_NAME.match(release_name or '')
    return bool(m) and int(m.group(1)) >= NR_FIRST_RELEASE


def release_code(release_name: str) -> str:
    """Portal 검색의 Release 코드. 대상 밖 이름은 ValueError, 코드를 확인하지 않은 대상 Release 는 LookupError."""
    if not is_target_release(release_name):
        raise ValueError(f"대상 Release 가 아님(Rel-N, N ≥ {NR_FIRST_RELEASE}): {release_name}")
    code = VERIFIED_RELEASE_CODES.get(release_name) or RELEASE_CODE_OVERRIDES.get(release_name) or RELEASES.get(release_name)
    if code is None:
        raise LookupError(
            f"{release_name}: Portal Release 코드를 확인하지 않아 보류한다 — Portal Release 목록에서 확인한 코드를 "
            f"--release-code {release_name}=<코드> 로 준다(번호에서 코드를 추정하지 않는다)"
        )
    return code


def set_release_codes(pairs: list[str]) -> None:
    """`Rel-N=코드` 꼴의 확인된 코드를 받는다. RELEASES 에 있는 Release 에 다른 코드를 주면 거부한다."""
    for pair in pairs:
        name, sep, code = pair.partition('=')
        if not sep or not is_target_release(name) or not code.isdigit():
            raise ValueError(f"--release-code 는 Rel-N=숫자코드(N ≥ {NR_FIRST_RELEASE}) 꼴이어야 한다: {pair}")
        known = VERIFIED_RELEASE_CODES.get(name) or RELEASES.get(name) or RELEASE_CODE_OVERRIDES.get(name)
        if known is not None and known != code:
            raise ValueError(f"{name} 의 확인된 코드 {known} 와 다른 코드: {code}")
        RELEASE_CODE_OVERRIDES[name] = code


def parse_release_catalog(html: str) -> dict[str, str]:
    """실제 Target Release RadTreeView의 표시명과 nodeData 값을 교차 확인한다.

    JavaScript를 실행하지 않고 JSON인 초기화 인자만 읽는다. 다른 위젯의 Release 문자열,
    빈 로그인 페이지, 충돌·중복·기존 확인 코드의 변화는 코드 추정 대신 실패시킨다.
    """
    decoder = json.JSONDecoder()
    candidates = []
    for match in re.finditer(r'\$create\(Telerik\.Web\.UI\.RadTreeView\s*,\s*', html):
        try:
            value, _ = decoder.raw_decode(html[match.end():])
        except (ValueError, TypeError) as error:
            raise ValueError("Portal RadTreeView 초기화 JSON 구조 변경") from error
        if not isinstance(value, dict):
            raise ValueError("Portal RadTreeView 인자 형식 변경")
        uid = value.get("_uniqueId", "")
        if "ReleaseSearchControl" in uid and uid.endswith("$rtvReleases"):
            candidates.append(value)
    if len(candidates) != 1:
        raise ValueError("Portal Target Release 위젯을 하나로 확인할 수 없음")
    catalog = candidates[0]
    rows = catalog.get("nodeData")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Portal Release nodeData 없음")
    codes = {}
    used = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Portal Release node 형식 변경")
        name, code = row.get("text"), row.get("value")
        if not isinstance(name, str):
            raise ValueError("Portal Release 표시명 형식 변경")
        if not is_target_release(name):
            continue
        if not isinstance(code, str) or not code.isdigit() or name in codes or code in used:
            raise ValueError("Portal Release 코드·이름 중복 또는 형식 오류")
        codes[name] = code
        used.add(code)
    if any(codes.get(name) != code for name, code in RELEASES.items()):
        raise ValueError("Portal Release 목록의 기존 확인 코드와 충돌·누락")
    soup = BeautifulSoup(html, "html.parser")
    widget = soup.find_all(id=catalog["_uniqueId"].replace("$", "_"))
    if len(widget) != 1:
        raise ValueError("Portal Release 표시 위젯 ID 불일치")
    labels = [node.get_text(strip=True) for node in widget[0].select(".rbText")]
    target_labels = [name for name in labels if is_target_release(name)]
    if len(target_labels) != len(set(target_labels)) or set(target_labels) != set(codes):
        raise ValueError("Portal Release 표시명과 검색 코드 목록이 다름")
    return codes


def refresh_release_codes() -> dict:
    """공식 Portal의 현재 목록을 읽고 받은 HTTP 본문·URL·UTC·SHA를 검증 기록으로 저장한다."""
    url = BASE_URL + "?q=1"
    response = requests.get(url, headers=source_headers(), timeout=60)
    raw = response.content
    sha256 = hashlib.sha256(raw).hexdigest()
    directory = PROJECT_ROOT / "logs/common/bootstrap/inputs/portal-releases"
    directory.mkdir(parents=True, exist_ok=True)
    html_path = directory / f"{sha256}.html"
    if html_path.exists() and html_path.read_bytes() != raw:
        raise ValueError("Portal raw HTTP content-address 충돌")
    if not html_path.exists():
        temporary = html_path.with_suffix(".tmp")
        temporary.write_bytes(raw)
        os.replace(temporary, html_path)
    receipt = {"url": url, "response_url": response.url, "status": response.status_code,
               "retrieved_at": datetime.now(timezone.utc).isoformat(), "sha256": sha256,
               "size_bytes": len(raw), "raw_html": html_path.relative_to(PROJECT_ROOT).as_posix(),
               "tls_ca_bundle": os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE") or "requests-default"}
    path = directory / "latest.json"
    try:
        response.raise_for_status()
        if not response.url.startswith(BASE_URL) or response.status_code != 200:
            raise ValueError("공식 Portal 이외의 응답 또는 비정상 HTTP 상태")
        codes = parse_release_catalog(response.text)
        for name, code in RELEASE_CODE_OVERRIDES.items():
            if codes.get(name) != code:
                raise ValueError(f"수동 Release 코드가 현재 공식 목록과 다름: {name}")
        receipt.update(status="verified", http_status=response.status_code, codes=codes)
    except Exception as error:
        receipt.update(verification="rejected", reason=str(error))
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        raise
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    VERIFIED_RELEASE_CODES.clear()
    VERIFIED_RELEASE_CODES.update(codes)
    LAST_RELEASE_DISCOVERY.clear()
    LAST_RELEASE_DISCOVERY.update(receipt)
    return receipt


def discover_releases(wg: str, *, refresh: bool = True) -> list[str]:
    """현재 공식 목록과 이 WG 기존 source 폴더의 합. 새 Release의 코드는 추정하지 않는다."""
    if refresh:
        refresh_release_codes()
    names = set(RELEASES) | set(RELEASE_CODE_OVERRIDES) | set(VERIFIED_RELEASE_CODES)
    source = _source_dir(wg)
    if source.is_dir():
        names |= {p.name for p in source.iterdir() if p.is_dir() and is_target_release(p.name)}
    return sorted(names, key=lambda n: int(RELEASE_NAME.match(n).group(1)))


def release_csv_path(wg: str, release_name: str) -> Path:
    """Release 하나의 cr_list.csv 경로."""
    return _source_dir(wg) / release_name / "metadata" / "cr_list.csv"


def fetch_release(wg: str, release_name: str, *, allow_verified_empty: bool = False) -> list[dict]:
    """WG 의 대상 spec 전체에서 한 Release 의 approved CR 을 받는다. Phase-11 CR-0 도 이 함수를 부른다.

    요청 실패와 spec별 전체 수집 확인 실패(crawl_spec_release_with_total)는 예외로 전달한다. 행이 없는 spec 은
    표지가 총계 0 을 명시하면 확인된 0 이고, 표지가 없거나 총계가 0 보다 크면(절단) 미확인이다. 기존
    CSV 에 행이 있던 spec 이 확인된 0 이 되어도 그 키를 지우는 것은 write_release_csv 의 키 손실 거부가
    막는다. 미확인 spec이 하나라도 있으면 Release CSV 저장 전에 예외를 발생시킨다. 모든 spec 을 합쳐 0건이면
    Portal 이 접속을 막을 때 돌려주는 빈 표와 가를 수 없으므로 기본 경로에서는 RuntimeError를 발생시킨다. spec 별 판정은
    `LAST_SPEC_STATUS` 에 남는다(complete · confirmed_empty · unconfirmed_empty · failed).
    """
    if wg not in WG_SPECS:
        raise ValueError(f"WG-Spec 매핑에 없는 WG: {wg}")
    code = release_code(release_name)
    LAST_SPEC_STATUS.clear()
    LAST_RELEASE_PAGES.clear()
    crs = []
    for spec in WG_SPECS[wg]:
        print(f"  {spec}:")
        try:
            found, total = crawl_spec_release_with_total(spec, release_name, code)
        except Exception as e:
            LAST_SPEC_STATUS[spec] = {"status": "failed", "reason": str(e)}
            raise
        reason = None
        if found:
            status = "complete"
        elif total == 0:
            status = "confirmed_empty"
        else:
            status = "unconfirmed_empty"
            reason = "표지 없음" if total is None else f"표지 총계 {total} 인데 행 없음(절단)"
        LAST_SPEC_STATUS[spec] = {"status": status, "rows": len(found), "pager_total": total}
        if reason:
            LAST_SPEC_STATUS[spec]["reason"] = reason
        print(f"    → {len(found)}건 ({status}{', ' + reason if reason else ''})")
        crs.extend(found)
    unique = _dedup(crs)
    unconfirmed = [s for s, v in LAST_SPEC_STATUS.items() if v["status"] == "unconfirmed_empty"]
    if unconfirmed:
        raise RuntimeError(
            f"{wg} {release_name}: 표지가 0 을 명시하지 않은 빈 결과 spec {len(unconfirmed)}개 — 확인되지 않은 0 "
            f"({', '.join(unconfirmed)}). 이 Release 를 기록하지 않는다"
        )
    if not unique:
        if allow_verified_empty and LAST_RELEASE_DISCOVERY.get('status') == 'verified':
            if (LAST_RELEASE_DISCOVERY.get('codes', {}).get(release_name) != code
                    or len(LAST_RELEASE_PAGES) != len(WG_SPECS[wg])):
                raise RuntimeError('CR 빈 Release의 공식 코드/전수 HTTP 근거 없음')
            by_spec = {parse_qs(urlparse(row['url']).query)['specnumber'][0]: row for row in LAST_RELEASE_PAGES}
            if set(by_spec) != set(WG_SPECS[wg]):
                raise RuntimeError('CR 빈 Release의 spec별 원문 증거 누락')
            for spec, receipt in by_spec.items():
                verify_page_receipt(receipt, spec, release_name, empty=True)
            return []  # bootstrap이 별도 양성 control + 독립2회 + 기존 키 보호 후에만 header CSV를 쓴다.
        raise RuntimeError(
            f"{wg} {release_name}: 모든 spec 의 표지가 총계 0 — 기록할 CR 이 없다"
        )
    print(f"\n✓ {release_name}: {len(unique)} unique CRs (중복 제거 전 {len(crs)})")
    return unique


def positive_control(wg: str, target_release: str) -> dict:
    """과거 Release에서 행·총계·검색 조건이 일치하는 응답을 찾고 원문 검증 기록을 반환한다."""
    target_number = int(RELEASE_NAME.fullmatch(target_release).group(1))
    prior = [name for name in LAST_RELEASE_DISCOVERY.get('codes', {})
             if is_target_release(name) and int(RELEASE_NAME.fullmatch(name).group(1)) < target_number]
    # 이미 운영하던 Rel-19 이하를 먼저 대조하고 그 외 현재 목록의 이전 Release도 확인한다.
    prior.sort(key=lambda name: (int(RELEASE_NAME.fullmatch(name).group(1)) <= 19,
                                int(RELEASE_NAME.fullmatch(name).group(1))), reverse=True)
    for release in prior:
        for spec in WG_SPECS[wg]:
            time.sleep(REQUEST_INTERVAL)
            rows, total = fetch_page(build_url(spec, release_code(release)))
            if rows and total is not None and total >= len(rows) and all(
                    row['spec_number'] == spec and row['target_release'] == release
                    and row['tsg_status'].lower() == 'approved' for row in rows):
                receipt = dict(LAST_PAGE_RECEIPT)
                verify_page_receipt(receipt, spec, release, empty=False)
                return {'spec': spec, 'release': release, 'rows': len(rows), 'pager_total': total,
                        'receipt': receipt}
    raise RuntimeError(f'{wg} {target_release}: 알려진 과거 Release의 실제 양성 control을 확인하지 못함')


def write_verified_empty_csv(output_path: Path, proof: dict) -> int:
    """전수 0 두 번 + 실제 양성 control 두 번이 있는 최초/기존 빈 CSV만 기록한다."""
    if (proof.get('rows') != 0 or proof.get('independent_passes') != 2
            or len(proof.get('positive_controls', [])) != 2
            or proof.get('release_discovery', {}).get('status') != 'verified'):
        raise ValueError('빈 CR CSV의 독립 검증·양성 control 근거 없음')
    if output_path.exists():
        with output_path.open(newline='', encoding='utf-8') as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != CSV_FIELDS or next(reader, None) is not None:
                raise ValueError('기존 CR 행 또는 다른 스키마를 빈 CSV로 바꾸지 않음')
    for control in proof['positive_controls']:
        verify_page_receipt(control['receipt'], control['spec'], control['release'], empty=False)
    passes = proof.get('empty_pass_pages', [])
    expected = set(WG_SPECS[proof['wg']])
    if len(passes) != 2:
        raise ValueError('빈 CR의 두 전수 HTTP 수집 근거 없음')
    for pages in passes:
        if set(pages) != expected:
            raise ValueError('빈 CR의 전수 spec 원문 근거 누락')
        for spec, receipt in pages.items():
            verify_page_receipt(receipt, spec, proof['release'], empty=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_name(output_path.name + '.tmp')
    with temporary.open('w', newline='', encoding='utf-8') as stream:
        csv.DictWriter(stream, fieldnames=CSV_FIELDS).writeheader()
    os.replace(temporary, output_path)
    return 0


def save_csv(crs: list[dict], output_path: Path):
    """CSV 저장."""
    if not crs:
        print("  ⚠ No data to save")
        return

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = CSV_FIELDS
    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(crs)
    print(f"  ✓ Saved {len(crs)} CRs to {output_path}")


def load_key_file(path: Path) -> set[tuple[str, str, str]]:
    """제거를 받아들일 키 목록. cr_list.csv 와 같은 spec_number · cr_number · revision 열을 가진 CSV."""
    with open(path, newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        missing = {'spec_number', 'cr_number', 'revision'} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path}: 키 열이 없음 ({', '.join(sorted(missing))})")
        return {_cr_key(row) for row in reader}


def write_release_csv(crs: list[dict], output_path: Path, *, accept_first_seed: bool = False,
                      accept_removed: set[tuple[str, str, str]] | None = None) -> int:
    """Release CSV를 새 CR 목록으로 교체하며 승인하지 않은 기존 CR 누락은 예외로 거부한다.

    새 결과에 없는 기존 CR 은 대개 일부만 받았다는 신호다(workitem 단위 검색, 끊긴 페이지네이션,
    막힌 접속). Portal 에서 실제로 빠진 것인지는 크롤러가 가를 수 없으므로, 사람이 확인한 키만
    accept_removed 로 받아들이고 그 키를 출력에 남긴다. 그 밖의 기존 키가 새 결과에 없으면 RuntimeError를 발생시킨다.
    기존 CSV 가 없으면 견줄 키가 없어 부분 결과를 가릴 수 없으므로 accept_first_seed 가 있어야 쓴다.
    임시 파일에 쓴 뒤 한 번에 바꾼다.
    """
    if not crs:
        raise ValueError(f"저장할 CR 이 없음: {output_path}")
    if output_path.exists():
        with open(output_path, newline='', encoding='utf-8') as f:
            old = {_cr_key(row) for row in csv.DictReader(f)}
        lost = old - {_cr_key(cr) for cr in crs}
        accepted = lost & (accept_removed or set())
        lost -= accepted
        if lost:
            sample = ", ".join("/".join(k) for k in sorted(lost)[:5])
            raise RuntimeError(
                f"{output_path}: 기존 CR {len(lost)}건이 새 결과에 없음 ({sample}) — 덮어쓰지 않는다"
            )
        for key in sorted(accepted):
            print(f"  제거 수용: {'/'.join(key)}")
    elif not accept_first_seed:
        raise RuntimeError(
            f"{output_path}: 기존 CSV 가 없어 부분 결과를 가릴 수 없음 — 결과를 확인한 뒤 --accept-first-seed 로 다시 실행한다"
        )
    tmp = output_path.with_name(output_path.name + ".tmp")
    save_csv(crs, tmp)
    os.replace(tmp, output_path)
    return len(crs)


def main():
    parser = argparse.ArgumentParser(description='CR list crawler (spec-based)')
    parser.add_argument('--wg', required=True, choices=list(WG_SPECS.keys()))
    parser.add_argument('--releases', nargs='+', default=None,
                        help='Rel-N(N ≥ 15). 생략하면 코드를 아는 Release 와 이미 있는 Rel-N 폴더 전부')
    parser.add_argument('--release-code', nargs='+', default=[], metavar='Rel-N=CODE',
                        help='RELEASES 에 없는 Release 의 Portal 코드(Portal Release 목록에서 확인한 값)')
    parser.add_argument('--dry-run', action='store_true', help='크롤링만, 저장 안 함')
    parser.add_argument('--accept-first-seed', action='store_true',
                        help='기존 CSV 가 없는 Release 를 처음 쓴다(받은 결과를 확인한 뒤에만)')
    parser.add_argument('--accept-removed', type=Path, metavar='KEY_CSV',
                        help='Portal 에서 빠진 것을 확인한 키(spec_number, cr_number, revision 열) — 이 키의 제거만 받아들인다')
    args = parser.parse_args()
    accept_removed = load_key_file(args.accept_removed) if args.accept_removed else None
    try:
        set_release_codes(args.release_code)
    except ValueError as e:
        parser.error(str(e))
    if args.releases is None:
        args.releases = discover_releases(args.wg)
    outside = [r for r in args.releases if not is_target_release(r)]
    if outside:
        parser.error(f"대상 Release 가 아님(Rel-N, N ≥ {NR_FIRST_RELEASE}): {', '.join(outside)}")

    specs = WG_SPECS[args.wg]
    print("=" * 80)
    print(f"CR CSV Crawler (spec-based) — {args.wg}")
    print(f"Specs: {', '.join(specs)}")
    print(f"Releases: {', '.join(args.releases)}")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 80)

    failed = []
    for rel_name in args.releases:
        print(f"\n{'='*60}")
        print(f"Crawling {rel_name}")
        print(f"{'='*60}")
        try:
            unique_crs = fetch_release(args.wg, rel_name)
            if not args.dry_run:
                write_release_csv(unique_crs, release_csv_path(args.wg, rel_name),
                                  accept_first_seed=args.accept_first_seed, accept_removed=accept_removed)
        except Exception as e:
            print(f"  ✗ {rel_name}: {e}")
            failed.append(rel_name)

    print(f"\n{'='*80}")
    print(f"실패: {', '.join(failed)}" if failed else "완료")
    print(f"{'='*80}")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
