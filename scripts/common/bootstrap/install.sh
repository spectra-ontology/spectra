#!/usr/bin/env bash
# install.sh — 원본 수집부터 그래프(Neo4j)·벡터 DB(Qdrant) 구축까지 실행한다.
#
# 하는 일(차례대로):
#   1. 파이썬이 검증한 3.10 인지 본다(PYTHON 환경변수로 고를 수 있다. 기본 python3).
#      3.10 이 아니면 경고하고 멈춘다. 검증하지 않은 판본으로 계속하려면 ALLOW_UNTESTED_PYTHON=1 을 준다
#   2. GPU는 .venv, CPU는 .venv-cpu에 가상환경을 만들고 공통 고정 패키지를 설치한다.
#      --profile cpu는 공식 CPU torch 휠을 쓰며 CPython 3.10·Linux x86_64·glibc 2.28 이상에서 지원한다.
#   3. 저장소 루트 .env 가 없으면 .env.example 로 만들고, NEO4J_PASSWORD 가 비어 있으면
#      무작위 값을 넣는다. 값은 화면에 찍지 않는다
#   4. --smoke는 고정한 소량 공식자료로 다운로드·파싱·그래프·벡터 구축을 검증한다.
#      패키지를 준비하기 전에 배포 manifest와 소스 파일을 대조한다.
#      업무용 구축은 prepare_scope.py로 모드·범위를 선택하고 초기 입력을 준비한다.
#   5. 선택한 CQ의 회의 범위를 확인한 뒤 doctor.py --fetch-model 로 bge-m3 를 받고 환경을 점검한다
#      범위 누락이나 FAIL 이 있으면 모델·원본 자료 구축으로 진행하지 않는다
#   6. run_bootstrap.py --execute로 각 단계를 순서대로 실행한다
#
# --plan 이면 5 에서 bge-m3 를 받지 않고 점검 결과만 보여 준 뒤(FAIL 이어도 멈추지 않는다),
# 6에서는 구축 작업을 실행하지 않고 계획만 표시한다.
#
# 중단 후 같은 명령을 다시 실행하면 1~5를 다시 확인하고, 6은 완료한 단계를 건너뛰어 재개한다.
#
# 사용:
#   --target pc      개인 PC에서 처음 설치할 때 CPU를 쓴다. 기존 환경 또는 --profile 선택이 우선한다.
#   --target server  격리된 서버에서 직접 실행한다. 장치와 디스크 증가 한도·가용 RAM 하한을 명시한다.
#      예: --target server --profile gpu --max-new-gb 40 --min-memory-gb 4
#      두 환경 모두 자료 범위는 별도로 선택한다. --preview에서 확인한 옵션을 계획·실행에도 유지한다.
#   bash scripts/common/bootstrap/install.sh --smoke                 # 소량 자료로 통합 검증
#   bash scripts/common/bootstrap/install.sh --smoke --plan          # 통합 검증 입력·실행 계획
#   bash scripts/common/bootstrap/install.sh --smoke --allow-cpu     # GPU 없이 소량 통합 검증
#   bash scripts/common/bootstrap/install.sh --profile cpu --smoke   # CPU 패키지·장치로 소량 검증
#   bash scripts/common/bootstrap/install.sh --profile cpu --build-mode bounded --scope RAN1 --data-kind TS --spec RAN1:38.214 --release 18 --plan
#   bash scripts/common/bootstrap/install.sh --target pc --profile cpu --build-mode bounded --scope RAN1:120-121 --data-kind tdoc --until bounded.meetings.urls --plan
#      선택 회의의 TDoc·Phase-1 그래프·Phase-6 본문과 벡터만 구축한다.
#      같은 번호의 bis·전자회의도 포함한다. 정확한 폴더는 --meeting WG:폴더로 지정한다.
#      CPU 환경을 별도로 준비한다. --profile gpu는 기존 GPU 환경을 고른다.
#      대상과 프로필을 모두 생략하면 활성/단독 기존 환경을 재사용하고, 새 설치는 GPU를 기본으로 한다.
#   --until 단계 는 업무 구축을 해당 단계까지 실행한다. 준비·모델·자원 점검은 같은 순서로 수행한다.
#      첫 TDoc 구축은 --until bounded.meetings.urls 로 목록까지 실행하고 파일 수와 디스크 여유를 확인한다.
#      실패한 단계의 --retry-step은 기존 --until을 유지한다. 성공 후 두 옵션을 빼면 후속 단계를 실행한다.
#   bash scripts/common/bootstrap/install.sh                          # 저장된 같은 범위 재개
#   bash scripts/common/bootstrap/install.sh --build-mode full --scope RAN1 # RAN1의 전체 구축 경로
#   bash scripts/common/bootstrap/install.sh --build-mode full --scope RAN1 --meeting RAN1:TSGR1_115 --plan
#      회의·TDoc에 적용할 정확한 회의 폴더 선택. TS·TR·CR·메일은 RAN1 전체 범위를 유지한다.
#      --exclude-meeting WG:폴더로 특정 회의를 뺄 수도 있다.
#   --min-company-tdocs N 은 Company 생성 최소 기고 수다(기본 10, 소량 입력은 1).
#      구축 범위와 함께 저장하며, 구축을 시작한 뒤에는 같은 값을 사용한다.
#   bash scripts/common/bootstrap/install.sh --plan                   # 실행 환경·범위 준비 후 점검·계획
#   bash scripts/common/bootstrap/install.sh --profile cpu --build-mode bounded --scope RAN1 --data-kind TS --spec RAN1:38.214 --release 18 --preview
#      패키지 설치·다운로드·파일 쓰기 없이 선택 범위와 현재 자원을 확인한다.
#   bash scripts/common/bootstrap/install.sh --profile cpu --build-mode bounded --scope RAN1 --data-kind TS --spec RAN1:38.214 --release 18 --plan
#      RAN1~5에서 명시한 TS 또는 TR 규격·Release의 전용 경로를 준비한다.
#   bash scripts/common/bootstrap/install.sh --profile cpu --build-mode bounded --scope RAN1 --scope RAN3 --document RAN1:TS:38.211:18 --document RAN3:TR:38.743:19 --preview
#      자료마다 종류·규격·Release를 묶어 지정한다. 같은 WG·종류·규격에는 한 판본을 고른다.
#   --min-free-gb N / --max-new-gb N / --min-memory-gb N 으로 실행 여유·증가 한도를 정한다.
#      GB는 10억 바이트이며 최대 사용량 예측과 구분한다. 설치기의 기본 메모리 여유는 2 GiB다.
#   bash scripts/common/bootstrap/install.sh --agent claude           # 내부 판단을 별도 Claude CLI에 맡길 때
#   bash scripts/common/bootstrap/install.sh --agent codex            # 내부 판단을 별도 Codex CLI에 맡길 때
#      기본은 현재 Claude Code·Codex 대화에서 로컬 구축을 실행한다. 별도 CLI의 인증을 요구하지 않는다.
#   bash scripts/common/bootstrap/install.sh --allow-open             # open이 남은 단계도 실행한다
#
# 망 · 프록시는 이 컴퓨터의 설정(http_proxy · https_proxy · no_proxy · PIP_INDEX_URL 등)을 그대로 쓴다.
# wheel 전송은 SPECTRA_WHEEL_DOWNLOAD_MODE=auto|range|full로 선택한다(기본 auto).
set -euo pipefail
export PYTHONUNBUFFERED=1
umask 077

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PYTHON="${PYTHON:-python3}"
install_args=("$@")

