#!/usr/bin/env python3
"""doctor.py — 로컬 구축을 시작하기 전에 실행 환경을 점검한다.

Spec: docs/common/process/internal_install_guide.md 준비물·망·프록시.
Cycle: 설치 환경과 고정 모델의 내용 검증.

점검하는 것:
  1. 파이썬 판본과 패키지(requirements.txt 의 판본과 대조)
  2. 외부 도구(aria2c · 7z · soffice · pandoc · docker compose)
  3. GPU(CUDA 가 보이는 torch)
  4. 가용 디스크와 RAM, 실행 범위와 자원 예산
  5. 포트(Neo4j 는 axis 레지스트리, Qdrant 는 compose 파일이 정한 자리)
  6. 저장소 루트 `.env` 의 NEO4J_PASSWORD
  7. bge-m3 가중치(HuggingFace 캐시, 가중치 파일의 내용 해시로 같은 판인지 대조)
  8. 망 접속(선택 범위의 실행 단계가 받는 곳에 닿는가. 표준 프록시 환경변수를 따른다)

모든 WG와 모든 회의를 선택했을 때만 과거 전체 구축의 디스크 사용량을 표시하고
가용 공간이 그보다 작으면 FAIL로 판정한다. 범위 미선택·부분 범위와 --smoke는
가용 공간과 최대 사용량 미측정을 WARN으로 알린다. 실행 예산은 모든 범위에서 검사한다.

판정:
  FAIL — 하나 이상의 필수 점검 조건을 충족하지 못했다
  WARN — 확인하거나 조정할 점검 항목이 있다
  OK

사용:
  python3 scripts/common/bootstrap/doctor.py
  python3 scripts/common/bootstrap/doctor.py --fetch-model   # bge-m3 를 받아 캐시에 넣는다
  python3 scripts/common/bootstrap/doctor.py --json out.json
  python3 scripts/common/bootstrap/doctor.py --no-network     # 망 접속 점검을 건너뛴다

종료 코드: FAIL 이 하나라도 있으면 1, 아니면 0.

망 접속: 서버 도달 여부는 HEAD 요청으로 확인한다. --smoke에서 3GPP 회의 목록은
Phase-10 수집기와 같은 GET 요청으로 고정한 회의의 회의록 폴더가 보이는지 확인한다.
--fetch-model 이면 huggingface.co 에서 bge-m3 를 받는다.
LLM 호출: 기본 0건. 일반 점검은 로컬 설치 환경을 확인하며 CLI 인증을 요구하지 않는다.
--agent-only는 별도 CLI 설정만, --probe-agent는 해당 CLI의 실제 준비 응답을 확인한다.
명시적인 일시 통신 실패는 전체 응답 대기 예산 안에서 최대 1회 재시도한다.
기본 예산은 180초이며 SPECTRA_AGENT_PROBE_BUDGET_SECONDS로 1~3600초를 지정할 수 있다."""
from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from importlib import metadata
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = next(p for p in HERE.parents if (p / ".git").exists())
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "common" / "common"))
import axis  # noqa: E402
import credentials  # noqa: E402
from local_model import BGE_M3_REPO, BGE_M3_REVISION, BGE_M3_FILES, validate_snapshot_layout  # noqa: E402
from prepare_internal_release import NATIVE_WORD_SOURCE, SYSTEM_PYTHON_BRIDGES  # noqa: E402
from bounded_download import content_hash  # noqa: E402
from install_python_packages import exact_pins  # noqa: E402
from python_profiles import (PROFILES, check_environment_profile, profile_pins, select_profile)  # noqa: E402

REQUIREMENTS = HERE / "requirements.txt"
QDRANT_COMPOSE = PROJECT_ROOT / "scripts" / "common" / "infra" / "qdrant" / "docker-compose.yml"

PYTHON_MIN = (3, 10)
# 기준 환경의 torch 가 묶여 빌드된 CUDA 판(torch.version.cuda).
TORCH_CUDA = "13.0"

# 빌드 트리가 부르는 외부 도구. 둘 중 하나면 되는 것은 묶어 적는다.
TOOLS = (
    (("aria2c",), "3GPP FTP 에서 회의 · CR · TS 묶음을 받는다"),
    (("7z", "7za"), "회의 ZIP과 확장자·실제 형식이 다른 압축파일을 푼다"),
    (("soffice", "libreoffice"), ".doc 을 .docx 로 바꾼다"),
    (("pandoc",), "RAN1 · RAN4 회의 보고서의 수식을 LaTeX 로 바꾼다(없으면 그 수식을 조용히 건너뛰어 산출이 달라진다)"),
    (("docker",), "Neo4j · Qdrant 컨테이너를 띄운다"),
)

# 과거 전체 구축에서 측정한 크기(GB). 선택 범위의 필요량·최대 사용량과 구분한다.
FOOTPRINT_GB = {
    "수집 원본과 푼 파일(data/corpus)": 319,
    "파싱 산출(vectordb/parsed)": 136,
    "온톨로지 입력(ontology/input)": 14,
    "Qdrant 볼륨": 62,
    "Neo4j 볼륨": 8,
}

