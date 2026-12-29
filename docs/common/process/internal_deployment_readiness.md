# 사내 배포 점검 안내

[English](../../en/common/process/internal_deployment_readiness.md) · **한국어**

SPECTRA는 사용자가 공식 원문을 내려받아 자신의 PC에 온톨로지·Neo4j·Qdrant를 구축하고,
로컬 검색과 승인 에이전트로 답변·기능 기획·보고서를 작성하도록 구성되어 있습니다.
이 문서는 배포 담당자의 소스 선별과 사용자의 첫 실행을 점검하는 절차입니다.
작업 1·2·5는 개발 저장소를 관리하는 배포 담당자가, 작업 3·4는 설치 PC의 사용자가 수행합니다.
처음 사용하는 분은 [에이전트 시작 안내](internal_agent_workflow.md)에서 목적과 데이터 범위를 정하세요.

CQ는 구축한 지식으로 답해야 할 검증 질문입니다. 메일의 E0~E5는 수집·정규화(E0),
메일 KG(E1), 메일 VDB(E2), 문서 연결(E3), 연결 상태·지표(E4), 질의 문맥 제공·검수(E5)를
뜻합니다. 선택한 경로의 선행 조건과 실제 검사 결과를 함께 확인합니다.

## 작업 1. 전달 범위 정하기

개발 저장소에서 운영에 필요한 파일을 선별해 전달합니다. 각 PC는 필요한 원문을 직접
수신하고, 파싱 결과·그래프·벡터·원문 검토 입력을 자신의 환경에서 생성합니다.

| 범주 | 전달할 내용 | 로컬에서 관리할 내용 |
|---|---|---|
| 실행 코드 | 운영 코드·설정·재사용 검사 | 일회성 실험·수리 스크립트와 실행 결과 |
| 온톨로지 | 스키마·SHACL·수동 추출 규칙·빈 검토 입력 양식 | 원문 인용이 든 검토 기록·파싱 인스턴스·기존 DB |
| 초기 입력 | 수집 목록·패키지와 모델의 고정 선언·`.env.example` | 원문·모델 가중치·패키지 캐시·개인 `.env`와 인증정보 |
| 에이전트 | 배포용 `AGENTS.md`·`CLAUDE.md`·운영 스킬 | 개인 설정·memory·대화 이력 |
| 안내 | 소개·설치·활용·확장·갱신·복원 문서 | 일회성 검수 보고·인계 메모·과거 후보 |
| 연구 자료 | 운영에 필요한 방법의 구현과 설명 | 논문·특허·연구용 자료와 개발 저장소의 Git 이력 |

구성요소의 출처·라이선스와 코드 사용·수정·공유 범위는 [구성 안내](internal_components.md)를 확인합니다.
본문·파싱 출력 예시와 원문 없이 실행하는 회귀 검사는 합성 입력으로 제공합니다.
[검토된 치환 규칙](../../../scripts/common/bootstrap/seeds/distribution_privacy.json)은
검토한 원문 블록의 SHA를 확인해 배포용 예시로 바꿉니다. 해당 소스가 바뀌면 규칙을 재검토합니다.

## 작업 2. 배포 소스 선별하기

[소스 선별기](../../../scripts/common/bootstrap/prepare_internal_release.py)로 포함 파일과
제외 사유를 확인한 뒤 새 후보 폴더를 만듭니다. 개발 저장소 루트에서 실행합니다.

```bash
python3 -B scripts/common/bootstrap/prepare_internal_release.py
python3 -B scripts/common/bootstrap/prepare_internal_release.py \
  --output logs/publication/internal-release/candidate
```