scope_args=()
scope_explicit=0
plan=0
preview=0
smoke=0
allow_cpu=0
allow_open=0
retry_args=()
agent=""
profile=""
target=""
minimum_free_gb=""
maximum_new_gb=""
minimum_memory_gb=""
until=""
while [ $# -gt 0 ]; do
  case "$1" in
    --min-company-tdocs)
      [ $# -ge 2 ] && [[ "$2" =~ ^[1-9][0-9]*$ ]] || { echo "--min-company-tdocs 뒤에 1 이상의 정수가 필요하다" >&2; exit 2; }
      scope_args+=("$1" "$2"); shift 2 ;;
    --scope|--meeting|--exclude-meeting)
      [ $# -ge 2 ] && [[ "$2" != --* ]] || { echo "$1 뒤에 범위 또는 WG:폴더가 필요하다" >&2; exit 2; }
      [ "$1" != --scope ] || scope_explicit=1
      scope_args+=("$1" "$2"); shift 2 ;;
    --build-mode|--data-kind|--spec|--release|--document|--cr-pack|--mail-message|--mail-from|--mail-until)
      [ $# -ge 2 ] && [[ "$2" != --* ]] || { echo "$1 뒤에 선택 값이 필요하다" >&2; exit 2; }
      scope_args+=("$1" "$2"); shift 2 ;;
    --min-free-gb|--max-new-gb|--min-memory-gb)
      [ $# -ge 2 ] && [[ "$2" =~ ^[0-9]+([.][0-9]+)?$ ]] || { echo "$1 뒤에 0 이상의 GB 값이 필요하다" >&2; exit 2; }
      case "$1" in
        --min-free-gb) minimum_free_gb="$2" ;;
        --max-new-gb) maximum_new_gb="$2" ;;
        --min-memory-gb) minimum_memory_gb="$2" ;;
      esac
      shift 2 ;;
    --plan) plan=1; shift ;;
    --preview) preview=1; shift ;;
    --smoke) smoke=1; shift ;;
    --until)
      [ -z "$until" ] || { echo "--until은 한 번만 지정한다" >&2; exit 2; }
      [ $# -ge 2 ] && [[ "$2" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] || { echo "--until 뒤에 비어 있지 않은 단계 이름이 필요하다" >&2; exit 2; }
      until="$2"; shift 2 ;;
    --allow-cpu) allow_cpu=1; shift ;;
    --target)
      [ -z "$target" ] && [ $# -ge 2 ] && [[ "$2" = pc || "$2" = server ]] || { echo "--target pc 또는 --target server를 한 번만 지정하세요." >&2; exit 2; }
      target="$2"; shift 2 ;;
    --profile)
      [ $# -ge 2 ] && [[ "$2" = cpu || "$2" = gpu ]] || { echo "--profile cpu 또는 --profile gpu를 지정한다" >&2; exit 2; }
      profile="$2"; shift 2 ;;
    --agent)
      [ $# -ge 2 ] && [[ "$2" = codex || "$2" = claude ]] || { echo "--agent codex 또는 --agent claude를 지정한다" >&2; exit 2; }
      agent="$2"; shift 2 ;;
    --allow-open) allow_open=1; shift ;;
    --retry-step)
      [ $# -ge 2 ] || { echo "--retry-step 뒤에 단계@WG가 필요하다" >&2; exit 2; }
      retry_args+=(--retry-step "$2"); shift 2 ;;
    -h|--help) awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "모르는 인자: $1 (--help 로 쓰는 법을 본다)" >&2; exit 2 ;;
  esac