class Report:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def add(self, area: str, status: str, what: str, detail: str = "") -> None:
        self.rows.append({"area": area, "status": status, "what": what, "detail": detail})

    def count(self, status: str) -> int:
        return sum(1 for r in self.rows if r["status"] == status)


def read_pins(profile: str | None = None) -> list[tuple[str, str]]:
    return list(profile_pins(REQUIREMENTS, select_profile(profile)).items())


def check_python(rep: Report, profile: str | None = None) -> None:
    v = sys.version_info
    status = "OK" if (v.major, v.minor) >= PYTHON_MIN else "FAIL"
    rep.add("python", status, f"python {v.major}.{v.minor}.{v.micro}",
            f"{PYTHON_MIN[0]}.{PYTHON_MIN[1]} 이상이 필요하다" if status == "FAIL" else "")
    try:
        profile = select_profile(profile)
        check_environment_profile(profile, Path(sys.prefix))
        pins = read_pins(profile)
    except (OSError, ValueError) as exc:
        rep.add("python", "FAIL", "설치 프로필", str(exc))
        return
    rep.add("python", "OK", f"{profile} 패키지 프로필")
    for name, want in pins:
        try:
            have = metadata.version(name)
        except metadata.PackageNotFoundError:
            rep.add("python", "FAIL", name, f"설치되지 않았다(기준 {want})")
            continue
        if have == want:
            rep.add("python", "OK", f"{name} {have}")
        else:
            status = "FAIL" if profile == "cpu" and name == "torch" else "WARN"
            rep.add("python", status, f"{name} {have}", f"기준 {want} 과 다르다(검증하지 않은 조합)")


def check_tools(rep: Report) -> None:
    for names, why in TOOLS:
        found = next((n for n in names if shutil.which(n)), None)
        label = " 또는 ".join(names)
        if found:
            rep.add("tools", "OK", f"{found}", why)
        else:
            rep.add("tools", "FAIL", label, f"없다 — {why}")
    # libarchive-c 는 판본 대조(check_python)를 통과해도 OS 공유 라이브러리가 없으면 import 에서 멈춘다.
    why = "7z(p7zip+dfsg)가 풀지 못하는 RAR 기고를 푼다(scripts/common/common/rar_archive.py)"
    try:
        importlib.import_module("libarchive")
        rep.add("tools", "OK", "libarchive", why)
    except (ImportError, OSError) as e:
        rep.add("tools", "FAIL", "libarchive", f"불러오지 못했다({type(e).__name__}) — {why}")
    check_system_python_bridges(rep)
    if shutil.which("docker"):
        r = subprocess.run(["docker", "compose", "version"], capture_output=True, text=True)
        if r.returncode == 0:
            rep.add("tools", "OK", "docker compose", r.stdout.strip().splitlines()[0] if r.stdout else "")
        else:
            rep.add("tools", "FAIL", "docker compose", "compose 플러그인이 없다")
        r = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True, text=True)
        if r.returncode != 0:
            rep.add("tools", "FAIL", "docker daemon", "데몬에 붙지 못했다(권한 또는 데몬 꺼짐)")


def check_system_python_bridges(rep: Report) -> None:
    """Check OS-supplied imports in the interpreter used by native recovery."""
    bridge = SYSTEM_PYTHON_BRIDGES.get(NATIVE_WORD_SOURCE)
    if (not isinstance(bridge, dict)
            or not isinstance(bridge.get("interpreter"), str)
            or not Path(bridge["interpreter"]).is_absolute()
            or not bridge.get("os_packages") or not bridge.get("imports")
            or not isinstance(bridge.get("probe"), str) or not bridge["probe"]):
        rep.add("tools", "FAIL", "native Word pyuno", "시스템 Python 브리지 의존성 계약이 없다")
        return
    # pyuno supplies com.sun.star through its Python import hook, not importlib.
    command = [bridge["interpreter"], "-I", "-B", "-c", bridge["probe"]]
    packages = " ".join(bridge["os_packages"])
    why = f"{bridge['interpreter']} · OS 패키지 {packages} · native Word accepted-view 복구"
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        rep.add("tools", "FAIL", "native Word pyuno", f"{why} · {type(exc).__name__}")
        return
    rep.add("tools", "OK" if result.returncode == 0 else "FAIL", "native Word pyuno",
            why if result.returncode == 0 else f"{why} · 시스템 브리지를 불러오지 못했다")


