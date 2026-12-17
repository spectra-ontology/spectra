"""
common.py — ETSI 이메일 수집 공통 상수/유틸리티 (SPECTRA Email Layer Phase-0)

디렉토리 구조 (TSG-first · 단위 아래 처리 단계):
  data/corpus/tsg/RAN/email/{단위}/source/...  ← 원본 mailbox (crawl 산출)
  data/corpus/tsg/RAN/email/{단위}/derived/...    ← 정제 산출 (quote 제거·threads·attachments)
  data/corpus/tsg/RAN/email/{단위}/...         ← 정규 레코드 (스레드 정규화·앵커·dedup, Phase-1/2 SSoT 입력)
  logs/tsg/RAN/email/{단위}/...                ← 수집 로그

단위 = RAN1~5 + TSG_RAN (6단위, flat — tsg_group 중간층 없음).
TSG_RAN = plenary 심의 이메일(RP-WID 아님; data/ TR 타입의 6번째 단위와 평행).

배경: 외부 수집 파이프라인(18 WG, tsg_group 트리)을 6단위 flat 규약으로 포트.
SoT: docs/tsg/RAN/email/email_layer_plan.md §1
LLM 호출: 0건 (순수 ETSI LISTSERV 크롤러).
"""

import argparse
import json
import re
import sys
from pathlib import Path

# scripts/tsg/RAN/email/common/phase-0/common.py → .git 을 가진 조상 = 리포 루트
WORKSPACE_ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
sys.path.insert(0, str(WORKSPACE_ROOT / "scripts" / "common" / "common"))
from source_http import source_headers  # noqa: E402
import axis  # noqa: E402

# Email Layer 수집 단위 (RAN1~5 + TSG_RAN). ETSI LISTSERV 리스트 이름 매핑.
WG_LIST_NAMES = {
    "RAN1": "3GPP_TSG_RAN_WG1",
    "RAN2": "3GPP_TSG_RAN_WG2",
    "RAN3": "3GPP_TSG_RAN_WG3",
    "RAN4": "3GPP_TSG_RAN_WG4",
    "RAN5": "3GPP_TSG_RAN_WG5",
    "TSG_RAN": "3GPP_TSG_RAN",
}


# 절대 규칙 1: NR Study Item 시작 (2016-03 = 1603A) 이후 archive만 수집
# 01_crawl_archives 가 이 기준으로 모으고, verify_emails_etsi 가 같은 기준으로 ETSI 목록과 대조한다.
# Rel-15 정식 frozen은 2017-02이지만, NR 관련 논의는 2016 SI 단계부터 시작됨
# YYMM의 2자리 연도(YY)를 세기 보정한 YYYYMM(=201603)로 비교한다.
NR_CUTOFF_YYYYMM = 201603

# 아카이브 코드: YYMM[A-E] 또는 고트래픽 주차 분할본 YYMM[A-E]_N
# (예: 2108D_1). 분할 접미사 _N 미허용 시 분할 아카이브가 통째로 누락된다.
ARCHIVE_CODE_RE = re.compile(r'^(\d{2})(\d{2})[A-E](?:_\d+)?$')


def load_draft_thread(path: Path, wg_key: str) -> dict | None:
    """생성 스레드는 엄격히 읽고, 사용자 JSON은 소비 대상에서 제외한다.

    예약 파일명과 기존 thread_key/messages 형식을 소유 경계로 사용한다.
    개별 단계의 필드·날짜·신원 계약은 해당 사용 코드가 추가 검사한다.
    """
    reserved = bool(re.fullmatch(r'.+_[0-9a-f]{12}', path.stem))
    if path.is_symlink():
        if reserved:
            raise ValueError(f'생성 스레드는 일반 파일이어야 합니다: {path}')
        return None
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        if reserved:
            raise
        return None
    if not reserved and not (isinstance(value, dict) and 'thread_key' in value and 'messages' in value):
        return None
    if (not isinstance(value, dict) or value.get('wg') != wg_key
            or not isinstance(value.get('thread_key'), str)
            or not isinstance(value.get('messages'), list) or not value['messages']
            or any(not isinstance(message, dict) for message in value['messages'])):
        raise ValueError(f'스레드 객체·WG·메시지 목록이 다릅니다: {path}')
    return value


def parse_archive_code(value: str) -> str:
    """CLI 범위에 쓸 실제 월·주차 코드를 검증한다."""
    code = value.strip().upper()
    match = ARCHIVE_CODE_RE.fullmatch(code)
    if not match or not 1 <= int(match.group(2)) <= 12:
        raise argparse.ArgumentTypeError("아카이브 코드는 YYMM[A-E] 또는 YYMM[A-E]_N 형식이어야 합니다")
    return code