done

case "${SPECTRA_WHEEL_DOWNLOAD_MODE-auto}" in
  auto|range|full) ;;
  *) echo "SPECTRA_WHEEL_DOWNLOAD_MODE는 auto, range, full 중 하나로 지정한다." >&2; exit 2 ;;
esac

if [ "$plan" = 1 ] && [ "$preview" = 1 ]; then
  echo "--preview는 설치 전 읽기 전용 조회이고 --plan은 환경을 준비한다. 하나를 선택한다." >&2
  exit 2
fi
if [ -n "$until" ] && { [ "$smoke" = 1 ] || [ "$preview" = 1 ]; }; then
  echo "--until은 업무 구축의 실행·계획에 사용한다. --smoke 또는 --preview와 함께 지정하지 않는다." >&2
  exit 2
fi
stage_args=()
[ -z "$until" ] || stage_args+=(--until "$until")

gb_to_bytes() {
  "$PYTHON" - "$1" <<'PY_GB'
from decimal import Decimal
import sys
value = Decimal(sys.argv[1]) * 1000000000
if value != value.to_integral_value() or value > 2**63 - 1:
    sys.exit("GB 값은 바이트 단위로 표현 가능한 범위에서 지정한다")
print(int(value))
PY_GB
}
if [ -n "$minimum_free_gb" ]; then
  SPECTRA_MIN_FREE_BYTES="$(gb_to_bytes "$minimum_free_gb")"
  export SPECTRA_MIN_FREE_BYTES
