#!/usr/bin/env python3
"""axis 레지스트리의 설정으로 Neo4j 컨테이너를 생성하고 적재 경로를 검증한다.

포트·컨테이너 이름·볼륨·import 기준 경로는 `axis`에서 읽는다. RAN1~3의 import
기준 경로는 `/import`, RAN4·RAN5·TSG_RAN은 `/var/lib/neo4j/import`다. 이미지의
진입 스크립트가 경로를 자동 선택할 수도 있으므로, 이 도구는 등록된 값을
`NEO4J_server_directories_import` 환경변수로 명시한다.

생성 전에는 기존 컨테이너·포트 점유와 입력 디렉터리의 존재·내용을 확인한다.
잘못된 마운트나 볼륨은 빈 입력·빈 그래프로 보일 수 있어 설정을 먼저 대조한다.
생성 뒤에는 컨테이너의 사용자·포트·볼륨·읽기 전용 마운트를 검사하고,
`apoc.load.json`으로 실제 파일을 읽어 적재 경로까지 확인한다.
클라이언트가 Cypher로만 적재하는 독립 메일 경로는 `--without-import`를 명시한다.
이 경우 호스트 입력을 마운트하지 않고, 사용자·포트·볼륨과 실제 Bolt 응답을 검증한다.

이 도구의 비밀번호 입력은 프로세스 환경의 `NEO4J_PASSWORD`다. `.env`에만
저장했다면 실행 전에 환경변수로 전달한다. Phase-1 적재기는 공용
`credentials.neo4j_auth()`를 사용하며, 환경변수 다음으로 저장소 루트 `.env`를
읽는다. 컨테이너 생성과 적재에 같은 비밀번호를 사용해야 한다.

사용법:
  NEO4J_PASSWORD=… python3 scripts/common/infra/provision_neo4j_instance.py \
      --wg RAN2 --phase 1 [--dry-run] [--verify-only]

Spec: docs/common/standards/directory_structure_guide.md (Neo4j 인스턴스 절) · CLAUDE.md §1.2
모델 호출 없이 Docker 컨테이너를 구성하고 실행 상태를 검사한다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents
                            if (p / ".git").exists()) / "scripts" / "common" / "common"))
import axis  # noqa: E402
from credentials import neo4j_startup_error  # noqa: E402

#: Neo4j와 APOC 판본을 재현하기 위해 태그와 이미지 digest를 함께 고정한다.
IMAGE = "neo4j:5.26.0@sha256:5a015e53de1895e7eee1574ae0325cf8c4b89587222778108c594bdd45a474b5"
HOST_BIND = "127.0.0.1"

#: 이미지 안의 데이터·로그 경로. WG별 볼륨 이름은 axis에서 얻는다.
DATA_MOUNT = "/data"
LOGS_MOUNT = "/logs"

#: APOC 파일 접근을 허용하고 `file:///…`를 Neo4j import 기준 경로에서 해석한다.
APOC_ENV = {
    "NEO4J_PLUGINS": '["apoc"]',
    "NEO4J_apoc_import_file_enabled": "true",
    "NEO4J_apoc_export_file_enabled": "true",
    "NEO4J_apoc_import_file_use__neo4j__config": "true",
    "NEO4J_dbms_security_procedures_unrestricted": "apoc.*",
    "NEO4J_dbms_security_procedures_allowlist": "apoc.*",
}


#: 컨테이너 **안에서** 자격증명을 푼다. 호스트에서 풀어 `-p` 로 넘기면 그 값이
#: 프로세스 인자로 남아 `ps` 와 이 도구의 출력에 실린다.
_PW_FROM_ENV = 'p=${NEO4J_AUTH#*/};'


class Refused(RuntimeError):
    """인프라 준비·검증 실패의 단계와 원인을 전달한다."""


def docker(*args: str, check: bool = True, env=None, input=None,
           timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True,
                          check=check, env=env, input=input, timeout=timeout)


def container_state(name: str) -> str | None:
    """그 이름의 컨테이너가 있으면 상태 문자열, 없으면 None."""
    r = docker("inspect", name, "--format", "{{.State.Status}}", check=False)
    return r.stdout.strip() if r.returncode == 0 else None


def volume_exists(name: str) -> bool:
    return docker("volume", "inspect", name, check=False).returncode == 0


def port_is_listening(port: int) -> bool:
    """로컬 포트의 TCP 응답을 확인한다. 등록된 포트 간 중복은 axis가 검사한다."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def build_plan(wg: str, phase: int | str | None, additional_phases=(), *, without_import=False) -> dict:
    """세울 것 전부를 선언에서 유도한다. 이 함수 밖에서 경로를 조립하지 않는다."""
    inst = axis.neo4j_instance(wg)  # 미배정이면 UnassignedInstance
    if without_import and (phase is not None or additional_phases):
        raise Refused('입력 마운트 없는 Cypher 적재와 phase 마운트를 함께 지정할 수 없다')
    if phase is None and not without_import:
        raise Refused('실제 입력 phase 또는 --without-import를 명시한다')
    plan = {
        "wg": wg,
        "phase": phase,
        "container": inst["container"],
        "bolt": inst["bolt"],
        "http": inst["http"],
        "host_bind": HOST_BIND,
        "data_volume": inst["data_volume"],
        "logs_volume": inst["logs_volume"],
        # 마운트와 APOC URL이 같은 기준 경로를 사용하도록 create()에도 전달한다.
        "import_root": inst["import_root"],
        "image": IMAGE,
        # 호스트의 실행 UID/GID를 사용해 이미지 진입 스크립트가 bind mount의
        # 호스트 산출물 소유권을 Neo4j 기본 UID(7474)로 변경하는 일을 방지한다.
        "run_as": f"{os.getuid()}:{os.getgid()}",
    }
    if without_import:
        plan['import_mode'] = 'client-cypher'
        return plan
    plan.update(mount_source=axis.import_mount_source(wg, phase),
                mount_target=axis.import_mount_target(wg, phase),
                import_url=axis.import_url(wg, phase))
    # 같은 WG의 선행 phase를 APOC로 읽는 적재기는 그 입력도 필요하다.
    # 원래 단일 phase의 계획 키는 유지하고, 추가 경로도 축에서만 유도한다.
    additions = []
    targets = {plan["mount_target"]}
    for extra in additional_phases:
        target = axis.import_mount_target(wg, extra)
        if target in targets:
            continue
        targets.add(target)
        additions.append({"phase": extra,
                          "mount_source": axis.import_mount_source(wg, extra),
                          "mount_target": target,
                          "import_url": axis.import_url(wg, extra)})
    if additions:
        plan["additional_mounts"] = additions
    return plan


