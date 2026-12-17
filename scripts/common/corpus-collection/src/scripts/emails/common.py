"""
ETSI 메일 수집 공통 상수/유틸리티

디렉토리 구조 (단일 트리, TSG 그룹화):
  data/data_raw/{category}/{tsg_group}/{WG}/...
  logs/{category}/{tsg_group}/{WG}/...

TSG 그룹: tsg_ran(RAN1-5), plenary(TSG_RAN)
수집기 내부 저장 위치는 이 모듈의 경로 함수가 정합니다.
"""

from pathlib import Path
import os
import tempfile
import sys

_PROJECT = Path(__file__).resolve().parents[6]
sys.path.insert(0, str(_PROJECT / "scripts/common/common"))
from source_http import source_headers  # noqa: E402
from email_fetch_status import FAILED_FILE_STATUSES, message_file_status  # noqa: E402
from email_message_index import archive_code_year_month, load_archive_records  # noqa: E402

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]

WG_LIST_NAMES = {
    "RAN1": "3GPP_TSG_RAN_WG1",
    "RAN2": "3GPP_TSG_RAN_WG2",
    "RAN3": "3GPP_TSG_RAN_WG3",
    "RAN4": "3GPP_TSG_RAN_WG4",
    "RAN5": "3GPP_TSG_RAN_WG5",
    "TSG_RAN": "3GPP_TSG_RAN",
}

RAN_WGS = {"RAN1", "RAN2", "RAN3", "RAN4", "RAN5"}
PLENARY_WGS = {"TSG_RAN"}


def get_tsg_group(wg_key: str) -> str:
    """WG → TSG 그룹 이름 (tsg_ran / plenary)."""
    if wg_key in RAN_WGS:
        return "tsg_ran"
    if wg_key in PLENARY_WGS:
        return "plenary"
    raise ValueError(f"Unknown WG: {wg_key}")


def data_raw_path(category: str, wg_key: str) -> Path:
    """data/data_raw/{category}/{tsg_group}/{wg}/ 경로 반환."""
    return WORKSPACE_ROOT / "data" / "data_raw" / category / get_tsg_group(wg_key) / wg_key


def data_processed_path(category: str, wg_key: str) -> Path:
    return WORKSPACE_ROOT / "data" / "data_processed" / category / get_tsg_group(wg_key) / wg_key


def log_path(category: str, wg_key: str) -> Path:
    return WORKSPACE_ROOT / "logs" / category / get_tsg_group(wg_key) / wg_key


BASE_URL = "https://list.etsi.org"


def write_atomic(path: Path, content: str | bytes) -> None:
    """같은 디렉토리의 임시 파일을 완성한 뒤 목적지를 교체합니다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', dir=path.parent,
                                         prefix=f'.{path.name}.', delete=False) as f:
            tmp = Path(f.name)
            f.write(content.encode('utf-8') if isinstance(content, str) else content)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def safe_child_path(base: Path, *components: str) -> Path:
    """입력에서 얻은 이름이 지정한 디렉토리 밖을 가리키면 거부합니다."""
    for component in components:
        if (not isinstance(component, str) or component in ('', '.', '..')
                or '/' in component or '\\' in component or '\x00' in component):
            raise ValueError('잘못된 파일 경로 구성 요소입니다')
    path = base.joinpath(*components)
    if not path.resolve().is_relative_to(base.resolve()):
        raise ValueError('파일 경로가 지정한 디렉토리 밖을 가리킵니다')
    return path