fi
if [ -n "$maximum_new_gb" ]; then
  SPECTRA_MAX_NEW_BYTES="$(gb_to_bytes "$maximum_new_gb")"
  export SPECTRA_MAX_NEW_BYTES
fi
if [ -n "$minimum_memory_gb" ]; then
  SPECTRA_MIN_AVAILABLE_MEMORY_BYTES="$(gb_to_bytes "$minimum_memory_gb")"
  export SPECTRA_MIN_AVAILABLE_MEMORY_BYTES
fi
export SPECTRA_MIN_AVAILABLE_MEMORY_BYTES="${SPECTRA_MIN_AVAILABLE_MEMORY_BYTES:-2147483648}"
export SPECTRA_INSTALL_TARGET="$target"
if [ "$target" = server ] && { [ -z "$profile" ] || [ -z "$maximum_new_gb" ] || [ -z "$minimum_memory_gb" ] ||
    [ "${SPECTRA_MAX_NEW_BYTES:-0}" = 0 ] || [ "$SPECTRA_MIN_AVAILABLE_MEMORY_BYTES" = 0 ]; }; then
  echo "--target server에는 --profile cpu|gpu, 디스크 증가 한도 --max-new-gb, 남겨 둘 가용 RAM --min-memory-gb가 필요합니다. 두 값 모두 0보다 크게 지정하세요." >&2
  exit 2
fi