def import_mounts(plan: dict) -> list[dict]:
    """주 phase와 명시한 선행 phase의 읽기 전용 마운트 계획."""
    if plan.get('import_mode') == 'client-cypher':
        if plan.get('phase') is not None or plan.get('additional_mounts'):
            raise Refused('Cypher 전용 적재 계획에 입력 phase 마운트가 섞였다')
        return []
    return [plan, *plan.get("additional_mounts", [])]


def preflight(plan: dict) -> list[str]:
    """세우기 전에 거절할 이유를 **전부** 모은다.

    첫 이유에서 멈추지 않는 것은 의도다. 하나씩 고치고 다시 돌리면 다음 이유를
    그때 처음 보게 되고, 그 사이 이미 만들어진 자원이 남는다.
    """
    reasons: list[str] = []

    state = container_state(plan["container"])
    if state is not None:
        reasons.append(
            f"컨테이너 {plan['container']} 가 이미 있다(state={state}) — 다시 세우면 "
            f"같은 볼륨에 두 번째 인스턴스가 붙거나 이름만 같고 마운트가 다른 것이 "
            f"만들어진다. 지우고 다시 세울지는 사람이 정한다"
        )

    for mount in import_mounts(plan):
        src: Path = mount["mount_source"]
        if not src.exists():
            reasons.append(
                f"마운트 원본이 없다: {src.relative_to(axis.PROJECT_ROOT)} — 이대로 세우면 "
                f"Docker 가 root 소유의 빈 디렉토리를 만들어 주고, 적재기는 파일의 부재 "
                f"대신 0행을 본다. 먼저 그 phase 의 인스턴스를 생산할 것"
            )
        elif not src.is_dir():
            reasons.append(
                f"마운트 원본이 디렉토리가 아니다: {src.relative_to(axis.PROJECT_ROOT)} — "
                "축이 선언한 phase 산출 디렉토리를 준비할 것"
            )
        elif not any(src.iterdir()):
            reasons.append(
                f"마운트 원본이 비어 있다: {src.relative_to(axis.PROJECT_ROOT)} — 빈 자리를 "
                f"마운트하면 적재는 성공한 모습으로 0행을 남긴다"
            )

    for label, port in (("bolt", plan["bolt"]), ("http", plan["http"])):
        if port_is_listening(port):
            reasons.append(
                f"{label} 포트 {port} 을 이미 무언가 듣고 있다 — 선언 밖 점유자다. "
                f"그대로 세우면 기동이 실패하거나, 실패하지 않고 남의 그래프에 붙는다"
            )
    return reasons