def check_gpu(rep: Report, profile: str | None = None) -> None:
    try:
        profile = select_profile(profile)
    except (OSError, ValueError) as exc:
        rep.add("gpu", "FAIL", "설치 프로필", str(exc))
        return
    try:
        import torch
    except ImportError:
        rep.add("gpu", "FAIL", "torch", "torch 설치 후 연산 장치를 확인한다")
        return
    if profile == "cpu":
        cuda_build = getattr(getattr(torch, "version", None), "cuda", None)
        if cuda_build is None and not torch.cuda.is_available():
            rep.add("gpu", "OK", "CPU 연산 프로필", "공식 CPU torch 휠로 로컬 임베딩을 실행한다")
        else:
            rep.add("gpu", "FAIL", "CPU 연산 프로필", "CPU 전용 가상환경과 공식 CPU torch 휠을 사용한다")
        return
    if not torch.cuda.is_available():
        rep.add("gpu", "WARN", "CUDA 없음",
                "load_local_encoder가 CPU로 임베딩한다. 대량 구축의 처리 시간은 선택 범위와 CPU 성능에 따라 달라진다")
        return
    name = torch.cuda.get_device_name(0)
    cc = ".".join(map(str, torch.cuda.get_device_capability(0)))
    mem = torch.cuda.get_device_properties(0).total_memory / 2**30
    rep.add("gpu", "OK", name, f"compute capability {cc} · {mem:.1f} GiB")
    if torch.version.cuda == TORCH_CUDA:
        rep.add("gpu", "OK", f"torch CUDA {torch.version.cuda}")
    else:
        rep.add("gpu", "WARN", f"torch CUDA {torch.version.cuda}", f"기준 {TORCH_CUDA} 빌드와 다르다(검증하지 않은 조합)")


