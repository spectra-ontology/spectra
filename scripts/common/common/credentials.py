#!/usr/bin/env python3
"""자격증명 접근을 공통 모듈로 관리한다.

도입 배경
---------
`NEO4J_PASSWORD`의 평문 기본값이 저장소의 수백 곳에 복제되어 있었다.
각 호출부가 `os.environ.get("NEO4J_PASSWORD", "<평문>")`처럼 독립적인 기본값을
사용하여, 환경변수가 없어도 실행되었고 비밀번호를 변경할 때 모든 호출부를 수정해야 했다.

관리 원칙
---------
1. 파일에 보관하는 비밀값의 정본은 저장소 루트의 `.env`다. 이 모듈에서 읽으며,
   다른 코드에는 비밀값을 기록하지 않는다. 이 파일에도 비밀값은 없다.
2. 비밀값의 기본값을 두지 않는다. 값이 없으면 `MissingCredential` 예외를 발생시킨다.
   호출부마다 별도의 기본값을 관리하지 않도록 한다.
3. 저장소 루트는 `axis.PROJECT_ROOT`를 참조한다. 루트 경로의 정의를 중복하지 않는다.

사용법
------
    from common import credentials
    driver = GraphDatabase.driver(uri, auth=credentials.neo4j_auth())
"""

from __future__ import annotations

import base64
import os
import secrets
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from axis import PROJECT_ROOT  # noqa: E402  저장소 루트의 선언 정본

ENV_FILE = PROJECT_ROOT / ".env"


def generate_neo4j_password() -> str:
    """Neo4j 초기 설정 명령이 옵션으로 해석할 수 없는 192비트 난수를 생성한다."""
    return secrets.token_hex(24)


def neo4j_startup_error(password: str) -> str | None:
    """고정 이미지가 기동할 때 neo4j-admin 옵션으로 해석하는 값은 미리 거절한다."""
    if password.startswith("-"):
        return ("NEO4J_PASSWORD가 '-'로 시작하면 Neo4j가 옵션으로 인식합니다. "
                "새 DB는 초기 비밀번호를 바꾸고 기존 DB는 관리자와 설정을 확인하세요.")
    return None


class MissingCredential(RuntimeError):
    """필수 자격증명이 없을 때 발생하는 예외. 기본값으로 대체하지 않는다."""


def parse_env_text(text: str) -> dict[str, str]:
    """`.env` 형식의 텍스트를 파싱한다. 주석·빈 줄·`export` 접두·값을 감싼 따옴표를 처리한다."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            out[key] = value
    return out


def env_file_values(env_file: str | Path | None = None) -> dict[str, str]:
    """정본 파일의 내용을 사전으로 돌려준다. 파일이 없으면 빈 사전이다."""
    path = Path(env_file) if env_file else ENV_FILE
    if not path.exists():
        return {}
    return parse_env_text(path.read_text(encoding="utf-8"))


def secret(name: str, *, env_file: str | Path | None = None) -> str:
    """`name`의 값을 반환한다. 프로세스 환경변수를 우선하고, 다음으로 정본 파일을 확인한다.

    호출부에서 별도의 비밀값을 기본값으로 지정할 수 없도록 기본값 인자를 제공하지 않는다.
    """
    value = os.environ.get(name)
    if value:
        return value
    value = env_file_values(env_file).get(name)
    if value:
        # 하위 프로세스(docker exec · subprocess)도 같은 정본을 보게 한다.
        os.environ[name] = value
        return value
    where = ENV_FILE.relative_to(PROJECT_ROOT) if ENV_FILE.is_relative_to(PROJECT_ROOT) else ENV_FILE
    raise MissingCredential(
        f"{name} 값이 없습니다. 환경변수 또는 저장소 루트의 `{where}`에 설정하세요. "
        f"비밀값의 기본값은 제공하지 않습니다."
    )


def neo4j_user() -> str:
    """Neo4j 관리자 계정 이름. 비밀값이 아니므로 기본 계정 이름을 코드에 지정한다."""
    return os.environ.get("NEO4J_USER") or "neo4j"


def neo4j_password(*, env_file: str | Path | None = None) -> str:
    return secret("NEO4J_PASSWORD", env_file=env_file)


def neo4j_auth(*, env_file: str | Path | None = None) -> tuple[str, str]:
    """`GraphDatabase.driver(..., auth=...)`에 전달할 (사용자 이름, 비밀번호) 튜플을 반환한다."""
    return (neo4j_user(), neo4j_password(env_file=env_file))


def neo4j_http_authorization() -> str:
    """Read credentials when a request is made, using the configured account name."""
    user, password = neo4j_auth()
    return 'Basic ' + base64.b64encode(f'{user}:{password}'.encode('utf-8')).decode('ascii')