def resolve_password() -> str:
    pw = os.environ.get("NEO4J_PASSWORD")
    if not pw:
        raise Refused(
            "NEO4J_PASSWORD 가 환경에 없다. 여기에 기본값을 두지 않는 이유는 적재기도 "
            "같은 환경변수를 읽기 때문이다 — 프로비저닝한 값과 적재하는 값이 갈리면 "
            "인증 실패가 데이터 부재와 구분되지 않는 자리에서 나타난다"
        )
    return pw


_CHOWN_FAILURE_MARKER = "SPECTRA_VOLUME_CHOWN_FAILED"


_SENSITIVE_QUERY_KEYS = {
    "token", "accesstoken", "idtoken", "refreshtoken", "apikey", "key", "auth",
    "authorization", "password", "passwd", "pwd", "secret", "clientsecret",
    "credential", "credentials", "signature", "sig", "verify", "awsaccesskeyid",
    "xamzsignature", "xamzcredential", "xamzsecuritytoken", "xgoogsignature",
    "xgoogcredential", "googleaccessid",
}
_DIAGNOSTIC_URL = re.compile(r"""(?i)[a-z][a-z0-9+.-]*://[^\s<>"']+""")


def _redact_query_credentials(query: str) -> str:
    """Preserve ordinary query fields verbatim and mask credential values."""
    fields = []
    for field in query.split("&"):
        key, separator, value = field.partition("=")
        decoded = key
        for _ in range(4):
            expanded = unquote(decoded)
            if expanded == decoded:
                break
            decoded = expanded
        normalized = re.sub(r"[^a-z0-9]", "", decoded.lower())
        # A key that cannot be decoded reliably has an unknown meaning. Its
        # value stays private; the host/path and remaining fields remain useful.
        unknown_encoding = "%" in decoded or "\ufffd" in decoded
        if separator and (normalized in _SENSITIVE_QUERY_KEYS or unknown_encoding):
            fields.append(key + "=<redacted>")
        else:
            fields.append(field)
    return "&".join(fields)


def _redact_diagnostic_url(match: re.Match) -> str:
    """Mask URL credentials before literal-secret replacement can change syntax."""
    try:
        parsed = urlsplit(match.group())
        if parsed.netloc:
            if not parsed.hostname:
                raise ValueError("missing URL hostname")
            parsed.port  # Validate malformed ports as well as IPv6 brackets.
        elif parsed.scheme.lower() in {"http", "https"}:
            raise ValueError("missing HTTP authority")
        authority = ("<redacted>@" + parsed.netloc.rsplit("@", 1)[1]
                     if "@" in parsed.netloc else parsed.netloc)
        return urlunsplit((parsed.scheme, authority, parsed.path,
                           _redact_query_credentials(parsed.query),
                           _redact_query_credentials(parsed.fragment)))
    except ValueError:
        # A malformed URL cannot be split into public and credential fields.
        return "<redacted-url>"