첫 명령은 파일을 쓰지 않는 계획입니다. 둘째 명령의 출력 위치에는 새 폴더를 지정합니다.
`internal_release_manifest.json`은 포함 파일·SHA·제외 사유를,
`internal_release_diagnostics.json`은 의존 검사와 추가 확인 항목을 담습니다.
동적 경로·개인정보·사용할 기능은 실제 실행과 파일 내용으로 함께 확인합니다.
`reviewed_content_changed_requires_review`가 나오면 해당 파일의 배포 제외 규칙을 재검토합니다.
이 규칙은 개인정보·운영 참조·문서 링크를 정리한 후보에 적용됩니다. 개발 파일과 적용 직전
후보를 함께 대조하고, 제외할 본문 블록과 입력·출력 SHA를 확인한 뒤 새 후보를 생성하세요.
이미 선별한 배포본을 다시 선별할 때는 기존 manifest도 함께 유지하세요. 선별기는 이전에
생략한 개발 스크립트 경로를 현재 제외 정책으로 다시 확인해 단계 점검에 필요한 사유를 보존합니다.
기존 기능 기획의 배포 이력도 manifest의 SHA와 공개 형식을 대조한 뒤 같은 바이트로 유지합니다.
개인 피드백·실행 기록은 로컬에 보관하고, 공유할 코드·규칙 변경은 로컬 실행 기록이 없는
배포 정본에 반영해 새 후보를 만드세요.

단계 연결 검사에는 PyYAML이 필요합니다. 개발 저장소 루트에서 설치 패키지를 갖춘
가상환경의 Python 절대 경로를 `PY`로 지정합니다. 아래 기본값은 CPU용이며 GPU용은
`.venv/bin/python`을 사용합니다. 환경이 없으면 별도 설치 사본에서 작업 3의 `--plan`까지
진행해 준비합니다. 압축할 후보에는 가상환경·로그·검사 보고서를 만들지 마세요.

단계 연결 검사를 통과하면 같은 후보에서 배포 회귀 검사를 실행합니다.
검사 목록은 마지막 명령에 `--list`를 추가해 확인할 수 있습니다.

```bash
(
  PY="${PY:-$PWD/scripts/common/bootstrap/.venv-cpu/bin/python}"
  cd "$PWD/logs/publication/internal-release/candidate" || exit 1
  "$PY" -B scripts/common/bootstrap/check_stage_graph.py \
    --all --source-manifest internal_release_manifest.json || exit 1
  "$PY" -B scripts/common/data-integrity/run_all_integrity_checks.py --release
)
```

`--release`는 선별한 합성·정적 회귀 검사를 순차 실행하고 전후에 manifest와 각 파일의 SHA를 대조합니다.
`formal/common` 바로 아래의 `test_*.py`는 전체를 실행하며, CQ는 배포된 seed를,
문서 근거 검사는 시험 중 생성한 합성 입력을 사용합니다. 기존 DB 마이그레이션과 배포 범위 밖
이메일 분석의 개발 시험은 해당 기능 디렉터리에서 별도로 실행합니다.
필요하면 `--report /path/to/new-local-report.json`으로 후보 manifest의 SHA가 포함된 결과를 보관합니다. 이 기록과
다음 작업의 실제 설치·모델·DB 검증 결과를 함께 사용해 전달할 범위를 판단하세요.