def positive_int(value) -> int:
    """0을 무제한 수집으로 해석하지 않도록 수집 개수·병렬도 입력을 제한한다."""
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError("1 이상의 정수가 필요합니다") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("1 이상의 정수가 필요합니다")
    return parsed


def is_nr_archive_code(archive_code: str) -> bool:
    """archive_code가 NR 컷오프(1603A) 이후인지 판단.

    형식 YYMM[A-E] 및 분할본 YYMM[A-E]_N. 2자리 연도(YY)라 세기 보정 필수.
    예: 9911A=1999-11(컷오프 이전), 1603A=2016-03(컷오프),
    2108D_1=2021-08(분할본, 수집 대상). YY>=80이면 1900년대.
    """
    if not archive_code:
        return False
    # NNNN (1999~2000 옛 ETSI 형식) — 무조건 X
    if len(archive_code) == 4 and archive_code.isdigit():
        return False
    m = ARCHIVE_CODE_RE.match(archive_code)
    if not m or not 1 <= int(m.group(2)) <= 12:
        return False
    yy = int(m.group(1))
    mm = int(m.group(2))
    year = 1900 + yy if yy >= 80 else 2000 + yy
    return (year * 100 + mm) >= NR_CUTOFF_YYYYMM


def unit_path(wg_key: str) -> Path:
    """data/corpus/tsg/RAN/email/{단위}/ 경로 반환.

    단위의 뿌리이자 정규 레코드(Phase-1/2 SSoT 입력)가 놓이는 자리다. 아래 두
    헬퍼가 여기서 파생한다.

    category 인자를 받지 않는다 — 코퍼스 축에서 이 계층의 자리는 RAN/email
    하나뿐이므로(log_path 와 같은 이유), 인자로 받으면 호출부마다 축을 재선언하게
    된다.
    """
    return axis.tree_path("corpus", wg=wg_key, track="email")


def source_path(wg_key: str) -> Path:
    """{단위}/source/ 경로 반환 (crawl 원본 — mailbox·attachments)."""
    return unit_path(wg_key) / "source"


def derived_path(wg_key: str) -> Path:
    """{단위}/derived/ 경로 반환 (정제 산출 — quote 제거·threads)."""
    return unit_path(wg_key) / "derived"


def log_path(wg_key: str) -> Path:
    """logs/tsg/RAN/email/{단위}/ 경로 반환."""
    return axis.tree_path("logs", wg=wg_key, track="email")


def audit_log_path() -> Path:
    """logs/tsg/RAN/email/audit/ 경로 반환 (WG 횡단 감사 산출물).

    log_path 와 달리 단위 인자를 받지 않는다 — 감사 산출물은 여러 WG 를 한 파일에
    묶거나 WG 별 파일을 한 디렉토리에 모으므로 단위가 경로가 아니라 파일명에 온다.
    호출부가 상대 경로를 쓰면 실행 cwd 에 따라 스크립트 디렉토리 밑에 유령 logs/
    트리가 생기므로 반드시 이 헬퍼를 경유한다.
    """
    return axis.tree_path("logs", tsg="RAN", track="email") / "audit"


# 검증기와 retry_until_done.sh가 같은 실패 분류를 사용한다.
# 공개 이름은 기존 수집기·검증기와의 호환을 위해 이 모듈에서도 제공한다.
from email_fetch_status import (  # noqa: E402
    FETCH_FAILURE_STATUSES, FAILED_FILE_STATUSES, message_file_status,
)


BASE_URL = "https://list.etsi.org"


def archive_links(html: str, wg_key: str) -> list[tuple[str, str]]:
    """선택 LISTSERV의 유효한 월별 링크를 수집기와 감사에서 함께 판정한다."""
    from urllib.parse import parse_qs, urljoin, urlsplit
    from bs4 import BeautifulSoup

    list_name = WG_LIST_NAMES[wg_key]
    url = f'{BASE_URL}/scripts/wa.exe?A0={list_name}'
    archives, seen = [], set()
    for anchor in BeautifulSoup(html, 'html.parser').find_all('a', href=True):
        try:
            href = urlsplit(urljoin(url, anchor['href']))
        except ValueError:
            continue
        if href.scheme not in ('http', 'https') or href.netloc != 'list.etsi.org' or href.path != '/scripts/wa.exe':
            continue
        query = parse_qs(href.query, keep_blank_values=True)
        values = query.get('A1', [])
        if len(values) != 1 or not values[0].startswith('ind') or ('L' in query and query['L'] != [list_name]):
            continue
        code = values[0][3:]
        match = ARCHIVE_CODE_RE.fullmatch(code)
        if not match or not 1 <= int(match.group(2)) <= 12 or code in seen:
            continue
        seen.add(code)
        archives.append((code, anchor.get_text(strip=True)))
    return archives