def _docker_failure_detail(result: subprocess.CompletedProcess, *, secrets: tuple[str, ...] = ()) -> str:
    """두 출력의 자격증명과 내부 표식을 가리고 앞뒤를 합계 4096자 이내로 보존한다."""
    streams = "\n".join(value for value in (result.stderr, result.stdout) if value)
    detail = "\n".join(line for line in streams.splitlines()
                       if line != _CHOWN_FAILURE_MARKER).strip()
    detail = _DIAGNOSTIC_URL.sub(_redact_diagnostic_url, detail)
    credentials = ({os.environ.get(name) for name in ("NEO4J_PASSWORD", "NEO4J_AUTH")}
                   | set(secrets)) - {None, ""}
    for credential in sorted(credentials, key=len, reverse=True):
        detail = detail.replace(credential, "<redacted>")
    if not detail:
        return "사유 없음"
    if len(detail) > 4096:
        omitted = "\n…(중간 생략)…\n"
        keep = (4096 - len(omitted)) // 2
        detail = detail[:keep] + omitted + detail[-keep:]
    return detail


def _transient_pull_failure(result: subprocess.CompletedProcess) -> bool:
    """명시된 연결 오류만 재시도하며 인증·인증서 오류가 함께 있으면 거절한다."""
    detail = ((result.stderr or "") + "\n" + (result.stdout or "")).lower()
    permanent = ("x509", "certificate", "unauthorized", "authentication", "authorization",
                 "authorize", "forbidden", "denied", "credentials", "invalid username",
                 "incorrect username", "invalid password")
    if any(text in detail for text in permanent) or re.search(r"\b(?:401|403)\b", detail):
        return False
    return result.returncode != 0 and any(text in detail for text in (
        "tls handshake timeout", "connection reset by peer"))