if [ "$smoke" = 1 ] && { [ ${#scope_args[@]} -ne 0 ] || [ "$allow_open" = 1 ] || [ ${#retry_args[@]} -ne 0 ]; }; then
  echo "--smoke는 고정한 소량 입력을 사용한다. --scope·--meeting·--exclude-meeting·--min-company-tdocs·--allow-open·--retry-step은 업무용 범위 구축에 사용한다." >&2
  exit 2
fi
if [ "$allow_cpu" = 1 ] && [ "$smoke" = 0 ]; then
  echo "--allow-cpu는 --smoke의 소량 통합 검증에 사용한다." >&2
  exit 2
fi

check_python() {
ALLOW_UNTESTED_PYTHON="${ALLOW_UNTESTED_PYTHON:-0}" "$1" - <<'PY'
import os, sys
ver = sys.version.split()[0]
if sys.version_info < (3, 10):
    sys.exit(f"python {ver} — 3.10 이상이 필요하다(PYTHON 환경변수로 다른 파이썬을 고른다)")
if sys.version_info[:2] != (3, 10):
    print(f"경고: python {ver} 는 검증하지 않은 판본이다. 기준은 3.10.12 다(requirements.txt 머리말).",
          file=sys.stderr)
    if os.environ.get("ALLOW_UNTESTED_PYTHON") != "1":
        sys.exit("PYTHON 으로 3.10 을 고르거나, 검증하지 않은 판본으로 계속하려면 ALLOW_UNTESTED_PYTHON=1 을 준다")
print(f"python {ver}")
PY
}

# 프로필 모듈을 실행하거나 잠금 파일을 만들기 전에 배포본을 대조한다.
# 미리보기의 stdout에는 결과 JSON만 남긴다.
if [ "$smoke" = 1 ]; then
  if [ "$preview" = 0 ]; then
    smoke_python="$(check_python "$PYTHON")"
  fi
  "$PYTHON" -B "$HERE/run_smoke.py" --check-source >/dev/null
fi

if [ "$preview" = 1 ]; then
  preview_args=()
  [ -z "$profile" ] || preview_args+=(--profile "$profile")
  [ "$smoke" = 0 ] || preview_args+=(--smoke)
  exec "$PYTHON" -B "$HERE/preview_install.py" "${preview_args[@]}" ${scope_args[@]+"${scope_args[@]}"}
fi

if [ "$smoke" = 0 ] && [ "$scope_explicit" = 0 ] && [ ! -f "$ROOT/logs/common/bootstrap/scope.json" ]; then
  echo "처음 설치할 때는 --smoke 또는 --scope와 --build-mode로 구축 범위를 명시하세요." >&2
  echo "소량 업무 구축 예: --build-mode bounded --scope RAN1 --data-kind TS --spec RAN1:38.214 --release 18" >&2
  echo "회의 TDoc 구축 예: --build-mode bounded --scope RAN1:120-121 --data-kind tdoc" >&2
  echo "저장된 범위가 있는 경우에만 --scope를 생략해 같은 범위를 재사용합니다." >&2
  exit 2
fi

profile_args=(--bootstrap-directory "$HERE" --select)
[ -z "$profile" ] || profile_args+=(--profile "$profile")
profile="$("$PYTHON" "$HERE/python_profiles.py" "${profile_args[@]}")"
VENV="$HERE/.venv"
if [ "$profile" = cpu ]; then
  VENV="$HERE/.venv-cpu"
  export CUDA_VISIBLE_DEVICES=""
  export OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"
  export MKL_NUM_THREADS="${MKL_NUM_THREADS:-2}"
  export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-2}"
  export TOKENIZERS_PARALLELISM="${TOKENIZERS_PARALLELISM:-false}"
fi
export SPECTRA_INSTALL_PROFILE="$profile"

# 지원 범위 밖 업무 선택은 가상환경·패키지를 준비하기 전에 거절한다.
if [ "$smoke" = 0 ]; then
  "$PYTHON" -B "$HERE/preview_install.py" --profile "$profile" ${scope_args[@]+"${scope_args[@]}"} >/dev/null
fi

# sg/newgrp는 주 GID를 바꾼다. 설치 산출물과 Neo4j 실행 신원은 로그인 계정을 기준으로 맞춘다.
"$PYTHON" - <<'PY_IDENTITY'
import grp
import os
import pwd
import sys
uid, gid = os.getuid(), os.getgid()
try:
    account_gid = pwd.getpwuid(uid).pw_gid
    group_name = grp.getgrgid(gid).gr_name
except KeyError:
    sys.exit("실행 계정의 UID/GID를 확인하지 못했다. 일반 사용자 로그인 세션을 확인한다.")
if group_name == "docker" and gid != account_gid:
    sys.exit("docker가 주 그룹인 세션에서는 설치·구축을 실행하지 않는다. "
             "sg/newgrp 셸을 종료하고 WSL 재로그인 후 docker를 보조 그룹으로 적용한다. "
             "설치 안내 2.2절의 id -g와 id -G 확인 절차를 따른다.")
PY_IDENTITY

# 범위 준비·패키지 설치·구축 실행을 한 잠금 안에서 진행한다. 자식에게 열린 FD를 넘긴다.
if [ -z "${SPECTRA_BOOTSTRAP_LOCK_FD:-}" ]; then
  exec "$PYTHON" "$HERE/bootstrap_runtime.py" --lock-command bash "$HERE/install.sh" "${install_args[@]}"
fi
"$PYTHON" - "$HERE" "$ROOT" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from bootstrap_runtime import Refused, inherited_lock_fd
try:
    if inherited_lock_fd(Path(sys.argv[2])) is None:
        raise Refused("설치 잠금이 없다")
except Refused as exc:
    sys.exit(f"거절: {exc}")
PY

step() { printf '\n== %s\n' "$*"; }

case "$target" in
  pc) echo "개인 PC ($profile) · 첫 질문에 필요한 범위를 확인하세요. 소량 검증 후에도 전체 구축은 선택 사항입니다." ;;
  server) echo "서버 ($profile) · 디스크 증가 한도 ${maximum_new_gb} GB · 가용 RAM 하한 ${minimum_memory_gb} GB. 이 서버의 전용 작업 폴더와 Docker 환경을 확인하세요." ;;