def docker_root() -> Path | None:
    if not shutil.which("docker"):
        return None
    try:
        r = subprocess.run(["docker", "info", "--format", "{{.DockerRootDir}}"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


def scope_is_full() -> bool | None:
    """Return the explicit scope choice; None means no scope was selected."""
    try:
        sys.path.insert(0, str(HERE))
        import stage_graph
    except ImportError:          # PyYAML 이 없으면 패키지 점검이 이미 FAIL 이다
        return None
    scope = stage_graph.load_scope()
    if scope is None:
        return None
    if not isinstance(scope, dict) or type(scope.get("full")) is not bool:
        raise ValueError("scope.json의 full 값은 true 또는 false여야 한다")
    return scope["full"]


def check_disk(rep: Report, *, smoke: bool = False) -> None:
    from resource_budget import DiskBudget, ResourceBudgetError, read_policy

    try:
        policy = read_policy()
    except ValueError as exc:
        rep.add("disk", "FAIL", "저장 공간 정책", str(exc))
        return
    full = None if smoke else scope_is_full()
    need_repo = need_docker = 0
    if full is True:
        need_repo = sum(v for k, v in FOOTPRINT_GB.items() if "볼륨" not in k)
        need_docker = sum(v for k, v in FOOTPRINT_GB.items() if "볼륨" in k)
    places = {PROJECT_ROOT: need_repo}
    droot = docker_root()
    if droot is not None and droot.exists():
        places[droot] = places.get(droot, 0) + need_docker
    else:
        if droot is not None:
            note = ("볼륨 몫은 저장소 쪽에 더한다" if full is True else
                    "Docker가 쓰는 디스크의 여유 공간을 별도로 확인한다")
            rep.add("disk", "WARN", str(droot), f"Docker 저장 위치를 읽지 못했다. {note}")
        places[PROJECT_ROOT] += need_docker
    # 같은 파일시스템이면 필요량을 합친다.
    by_dev: dict[int, dict] = {}
    for path, need in places.items():
        dev = os.stat(path).st_dev
        slot = by_dev.setdefault(dev, {"paths": [], "need": 0, "free": shutil.disk_usage(path).free / 1e9})
        slot["paths"].append(str(path.relative_to(PROJECT_ROOT)) if path == PROJECT_ROOT else str(path))
        slot["need"] += need
    for slot in by_dev.values():
        detail = f"가용 디스크 {slot['free']:g} GB · "
        if full is True:
            status = "OK" if slot["free"] >= slot["need"] else "FAIL"
            detail += (f"사전 점검 기준 {slot['need']} GB(과거 전체 WG·회의 구축의 디스크 사용량) · "
                       "이번 구축의 최대 사용량은 미측정.")
        else:
            status = "WARN"
            if full is None and not smoke:
                detail += "범위 미선택 · 최대 사용량은 미측정. 작업 범위와 디스크 예산을 정한다."
            else:
                label = "대표 입력 소량 검증" if smoke else "부분 범위"
                detail += f"{label} · 최대 사용량은 미측정. 디스크 예산과 실제 사용량을 비교한다."
        detail += " RAM은 [memory]에서 확인한다."
        rep.add("disk", status, " + ".join(p if p != "." else "저장소" for p in slot["paths"]),
                detail)

    if policy["minimum_free_bytes"] or policy["maximum_new_bytes"] is not None:
        from resource_preflight import collect_storage_paths
        storage = collect_storage_paths(PROJECT_ROOT, Path(sys.prefix), docker_root=droot,
                                        inspect_docker=False)
        budget = DiskBudget(minimum_free_bytes=policy["minimum_free_bytes"],
                            maximum_new_bytes=policy["maximum_new_bytes"],
                            baselines=policy["disk_baselines"])
        try:
            result = budget.check([{"path": Path(path), "required_bytes": 0}
                                   for path in storage['paths'].values()])
        except ResourceBudgetError as exc:
            result, status = exc.report, "FAIL"
        else:
            status = "OK"
        growth = result.get("known_projected_new_bytes", 0)
        limit = policy["maximum_new_bytes"]
        detail = (f"최소 여유 {policy['minimum_free_bytes'] / 1e9:g} GB · "
                  f"관측한 파일시스템 사용 증가 {growth / 1e9:.3f} GB")
        if limit is not None:
            detail += f" · 이번 실행의 증가 한도 {limit / 1e9:g} GB"
        detail += " · 다음 작업의 임시 파일·DB 증가량은 단계별로 확인한다"
        rep.add("disk", status, "실행 용량 정책", detail)


def check_resources(rep: Report) -> None:
    """현재 읽을 수 있는 메모리와 명시한 실행 여유를 함께 보고한다."""
    from resource_budget import ResourceBudgetError, memory_snapshot, read_policy, require_memory

    try:
        policy = read_policy()
        snapshot = memory_snapshot()
        if snapshot.get("available_bytes") is not None or policy["minimum_available_bytes"]:
            require_memory(0, minimum_available_bytes=policy["minimum_available_bytes"],
                           snapshot=snapshot)
    except ResourceBudgetError as exc:
        rep.add("memory", "FAIL", "사용 가능한 메모리", str(exc))
        return
    except ValueError as exc:
        rep.add("memory", "FAIL", "메모리 정책", str(exc))
        return
    available = snapshot.get("available_bytes")
    status = "OK" if snapshot.get("state") == "observed" else "WARN"
    detail = (f"현재 {available / 2**30:.2f} GiB · " if available is not None else "")
    if snapshot.get("state") != "observed":
        detail += "일부 메모리 제한을 읽지 못했다. "
    detail += "호스트와 읽을 수 있는 cgroup 제한 기준. Windows 호스트와 기존 서비스도 확인한다"
    rep.add("memory", status, "사용 가능한 메모리", detail)


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def qdrant_ports() -> list[int]:
    import yaml
    try:
        document = yaml.safe_load(QDRANT_COMPOSE.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError("Qdrant compose YAML 구문을 확인한다") from exc
    bindings = document["services"]["qdrant"].get("ports", [])
    ports = set()
    for binding in bindings:
        if isinstance(binding, dict):
            published = binding.get("published")
        else:
            fields = str(binding).split("/", 1)[0].rsplit(":", 2)
            published = fields[-2] if len(fields) >= 2 else None
        if published is None:
            raise ValueError("Qdrant host 포트를 명시해야 한다")
        if not str(published).isdigit() or not 1 <= int(published) <= 65535:
            raise ValueError("Qdrant published 포트가 유효하지 않다")
        ports.add(int(published))
    if not ports:
        raise ValueError("Qdrant published 포트가 없다")
    return sorted(ports)


def check_ports(rep: Report) -> None:
    for wg in axis.wgs_in(("RAN",), include_plenary=True):
        inst = axis.neo4j_instance(wg)
        for field in ("bolt", "http"):
            port = inst[field]
            used = port_in_use(port)
            rep.add("ports", "WARN" if used else "OK", f"Neo4j {wg} {field} {port}",
                    "이미 사용 중인 포트다. 기존 서비스와 구분된 새 DB 환경에서 최초 구축을 진행한다" if used else "비어 있다")
    try:
        ports = qdrant_ports()
    except (OSError, KeyError, TypeError, ValueError) as exc:
        rep.add("ports", "FAIL", "Qdrant compose 포트", str(exc))
        return
    for port in ports:
        used = port_in_use(port)
        rep.add("ports", "WARN" if used else "OK", f"Qdrant {port}",
                "이미 사용 중인 포트다. 기존 서비스와 구분된 새 DB 환경에서 최초 구축을 진행한다" if used else "비어 있다")


def check_env(rep: Report, *, smoke: bool = False) -> None:
    if smoke:
        rep.add("env", "OK", "NEO4J_PASSWORD", "소량 검증은 실행 폴더에서 새 비밀번호를 생성합니다")
        return
    password = os.environ.get("NEO4J_PASSWORD")
    location = "환경변수"
    if not password:
        if not credentials.ENV_FILE.exists():
            rep.add("env", "FAIL", ".env", "저장소 루트에 .env 파일이 없습니다. 설치기로 준비하세요.")
            return
        password = credentials.env_file_values().get("NEO4J_PASSWORD")
        location = ".env"
    if not password:
        rep.add("env", "FAIL", "NEO4J_PASSWORD", ".env에 값이 없습니다. 설치기로 준비하세요.")
        return
    issue = credentials.neo4j_startup_error(password)
    rep.add("env", "FAIL" if issue else "OK", "NEO4J_PASSWORD", issue or f"{location}에 설정되어 있습니다")


def check_agent(rep: Report, *, probe: bool = False) -> None:
    """대량 다운로드 전에 승인 CLI 설정·실행 파일·선택적 실제 인증을 확인한다."""
    from prepare_agent_task import runner_argv
    from approved_cli_runner import invoke, FAILURE_HINTS, reported_failure_details
    configured = (os.environ.get("SPECTRA_AGENT_RUNNER_CONFIG") or
                  credentials.env_file_values().get("SPECTRA_AGENT_RUNNER_CONFIG"))
    if not configured:
        rep.add("agent", "FAIL", "승인 CLI 설정",
                "doctor 단독 점검에는 SPECTRA_AGENT_RUNNER_CONFIG로 argv JSON 파일 경로를 지정한다. "
                "설치기에서는 --agent claude 또는 --agent codex로 내장 설정을 선택한다")
        return
    if configured.lstrip().startswith(("{", "[")):
        rep.add("agent", "FAIL", "승인 CLI 설정",
                'SPECTRA_AGENT_RUNNER_CONFIG는 JSON 문자열이 아닌 파일 경로다. '
                '파일 내용은 {"argv": [...]} 형식이며 설치 안내 4.3절의 내장 설정을 사용할 수 있다')
        return
    path = Path(configured)
    path = path if path.is_absolute() else PROJECT_ROOT / path
    try:
        argv = runner_argv(path)
        if not shutil.which(argv[0]):
            rep.add("agent", "FAIL", "승인 CLI 설정",
                    "설정의 argv[0] 실행 파일을 찾지 못했다. 현재 터미널의 PATH와 runner 설치를 확인한다")
            return
        if len(argv) > 1 and Path(argv[1]).name == "approved_cli_runner.py":
            adapter = Path(argv[1])
            adapter = adapter if adapter.is_absolute() else PROJECT_ROOT / adapter
            if not adapter.is_file() or "--agent" not in argv:
                raise ValueError("승인 CLI adapter 설정이 유효하지 않다")
            agent = argv[argv.index("--agent") + 1]
            if agent not in ("codex", "claude"):
                raise ValueError("지원하는 승인 CLI 이름을 지정한다")
            if not shutil.which(agent):
                rep.add("agent", "FAIL", "승인 CLI 설정",
                        f"{agent} 실행 파일을 찾지 못했다. 같은 터미널의 command -v {agent}로 확인하고 "
                        "회사 안내에 따라 CLI를 설치·인증한다. SDK 설치 표시는 CLI 연결 성공과 구분한다")
                return
            if "--mode" not in argv or argv[argv.index("--mode") + 1] != "json":
                rep.add("agent", "FAIL", "승인 CLI 설정",
                        "구축 runner는 --mode json 설정을 사용한다. 설치 안내 4.3절의 내장 JSON 설정을 확인한다")
                return
        rep.add("agent", "OK", "승인 CLI 설정", "표준입력 JSON runner와 실행 파일을 확인했다")
    except OSError:
        rep.add("agent", "FAIL", "승인 CLI 설정",
                "runner JSON 파일을 읽지 못했다. SPECTRA_AGENT_RUNNER_CONFIG의 파일 존재·읽기 권한을 확인한다")
        return
    except (ValueError, IndexError, AttributeError, subprocess.TimeoutExpired) as exc:
        # CLI 원문 오류에는 계정 정보가 들어갈 수 있어 진단 종류만 기록한다.
        rep.add("agent", "FAIL", "승인 CLI 설정",
                f'{type(exc).__name__}: runner 파일의 {{"argv": [...]}} 형식과 adapter·--mode json 설정을 확인한다')
        return
    if not probe:
        return
    raw_budget = os.environ.get("SPECTRA_AGENT_PROBE_BUDGET_SECONDS", "180")
    if not re.fullmatch(r"[0-9]{1,4}", raw_budget) or not 1 <= int(raw_budget) <= 3600:
        rep.add("agent", "FAIL", "승인 CLI 실제 연결",
                "SPECTRA_AGENT_PROBE_BUDGET_SECONDS는 1~3600 범위의 정수 초로 지정한다. 호출하지 않았다")
        return
    budget = int(raw_budget)
    deadline = time.monotonic() + budget
    for attempt in range(2):
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                rep.add("agent", "FAIL", "승인 CLI 실제 연결",
                        f"timeout: 승인 CLI 응답 대기 예산 {budget}초가 지났다. 추가 호출을 시작하지 않았다")
                return
            result = invoke(argv, cwd=PROJECT_ROOT, text=True, capture_output=True,
                            input='Return exactly one JSON object: {"ready":true}. Do not read files or call tools.',
                            timeout=remaining)
            if result.returncode:
                failure = reported_failure_details(result.stderr or "")
                category = failure['category']
                if category == "network_transient" and attempt == 0 and deadline - time.monotonic() > 2:
                    time.sleep(2)
                    continue
                origin = {'child_cli': '별도 CLI', 'adapter': 'CLI 실행 adapter',
                          'unknown': '별도 runner(실패 위치 미확인)'}[failure['source']]
                if failure['agent']:
                    origin += f" {failure['agent']}"
                exit_detail = f"runner 종료 코드 {result.returncode}"
                if failure['child_exit'] is not None:
                    exit_detail += f", CLI 종료 코드 {failure['child_exit']}"
                rep.add("agent", "FAIL", "승인 CLI 실제 연결",
                        f"{category}: {FAILURE_HINTS[category]} "
                        f"({origin}; {exit_detail}; 호출 {attempt + 1}회). "
                        "현재 대화의 연결 상태와는 별개다")
                return
            value = json.loads(result.stdout)
            if not isinstance(value, dict) or value.get("ready") is not True:
                raise ValueError("준비 응답은 ready=true인 JSON 객체여야 한다")
            detail = "인증된 별도 호출에서 ready=true를 받았다"
            if attempt:
                detail += " (통신 실패 후 1회 재시도)"
            rep.add("agent", "OK", "승인 CLI 실제 연결", detail)
            return
        except subprocess.TimeoutExpired:
            rep.add("agent", "FAIL", "승인 CLI 실제 연결", f"timeout: {FAILURE_HINTS['timeout']}")
            return
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            rep.add("agent", "FAIL", "승인 CLI 실제 연결",
                    f"{type(exc).__name__}: CLI 실행 또는 ready=true JSON 응답을 확인한다. 원인은 확정하지 않았다")
            return


def hf_cache_dir() -> Path:
    from huggingface_hub import constants
    return Path(constants.HF_HUB_CACHE)


def check_model(rep: Report, *, plan: bool = False) -> None:
    repo_dir = hf_cache_dir() / ("models--" + BGE_M3_REPO.replace("/", "--"))
    snap = repo_dir / "snapshots" / BGE_M3_REVISION
    if not snap.is_dir():
        if plan:
            rep.add("model", "WARN", BGE_M3_REPO, "고정 모델은 실제 구축 명령에서 자동으로 받는다")
        else:
            rep.add("model", "FAIL", BGE_M3_REPO, "고정 revision이 캐시에 없다 — --fetch-model 로 받는다")
        return
    wrong = []
    try:
        validate_snapshot_layout(snap)
    except ValueError:
        wrong.append("검증한 bin 외의 우선 로드 가중치가 있음")
    for rel, want in BGE_M3_FILES.items():
        f = snap / rel
        if not f.is_file():
            wrong.append(f"{rel} 없음")
            continue
        try:
            have = file_content_hash(f, want)
        except (OSError, ValueError):
            wrong.append(f"{rel} 읽기 또는 안정된 내용 확인 실패")
            continue
        if have != want:
            wrong.append(f"{rel} 해시 다름")
    if wrong:
        rep.add("model", "FAIL", f"{BGE_M3_REPO} @ {snap.name[:12]}",
                "배포 모델 계약 불일치: " + ", ".join(wrong))
    else:
        rep.add("model", "OK", f"{BGE_M3_REPO} @ {snap.name[:12]}", "기준 가중치와 파일 해시가 같다")


def file_content_hash(path: Path, expected: str) -> str:
    """HF blob 이름과 같은 방식으로 실제 바이트를 해시한다.

    symlink 대상 이름만 비교하면 그 파일의 내용이 바뀌어도 통과한다. 큰 파일은
    SHA-256, 작은 파일은 Git의 `blob <크기>\0` 머리말을 포함한 SHA-1이다.
    """
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", expected):
        raise ValueError(f"모델 해시 형식이 예상과 다르다: {path.name}")
    return content_hash(path, expected, changed_error="모델 해시 확인 중 내용 변경")


def fetch_model() -> None:
    from download_pinned_model import download_model
    # 같은 pinned 계약을 재개 가능한 다운로드와 최종 바이트 검증에 사용한다.
    # 검증된 캐시는 외부 요청 없이 재사용한다.
    result = download_model(transport="auto")
    print(f"모델 검증: {result['revision']} · {len(result['files'])}개 파일 · {result['total_bytes']} bytes")


# ── 망 접속 ─────────────────────────────────────────────────────────────

# (이름, 주소, 무엇이 쓰는가, 닿지 않을 때 판정)
NETWORK_TARGETS = (
    ("3GPP FTP", axis.FTP_BASE + "/", "회의 문서 · TS · TR · CR 원본", "FAIL"),
    ("3GPP portal", "https://portal.3gpp.org/", "CR 목록(prepare_inputs.py --kind cr)", "FAIL"),
    ("ETSI 메일 목록", "https://list.etsi.org/", "메일 수집(email phase-0)", "FAIL"),
    ("PyPI", "https://pypi.org/simple/", "파이썬 패키지 설치(install.sh)", "WARN"),
)
HF_URL = "https://huggingface.co/"
DOCKER_REGISTRY_URL = "https://registry-1.docker.io/v2/"


def network_targets_for_scope(scope: dict | None, *, smoke: bool = False) -> list[tuple]:
    """실제 DAG의 네트워크 단계에 필요한 자료 서버와 공통 패키지 서버를 고른다.

    3gpp 태그는 FTP와 portal의 공통 속도 제한 구분이다. portal은 CR 목록
    수집기가 있는 DAG에서만 필요하며, 고정 CR ZIP을 받는 제한 구축과 구분한다.
    범위 미선택이면 자료 수집 서버는 선택 후 검사한다. smoke는 ETSI 메일
    서버를 점검하고, 3GPP FTP는 고정 회의 목록 조회로 따로 확인한다.
    """
    names = {"PyPI"}
    if smoke:
        names.add("ETSI 메일 목록")
    elif scope is not None:
        import stage_graph
        if (not isinstance(scope, dict) or not isinstance(scope.get('wgs'), list)
                or not scope['wgs'] or any(not isinstance(wg, str) for wg in scope['wgs'])
                or len(scope['wgs']) != len(set(scope['wgs']))
                or scope.get('build_mode') not in (None, 'full', 'bounded')):
            raise ValueError('망 점검에 사용할 저장된 구축 범위가 유효하지 않다')
        graph = stage_graph.load()
        all_steps = stage_graph.expand(graph)
        available = {step.wg for step in all_steps} - set(stage_graph.SPECIAL_WGS)
        if set(scope['wgs']) - available:
            raise ValueError('망 점검 범위에 실행 단계가 없는 WG가 있다')
        steps = (stage_graph.expand_for_scope(graph, scope)
                 if scope.get('build_mode') == 'bounded' else all_steps)
        selected = [step for step in steps
                    if step.wg in scope['wgs'] or step.wg in stage_graph.SPECIAL_WGS]
        if any(step.network == '3gpp' for step in selected):
            names.add('3GPP FTP')
        portal_aliases = {alias for alias, entry in graph.get('resource_catalog', {}).items()
                          if isinstance(entry, dict)
                          and entry.get('resource') == 'remote:https://portal.3gpp.org/'}
        if any(any(isinstance(item, str) and item in portal_aliases
                   for item in graph.get('stage_io', {}).get(step.stage_id, {}).get('reads', []))
               for step in selected):
            names.add('3GPP portal')
        if any(step.network == 'etsi' for step in selected):
            names.add('ETSI 메일 목록')
    return [row for row in NETWORK_TARGETS if row[0] in names]


def docker_images() -> list[str]:
    """실행기가 띄우는 컨테이너 이미지. compose 파일과 Neo4j 프로비저너가 정한 것을 읽는다."""
    out = []
    m = re.search(r"^\s*image:\s*(\S+)", QDRANT_COMPOSE.read_text(encoding="utf-8"), re.M)
    if m:
        out.append(m.group(1))
    prov = PROJECT_ROOT / "scripts" / "common" / "infra" / "provision_neo4j_instance.py"
    m = re.search(r'^IMAGE\s*=\s*"([^"]+)"', prov.read_text(encoding="utf-8"), re.M)
    if m:
        out.append(m.group(1))
    return out


def reach(url: str) -> tuple[bool, str]:
    """요청 한 번에 HTTP 응답이 오면 닿은 것으로 본다(4xx · 5xx 도 서버가 답한 것이다)."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "spectra-doctor"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return True, f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return True, f"HTTP {e.code}"
    except urllib.error.URLError as e:
        reason = e.reason
        if "CERTIFICATE_VERIFY_FAILED" in str(reason):
            return False, ("인증서 검증 실패 — 사내 프록시가 TLS를 중계하면 회사 루트 CA를 시스템에 등록하고, "
                           "통합 CA 번들 경로를 SSL_CERT_FILE · REQUESTS_CA_BUNDLE로 지정한다")
        return False, f"닿지 않음({reason})"
    except (TimeoutError, OSError) as e:
        return False, f"닿지 않음({e})"


def proxy_note(url: str) -> str:
    """이 주소에 쓰이는 프록시(계정 정보는 지운다)."""
    host = urllib.parse.urlsplit(url).hostname or ""
    if urllib.request.proxy_bypass(host):
        return "프록시 없이(no_proxy)"
    proxy = urllib.request.getproxies().get("https")
    if not proxy:
        return "프록시 없이"
    parts = urllib.parse.urlsplit(proxy)
    return f"프록시 {parts.scheme}://{parts.hostname}{f':{parts.port}' if parts.port else ''}"


def check_smoke_meeting_listing(rep: Report) -> None:
    from run_smoke import DEFAULT_MANIFEST, Refused, manifest, probe_meeting_listing

    what = '3GPP 회의 목록(Phase-10)'
    try:
        label = probe_meeting_listing(manifest(DEFAULT_MANIFEST))
    except Refused as exc:
        rep.add('network', 'FAIL', what, str(exc))
    except (OSError, ValueError):
        rep.add('network', 'FAIL', what,
                '공식 배포본의 smoke_manifest.json과 SPECTRA_HTTP_USER_AGENT 설정을 확인하세요. '
                '기본값은 SPECTRA/1.0이며 승인된 영문 라벨을 괄호 안에 덧붙일 수 있습니다.')
    else:
        if label:
            rep.add('network', 'OK', what, f'{label}의 회의록 폴더 확인(실제 수집기 GET)')


def check_network(rep: Report, *, smoke: bool = False) -> None:
    from bootstrap_runtime import Refused
    try:
        import stage_graph
        scope = None if smoke else stage_graph.load_scope()
        targets = network_targets_for_scope(scope, smoke=smoke)
    except (OSError, ValueError, ImportError, Refused) as exc:
        rep.add('network', 'FAIL', '자료 서버 선택', f'저장된 범위와 실행 단계 확인: {exc}')
        return
    if smoke:
        check_smoke_meeting_listing(rep)
    elif scope is None:
        rep.add('network', 'WARN', '자료 서버 선택',
                '업무 범위가 아직 없다. 패키지·모델·이미지 서버를 점검하고 자료 서버는 범위 선택 후 검사한다')
    for name, url, used_by, severity in targets:
        ok, detail = reach(url)
        rep.add("network", "OK" if ok else severity, name, f"{detail} · {proxy_note(url)} · {used_by}")

    ok, detail = reach(HF_URL)
    cached = (hf_cache_dir() / ("models--" + BGE_M3_REPO.replace("/", "--"))
              / "snapshots" / BGE_M3_REVISION).is_dir()
    rep.add("network", "OK" if ok or cached else "FAIL", "huggingface.co",
            f"{detail} · {proxy_note(HF_URL)} · bge-m3 받기" + (" (이미 캐시에 있어 다시 받지 않는다)" if cached else ""))

    images = docker_images()
    local = []
    if shutil.which("docker"):
        local = [i for i in images
                 if subprocess.run(["docker", "image", "inspect", i], capture_output=True).returncode == 0]
    missing = [i for i in images if i not in local]
    ok, detail = reach(DOCKER_REGISTRY_URL)
    if not missing:
        rep.add("network", "OK", "Docker Hub", f"이미지가 이미 있다({', '.join(images)})")
    else:
        rep.add("network", "OK" if ok else "WARN", "Docker Hub",
                f"{detail} · 셸 접속 확인 · {proxy_note(DOCKER_REGISTRY_URL)} · 받을 이미지 {', '.join(missing)}. "
                "실제 이미지 수신은 Docker daemon의 연결에서 확인한다")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    model_mode = ap.add_mutually_exclusive_group()
    model_mode.add_argument("--fetch-model", action="store_true", help="bge-m3 를 huggingface.co 에서 받아 캐시에 넣는다")
    model_mode.add_argument("--plan", action="store_true", help="캐시에 아직 없는 고정 모델은 구축 시 받을 항목으로 표시한다")
    ap.add_argument("--json", type=Path, help="결과를 JSON 으로도 쓴다")
    ap.add_argument("--no-network", action="store_true", help="망 접속 점검을 건너뛴다")
    ap.add_argument("--probe-agent", action="store_true", help="승인 CLI 준비 확인(응답 대기 예산은 기본 180초, SPECTRA_AGENT_PROBE_BUDGET_SECONDS로 조정; 일시 통신 실패 시 최대 2회)")
    ap.add_argument("--agent-only", action="store_true", help="패키지·모델 설치 전에 승인 CLI만 점검한다")
    ap.add_argument("--smoke", action="store_true", help="대표 입력 검증용 환경 점검: 가용 공간과 실제 수집기로 3GPP 회의 목록을 확인한다")
    ap.add_argument("--profile", choices=PROFILES, help="선택한 CPU/GPU 패키지·연산 프로필을 대조한다")
    args = ap.parse_args()
    if args.agent_only and args.fetch_model:
        ap.error("--agent-only와 --fetch-model은 함께 사용하지 않는다")
    if args.agent_only and args.smoke:
        ap.error("--agent-only와 --smoke는 함께 사용하지 않는다")
    rep = Report()
    if args.agent_only or args.probe_agent:
        check_agent(rep, probe=args.probe_agent)
    checks = [] if args.agent_only else [check_python, check_tools, check_gpu, check_disk,
                                       check_resources, check_ports, check_env]
    if not args.no_network and not args.agent_only:
        checks.append(check_network)
    for check in checks:
        if check in (check_disk, check_network, check_env) and args.smoke:
            check(rep, smoke=True)
        elif args.profile is not None and check in (check_python, check_gpu):
            check(rep, profile=args.profile)
        else:
            check(rep)

    # 모델 수신 전에 패키지·daemon·저장 공간·메모리 조건을 먼저 확인한다.
    if args.fetch_model and not rep.count("FAIL"):
        fetch_model()
    if not args.agent_only:
        check_model(rep, plan=args.plan)

    width = max(len(r["what"]) for r in rep.rows)
    area = None
    for r in rep.rows:
        if r["area"] != area:
            area = r["area"]
            print(f"\n[{area}]")
        print(f"  {r['status']:<4} {r['what']:<{width}}  {r['detail']}")
    print(f"\nOK {rep.count('OK')} · WARN {rep.count('WARN')} · FAIL {rep.count('FAIL')}")

    if args.json:
        args.json.write_text(json.dumps(rep.rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if rep.count("FAIL") else 0


if __name__ == "__main__":
    sys.exit(main())