def prepare_volumes(plan: dict) -> None:
    """데이터·로그 볼륨을 만들고 소유 UID/GID를 계획의 실행 사용자로 맞춘다.

    Docker가 새 named volume을 초기화하면 이미지 디렉터리의 내용과 소유권을 복사한다.
    Neo4j 이미지의 `/data`는 UID 7474 소유이므로 호스트 UID/GID로 실행할 컨테이너에는
    쓰기 권한이 없을 수 있다. 서버 기동·적재 전에 해당 UID/GID로 소유권을 맞춘다.

    대상은 axis 선언에서 얻은 데이터·로그 볼륨 두 개이며 기존 볼륨도 포함한다.
    호스트의 파싱 산출물 bind mount는 이 준비 컨테이너에 연결하지 않는다.
    """
    # 이미지 수신과 컨테이너 실행을 나눠 보고한다. daemon 접근 실패를 이미지 부재로
    # 해석하지 않고, Docker가 해당 이미지의 부재를 명시한 경우에만 pull한다.
    image = docker("image", "inspect", plan["image"], check=False)
    if image.returncode != 0:
        missing = (image.stderr or "").strip() in (
            f"Error: No such image: {plan['image']}",
            f"Error response from daemon: No such image: {plan['image']}",
        )
        if not missing:
            raise Refused(f"로컬 이미지 확인 실패(exit={image.returncode}): {_docker_failure_detail(image)}")
        # 이미지 수신은 최대 2회다. 명시한 일시적 연결 오류에만 2초 후 한 번 재시도한다.
        for attempt in (1, 2):
            received = docker("pull", plan["image"], check=False)
            if received.returncode == 0:
                break
            if attempt == 1 and _transient_pull_failure(received):
                print("이미지 수신 중 일시적 연결 오류: 2초 후 1회 재시도합니다(최대 2회).", file=sys.stderr)
                time.sleep(2)
                continue
            raise Refused(f"이미지 수신 명령 실패(시도={attempt}/2, exit={received.returncode}): "
                          f"{_docker_failure_detail(received)}")
    for name in (plan["data_volume"], plan["logs_volume"]):
        if not volume_exists(name):
            created = docker("volume", "create", name, check=False)
            if created.returncode != 0:
                raise Refused(f"볼륨 생성 실패({name}, exit={created.returncode}): {_docker_failure_detail(created)}")
    r = docker(
        "run", "--rm", "--pull=never", "--user", "0:0", "--entrypoint", "sh",
        "-v", f"{plan['data_volume']}:{DATA_MOUNT}",
        "-v", f"{plan['logs_volume']}:{LOGS_MOUNT}",
        plan["image"], "-c",
        f"chown -R {plan['run_as']} {DATA_MOUNT} {LOGS_MOUNT} || "
        f"{{ status=$?; printf '\\n{_CHOWN_FAILURE_MARKER}\\n' >&2; exit \"$status\"; }}",
        check=False,
    )
    if r.returncode != 0:
        # 표식은 컨테이너 안에서 chown 명령이 실패한 경우에만 출력된다. 표식이 없으면
        # Docker/컨테이너 단계의 실패로 보고하고 소유권 변경 결과는 단정하지 않는다.
        stage = ("소유권 변경 명령 실패" if _CHOWN_FAILURE_MARKER in (r.stderr or "").splitlines()
                 else "볼륨 준비 컨테이너 실행 실패(소유권 변경 결과 미확인)")
        raise Refused(f"{stage}(exit={r.returncode}): {_docker_failure_detail(r)}")


def create(plan: dict, password: str) -> None:
    args = [
        "run", "-d",
        "--name", plan["container"],
        "--user", plan["run_as"],
        "--restart", "unless-stopped",
        "-p", f"{plan['host_bind']}:{plan['bolt']}:7687",
        "-p", f"{plan['host_bind']}:{plan['http']}:7474",
        "-v", f"{plan['data_volume']}:{DATA_MOUNT}",
        "-v", f"{plan['logs_volume']}:{LOGS_MOUNT}",
        # 생성된 입력은 읽기 전용으로 마운트해 컨테이너에서 수정되지 않도록 한다.
    ]
    for mount in import_mounts(plan):
        args += ["-v", f"{mount['mount_source']}:{mount['mount_target']}:ro"]
    args += ["-e", "NEO4J_AUTH"]
    import_files = bool(import_mounts(plan))
    apoc_env = dict(APOC_ENV)
    if not import_files:
        apoc_env.update(NEO4J_apoc_import_file_enabled='false',
                        NEO4J_apoc_export_file_enabled='false')
    for k, v in apoc_env.items():
        args += ["-e", f"{k}={v}"]
    # import 뿌리를 환경변수로도 넘긴다. neo4j 이미지의 진입 스크립트는 `/import`
    # 디렉토리가 있을 때만 그 값을 `/import` 로 잡으므로, 축 선언의 뿌리를 직접 넘겨
    # 이미지 동작에 기대지 않는다. 마운트 자리가 import 뿌리 바깥에 놓이면 Neo4j 는
    # 기동에 실패하지 않고 `file:///…` 만 풀지 못해, 적재기에는 오류가 아니라 0행으로
    # 돌아온다.
    if import_files:
        args += ["-e", f"NEO4J_server_directories_import={plan['import_root']}"]
    args.append(plan["image"])
    r = docker(*args, check=False,
               env={**os.environ, 'NEO4J_AUTH': f'neo4j/{password}'})
    if r.returncode != 0:
        detail = _docker_failure_detail(r, secrets=(password,))
        raise Refused(f"docker run 실패: {detail}")