esac
step "1. 파이썬"
if [ "$smoke" = 1 ]; then
  printf '%s\n' "$smoke_python"
else
  check_python "$PYTHON"
fi
"$PYTHON" "$HERE/python_profiles.py" --profile "$profile" --check-compatibility >/dev/null

if [ "$smoke" = 1 ]; then
  "$PYTHON" -B "$HERE/preview_install.py" --profile "$profile" --smoke >/dev/null
fi

mode=work
[ "$smoke" = 0 ] || mode=smoke
# 환경·모델·DB에 쓰기 전에 같은 실행의 고정 기준으로 가용량을 확인한다.
# 이 모듈은 export 값만 stdout에 쓰고 진단은 stderr에 쓴다.
resource_exports="$("$PYTHON" -B "$HERE/resource_preflight.py" \
  --repo "$ROOT" --venv "$VENV" \
  --state "$ROOT/logs/common/bootstrap/resource-budget-${profile}-${mode}.json" \
  --run-key "${mode}-${profile}" --export-shell)"
eval "$resource_exports"

guarded() {
  "$PYTHON" -B "$HERE/resource_preflight.py" --repo "$ROOT" --venv "$VENV" \
    --state "$ROOT/logs/common/bootstrap/resource-budget-${profile}-${mode}.json" \
    --run-key "${mode}-${profile}" --monitor-command "$@"
}

if [ "$plan" = 0 ] && { [ "$smoke" = 1 ] || [ "$target" = server ]; }; then
  # 패키지·모델 준비 전에 현재 세션의 daemon 접근 권한을 확인한다.
  "$PYTHON" - "$HERE" <<'PY_DOCKER'
import sys
sys.path.insert(0, sys.argv[1])
from bootstrap_runtime import Refused, check_docker_access
try:
    check_docker_access()
except Refused as exc:
    sys.exit(f"거절: {exc}")
PY_DOCKER
fi

plan_next_step() {
  local arg
  local has_profile=0
  local next_args=()
  for arg in "${install_args[@]}"; do
    [ "$arg" != --profile ] || has_profile=1
    [ "$arg" = --plan ] || next_args+=("$arg")
  done
  # 프로필 자동 선택 결과도 보존하되 조직별 runner·인증 환경변수 값은 출력하지 않는다.
  [ "$has_profile" = 1 ] || next_args+=(--profile "$profile")
  printf '\n계획 조회를 마쳤습니다. 실제 구축은 아직 실행하지 않았습니다.\n'
  printf '표시된 FAIL의 원인을 확인한 뒤 같은 터미널 환경·범위로 실행하세요.\n'
  printf '새 터미널에서는 프록시·CA 등 일회성 환경변수도 다시 적용하세요.\n'
  printf '다음 설치 명령: '
  case "${SPECTRA_PYTHON_DOWNLOAD_MODE-}" in
    auto|bounded|pip) printf 'SPECTRA_PYTHON_DOWNLOAD_MODE=%q ' "$SPECTRA_PYTHON_DOWNLOAD_MODE" ;;
  esac
  case "${SPECTRA_WHEEL_DOWNLOAD_MODE-}" in
    auto|range|full) printf 'SPECTRA_WHEEL_DOWNLOAD_MODE=%q ' "$SPECTRA_WHEEL_DOWNLOAD_MODE" ;;
  esac
  printf 'PYTHON=%q bash %q' "$PYTHON" "$HERE/install.sh"
  printf ' %q' "${next_args[@]}"
  printf '\n'
}