개발 저장소의 Git 이력은 연구 자료를 포함할 수 있으므로 로컬에서 관리합니다.
Git으로 전달할 때는 별도 사본에 배포 이력을 만들고
[코드 공유 검사](internal_components.md#개인-구축본에서-코드만-공유하기)를 적용합니다.
압축용 후보의 `.git`은 프로젝트 위치 탐색용 빈 저장소로 유지합니다.

<a id="새-가상환경의-설치통합-검증"></a>

## 작업 3. 새 가상환경에서 소량 구축 확인하기

수신 환경에 맞춰 Windows의 WSL2 Ubuntu 또는 Linux Ubuntu에서 Docker를 준비합니다.
별도 설치 사본의 루트에서 [설치 안내 5.1절](internal_install_guide.md#51-대표-자료로-소량-구축을-검증한다)의
미리보기·계획·실행 명령을 순서대로 사용합니다. 세 명령에서 [실행 위치](internal_install_guide.md#installation-target),
프로필과 자원 한도를 유지합니다. 서버에서는 운영자가 배정한 독립 환경에서 실행합니다.

처음 받는 사람의 설치를 확인할 때는 첫 `install.sh` 호출 전에 새 코드 사본에 가상환경이 아직
생성되지 않았는지 확인하고, 패키지 다운로드·모델 캐시를 빈 전용 경로로 설정합니다.
pip 캐시(`PIP_CACHE_DIR` 등)와 Hugging Face 캐시(`HF_HUB_CACHE`·`HF_HOME`·`HUGGINGFACE_HUB_CACHE`)의
실제 경로와 마운트를 확인합니다.
패키지 설치기의 기본 휠 저장 위치는 `logs/common/bootstrap/python-download/` 아래
CPU용 `wheels-cpu/`, GPU용 `wheels/`입니다. 패키지 다운로드 모드 `bounded`는 이 경로를
사용합니다. `auto`에서는 CPU가 바로 사용하고 GPU는 pip 직접 설치 실패 시 사용합니다.
`--cache-root`나 `--wheelhouse`를 지정했다면 해당 경로를 확인합니다.
`--plan`부터 설치한 패키지는 같은 설치 과정에서 이어 사용합니다.

실행은 TS·회의·TDoc·CR·TR·메일을 소량 수신해 최초 구축·검색과 Phase-10·11 갱신을
순서대로 진행합니다. 각 단계에서 원래 처리 경로와 실제 입력·산출물의 식별정보를 확인합니다.

모델 준비 단계에서 [고정 BGE-M3 판본과 파일 해시](../../../scripts/common/common/local_model.py)를
검사합니다. 모델을 새로 받으면 터미널에 판본·파일 수·총 바이트가 출력됩니다.
준비 중 실패해 결과 파일이 없으면 터미널 오류를 확인합니다.

실행 후 `logs/common/bootstrap/smoke-<UTC시각>/result.json`에서 다음을 확인합니다.

- 최종 `status`, 단계별 `steps[].exit`와 `steps[].log`, 배포본 `source.manifest_sha256`과 TS 원문 `official_source.sha256`.
- `coverage`의 자료 범위와 `phase_coverage`의 단계별 결과. 최종 자료 간 연결 검사 `formal.integration`도 확인합니다.
- `original_gates`와 `bounded_gates`, `p7.check.relevance` 단계의 `evidence.hits`와 `evidence.actual_KG_section_ids`.
- `steps[].evidence`가 있는 단계의 수행 범위와 `full_cq` 판정(해당 시). `component_only`는 개별 구성요소 검증입니다.
- `namespace.daemon_id`, `created_services`의 컨테이너·볼륨과 `source_only_work_root`.

`status`가 `PASS`이면 `next_action`을 확인하고 `source_only_work_root`에서
[첫 질문](internal_user_manual.md#first-question)을 확인합니다. `$PY`는 최초 설치 가상환경의 Python 절대 경로를 유지합니다.

배포 커밋 또는 manifest SHA, OS·Python, 설치 전 가상환경·캐시 상태, 실제 패키지·원문·모델 수신, Docker
daemon ID와 빈 DB 확인, 실행 명령·종료 코드를 함께 기록합니다. 별도 CLI를 함께 점검하는 경우에는
실행 파일 설치, 회사 계정 준비, 실제 연결 결과를 따로 기록합니다.
기존 패키지·모델 캐시를 사용한 실행은 처리 경로 연결 검증으로 기록하고, 최초 설치 검증은
위 빈 환경에서 시작한 실행 결과로 판단합니다.
전체 업무 자료의 시간·메모리·디스크 소요는 선택한 범위에서 측정합니다.

### 확인한 최초 설치 경로

선별 소스 `f5553ed`를 새 환경에 받아 가상환경·패키지·모델 캐시가 없는 상태에서
아래 경로를 실측했습니다. 표의 Codex 설치와 연결은 당시 함께 측정한 항목입니다. 현재 소량
검증은 설치 안내 5.1절의 명령을 사용합니다.
패키지 설치 건수와 모델 수신량은 [설치 안내 2.3절](internal_install_guide.md#23-자원과-저장-위치를-확인한다)에
정리했습니다.

| 항목 | 확인한 조건과 결과 |
|---|---|
| 실행 환경 | Ubuntu 22.04 새 격리 컨테이너, Python 3.10.12, CPU 4개, 독립 Docker daemon |
| 시작 상태 | 가상환경·개인 `.env` 미생성, 패키지·모델 캐시 0건, DB 컨테이너·볼륨 미생성 |
| 실행 명령 | `PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --smoke --allow-cpu --agent codex` |
| 패키지·모델 | 패키지 신규 수신·고정 판본 대조·`pip-check` 통과, BGE-M3 신규 수신·고정 크기·파일 해시 대조 통과 |
| 당시 함께 점검한 Codex CLI | Codex 0.169.0을 새로 설치하고 기존 구독 계정의 `auth.json`만 준비한 뒤 실제 연결 점검에서 `ready=true` 확인 |
| 소량 구축 | TS·회의·TDoc·CR·TR·메일과 Phase-10 선택 회의·Phase-11 TS 갱신을 포함한 57개 단계 모두 종료 코드 0, 설치기 종료 코드 0 |

이 측정은 당시 57개 단계에 대한 결과입니다. 이후 추가된 최종 자료 간 연결 검사
(`formal.integration`)의 실행 결과는 이 측정에 포함되지 않습니다.
이 결과의 메일 E3~E5는 `component_only`이며, 원래 전체 CQ에는 선행 산출물 부재로
`FAIL` 진단이 기록됐습니다. Phase-11의 수집 시점 FTP 버전 목록과의 비교
`CQ-TS-C2`는 `SKIP`입니다. 전체 회의·다중 규격 CQ와 승인 에이전트의 업무 본문 생성은
작업 4에서 선택한 자료와 선행 조건으로 확인합니다. Windows·WSL2 준비와 사내 Claude
계정 연결은 해당 PC에서 설치 안내에 따라 확인합니다.

모델 수신 성공 후 이전 전송의 임시 파일을 정리하는 보완은 같은 새 Python 환경에서
[다운로더 회귀 검사](../../../scripts/common/bootstrap/test_download_pinned_model.py) 18개로
별도 확인했습니다. 실패·중단 때의 재개 파일과 다른 모델·잠금 파일은 보존합니다.

<a id="bounded-cpu-example"></a>

### CPU로 규격 한 판본을 구축한 사례

CPU 전용 프로필은 별도의 Python 3.10.12 새 가상환경·빈 패키지 캐시에서 검증했습니다.
76개 휠 337,614,717바이트를 받아 고정 패키지 28개와 의존성을 설치했으며,
`pip check`·판본 대조·CPU 연산을 통과했습니다. 이 측정의 설치 패키지는 pip 포함 77개이고,
venv·휠·pip 캐시의 할당량 합계는 약 1.86 GB입니다.

같은 최초 설치 과정에서 BGE-M3 10개 파일 2,293,315,801바이트를 새로 받아 크기·해시를
대조한 뒤, Ubuntu 22.04와 독립 Docker daemon에서 `bounded` RAN1 TS 38.201·Release 18
한 개를 구축했습니다. 원문 수신부터 온톨로지·Neo4j·Qdrant·검색까지 13개 단계가 통과했고,
KG 절 28개와 벡터 청크 21개를 확인했습니다. 연결된 SHACL 검사와 원문 식별정보·Release
허브·KG 절·벡터 연결·로컬 검색의 선택 범위 CQ 5개가 통과했습니다. 이 CQ는 선택한 자료의
검사이며 전체 코퍼스 CQ와 구분합니다. 검증용 컨테이너·볼륨은 정리하고 기존 호스트의
컨테이너 ID 목록이 유지됐는지 대조했습니다.

CPU 스레드 2개로 모델을 새 프로세스에 로드하고 질의 한 개를 임베딩한 측정의 최대 RSS는
1,923,524 KiB였습니다. 이는 해당 모델 프로세스의 측정값입니다. DB와 작업 배치까지 포함한
전체 사용량은 실행할 범위와 환경에서 별도로 확인합니다. Windows·WSL2와 사내 계정 연결은
설치 PC에서 확인합니다.

<a id="최신-작업-소스의-최종-인수-조건"></a>
<a id="최신-작업-소스의-최종-완료-확인-조건"></a>

## 작업 4. 선택한 업무의 완료 확인하기

소량 설치 검증 뒤에는 사용할 WG·회의·규격·release·자료를 정합니다.
[설치 안내의 지원표](internal_install_guide.md#52-실제-업무용-구축-범위를-선택한다)에서
다운로드 조건, 자료 유형별 적용 범위와 CQ 선행 입력을 함께 확인합니다.

| 사용할 경로 | 확인할 내용 |
|---|---|
| TS/TR 선택 구축 | 자료별 WG·종류·규격·Release, 원문·본문 SHA와 KG·VDB의 신원·내용 검사, 선택한 단계와 남은 단계, 범위 gate·CQ와 실제 검색 |
| 회의 TDoc 선택 구축·추가 | 실제 회의 폴더·원문 SHA, 초기 계약 보존, 누적 KG·VDB·검색과 범위별 검사 |
| 최종 회의록 선택 구축 | 공식 TDoc 목록의 메타데이터, 결정 KG와 결정 본문 벡터·검색 |
| CR 팩 선택 구축 | 공식 ZIP의 SHA, 선택 WG·Release에 해당하는 CR 표지·팩 관계와 변경 본문 벡터·검색 |
| 메일 선택 구축 | 선택 메시지의 원문·정규화 결과, 메일 전용 KG와 본문 벡터·검색 |
| 전체 경로의 회의·TS·TR·CR 구축 | 선택한 자료·판본·식별정보와 생성 결과, 원래 gate와 CQ |
| 전체 경로의 메일 | 수신·정규화·원문 검사와 선택한 E0~E5 단계의 선행 조건 |
| Feature·Procedure 등 검토 입력 | 자신의 원문 SHA·인용·관계 양 끝의 실제 항목을 검증한 입력 |
| 검색·답변·기획·보고서 | 실제로 조회한 근거, 산출물의 검사 결과와 독립 내용 검토 |
| 전체 업무 구축본의 회의·규격 갱신 | Phase-10·11의 대상별 상태·보고서·종료 코드와 재실행 결과 |
| 속성·관계·모델 확장 | 의미 정의·추출·적재·검사 연결, 새 컬렉션의 검색 결과 |
| 백업·복원 | 같은 시점의 코드·설정·원문·DB와 복원 후 실제 질의 결과 |

빈 `.example.json`은 검토 입력의 양식입니다. 사용할 원문으로 채우고 검사한 뒤 적재합니다.
검토 대기와 완료 상태를 구분하며, 이전 PC의 총 건수를 새 구축의 정답으로 사용하지 않습니다.

구축·확장은 [온톨로지 안내](internal_ontology_guide.md),
메일은 [메일 Phase-0 안내](../../tsg/RAN/email/RAN1/phase-0/README.md),
모델 변경은 [임베딩 안내](internal_embedding_guide.md),
갱신과 복원은 [갱신 안내](internal_update_guide.md)·[백업 안내](internal_backup_guide.md)를 따릅니다.

## 작업 5. 전달하고 작업 자료 정리하기

개발 저장소 루트에서 아래 블록 전체를 실행합니다. 압축본과 `.sha256` 파일은 모두 새 이름을
사용합니다. 둘 중 하나라도 이미 있으면 `archive` 값을 바꿔 다시 실행합니다.

```bash
(
  set -o noclobber
  release="$PWD/logs/publication/internal-release"
  archive=spectra-internal.tar.gz
  if [[ -e "$release/$archive.sha256" || -L "$release/$archive.sha256" ]]; then
    printf '%s already exists\n' "$release/$archive.sha256" >&2
    exit 1
  fi
  python3 -B scripts/common/bootstrap/prepare_internal_release.py \
    --source "$release/candidate" --archive "$release/$archive" || exit 1
  cd "$release" || exit 1
  sha256sum "$archive" > "$archive.sha256" || exit 1
  sha256sum -c "$archive.sha256"
)
```

포장 과정에서 파일 목록, manifest에 기록된 크기와 SHA, 빈 Git 저장소 구성을 검사합니다.
압축본에 후보의 읽기·쓰기·실행 권한을 그대로 기록하므로 배포 전에 권한을 검토하세요.
블록 종료 코드가 0이고 해시 검사에서 `OK`가 나오면 두 파일을 함께 전달합니다.
체크섬에는 경로 없이 압축본 이름이 들어갑니다. 수신자는 두 파일을 같은 폴더에 두고
설치 안내의 명령으로 대조할 수 있습니다.
전달 담당자는 게시한 소스나 압축본을 다시 받아 실제 설치 안내의 소량 경로를 확인합니다.

후보 사본·압축본은 필요할 때 다시 생성할 수 있습니다. 전달이 끝나면 이전 후보·임시
다운로드·로그·일회성 검수·인계 자료를 정리합니다. 코드·스키마·규칙·재사용 검사·사용 안내를
유지하고, 자신의 원문·설정·DB·필수 복구 자료는 보호합니다. 실행 기록의 수명은
[기록 관리 기준](../standards/record_keeping_standard.md)을 따릅니다.

## 코드 변경의 검토 기준

| 항목 | 확인할 내용 |
|---|---|
| 구조·중복 | 공통 처리와 WG별 해석의 책임, 기존 호출과 출력 계약 |
| 효율·복구 | 불필요한 재수신·재계산, 실패·중단·재개 때 자료 보존 |
| 주석·가이드 | 옵션·기본값·선행 조건·오류 처리와 실제 동작의 일치 |
| 구축 조건 | 다운로드·파싱·KG·VDB까지 같은 선택 범위를 적용하는지 |
| 검증 근거 | 변경 경로의 정상·반례 회귀, 주장과 실제 입력·결과의 일치 |

**통독한 내용을 수정하고 정상·반례 검사를 수행한 뒤, 수정 부분을 다시 읽어 확인**합니다.
공통 구현을 바꿀 때는 같은 유형의 호출 경로를 함께 검사합니다.
검증은 필요한 최소 입력으로 수행하고, 사용 범위와 실제 결과를 구분합니다.

## 실제 사내 사용자에게 전달할 때 준비할 것

| 준비할 항목 | 확인할 내용 |
|---|---|
| 저장소 접근·사용 범위 | 수신 계정의 저장소 접근과 코드 사용·수정·공유 고지 |
| 회사 네트워크·승인 에이전트 | 회사 CA, 원문·패키지·모델 다운로드, 현재 에이전트의 파일·명령 도구와 문맥 처리 설정. 별도 CLI는 자동 위임 선택 시 확인 |
| 첫 업무 | 목적·자료·WG·판본과 작은 설치 검증·첫 기능 실행 |
| 개인 변경·복구 | 개인 코드 보존, 새 소스 반영, 원문·설정·DB 백업과 복원 |
| 문의·수정 반영 | 담당자·보고 위치, 소스 commit·선택 범위·명령·종료 코드와 비밀값을 제거한 오류 |

설치 PC에서는 **접근·설치·소량 구축, 첫 업무 결과, 필요한 갱신·복원·모델 전환**을
차례로 확인합니다. 공유 문의에는 필요한 식별자와 오류를 담고, 원문·인증정보·업무 본문은
각 PC의 보호된 자료로 관리합니다.