def wait_ready(plan: dict, password: str, timeout_s: int = 180) -> None:
    """남은 대기 예산 안에서 cypher-shell 질의와 재시도 간격을 제한한다."""
    deadline = time.monotonic() + timeout_s
    last = ""
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            r = docker("exec", plan["container"], "sh", "-c",
                       f'{_PW_FROM_ENV} cypher-shell -u neo4j -p "$p" --format plain "RETURN 1"',
                       check=False, timeout=remaining)
        except subprocess.TimeoutExpired as exc:
            # TimeoutExpired의 출력은 text=True여도 bytes일 수 있다. 원문 오류는
            # 일반 Docker 실패와 같은 자격증명 제거·길이 제한을 거쳐 전달한다.
            def text(value):
                return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else value or ''
            result = subprocess.CompletedProcess([], 124, text(exc.stdout), text(exc.stderr))
            last = '준비 확인 명령의 응답 대기 시간 초과: ' + _docker_failure_detail(result, secrets=(password,))
            break
        if r.returncode == 0:
            return
        last = _docker_failure_detail(r, secrets=(password,))
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(3, remaining))
    raise Refused(f"{timeout_s}초 안에 bolt 가 응답하지 않았다 — 마지막 사유: {last}")


def verify(plan: dict) -> list[str]:
    """세운 것을 선언과 대조한다. 기동 성공은 적재 경로가 풀린다는 뜻이 아니다."""
    problems: list[str] = []
    # 마운트 JSON 을 맨 뒤에 둔다. 앞 네 값에는 `|` 가 들어갈 수 없고, 마운트 경로에는 들어갈 수 있다.
    r = docker("inspect", plan["container"], "--format",
               "{{.State.Status}}|{{.Config.User}}|{{.Config.Image}}|{{json .HostConfig.PortBindings}}|{{json .Mounts}}",
               check=False)
    if r.returncode != 0:
        return [f"컨테이너 {plan['container']} 를 찾을 수 없다"]
    status, user, image, ports_j, mounts_j = r.stdout.strip().split("|", 4)
    if status != "running":
        problems.append(f"상태가 running 이 아니다: {status}")
    if image != plan["image"]:
        problems.append(f"이미지가 선언과 다르다: 선언={plan['image']} 실물={image}")
    # `create()` 가 호스트 사용자로 세우는 까닭(`build_plan` 의 run_as)이 지켜지는지 본다.
    # 비어 있으면 이미지 기본 사용자로 돈 것이고, 그때 진입 스크립트가 마운트 자리의 소유권을 가져간다.
    if user != plan["run_as"]:
        problems.append(f"실행 사용자가 선언과 다르다: 선언={plan['run_as']} 실물={user or '(이미지 기본값)'}")

    mounts = json.loads(mounts_j)
    binds = {m["Destination"]: m for m in mounts if m["Type"] == "bind"}
    vols = {m["Destination"]: m["Name"] for m in mounts if m["Type"] == "volume"}
    if not import_mounts(plan) and binds:
        problems.append('Cypher 전용 적재 컨테이너에 선언하지 않은 호스트 입력 마운트가 있다')
    if plan.get('import_mode') == 'client-cypher':
        expected_volumes = {DATA_MOUNT: plan['data_volume'], LOGS_MOUNT: plan['logs_volume']}
        if len(mounts) != 2 or vols != expected_volumes or binds:
            problems.append('Cypher 전용 적재의 마운트는 선언된 data·logs 볼륨 두 개여야 한다')
        configured = docker('inspect', plan['container'], '--format', '{{json .Config.Env}}', check=False)
        try:
            environment = json.loads(configured.stdout)
            if configured.returncode or not isinstance(environment, list):
                raise ValueError('configuration unavailable')
            values = dict(value.split('=', 1) for value in environment)
            disabled = all(values.get(key) == 'false' for key in
                           ('NEO4J_apoc_import_file_enabled', 'NEO4J_apoc_export_file_enabled'))
            if not disabled:
                problems.append('Cypher 전용 적재의 APOC 파일 import·export가 비활성 상태여야 한다')
        except (ValueError, TypeError):
            problems.append('Cypher 전용 적재의 APOC 파일 접근 설정을 확인하지 못했다')
    for mount in import_mounts(plan):
        bind = binds.get(mount["mount_target"])
        if bind is None or bind["Source"] != str(mount["mount_source"]):
            problems.append(
                f"바인드가 선언과 다르다: 선언 {mount['mount_source']} -> {mount['mount_target']} · "
                f"실물 { {d: m['Source'] for d, m in binds.items()} }"
            )
        elif bind.get("RW", True):
            # `create()` 가 `:ro` 로 세우는 까닭과 같다. 데이터 · 로그 볼륨은 쓰기가 정상이라 보지 않는다.
            problems.append(f"바인드가 읽기 전용이 아니다: {mount['mount_target']} (RW)")
    for want_name, dest in ((plan["data_volume"], DATA_MOUNT), (plan["logs_volume"], LOGS_MOUNT)):
        if vols.get(dest) != want_name:
            problems.append(f"{dest} 볼륨이 선언과 다르다: 선언={want_name} 실물={vols.get(dest)}")

    ports = json.loads(ports_j) or {}
    for cport, want in (("7687/tcp", plan["bolt"]), ("7474/tcp", plan["http"])):
        got = [(b.get("HostIp"), b.get("HostPort")) for b in (ports.get(cport) or [])]
        expected = [(plan["host_bind"], str(want))]
        if expected != got:
            problems.append(f"{cport} 매핑이 선언과 다르다: 선언={expected} 실물={got}")

    if plan.get('import_mode') == 'client-cypher':
        response = docker('exec', plan['container'], 'sh', '-c',
                          f'{_PW_FROM_ENV} cypher-shell -u neo4j -p "$p" --format plain "RETURN 1"',
                          check=False)
        if response.returncode:
            problems.append('Cypher 적재용 Bolt 질의 실패: ' + _docker_failure_detail(response))
    else:
        problems += verify_import_url(plan)
    return problems


