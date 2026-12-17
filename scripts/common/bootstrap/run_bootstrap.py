#!/usr/bin/env python3
"""run_bootstrap.py — stages.yaml 의 단계를 처음부터 차례로 돌린다.

Spec: docs/common/process/internal_deployment_readiness.md 작업 3·4.
Ontology: 해당 없음 (설치 단계 실행과 산출 계약 검증).
Cycle: 빈 환경 구축과 검증 후 재개.
배경: 선택한 범위의 단계와 고정된 입력·산출 계약을 순서대로 실행하고 검증한다.

기본은 계획만 보여 주고 아무것도 실행하지 않는다. `--execute` 를 줘야 돈다.

실행 규칙:
  - 단계는 stages.yaml 에 적힌 순서, 한 단계 안에서는 WG 순서대로 하나씩 돈다.
    3GPP FTP · 메일 목록 서버에 동시에 여러 WG 를 보내지 않는다.
  - 단계가 실패하면 중단한다. 부분 산출을 확인한 뒤 같은 명령에 --retry-step 단계@WG를
    추가한다. 이전 실행에서 --until을 지정했다면 재시도도 그 단계에서 멈춘다.
  - GPU 단계(gpu: true)의 쉼은 적재기가 배치마다 건다(scripts/common/common/gpu_duty.py).
    주의: 여기서 단계가 끝난 뒤 또 쉬지 않는다. 쉼이 두 겹이면 전체 시간만 늘고 단계 안의 GPU 부하는 그대로다.
  - 처음 실행할 때 Neo4j · Qdrant 에 이미 데이터가 있으면 실행하지 않는다.
    처음부터 짓는 실행이 기존 데이터와 섞이면 결과를 대조할 수 없기 때문이다.
    재개는 코드·초기 입력·scope·모델·DB checkpoint와 산출 계약을 대조한다.
  - 고른 단계에 open(아직 근거로 정하지 못한 점)이 있으면 `--allow-open` 없이는 돌지 않는다.
  - 초기 입력(seeds)이나 env 가 없으면 그 단계 앞에서 멈춘다. 초기 입력은 prepare_scope.py 가 놓는다.
  - `--wg` 를 주지 않으면 prepare_scope.py 가 고른 범위(scope.json)의 WG 만 돈다.
    범위 밖의 WG 를 `--wg` 로 주면 돌지 않는다.
  - 단계에는 저장소 루트 .env 의 값을 환경변수로 넘긴다(이미 환경에 있는 값이 먼저).

상태 파일: logs/common/bootstrap/state.json
단계별 출력: logs/common/bootstrap/steps/<단계>@<WG>.log

사용:
  python3 scripts/common/bootstrap/run_bootstrap.py                      # 계획만
  python3 scripts/common/bootstrap/run_bootstrap.py --wg RAN1            # RAN1 과 공용 단계만
  python3 scripts/common/bootstrap/run_bootstrap.py --from p6.parse --until p6.embed
  python3 scripts/common/bootstrap/run_bootstrap.py --check-scope        # 선택 경로·CQ 선행 조건, 모델·DB 접근 없음
  python3 scripts/common/bootstrap/run_bootstrap.py --status             # 저장된 진행 상태만 조회(쓰기·네트워크 없음)
  python3 scripts/common/bootstrap/run_bootstrap.py --status --json      # 제한된 크기의 구조화 요약
  python3 scripts/common/bootstrap/run_bootstrap.py --execute

먼저 prepare_scope.py 로 범위를 고르고 doctor.py 로 환경을 점검한다(doctor 가 범위를 읽는다). install.sh 가 이 차례를 묶는다.
일반 설치·재개는 install.sh를 사용한다. 직접 --execute는 같은 환경에서 설치기의
패키지·모델·자원 사전 점검을 마친 뒤 사용하는 저수준 실행 경로다.

LLM 호출: 실행기 자체는 0건. p5.prepare.mappings는 작성·독립 검토 파일을 검증하며,
누락된 결과는 명시한 승인 CLI가 있을 때만 자동 작성한다.
임베딩 단계는 각 PC의 로컬 모델을 사용한다.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import socket
import shutil
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stage_graph  # noqa: E402
import bounded_scope  # noqa: E402
import cq_scope_preflight  # noqa: E402
from process_stream import stream_command  # noqa: E402
from bootstrap_runtime import (  # noqa: E402
    Refused, bootstrap_lock, code_manifest, contract_manifest,
    file_manifest, generated_metadata, lock_fds, relative_file, update_artifacts, validate_artifacts,
)

PROJECT_ROOT = stage_graph.PROJECT_ROOT
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "common" / "common"))
import axis  # noqa: E402
import credentials  # noqa: E402
sys.path.insert(0, str(PROJECT_ROOT / 'scripts/common'))
from common.atomic_io import write_json_atomic  # noqa: E402

LOG_DIR = PROJECT_ROOT / "logs" / "common" / "bootstrap"
STATE_FILE = LOG_DIR / "state.json"
STEP_LOG_DIR = LOG_DIR / "steps"
# Qdrant compose(scripts/common/infra/qdrant/docker-compose.yml)가 여는 REST 포트. 적재기들도 이 주소에 쓴다.
QDRANT_PORT = 6333
STATE_SCHEMA = 2
STAGE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
EMAIL_E3_ROOT = Path("logs/common/bootstrap/email-e3-contracts")
EMAIL_E3_ROOT_ENV = "SPECTRA_EMAIL_E3_CONTRACT_ROOT"
EMAIL_E4_ROOT = Path("logs/common/bootstrap/email-e4-contracts")
EMAIL_E4_ROOT_ENV = "SPECTRA_EMAIL_E4_CONTRACT_ROOT"
FORMAL_P1_ROOT = Path("logs/common/bootstrap/formal-p1-contracts")
FORMAL_P1_ROOT_ENV = "SPECTRA_FORMAL_P1_CONTRACT_ROOT"
EMAIL_E5_CONFIG = Path("ontology/config/tsg/RAN/email/common/e5_direct_channel_questions.json")
EMAIL_E5_EXAMPLE = EMAIL_E5_CONFIG.with_suffix(".example.json")


# ── 상태 ────────────────────────────────────────────────────────────────

def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"steps": {}}


def save_state(state: dict) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    write_json_atomic(STATE_FILE, state, mode=0o600)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def status_snapshot(root: Path) -> dict:
    """저장된 집계와 잠금만 읽는다. 파일 SHA·DB·프로세스 생존은 검사하지 않는다.

    running은 마지막으로 저장된 단계 상태다. held는 설치·범위 준비를 포함한
    구축 잠금의 점유를 뜻하며, 특정 단계 프로세스의 생존 증거로 사용하지 않는다.
    """
    warnings = []

    def document(path: Path, label: str) -> dict:
        try:
            relative_file(root, path)
            if not path.exists():
                return {}
            if not path.is_file():
                raise ValueError("regular file required")
            value = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(value, dict):
                raise ValueError("object required")
            return value
        except (Refused, OSError, ValueError):
            warnings.append(label + ":unreadable")
            return {}

    directory = root / "logs/common/bootstrap"
    scope = document(directory / "scope.json", "scope")
    state = document(directory / "state.json", "state")
    lock = "absent"
    try:
        path = directory / ".lock"
        relative_file(root, path)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("regular lock file required")
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                lock = "held"
            else:
                lock = "available"
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
    except FileNotFoundError:
        pass
    except (Refused, OSError, ValueError):
        lock = "unknown"
        warnings.append("lock:unreadable")

    known_wgs = axis.wgs_in(("RAN",), include_plenary=True)
    selected = scope.get("wgs", [])
    if not isinstance(selected, list):
        selected = []
    selected_wgs = [wg for wg in known_wgs if wg in selected]
    wgs = list(selected_wgs)
    counts = dict.fromkeys(("done", "running", "failed", "other"), 0)
    attention = []
    steps = state.get("steps", {})
    if not isinstance(steps, dict):
        warnings.append("steps:unreadable")
        steps = {}
    for key, row in steps.items():
        if (not isinstance(row, dict) or not isinstance(key, str)
                or re.fullmatch(r"[a-z][a-z0-9_.-]{0,79}@(?:RAN[1-5]|TSG_RAN|common)", key) is None):
            counts["other"] += 1
            continue
        status = row.get("status")
        status = status if status in ("done", "running", "failed") else "other"
        counts[status] += 1
        wg = key.rsplit("@", 1)[1]
        if wg in known_wgs and wg not in wgs:
            wgs.append(wg)
        if status in ("running", "failed") and len(attention) < 6:
            summary = {"key": key, "status": status}
            if type(row.get("exit")) is int:
                summary["exit"] = row["exit"]
            if isinstance(row.get("until"), str) and STAGE_NAME.fullmatch(row["until"]):
                summary["until"] = row["until"]
            attention.append(summary)

    downloads = []
    failure_kinds = {"http_401", "http_403", "http_429", "http_5xx", "http_other",
                     "http_unclassified", "timeout", "tls", "connection", "io", "validation", "other"}
    for wg in wgs:
        logs = axis.tree_path("logs", wg=wg, phase=0, root=root) / "urls"
        saved = document(logs / "downloads.json", wg + ":downloads")
        if not saved:
            continue
        files = saved.get("files", {})
        total = saved.get("total_files")
        if type(total) is not int or total < 0:
            contract = saved.get("scope", {})
            meetings = contract.get("meetings", {}) if isinstance(contract, dict) else {}
            values = list(meetings.values()) if isinstance(meetings, dict) else []
            total = sum(values) if values and all(type(n) is int and n >= 0 for n in values) else None
        journal_records = None
        try:
            journals = logs / "file-receipts"
            relative_file(root, journals)
            with os.scandir(journals) as entries:
                journal_records = sum(1 for entry in entries if re.fullmatch(r"[0-9a-f]{64}\.json", entry.name)
                                      and entry.is_file(follow_symlinks=False))
        except FileNotFoundError:
            pass
        except (Refused, OSError):
            warnings.append(wg + ":journals:unreadable")
        failures = saved.get("failures", [])
        failure_counts = {}
        if isinstance(failures, list):
            for failure in failures:
                kind = failure.get("kind") if isinstance(failure, dict) else None
                if not isinstance(kind, str) or kind not in failure_kinds:
                    reason = failure.get("reason") if isinstance(failure, dict) else None
                    legacy_kinds = {"HTTPError": "http_unclassified", "Timeout": "timeout",
                                    "ConnectTimeout": "timeout", "ReadTimeout": "timeout",
                                    "SSLError": "tls", "ConnectionError": "connection"}
                    kind = legacy_kinds.get(reason, "other") if isinstance(reason, str) else "other"
                failure_counts[kind] = failure_counts.get(kind, 0) + 1
        downloads.append({"wg": wg, "checkpoint_files": len(files) if isinstance(files, dict) else None,
                          "total_files": total, "journal_records": journal_records,
                          "complete": saved.get("complete") is True, "failure_counts": failure_counts})

    updates = None
    namespace = scope.get('namespace')
    if (bounded_scope.is_tdoc_scope(scope) and isinstance(namespace, str)
            and re.fullmatch(r'[a-f0-9]{16}', namespace)):
        history = document(directory / 'bounded' / namespace / 'updates/state.json', 'meeting_updates')
        if history:
            completed = history.get('completed', [])
            active = history.get('active')
            updates = {'recorded_completed': len(completed) if isinstance(completed, list) else None,
                       'active': None}
            if isinstance(active, dict):
                stage, generation, status = (active.get(key) for key in ('stage', 'generation', 'status'))
                updates['active'] = {
                    'generation': generation if isinstance(generation, str)
                        and re.fullmatch(r'[a-f0-9]{16}', generation) else None,
                    'status': status if status in ('running', 'failed', 'ready') else 'unknown',
                    'stage': stage if isinstance(stage, str) and re.fullmatch(
                        r'(?:kg|cq|(?:collect|vectors):TSGR[1-5]_+[0-9]+[A-Za-z0-9_-]*)', stage) else None}

    if lock == "held":
        action = "구축 잠금이 사용 중입니다. 기존 터미널의 작업을 확인하고 중복 실행을 피하세요."
    elif lock == "unknown":
        action = "구축 잠금 상태를 읽지 못했습니다. 기존 터미널과 파일 접근 권한을 확인하고 중복 실행을 피하세요."
    elif updates and updates['active']:
        action = ("회의 추가 실행 기록이 남아 있습니다. 갱신 안내에서 해당 실행의 선택 조건과 실패 단계를 "
                  "확인한 뒤 같은 추가 명령의 --retry로 재개 검사를 거칩니다.")
    elif counts["running"] or counts["failed"]:
        action = ("running은 저장된 상태이며 현재 실행 중이라는 뜻은 아닙니다. 원래 실행의 입력·실패 단계를 "
                  "확인한 뒤 같은 명령에 --retry-step 단계@WG를 지정하면 재개 검사를 거칩니다.")
    elif counts["done"]:
        action = "저장된 완료 단계만 집계했습니다. 전체 선택 경로의 완료 여부는 원래 실행 결과에서 확인하세요."
    else:
        action = "저장된 실행 단계가 없습니다. 업무 목적과 필요한 자료 범위를 먼저 선택하세요."
    return {"schema": 1, "scope": {"wgs": selected_wgs, "build_mode": scope.get("build_mode")
                if scope.get("build_mode") in ("bounded", "full") else None},
            "bootstrap_lock": lock, "recorded_steps": counts, "attention_steps": attention,
            "downloads": downloads, "meeting_updates": updates, "files_sha_verified_now": False,
            "next_action": action, "warnings": warnings}


def print_status(snapshot: dict, *, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(snapshot, ensure_ascii=False, indent=2))
        return
    counts = snapshot["recorded_steps"]
    print(f"구축 잠금: {snapshot['bootstrap_lock']} (특정 단계 프로세스 생존 여부와 별개)")
    print("저장된 단계: " + " · ".join(f"{key} {value}" for key, value in counts.items()))
    for step in snapshot["attention_steps"]:
        stop = f" · --until {step['until']}" if "until" in step else ""
        print(f"  {step['key']}: {step['status']}{stop}")
    updates = snapshot.get('meeting_updates')
    if updates:
        completed = updates['recorded_completed']
        print(f"회의 추가 완료 기록: {completed if completed is not None else '미상'}개")
        if updates['active']:
            active = updates['active']
            print(f"  추가 실행 {active['generation'] or '미상'}: {active['status']} · {active['stage'] or '단계 미상'}")
    for item in snapshot["downloads"]:
        total = item["total_files"] if item["total_files"] is not None else "미상"
        checkpoint = item["checkpoint_files"] if item["checkpoint_files"] is not None else "미상"
        journals = item["journal_records"] if item["journal_records"] is not None else "미상"
        print(f"{item['wg']} 회의 수신: 집계 저장 {checkpoint}/{total}개 · "
              f"개별 검증 기록 {journals}개 · 완료 기록 {item['complete']}")
        if item["failure_counts"]:
            print("  저장된 실패 유형: " + " · ".join(f"{kind} {count}" for kind, count in item["failure_counts"].items()))
    print("개별 기록 수는 현재 선택 범위와 대조하지 않은 집계입니다. 최종 파일 저장 여부와 현재 파일·SHA는 재검사하지 않았습니다.")
    print(snapshot["next_action"])
    if snapshot["warnings"]:
        print("읽기 경고: " + ", ".join(snapshot["warnings"]))


# ── 고르기 ──────────────────────────────────────────────────────────────

def retry_until(state: dict, retry_steps: list[str], until: str | None, *,
                filters: dict | None = None) -> str | None:
    """재시도 시 실행기에서 좁힌 WG·시작 단계를 대조하고 원래 종료 단계를 복원한다."""
    for key in retry_steps:
        record = state["steps"].get(key, {})
        if record.get("status") not in ("running", "failed"):
            continue
        if "filters" in record and record["filters"] != filters:
            raise Refused("재시도할 때는 run_bootstrap.py에 처음 지정한 --wg와 --from 조건을 유지하세요")
        if "until" not in record:
            continue
        saved = record["until"]
        if not isinstance(saved, str) or not STAGE_NAME.fullmatch(saved):
            raise Refused("재시도할 단계의 저장된 --until 값을 확인할 수 없습니다")
        if until is not None and until != saved:
            raise Refused(f"재시도에는 원래 명령과 같은 --until {saved} 옵션을 사용하세요")
        if until is None:
            print(f"재시도 시 원래 지정한 단계까지 진행합니다 (--until {saved}).")
        until = saved
    return until


def select(steps: list[stage_graph.Step], wgs: list[str] | None,
           start: str | None, until: str | None) -> list[stage_graph.Step]:
    ids = [s.stage_id for s in steps]
    for name, sid in (("--from", start), ("--until", until)):
        if sid is not None and sid not in ids:
            raise SystemExit(f"{name} {sid}: stages.yaml 에 없는 단계다")
    lo = ids.index(start) if start else 0
    hi = len(ids) - 1 - ids[::-1].index(until) if until else len(ids) - 1
    if lo > hi:
        raise SystemExit("--from 단계가 --until 단계보다 뒤에 있다")
    picked = steps[lo:hi + 1]
    if wgs:
        keep = set(wgs) | set(stage_graph.SPECIAL_WGS)
        picked = [s for s in picked if s.wg in keep]
    return picked


# ── 실행 전 검사 ────────────────────────────────────────────────────────

def env_missing(step: stage_graph.Step) -> list[str]:
    missing = []
    for name in step.env:
        if os.environ.get(name):
            continue
        if credentials.env_file_values().get(name):
            continue
        missing.append(name)
    return missing


def seeds_missing(step: stage_graph.Step) -> list[Path]:
    return [p for p in step.seeds if not p.exists()]


def listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def existing_data() -> list[str]:
    """Neo4j · Qdrant 에 이미 데이터가 있거나, 떠 있는데 비었는지 확인하지 못한 자리를 돌려준다.

    포트에 아무것도 듣고 있지 않을 때만 비어 있다고 본다. 떠 있는데 묻지 못한 경우
    (비밀번호가 다른 기존 인스턴스 등)를 비어 있다고 넘기면 기존 데이터에 덧쓰게 된다.
    """
    found = []
    if listening(QDRANT_PORT):
        try:
            from qdrant_client import QdrantClient
            client = QdrantClient(url=f"http://localhost:{QDRANT_PORT}", timeout=5)
            try:
                cols = client.get_collections().collections
            finally:
                client.close()
            if cols:
                found.append(f"Qdrant {QDRANT_PORT}: 컬렉션 {len(cols)}개")
        except Exception as e:
            found.append(f"Qdrant {QDRANT_PORT}: 떠 있는데 확인하지 못했다({type(e).__name__})")
    from neo4j import GraphDatabase
    for wg in axis.wgs_in(("RAN",), include_plenary=True):
        if not listening(axis.bolt_port(wg)):
            continue
        uri = axis.bolt_uri(wg)
        try:
            with GraphDatabase.driver(uri, auth=credentials.neo4j_auth()) as drv:
                with drv.session(default_access_mode="READ") as s:
                    rows = s.execute_read(
                        lambda tx: list(tx.run("MATCH (n) RETURN n LIMIT 1"))
                    )
                    if rows:
                        found.append(f"Neo4j {wg} {uri}: 노드가 있다")
        except credentials.MissingCredential:
            raise
        except Exception as e:
            found.append(f"Neo4j {wg} {uri}: 떠 있는데 확인하지 못했다({type(e).__name__})")
    return found


# ── 실행 ────────────────────────────────────────────────────────────────

def command(step: stage_graph.Step) -> list[str] | str:
    if step.shell is not None:
        return step.shell
    if step.script.suffix == ".sh":
        return ["bash", str(step.script), *step.argv]
    if step.stage_id.startswith('bounded.'):
        return [sys.executable, '-B', str(step.script), *step.argv]
    if step.stage_id == "p1.jsonld.company":
        minimum = stage_graph.company_min_tdocs(stage_graph.load_scope() or {})
        return [sys.executable, str(step.script), *step.argv, "--min-company-tdocs", str(minimum)]
    return [sys.executable, str(step.script), *step.argv]


def show(cmd: list[str] | str) -> str:
    if isinstance(cmd, str):
        return cmd
    return " ".join(str(Path(c).relative_to(PROJECT_ROOT)) if Path(c).is_relative_to(PROJECT_ROOT) else c
                    for c in cmd)


def child_env() -> dict[str, str]:
    """단계에 넘기는 환경. 프로세스 환경이 먼저이고 빈 자리만 .env 값으로 채운다.

    credentials.secret() 과 같은 순서다. provision_neo4j_instance.py 처럼 .env 를 읽지 않고
    환경변수만 보는 단계가 있어서, .env 만 채운 사용자도 같은 값으로 돌게 한다.
    """
    env = dict(os.environ)
    for name, value in credentials.env_file_values().items():
        if value and not env.get(name):
            env[name] = value
    for root_env, contract_root, phase in ((EMAIL_E3_ROOT_ENV, EMAIL_E3_ROOT, "E-3"),
                                           (EMAIL_E4_ROOT_ENV, EMAIL_E4_ROOT, "E-4"),
                                           (FORMAL_P1_ROOT_ENV, FORMAL_P1_ROOT, "formal Phase-1")):
        configured = env.get(root_env)
        if configured:
            supplied = Path(configured)
            supplied = supplied if supplied.is_absolute() else PROJECT_ROOT / supplied
            if supplied.resolve() != (PROJECT_ROOT / contract_root).resolve():
                raise Refused(f"{phase} 최초 계약 루트가 설치기의 고정 경로와 다르다")
        env[root_env] = contract_root.as_posix()
    if not env.get("REQUESTS_CA_BUNDLE") and not env.get("CURL_CA_BUNDLE"):
        certificate = env.get("SSL_CERT_FILE") or "/etc/ssl/certs/ca-certificates.crt"
        if Path(certificate).is_file():
            env["REQUESTS_CA_BUNDLE"] = certificate
    return env


def secret_values(env: dict[str, str]) -> list[str]:
    markers = ("PASSWORD", "TOKEN", "SECRET", "API_KEY")
    # 토크나이저 병렬 처리 설정은 공개 값이며 인증 TOKEN과 구분한다.
    values = {v for k, v in env.items() if k != "TOKENIZERS_PARALLELISM"
              and v and any(m in k.upper() for m in markers)}
    # 프록시 등 URL 환경변수의 이름에는 PASSWORD가 없어도 user:password가 들어간다.
    # 하위 도구가 URL 전체나 디코딩한 비밀번호를 출력하는 두 경우를 함께 처리한다.
    for value in env.values():
        if "://" not in value:
            continue
        try:
            parsed = urlsplit(value)
        except ValueError:
            values.add(value)
            continue
        if "@" in parsed.netloc:
            userinfo = parsed.netloc.rsplit("@", 1)[0]
            values.update((userinfo, unquote(userinfo)))
            if parsed.password:
                values.update((parsed.password, unquote(parsed.password)))
    return sorted(values - {""}, key=len, reverse=True)


def redact(text: str, values: list[str]) -> str:
    for value in values:
        text = text.replace(value, "<redacted>")
    return text


def resource_monitor(env: dict):
    """선택 실행의 고정 기준으로 자식 프로세스의 자원 여유를 계속 확인한다."""
    from resource_preflight import runtime_monitor
    return runtime_monitor(PROJECT_ROOT, Path(sys.prefix), env)


def run_step(step: stage_graph.Step, *, resource_environment: dict | None = None) -> tuple[int, float]:
    log_path = STEP_LOG_DIR / f"{step.key}.log"
    relative_file(PROJECT_ROOT, log_path)
    cmd = command(step)
    env = child_env()
    if resource_environment:
        env.update(resource_environment)
    env["PYTHONUNBUFFERED"] = "1"
    monitor = resource_monitor(env)
    STEP_LOG_DIR.mkdir(parents=True, exist_ok=True)
    secrets = secret_values(env)
    t0 = time.monotonic()
    fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as log:
        log.write(f"# {redact(show(cmd), secrets)}\n")
        log.flush()
        def record(line):
            line = redact(line, secrets)
            log.write(line)
            log.flush()
            sys.stdout.write(line)
            sys.stdout.flush()
        rc = stream_command(cmd, record, cwd=PROJECT_ROOT, env=env,
                            pass_fds=lock_fds(PROJECT_ROOT), shell=isinstance(cmd, str),
                            resource_check=monitor)
    return rc, time.monotonic() - t0


def email_review_context() -> dict:
    """로컬 E5 검토 입력은 있을 때 SHA로 고정한다. 예제는 검토 완료로 취급하지 않는다."""
    paths = [PROJECT_ROOT / name for name in (
        "ontology/config/tsg/RAN/email/common/e1_cq_templates.json",
        "ontology/config/tsg/RAN/email/common/e2_cq_questions.json",
        "ontology/config/tsg/RAN/email/common/e4_cq_questions.json")]
    actual = PROJECT_ROOT / EMAIL_E5_CONFIG
    example = PROJECT_ROOT / EMAIL_E5_EXAMPLE
    if actual.is_file():
        paths.append(actual)
    return {"files": file_manifest(PROJECT_ROOT, paths),
            "e5": {"status": "local_input_present" if actual.is_file() else "local_review_pending",
                   "example": file_manifest(PROJECT_ROOT, [example]) if example.is_file() else {}}}


def require_email_direct_review(picked: list[stage_graph.Step]) -> None:
    """로컬 검토 대기는 모델·DB·실행 상태를 만들기 전에 안내한다."""
    if not any(s.stage_id == "email.p5.prepare_probes" for s in picked):
        return
    path = PROJECT_ROOT / EMAIL_E5_CONFIG
    relative_file(PROJECT_ROOT, path)
    missing = not path.is_file()
    if not missing:
        value = json.loads(path.read_text(encoding="utf-8"))
        missing = isinstance(value, dict) and value.get("examples") == []
    if missing:
        raise Refused("local_review_pending: 자기 PC의 E-0 원문을 먼저 준비하고 승인 AI로 EX1/EX2 "
                      "질문·근거를 독립 검토한다. " + EMAIL_E5_EXAMPLE.as_posix() + "를 참고해 "
                      + EMAIL_E5_CONFIG.as_posix() + "를 작성하고 "
                      "prepare_direct_channel_probes.py --question-digest 경로 및 --check-review로 확인한다. "
                      "전체 구축의 첫 실행 전에 입력을 고정한다. 기존 실행의 config SHA 변경은 재개하지 않는다")


def execution_context() -> dict:
    scope = stage_graph.load_scope()
    if scope is None:
        raise Refused("구축 범위가 없다. prepare_scope.py를 먼저 실행한다")
    paths = [PROJECT_ROOT / name for name in scope.get("written", {})]
    seeds = file_manifest(PROJECT_ROOT, paths)
    for name, expected in scope.get("written", {}).items():
        if seeds.get(name) != expected:
            raise Refused(f"준비한 초기 입력 내용이 달라졌다: {name}")
    import doctor
    report = doctor.Report()
    doctor.check_model(report)
    if report.count("FAIL"):
        raise Refused("로컬 모델의 고정 revision·필수 파일 해시를 확인하지 못했다")
    review = email_review_context()
    return {"code": code_manifest(PROJECT_ROOT), "scope": scope, "seeds": seeds,
            "email_cq_config": review["files"], "email_e5_review": review["e5"],
            "email_e3_contract_root": EMAIL_E3_ROOT.as_posix(),
            "email_e4_contract_root": EMAIL_E4_ROOT.as_posix(),
            "formal_p1_contract_root": FORMAL_P1_ROOT.as_posix(),
            "model": {"repo": doctor.BGE_M3_REPO, "revision": doctor.BGE_M3_REVISION,
                      "files": doctor.BGE_M3_FILES}}


def docker_object(kind: str, name: str) -> dict | None:
    result = subprocess.run(["docker", kind, "inspect", name], capture_output=True,
                            text=True, timeout=15)
    if result.returncode:
        if "no such" in result.stderr.lower():
            return None
        raise Refused(f"Docker {kind} 신원을 조회하지 못했다: {name}")
    try:
        return json.loads(result.stdout)[0]
    except (ValueError, IndexError, TypeError) as exc:
        raise Refused(f"Docker {kind} 응답을 해석하지 못했다: {name}") from exc


def container_identity(obj: dict) -> dict:
    mounts = []
    for mount in obj.get("Mounts", []):
        item = {key: mount.get(key) for key in ("Type", "Name", "Destination", "RW")}
        if mount.get("Type") == "bind":
            try:
                item["source"] = Path(mount["Source"]).resolve().relative_to(PROJECT_ROOT).as_posix()
            except ValueError as exc:
                raise Refused("구축 컨테이너가 저장소 밖 bind 입력을 사용한다") from exc
        mounts.append(item)
    return {"id": obj["Id"], "image": obj["Image"],
            "ports": obj.get("HostConfig", {}).get("PortBindings"),
            "mounts": sorted(mounts, key=lambda m: str(m["Destination"]))}


def neo4j_checkpoint(wg: str) -> dict:
    from neo4j import GraphDatabase
    with GraphDatabase.driver(axis.bolt_uri(wg), auth=credentials.neo4j_auth(),
                              connection_timeout=10, max_transaction_retry_time=0) as drv:
        with drv.session(database="neo4j", default_access_mode="READ") as session:
            def read(tx):
                info = tx.run("CALL db.info() YIELD id, creationDate RETURN id, creationDate").single()
                if info is None:
                    raise Refused(f"Neo4j {wg} store 신원이 없다")
                total = tx.run("MATCH (n) RETURN count(n) AS count").single()["count"]
                rels = tx.run("MATCH ()-[r]->() RETURN count(r) AS count").single()["count"]
                labels = sorted(row["label"] for row in tx.run("CALL db.labels() YIELD label RETURN label"))
                counts = {}
                for label in labels:
                    escaped = label.replace("`", "``")
                    counts[label] = tx.run(f"MATCH (n:`{escaped}`) RETURN count(n) AS count").single()["count"]
                return {"id": str(info["id"]), "created": str(info["creationDate"]),
                        "nodes": total, "relationships": rels, "labels": counts}
            return session.execute_read(read)


def qdrant_checkpoint() -> dict:
    from qdrant_client import QdrantClient
    client = QdrantClient(url=f"http://localhost:{QDRANT_PORT}", timeout=10)
    try:
        result = {}
        for name in sorted(c.name for c in client.get_collections().collections):
            info = client.get_collection(name)
            result[name] = {"config": info.config.model_dump(mode="json"),
                            "payload_schema": {k: v.model_dump(mode="json")
                                               for k, v in info.payload_schema.items()},
                            "count": client.count(name, exact=True).count}
        return result
    finally:
        client.close()


def resource_checkpoint() -> dict:
    """현재 DB의 저장 신원과 가벼운 상태를 읽는다. 본문·벡터 전체 해시는 아니다."""
    if not shutil.which("docker"):
        raise Refused("Docker가 없어 DB 저장 신원을 확인하지 못했다")
    scope = stage_graph.load_scope()
    result = {"containers": {}, "volumes": {}, "neo4j": {}, "qdrant": None}
    instances = {wg: axis.neo4j_instance(wg) for wg in scope["wgs"]}
    names = [("qdrant", None)] + [(inst["container"], wg) for wg, inst in instances.items()]
    import yaml
    compose = yaml.safe_load((PROJECT_ROOT / "scripts/common/infra/qdrant/docker-compose.yml").read_text())
    volumes = {spec.get("name", f"{compose['name']}_{name}") if spec else f"{compose['name']}_{name}"
               for name, spec in compose.get("volumes", {}).items()}
    for inst in instances.values():
        volumes.update([inst["data_volume"], inst["logs_volume"]])
    for name, wg in names:
        obj = docker_object("container", name)
        result["containers"][name] = container_identity(obj) if obj else None
        if obj:
            if not obj.get("State", {}).get("Running"):
                raise Refused(f"DB 컨테이너가 내려가 checkpoint를 확인하지 못했다: {name}")
            try:
                if wg is None:
                    result["qdrant"] = qdrant_checkpoint()
                else:
                    result["neo4j"][wg] = neo4j_checkpoint(wg)
            except Exception as exc:
                raise Refused(f"DB checkpoint를 읽지 못해 재개하지 않는다: {name} ({type(exc).__name__})") from exc
    for name in sorted(volumes):
        obj = docker_object("volume", name)
        result["volumes"][name] = ({k: obj.get(k) for k in ("Name", "CreatedAt", "Driver", "Options")}
                                   if obj else None)
    return result


def plan(picked: list[stage_graph.Step], state: dict, graph: dict) -> None:
    done = state["steps"]
    for s in picked:
        mark = "done" if done.get(s.key, {}).get("status") == "done" else "    "
        flags = [f for f, on in (("gpu", s.gpu), (s.network or "", bool(s.network))) if on]
        print(f"[{mark}] {s.key:<44} {s.kind:<8} {','.join(flags):<8} {show(command(s))}")
        if s.processing_scope:
            print(f"         처리 범위: {s.processing_scope}")
        for p in seeds_missing(s):
            print(f"         초기 입력 없음: {p.relative_to(PROJECT_ROOT)}")
        if env_missing(s):
            print(f"         env 없음: {', '.join(env_missing(s))}")
        if s.open:
            print(f"         open: {s.open}")
    n_done = sum(1 for s in picked if done.get(s.key, {}).get("status") == "done")
    print(f"\n단계 {len(picked)}개 · 끝냄 {n_done} · 남음 {len(picked) - n_done}"
          f" · GPU {sum(s.gpu for s in picked)} · open {sum(bool(s.open) for s in picked)}")
    for note in graph.get("open", []):
        print(f"그래프 전체 open: {note}")
    scope_check = cq_scope_preflight.audit(PROJECT_ROOT, picked, stage_graph.load_scope(),
                                           stage_graph.expand(graph))
    if scope_check['missing']:
        print("선택 CQ의 회의 범위 누락(실행 시 단계·네트워크·DB 접근 전에 거절):")
        for message in cq_scope_preflight.diagnostics(scope_check):
            print(message)


def generated_roots(scope: dict, graph: dict) -> list[Path]:
    """선택한 파티션과 공용 입력만 읽는다. 전체 logs·연구·논문 트리는 순회하지 않는다."""
    roots = [LOG_DIR / "inputs", PROJECT_ROOT / "ontology/input/spec_titles.json"]
    if bounded_scope.is_bounded(scope):
        roots.extend(bounded_scope.work_dir(PROJECT_ROOT, scope, wg) for wg in scope['wgs'])
    config = PROJECT_ROOT / "ontology/config"
    roots.extend(p for p in config.glob("*") if p.is_file())
    phases = {(st.get("at", {}).get("track", "formal"), st.get("at", {}).get("phase"))
              for st in graph["stages"] if "phase" in st.get("at", {})}
    for wg in scope["wgs"]:
        roots.append(PROJECT_ROOT / FORMAL_P1_ROOT / wg)
        roots.append(PROJECT_ROOT / EMAIL_E3_ROOT / wg)
        roots.append(PROJECT_ROOT / EMAIL_E4_ROOT / wg)
        tsg = axis.tsg_of(wg)
        roots.append(PROJECT_ROOT / "data/inventory" / tsg)
        roots.append(PROJECT_ROOT / "logs/common" / wg)
        for track in ("formal", "email"):
            for tree in ("logs", "ontology_config", "ontology_intermediate"):
                roots.append(axis.tree_path(tree, wg=wg, track=track))
            if track == "email":
                roots.append(axis.tree_path("corpus", wg=wg, track=track))
            else:
                for tree in ("corpus", "ontology_input", "ontology_output"):
                    roots.extend(axis.tree_path(tree, wg=wg, track=track, doc_type=dt)
                                 for dt in axis.DOC_TYPES_BY_TREE[tree])
            roots.extend(axis.tree_path("ontology_instances", wg=wg, track=track, phase=phase)
                         for phase_track, phase in phases if phase_track == track)
            roots.extend(axis.tree_path("docs", wg=wg, track=track, phase=phase)
                         / "ratified_scope_contract.json"
                         for phase_track, phase in phases if phase_track == track)
        roots.extend(axis.tree_path("vectordb_parsed", wg=wg, doc_type=dt)
                     for dt in axis.DOC_TYPES_BY_TREE["vectordb_parsed"])
        roots.append(axis.tree_path("ontology_config", tsg=tsg, track="domain-vocab"))
    # 공용 수집기는 선택 WG를 한 번에 처리하며 그 진행 자료는 common 파티션에 둔다.
    for track in ("formal", "email"):
        roots.append(axis.tree_path("logs", tsg="RAN", track=track, wg="common"))
    return sorted(set(roots))


def receipt(step: stage_graph.Step) -> dict:
    inputs = contract_manifest(PROJECT_ROOT, step.inputs, step.wg)
    outputs = contract_manifest(PROJECT_ROOT, step.outputs, step.wg)
    return {"inputs": inputs, "outputs": outputs, "workspace_contract": True}


def latest_contract(recorded: dict, artifacts: dict) -> dict:
    """뒤 단계가 같은 파일을 갱신하면 최신 성공 checkpoint의 내용을 사용한다."""
    return {name: artifacts.get(name, checksum) for name, checksum in recorded.items()}


def validate_resume(picked: list[stage_graph.Step], state: dict, context: dict,
                    resources: dict, retry_steps: set[str], current_files: dict) -> None:
    if state.get("schema") != STATE_SCHEMA or not state.get("context"):
        raise Refused("기존 상태 파일에는 재개 신원 계약이 없다. 기존 DB를 새 실행으로 간주하지 않는다")
    if state["context"] != context:
        areas = [name for name in context if state["context"].get(name) != context[name]]
        raise Refused("재개 신원이 달라졌다: " + ", ".join(areas))
    if state.get("resources") != resources:
        raise Refused("DB checkpoint가 달라졌다. 컨테이너·볼륨·store·컬렉션 상태를 확인한다")
    if "artifacts" not in state:
        raise Refused("기존 상태 파일에는 산출 파일 checkpoint가 없다")
    validate_artifacts(PROJECT_ROOT, state["artifacts"], current_files)
    by_key = {step.key: step for step in stage_graph.expand_for_scope(stage_graph.load(), context['scope'])}
    unknown = set(state["steps"]) - set(by_key)
    if unknown:
        raise Refused("상태 파일의 단계가 현재 실행 그래프에 없다")
    picked_keys = {step.key for step in picked}
    if retry_steps - picked_keys:
        raise Refused("--retry-step은 이번 실행 범위의 부분 실패 단계만 지정한다")
    if any(state["steps"].get(key, {}).get("status") not in ("running", "failed") for key in retry_steps):
        raise Refused("--retry-step은 running·failed 상태의 단계만 지정한다")
    for key, rec in state["steps"].items():
        step = by_key[key]
        if rec.get("status") == "done":
            stored = rec.get("receipt", {})
            if not stored.get("workspace_contract"):
                raise Refused(f"{key}: 검증 가능한 산출 계약이 없어 완료 단계를 자동으로 건너뛰지 않는다")
            actual = receipt(step)
            if any(latest_contract(stored.get(kind, {}), state["artifacts"]) != actual[kind]
                   for kind in ("inputs", "outputs")):
                raise Refused(f"{key}: 완료 단계의 입력·산출이 달라졌다")
        elif rec.get("status") in ("running", "failed"):
            if key not in retry_steps:
                raise Refused(f"{key}: 부분 실행을 점검한 뒤 --retry-step {key}로 재시도를 명시한다")
            if latest_contract(rec.get("inputs", {}), state["artifacts"]) != contract_manifest(PROJECT_ROOT, step.inputs, step.wg):
                raise Refused(f"{key}: 부분 실패 단계의 입력이 달라졌다")
        else:
            raise Refused(f"{key}: 상태값을 해석하지 못했다")


def require_empty_bounded_workspace(root: Path, scope: dict) -> None:
    """선택한 자료 종류의 입력·출력 경계를 처음 실행하기 전에 검사한다."""
    if bounded_scope.is_tdoc_scope(scope):
        from bounded_meetings import require_empty_workspace
    elif scope.get('selection', {}).get('data_kinds') == ['email']:
        from bounded_email import require_empty_workspace
    else:
        from bounded_spec_sources import require_empty_workspace
    require_empty_workspace(root, scope)


def execute(picked: list[stage_graph.Step], state: dict, allow_open: bool,
            retry_steps: set[str] | None = None, *, until: str | None = None,
            filters: dict | None = None) -> int:
    from resource_budget import ResourceBudgetError
    from resource_preflight import preflight
    from python_profiles import select_profile

    scope = stage_graph.load_scope()
    scope_check = cq_scope_preflight.audit(PROJECT_ROOT, picked, scope)
    cq_scope_preflight.require(scope_check)
    require_email_direct_review(picked)
    opened = [s for s in picked if s.open]
    if opened and not allow_open:
        print(f"고른 단계 중 {len(opened)}개에 open 이 있다. 내용을 읽고 그래도 돌리려면 --allow-open 을 준다.")
        for s in opened:
            print(f"  {s.key}: {s.open}")
        return 2

    retry_steps = retry_steps or set()
    if not picked:
        raise Refused("실행할 단계가 없다")
    if bounded_scope.is_bounded(scope):
        stage_graph.require_scope_dependencies(stage_graph.load(), scope, picked, state)
        if not state.get('context') and not state.get('steps') and not STATE_FILE.exists():
            require_empty_bounded_workspace(PROJECT_ROOT, scope)
    context = execution_context()
    if context['scope'] != scope:
        raise Refused("CQ 범위 검사 후 scope가 바뀌었다")
    context_files = {**context['code'], **context['seeds']}
    if any(context_files.get(path) != expected for path, expected in scope_check['files'].items()):
        raise Refused("CQ 범위 검사 후 코드·정본·초기 입력이 바뀌었다")
    profile = select_profile()
    resource_setup = preflight(
        repo=PROJECT_ROOT, venv=Path(sys.prefix),
        state_path=LOG_DIR / f'resource-budget-{profile}-work.json',
        run_key=f'work-{profile}')
    resources = resource_checkpoint()
    roots = generated_roots(context["scope"], stage_graph.load())
    current_files = generated_metadata(PROJECT_ROOT, roots)
    started = bool(state.get("context")) or bool(state.get("steps")) or STATE_FILE.exists()
    if started:
        validate_resume(picked, state, context, resources, retry_steps, current_files)
    else:
        if retry_steps:
            raise Refused("처음 실행에는 --retry-step을 사용할 수 없다")
        found = existing_data()
        found += [f"기존 영구 볼륨: {name}" for name, obj in resources["volumes"].items() if obj]
        found += [f"기존 DB 컨테이너: {name}" for name, obj in resources["containers"].items() if obj]
        if found:
            print("처음 실행인데 DB 에 이미 데이터가 있어 멈춘다(처음부터 짓기가 기존 데이터와 섞인다):")
            for f in found:
                print(f"  {f}")
            return 2
        state.update({"schema": STATE_SCHEMA, "context": context, "resources": resources, "started": now(),
                      "artifacts": file_manifest(PROJECT_ROOT, [PROJECT_ROOT / name for name in current_files])})
        save_state(state)

    for s in picked:
        rec = state["steps"].get(s.key, {})
        if rec.get("status") == "done":
            continue
        if seeds_missing(s):
            print(f"{s.key}: 초기 입력이 없다 — " + ", ".join(str(p.relative_to(PROJECT_ROOT)) for p in seeds_missing(s)))
            print("prepare_scope.py 로 범위를 고르면 초기 입력을 제자리에 놓는다.")
            return 2
        if env_missing(s):
            print(f"{s.key}: env 가 없다 — " + ", ".join(env_missing(s)))
            return 2

        if code_manifest(PROJECT_ROOT) != context["code"] or stage_graph.load_scope() != context["scope"]:
            raise Refused("실행 도중 코드·설정 또는 범위가 바뀌었다")
        stage_started_ns = time.time_ns()
        if generated_metadata(PROJECT_ROOT, roots) != current_files:
            raise Refused("단계 사이에 구축 산출 파일이 바뀌었다")
        inputs = contract_manifest(PROJECT_ROOT, s.inputs, s.wg)

        print(f"\n=== {s.key} ({s.kind}) ===", flush=True)
        record = {"status": "running", "started": now(), "inputs": inputs}
        if filters:
            record["filters"] = filters
        if until is not None:
            record["until"] = until
        state["steps"][s.key] = record
        save_state(state)
        step_clock = time.monotonic()
        try:
            rc, secs = run_step(s, resource_environment=resource_setup['environment'])
        except ResourceBudgetError as exc:
            # 정지한 단계의 부분 파일과 DB 상태도 아래 공통 checkpoint에 포함한다.
            # 다음 실행은 --retry-step으로 해당 단계의 재시도를 명시해야 한다.
            rc, secs = 75, time.monotonic() - step_clock
            print(f"자원 여유가 부족해 {s.key}를 중단했다: {exc}. "
                  "부분 산출은 보존했다. 용량·메모리와 해당 단계 산출을 점검한 뒤 재개한다.")
        except BaseException:
            # 실행 중 기록은 남겨 두며 다음 실행이 부분 산출을 자동으로 재시도하지 않게 한다.
            raise
        record.update(status="done" if rc == 0 else "failed", exit=rc,
                      seconds=round(secs, 1), finished=now())
        after = generated_metadata(PROJECT_ROOT, roots)
        state["artifacts"] = update_artifacts(PROJECT_ROOT, state["artifacts"], current_files, after,
                                               started_ns=stage_started_ns)
        current_files = after
        state["resources"] = resource_checkpoint()
        if rc == 0:
            try:
                record["receipt"] = receipt(s)
                # 선언된 산출은 stat과 관계없이 실제 바이트 해시로 최신 producer를 갱신한다.
                state["artifacts"].update({name: checksum for name, checksum in
                    record["receipt"]["outputs"].items() if name in current_files})
            except Refused:
                record.update(status="failed", exit=2)
                save_state(state)
                raise
            record.pop("until", None)
            record.pop("filters", None)
        save_state(state)
        if rc != 0:
            print(f"\n{s.key} 가 종료 코드 {rc} 로 끝났다. 출력: "
                  f"{(STEP_LOG_DIR / f'{s.key}.log').relative_to(PROJECT_ROOT)}")
            return 1
    print("\n고른 단계를 모두 끝냈다.")
    return 0


def _main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 allow_abbrev=False)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true", help="실제로 돌린다(없으면 계획만 보여 준다)")
    mode.add_argument("--check-scope", action="store_true",
                      help="선택 CQ의 회의 범위를 확인한다. 재시도 시 저장된 중단 지점을 읽는다(모델·DB 접근과 쓰기 없음)")
    mode.add_argument("--status", action="store_true", help="저장된 단계·다운로드 집계만 조회한다(쓰기·네트워크 없음)")
    ap.add_argument("--json", action="store_true", help="--status 요약을 JSON으로 출력한다")
    ap.add_argument("--wg", action="append", choices=list(axis.wgs_in(("RAN",), include_plenary=True)),
                    help="이 WG 만(여러 번 줄 수 있다). WG 와 무관한 공용 단계는 늘 포함한다")
    ap.add_argument("--from", dest="start", help="이 단계부터")
    ap.add_argument("--until", help="이 단계까지")
    ap.add_argument("--allow-open", action="store_true", help="open 이 있는 단계도 돌린다")
    ap.add_argument("--retry-step", action="append", default=[], metavar="단계@WG",
                    help="실패한 단계를 재시도하고 저장된 --until까지 진행한다. 중단 지점이 없으면 끝까지 진행한다")
    args = ap.parse_args()
    if args.status:
        if args.wg or args.start or args.until or args.allow_open or args.retry_step:
            ap.error("--status는 실행 범위·재시도 옵션과 함께 사용하지 않는다")
        print_status(status_snapshot(PROJECT_ROOT), as_json=args.json)
        return 0
    if args.json:
        ap.error("--json은 --status와 함께 사용한다")

    graph = stage_graph.load()
    # Validate the complete registry before --from/--until can omit its gate step.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data-integrity"))
    from check_stage_dataflow_order import check as check_dataflow
    graph_errors, _usage, _count = check_dataflow(graph, require_contract=True)
    if graph_errors:
        raise Refused("단계 선행 조건 오류: " + "; ".join(graph_errors[:10]))
    scope = stage_graph.load_scope()
    wgs = args.wg
    if scope is not None:
        outside = sorted(set(wgs or []) - set(scope["wgs"]))
        if outside:
            print(f"--wg {', '.join(outside)}: prepare_scope.py 가 고른 범위({', '.join(scope['wgs'])}) 밖이다.")
            return 2
        wgs = wgs or scope["wgs"]
    elif args.execute or args.check_scope:
        print("범위를 고르지 않았다. prepare_scope.py에 필요한 WG를 --scope로 명시해 먼저 선택한다.")
        return 2
    state = load_state() if args.retry_step or not args.check_scope else {}
    filters = {}
    if args.wg and (scope is None or set(args.wg) != set(scope["wgs"])):
        filters["wgs"] = sorted(set(args.wg))
    if args.start:
        filters["start"] = args.start
    until = retry_until(state, args.retry_step, args.until, filters=filters)
    picked = select(stage_graph.expand_for_scope(graph, scope), wgs, args.start, until)
    if args.check_scope:
        report = cq_scope_preflight.audit(PROJECT_ROOT, picked, scope)
        cq_scope_preflight.require(report)
        if bounded_scope.is_bounded(scope):
            label = '선택 ' + '·'.join(scope['selection']['data_kinds'])
            print(f'{label} DAG 범위 OK · 실제 원문·KG·VDB·조회 CQ는 실행 단계에서 검증한다')
        else:
            print(f"CQ 회의 범위 OK · 검사 단계 {len(report['stages'])}개 · 검증 대상 회의 {len(report['anchors'])}개")
        return 0
    if not args.execute:
        print("계획 조회: 구축 작업을 실행하지 않습니다.")
        if scope is not None:
            kinds = (scope.get('selection') or {}).get('data_kinds', [])
            print(f"저장 범위: logs/common/bootstrap/scope.json · 모드 {scope.get('build_mode', 'full')}"
                  + (f" · 자료 {', '.join(kinds)}" if kinds else ""))
        print(f"범위: {', '.join(wgs) if wgs else '고르지 않음(모든 WG 를 보여 준다)'}\n")
        plan(picked, state, graph)
        return 0
    return execute(picked, state, args.allow_open, set(args.retry_step), until=until, filters=filters)


def main() -> int:
    try:
        # 계획 조회에는 scope·상태 파일을 쓰는 잠금을 만들지 않는다.
        if "--execute" not in sys.argv[1:] or "--status" in sys.argv[1:]:
            return _main()
        with bootstrap_lock(PROJECT_ROOT):
            return _main()
    except (Refused, OSError, ValueError) as exc:
        # 하위 도구 예외 문자열에는 연결 정보가 포함될 수 있어 임의 본문을 출력하지 않는다.
        detail = str(exc) if isinstance(exc, Refused) else type(exc).__name__
        print(f"거절: {detail}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