cd "$ROOT"

# WSL/Ubuntu의 OS 신뢰 저장소를 requests에도 사용한다. 사용자가 명시한
# REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE이 먼저이며 인증서 검증은 항상 유지한다.
if [ -z "${REQUESTS_CA_BUNDLE:-}" ] && [ -z "${CURL_CA_BUNDLE:-}" ]; then
  if [ -n "${SSL_CERT_FILE:-}" ]; then
    export REQUESTS_CA_BUNDLE="$SSL_CERT_FILE"
  elif [ -r /etc/ssl/certs/ca-certificates.crt ]; then
    export REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
  fi
fi
# Ubuntu 기본 pip로 최신 pip를 받는 첫 호출도 같은 공개 CA를 신뢰한다.
# 사용자가 지정한 PIP_CERT가 있으면 그대로 사용한다.
if [ -z "${PIP_CERT:-}" ]; then
  if [ -n "${REQUESTS_CA_BUNDLE:-}" ]; then
    export PIP_CERT="$REQUESTS_CA_BUNDLE"
  elif [ -n "${CURL_CA_BUNDLE:-}" ]; then
    export PIP_CERT="$CURL_CA_BUNDLE"
  fi
fi

step "2. 가상환경과 패키지 ($VENV)"
if [ ! -x "$VENV/bin/python" ]; then
  guarded "$PYTHON" -m venv "$VENV" || {
    echo "가상환경을 만들지 못했다. Ubuntu · Debian 이면 python3-venv 패키지가 필요하다." >&2; exit 1; }
fi
PY="$VENV/bin/python"
# 기존 가상환경도 실제 판본을 확인하고 모든 Python 자식에 같은 환경을 전달한다.
check_python "$PY"
"$PY" "$HERE/python_profiles.py" --profile "$profile" --environment "$VENV" --check-environment >/dev/null
export VIRTUAL_ENV="$VENV"
export PATH="$VENV/bin:$PATH"
export PIP_DEFAULT_TIMEOUT="${PIP_DEFAULT_TIMEOUT:-120}"
export PIP_RESUME_RETRIES="${PIP_RESUME_RETRIES:-10}"
# Ubuntu 기본 pip의 대용량 전송 중단을 재현했다. 검증한 자동 재개 지원 판을 먼저 고정한다.
guarded "$PY" -m pip install --quiet pip==26.2.2
guarded "$PY" "$HERE/install_python_packages.py" --execute --profile "$profile" --requirements "$HERE/requirements.txt"

step "3. .env"
# stdout은 업무 구축에서만 읽는 runner 경로에 사용한다. 상태 메시지는 stderr에 쓴다.
stored_runner_config="$("$PY" - "$ROOT/.env" "$smoke" <<'PY'
import os, re, stat, sys, tempfile
from pathlib import Path
env = Path(sys.argv[1])
if env.is_symlink():
    sys.exit(".env symlink를 일반 파일로 준비한 뒤 다시 실행한다")