def verify_import_url(plan: dict) -> list[str]:
    """`apoc.load.json` 이 선언한 URL 로 **마운트한 실제 파일**에 닿는가.

    바인드가 맞아도 import 뿌리가 다르면 URL 은 빗나간다. 그 빗나감은 적재 시점에
    IOException 으로 나타나므로, 여기서 한 번 읽어 보는 것이 유일한 증거다.
    """
    problems = []
    for mount in import_mounts(plan):
        problems.extend(verify_import_mount(plan, mount))
    return problems


def verify_import_mount(plan: dict, mount: dict) -> list[str]:
    """하나의 phase에서 실제 파일을 읽어 선언된 APOC 경로를 확인한다."""
    src: Path = mount["mount_source"]
    # Release-aware TS producers place their real JSON-LD beneath release-aware/.
    # Probe that actual mounted descendant instead of requiring a duplicate at
    # the mount root. The APOC read remains the acceptance condition.
    sample = next((p for p in sorted(src.rglob("*.jsonld")) if p.is_file()), None)
    if sample is None:
        sample = next((p for p in sorted(src.rglob("*")) if p.is_file()), None)
    if sample is None:
        return [f"마운트 원본에 읽어 볼 파일이 없다: {src}"]
    if sample.is_symlink() or not sample.resolve().is_relative_to(src.resolve()):
        return [f"마운트 원본의 검증 파일이 경계를 벗어났다: {sample}"]
    url = axis.import_url(plan["wg"], mount["phase"], sample.relative_to(src).as_posix())
    literal = url.replace('\\', '\\\\').replace("'", "\\'")
    query = f"CALL apoc.load.json('{literal}') YIELD value RETURN count(value) AS n\n"
    r = docker("exec", "-i", plan["container"], "sh", "-c",
               f'{_PW_FROM_ENV} cypher-shell -u neo4j -p "$p" --format plain',
               check=False, input=query)
    if r.returncode != 0:
        return [f"apoc 이 {url} 를 읽지 못했다 — {_docker_failure_detail(r)}"]
    return []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wg", required=True, choices=axis.ALL_PARTITIONS,
                    help="인스턴스를 세울 파티션. 미배정 파티션은 거절된다")
    inputs = ap.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--phase",
                    help="마운트할 인스턴스 디렉토리의 phase (예: 1 또는 phase-1). "
                         "기본값을 두지 않는 이유는 TSG_RAN 이 phase-5 를 마운트하기 "
                         "때문이다 — 하나를 기본으로 두면 다른 쪽이 조용히 틀린다")
    inputs.add_argument('--without-import', action='store_true',
                        help='클라이언트 Cypher 전용 적재. 호스트 파일을 마운트하지 않는다')
    ap.add_argument("--additional-phase", action="append", default=[],
                    help="같은 WG의 추가 입력 phase를 읽기 전용으로 마운트하고 검증한다. 반복 지정 가능")
    ap.add_argument("--dry-run", action="store_true", help="계획과 거절 사유만 보고 멈춘다")
    ap.add_argument("--verify-only", action="store_true", help="이미 선 인스턴스를 선언과 대조만 한다")
    args = ap.parse_args()

    phase = int(args.phase) if str(args.phase).isdigit() else args.phase
    additions = [int(value) if str(value).isdigit() else value for value in args.additional_phase]
    try:
        plan = (build_plan(args.wg, phase, additions, without_import=True)
                if args.without_import else build_plan(args.wg, phase, additions))
    except (Refused, axis.UnassignedInstance, axis.TreeGrammarError) as e:
        print(f"거절: {e}")
        return 1

    print(f"파티션      {plan['wg']} (phase={plan['phase']})")
    print(f"컨테이너    {plan['container']}  ({plan['image']})")
    print(f"포트        bolt {plan['bolt']} · http {plan['http']}")
    print(f"볼륨        {plan['data_volume']} -> {DATA_MOUNT} · {plan['logs_volume']} -> {LOGS_MOUNT}")
    for mount in import_mounts(plan):
        rel_src = mount["mount_source"]
        try:
            rel_src = rel_src.relative_to(axis.PROJECT_ROOT)
        except ValueError:
            pass
        print(f"바인드      {rel_src} -> {mount['mount_target']}")
        print(f"적재 URL    {mount['import_url']}")
    print()

    if args.verify_only:
        problems = verify(plan)
        for p in problems:
            print(f"  ✗ {p}")
        print("선언↔실물: 일치" if not problems else f"선언↔실물: 불일치 {len(problems)}건")
        return 0 if not problems else 1

    reasons = preflight(plan)
    issue = neo4j_startup_error(os.environ.get("NEO4J_PASSWORD", ""))
    if issue:
        reasons.append(issue)
    if args.dry_run:
        for r in reasons:
            print(f"  ✗ {r}")
        print("거절 사유 없음 — 세울 수 있다" if not reasons else f"거절 {len(reasons)}건")
        return 0 if not reasons else 1
    if reasons:
        for r in reasons:
            print(f"  ✗ {r}")
        print(f"거절 {len(reasons)}건 — 아무것도 만들지 않았다")
        return 1

    try:
        password = resolve_password()
        fresh_data = not volume_exists(plan["data_volume"])
        prepare_volumes(plan)
        create(plan, password)
        print(f"  기동함 · 데이터 볼륨 {'신규' if fresh_data else '재사용'}")
        wait_ready(plan, password)
        print("  bolt 응답 확인")
    except Refused as e:
        print(f"거절: {e}")
        return 1

    problems = verify(plan)
    for p in problems:
        print(f"  ✗ {p}")
    print("선언↔실물: 일치" if not problems else f"선언↔실물: 불일치 {len(problems)}건")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