try:
    fd = os.open(env, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
except FileExistsError:
    if not env.is_file():
        sys.exit(".env가 일반 파일이어야 한다")
else:
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write((env.parent / ".env.example").read_text(encoding="utf-8"))
    print(".env 를 .env.example 로 만들었다", file=sys.stderr)
# 경로 기반 nofollow chmod를 지원하지 않는 Python에서도 같은 파일의 권한을 바꾼다.
# 열기 직전에 FIFO 등으로 바뀌어도 대기하지 않고, 일반 파일인지 확인한 뒤 처리한다.
fd = os.open(env, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
try:
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        sys.exit(".env가 일반 파일이어야 한다")
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "r", encoding="utf-8", closefd=False) as stream:
        text = stream.read()
finally:
    os.close(fd)
sys.path.insert(0, str(env.parent / "scripts" / "common"))
from common import credentials
values = credentials.parse_env_text(text)
matches = list(re.finditer(r"^[ \t]*(?:export[ \t]+)?NEO4J_PASSWORD[ \t]*=.*$", text, re.M))
m = matches[-1] if matches else None
if os.environ.get("NEO4J_PASSWORD"):
    print("NEO4J_PASSWORD 는 환경변수에 있다(.env 는 그대로 둔다)", file=sys.stderr)
elif values.get("NEO4J_PASSWORD"):
    print("NEO4J_PASSWORD 는 .env 에 있다", file=sys.stderr)
else:
    line = f"NEO4J_PASSWORD={credentials.generate_neo4j_password()}"
    text = (text[:m.start()] + line + text[m.end():]) if m else text.rstrip("\n") + "\n" + line + "\n"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=env.parent,
                                         prefix=".env.", delete=False) as stream:
            temporary = Path(stream.name)
            os.fchmod(stream.fileno(), 0o600)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, env)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    print("NEO4J_PASSWORD 를 무작위 값으로 .env 에 넣었다(화면에 찍지 않는다)", file=sys.stderr)
if sys.argv[2] == "0":
    print(values.get("SPECTRA_AGENT_RUNNER_CONFIG", ""))
PY
)"

if [ "$smoke" = 1 ]; then
  step "4. 고정 대표 자료 검증(전체 업무 구축과 별도)"
  smoke_args=()
  [ "$plan" = 0 ] && smoke_args+=(--execute)
  { [ "$allow_cpu" = 1 ] || [ "$profile" = cpu ]; } && smoke_args+=(--allow-cpu)
  if [ "$plan" = 1 ]; then
    printf '%s\n' '아래 JSON의 쓰기·네트워크 횟수는 고정 입력 계획 생성에 해당합니다. 가상환경·패키지·.env 준비는 앞 단계에서 수행했습니다.'
    "$PY" "$HERE/run_smoke.py" "${smoke_args[@]}"
    plan_next_step
    exit 0
  fi
  exec "$PY" "$HERE/run_smoke.py" "${smoke_args[@]}"
fi

# 별도 CLI는 --agent, 환경변수, .env 순서로 선택한다. 기본은 현재 대화에서 수행한다.
if [ -n "$agent" ]; then
  export SPECTRA_AGENT_RUNNER_CONFIG="$HERE/config/approved_agent_${agent}_json.json"
elif [ -z "${SPECTRA_AGENT_RUNNER_CONFIG:-}" ] && [ -n "$stored_runner_config" ]; then
  export SPECTRA_AGENT_RUNNER_CONFIG="$stored_runner_config"
fi
if [ -z "${SPECTRA_AGENT_RUNNER_CONFIG:-}" ]; then
  printf '%s\n' '에이전트 판단이 필요한 단계는 작업팩과 필요한 작성·독립 검토 결과를 안내합니다.'
fi

step "4. 범위"
"$PY" "$HERE/prepare_scope.py" ${scope_args[@]+"${scope_args[@]}"}

if [ "$plan" = 1 ]; then
  step "5. 점검"
  "$PY" "$HERE/doctor.py" --plan || echo "(점검에 FAIL이 있다. 구축을 실행하기 전에 수정한다)"
  step "6. 계획(구축 작업 미실행)"
  run_args=()
else
  step "4a. 선택한 CQ의 회의 범위"
  "$PY" "$HERE/run_bootstrap.py" --check-scope "${stage_args[@]}" "${retry_args[@]}"
  step "5. 점검(bge-m3 받기 포함)"
  guarded "$PY" "$HERE/doctor.py" --fetch-model
  step "6. 구축 실행"
  run_args=(--execute)
fi
[ "$allow_open" = 1 ] && run_args+=(--allow-open)
"$PY" "$HERE/run_bootstrap.py" "${run_args[@]}" "${stage_args[@]}" "${retry_args[@]}"
[ "$plan" = 0 ] || plan_next_step
