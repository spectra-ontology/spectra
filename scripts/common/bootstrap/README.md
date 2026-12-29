<a id="scriptscommonbootstrap--빈-환경에서-처음부터-짓기"></a>
# scripts/common/bootstrap — 빈 환경에서 데이터 구축

이 폴더는 새 환경에서 원문을 수집·파싱하고 Neo4j 그래프와 로컬 임베딩 기반 Qdrant를
구축하는 도구를 제공합니다. RAN1~RAN5와 TSG RAN의 등록된 구축 경로를 사용합니다.

설치·구축 범위·기능 사용은 [에이전트 작업 안내](../../../docs/common/process/internal_agent_workflow.md)에서
시작하세요. 현재 목적과 환경에 맞는 상세 절차로 연결합니다.
처음 설치한다면 [사내 설치 안내](../../../docs/common/process/internal_install_guide.md)에 따라
실행 환경에 맞는 Windows·WSL2 또는 Linux Ubuntu 경로를 준비하고, 대표 자료의 소량 구축·갱신
확인을 마친 뒤 업무용 범위를 선택하세요.
이 README는 그 과정에서 사용하는 **도구·단계 실행 규칙·검사 명령의 기술 참조**입니다.
전달 파일 선별과 검증 상태는 [사내 배포 점검 안내](../../../docs/common/process/internal_deployment_readiness.md)에서 확인합니다.

처음 안내하는 에이전트는 [설치 대상 선택](../../../docs/common/process/internal_agent_workflow.md#installation-target)에
따라 메모리·디스크·기존 서비스를 확인합니다. `--target pc`로 새로 설치하면 기본 프로필은 CPU입니다.
서버에서는 할당받은 독립 환경에서 `--target server`로 실행하고 `--profile cpu` 또는 `--profile gpu`와
양수인 `--max-new-gb`·`--min-memory-gb`를 미리보기부터 명시합니다. 두 경우 모두 자료를 별도로
선택합니다. 검증이 끝나면 `result.json`의 `next_action`에 따라 [첫 질문](../../../docs/common/process/internal_agent_workflow.md#after-smoke)을 확인합니다.

WG는 관심 분야를 고르는 조건입니다. 실제 다운로드 범위는 사용할 자료 종류·규격·Release·회의로
별도로 정합니다. 새 업무 구축은 지원되는 제한 범위에서 시작하며, 전체 경로는
`--build-mode full`로 명시적으로 선택합니다. `--scope RAN1`만으로 전체 수집을 시작하지 않습니다.
제한 업무 구축은 **RAN1~5의 TS/TR 규격별 선택**, **회의 TDoc·최종 회의록**, **공식 CR 팩**, **개별 이메일**을
지원합니다. TS/TR은 여러 WG·자료 종류를 함께 선택하며 WG·자료 종류·규격마다 Release 한 개를 고릅니다.
다른 자료 유형은 위 설치 안내의 자료별 조건과 독립 환경을 사용합니다.

실행 전에는 [메모리와 서비스 점검](../../../docs/common/process/internal_agent_workflow.md#resource-safe-execution)에
따라 호스트·프로세스·컨테이너의 사용량과 제한을 확인하세요. 선택 WG의 Neo4j와 공용 Qdrant만
사용하고, 여러 DB·적재·임베딩의 동시 실행을 늘리기 전에 작은 범위로 순차 검증합니다.
Claude Code·Codex와 하위 에이전트도 명령·도구 호출마다 자원을 확인하며, 검증 후에는
이번 실행이 시작한 임시 서비스만 종료하고 기존 DB·영구 볼륨을 보존합니다.

`stages.yaml`은 **각 Phase 스크립트를 부르는 순서와 선행 조건**을 정의합니다.
파싱·적재·CQ의 구현은 각 Phase 경로에 있으며, 실행기는 그 코드를 정해진 순서로 호출합니다.

## 파일과 보존 이유

| 파일 | 역할 | 함께 확인할 내용 |
|---|---|---|
| `stages.yaml` | 단계 종류(kind)·WG·스크립트 위치(axis 좌표)·인자·초기 입력·환경변수·미결 항목(open)을 선언합니다 | 실행기와 검사기가 함께 읽습니다. 단계에서 호출하지 않는 실행 스크립트는 `excluded`에 이유를 기록합니다 |
| `install.sh` | 가상환경·패키지·`.env`·선택 범위를 준비하고 점검·실행으로 연결합니다 | 설치 안내의 소량 검증·업무용 구축 명령을 사용합니다. 재개할 때 저장된 식별정보와 산출물을 대조합니다 |
| `preview_install.py`·`python_profiles.py` | 설치 전 범위·자원을 조회하고 CPU/GPU 패키지 프로필을 선택합니다 | `--preview`는 표준 라이브러리만 사용해 조회하며, CPU는 `.venv-cpu`, GPU는 `.venv`를 사용합니다 |
| `resource_budget.py`·`resource_preflight.py` | 파일시스템별 사용 증가 기준과 디스크·메모리 여유를 확인합니다 | 설치·다운로드·실행 자식이 같은 기준을 계승하고, 재개 때 저장된 자원 정책을 대조합니다 |
| `prepare_scope.py` | WG·회의 조건 또는 지원하는 자료별 규격·Release를 선택하고 초기 입력을 준비합니다 | 선택 범위는 `logs/common/bootstrap/scope.json`에 기록합니다. 실행기·doctor·검사기가 범위 기록을 함께 읽습니다 |
| `bounded_scope.py`·`bounded_ts.py`·`bounded_tr.py` | RAN1~5의 선택 TS/TR과 규격별 Release를 수집·파싱·적재·검증합니다 | 자료별 선택 조건·원문·파생 파일의 SHA와 실제 규격·Release를 대조합니다 |
| `bounded_meetings.py` | RAN1~5의 선택 회의 TDoc를 수집하고 Phase-1 그래프·Phase-6 본문·벡터를 구축합니다 | 실제 폴더·TDoc 신원·원문 SHA와 KG·VDB의 대응을 검사합니다 |
| `bounded_meeting_update.py` | 완료한 제한 TDoc 구축에 명시한 새 회의를 추가합니다 | 초기 계약·기존 원문을 보존하고 누적 KG·본문·벡터를 별도 실행 기록으로 검증합니다 |
| `seeds/` | 회의 목록 다섯 개(`meeting_list_ran1.txt` ~ `_ran5.txt`)와 WG ↔ 규격 매핑(`wg_spec_mapping_ran.json`)의 추적 사본입니다 | 초기 수집 범위와 다운로드 결과를 대조하는 기준입니다 |
| `stage_graph.py` | `stages.yaml`을 (단계, WG) 목록으로 펼치고 `axis.tree_path()`로 스크립트 경로를 만듭니다. 회의 선택 조건도 공통 함수로 해석합니다 | 범위 준비기와 CQ 사전검사가 같은 회의 선택을 재현합니다 |
| `check_stage_graph.py` | 형식·파일 실재·Git 추적·import 의존 범위·인자·초기 입력·누락·미결·HEAD 일치·외부 패키지를 검사합니다 | 받은 소스에서 실행할 단계와 의존 파일을 확인합니다. 문제가 있으면 exit 1입니다 |
| `doctor.py` | 패키지 판본·외부 도구·CPU/GPU 장치·디스크·메모리·포트·`NEO4J_PASSWORD`·모델 해시·네트워크를 점검합니다 | `--profile cpu`는 CPU 패키지·장치를 대조하고, `--fetch-model`은 사전 조건 확인 후 bge-m3를 받습니다. `--no-network`는 망 점검을 생략합니다 |
| `manage_embeddings.py` | 로컬 인코더의 선언·준비 상태·검색을 확인하고, 명시한 별도 컬렉션의 이전을 계획·적용한 뒤 다시 읽어 검증합니다 | [임베딩 운영 안내](../../../docs/common/process/internal_embedding_guide.md)에 따라 사용하며 원본 ID·payload와 기존 검색 경로를 보존합니다 |
| `download_pinned_model.py`·`bounded_download.py` | 고정 모델의 검증된 구간부터 다운로드를 재개하고 전체 내용 해시를 확인합니다 | `doctor --fetch-model`과 직접 다운로드에 같은 모델 기준을 적용합니다 |
| `install_python_packages.py`·`prefetch_python_wheels.py` | 공식 PyPI 패키지와 고정한 공식 PyTorch CPU 휠의 출처·SHA를 검증한 뒤 설치합니다 | 검증된 wheelhouse와 전송 기록을 사용해 설치를 재개합니다 |
| `collect_python_inventory.py` | 실제 설치 패키지·직접 고정 판본(pin)·pip 의존 관계와 라이선스 메타데이터를 기록합니다 | 다운로드 계획과 실제 설치 환경을 대조합니다 |
| `requirements.txt` | 구축 환경의 파이썬 패키지와 판본을 정의합니다 | `doctor.py`가 설치 판본을, `check_stage_graph.py`가 단계의 외부 import를 대조합니다. 구축 가상환경은 이 목록으로 준비합니다 |
| `run_bootstrap.py` | `stages.yaml` 순서대로 단계를 실행합니다. 기본 모드는 계획 조회입니다 | 실제 구축과 `--status`의 짧은 상태 조회에 사용합니다 |
| `run_smoke.py`·`config/smoke_manifest.json` | 고정 TS·회의·TDoc·CR·TR·메일의 대표 입력으로 최초 구축과 갱신 경로를 확인합니다 | 첫 소량 통합 검증의 입력과 실행 범위를 정합니다 |
| `bootstrap_runtime.py` | 공유 잠금·파일 SHA·입출력 검증을 제공합니다 | 설치·범위 변경·재개에서 같은 상태를 보호합니다 |
| `prepare_inputs.py` | 회의 목록·보고서를 구축 입력으로 준비하고 TR 입력·원문 표지 제목·CR 최초 수집을 확인합니다 | 기존 Phase 도구를 사용해 초기 입력을 만듭니다 |
| `download_meetings.py` | 선택 회의와 원격·로컬 파일의 대응, HTTP 길이·ZIP CRC·SHA를 확인하고 검증된 파일을 최종 경로에 반영합니다 | 파일별 검증 기록을 사용해 중단 후 검증·다운로드를 재개합니다 |
| `prepare_tr_mappings.py` | 새 TR·CR·회의 원문의 작성·독립 검토 결과를 검증해 CSV와 인과 근거 기록을 만듭니다 | 현재 대화와 독립 검토 세션의 파일을 인수하거나 명시한 CLI로 자동 작성합니다. 인용·식별정보·편집 결과를 검증하고 후속 도구가 원문을 다시 확인합니다 |
| `materialize_formal_cq.py`·`seeds/formal-cq/` | 출처·문항 SHA가 있는 CQ 정의를 기존 검증기의 입력 경로에 준비합니다 | 질문·expected·판정 조건을 보존하며 과거 실행 결과와 구분합니다 |
| `cq_scope_preflight.py` | CQ가 참조하는 회의를 seed·구축 입력 회의 목록·scope와 대조합니다 | 실행기가 계획·실행·`--check-scope`에서 호출해 필수 회의 누락을 네트워크·DB 접근 전에 진단합니다 |
| `prepare_phase1_counts.py` | 선택 원본 자료와 회사 정규화 결과에서 Phase-1 기대 식별정보를 계산하고 build·scope·원문·규칙 SHA와 함께 고정합니다 | `p1.prepare.counts`가 JSON-LD 생성 전에 호출합니다. 새 원본 자료의 기대 건수를 기존 생성물의 건수와 구분합니다 |
| `seeds/input_provenance.json` | 정형 입력·파생 설정의 생성 코드와 미결 출처를 기록합니다 | 초기 seed에 포함할 입력의 출처를 확인합니다 |
| `check_input_stage_order.py` | 입력·JSON-LD·Neo4j·도메인 인덱스의 선행 순서를 검사합니다 | 파일·인프라를 단계 사이에서 넘기는 순서도 검증합니다 |
| `prepare_internal_release.py` | 기본 모드에서 소스 선별 계획을 조회하고 `--output`으로 새 로컬 후보를 만듭니다 | 파일·해시·제외 사유·정적 의존·추가 검토 항목을 기록합니다 |
| `prepare_agent_task.py` | 질문·기능 기획·보고서와 명시적 답변 유지보수·조건 진단의 작업팩을 만듭니다 | 입력과 적용 규칙의 해시를 기록합니다 |
| `run_evidence_workflow.py` | 원문 패킷을 단계별로 검토하고 결과를 검증·재개합니다. 별도 CLI 자동 실행은 선택 사항입니다 | [단계별 판단·후보 검토·결과 기록](../../../docs/common/process/internal_user_manual.md#evidence-workflows) |
| `approved_cli_runner.py`·`config/approved_agent_*.json` | Codex·Claude CLI에 JSON·작업 실행을 연결합니다 | 계정 정보가 포함될 수 있는 오류 원문 대신 실패 종류를 전달합니다. doctor의 준비 확인만 일시 통신 오류에 한해 응답 대기 예산 180초 안에서 최대 2회 요청합니다 |
| `isolated_smoke.py` | 새 Docker daemon·볼륨·네트워크에 Ubuntu 검증 환경을 준비합니다 | 호스트 DB·원문·캐시와 격리해 실행 결과를 확인합니다 |
| `test_*.py` | 준비·재개·보안·소스 선별의 정상·반례 입력을 검사합니다 | 합성 입력 시험과 실제 다운로드·업무 범위 구축·사내 PC 검증을 각각 기록합니다 |

TR 인과 근거 기록은 직접 원문 DOCX 또는 UTF-8 TXT/CSV의 인용과 독립 검토를 담으며,
CSV와 같은 산출 계약으로 기록·재검증합니다. ZIP·XLSX·변환본은 보조·WorkItem 근거로
함께 보존합니다.

승인 CLI의 프로세스 실행·시간 제한·중단·자식 회수는
[공용 실행부](../common/approved_cli_process.py)가 맡습니다. 이 폴더는 Codex/Claude
인자·JSON 응답·인증·권한 정책을 연결하며, 보고서도 같은 공용 실행부를 사용합니다.

## 쓰는 순서

새 환경의 준비·패키지 설치·소량 검증·업무 범위 구축은
[설치 안내](../../../docs/common/process/internal_install_guide.md)의 순서대로 진행하세요.
설치 전 선택과 현재 자원은 다음과 같이 조회합니다. 예시는 RAN1 TS 38.214의 Release 18입니다.

```bash
bash scripts/common/bootstrap/install.sh --profile cpu --build-mode bounded --scope RAN1 \
  --data-kind TS --spec RAN1:38.214 --release 18 --preview
```

자료별 Release와 TS/TR 혼합 선택은 `--document`를 사용합니다. 다음은 선택 문법의 예시이며,
요청한 판본의 제공 여부는 이후 공식 archive 조회·다운로드 단계에서 확인합니다.

```bash
bash scripts/common/bootstrap/install.sh --profile cpu --build-mode bounded \
  --scope RAN1 --scope RAN3 \
  --document RAN1:TS:38.211:18 --document RAN1:TS:38.214:19 \
  --document RAN3:TR:38.743:19 --preview
```

`--preview`는 패키지 설치·다운로드·파일 쓰기 없이 조회합니다. 첫 소량 검증에는
`--smoke --preview`를 사용하면 배포 파일까지 자동으로 검사합니다. 같은 선택에서 `--preview`를
`--plan`으로 바꾸면 가상환경·패키지·`.env`·초기 입력·범위를 준비하고 단계 계획을 표시하며,
이 환경 준비에는 네트워크를 사용합니다. `--profile cpu`는 공식 CPU torch와 `.venv-cpu`를
사용합니다. GPU 프로필은 `.venv`이며, 프로필 생략 시 활성 또는 단독 기존 환경을 선택합니다.
새 환경의 기본 프로필은 GPU입니다.

`--min-free-gb`·`--max-new-gb`·`--min-memory-gb`는 최소 디스크 여유·파일시스템 사용 증가 한도·
메모리 여유를 지정합니다(GB는 10억 바이트). 설치기의 기본 메모리 여유는 2 GiB입니다.
자원 checkpoint와 고정 기준은 재개 때 계승하며, 선택 범위의 최대 사용량은 실제 측정으로 확인합니다.

아래 명령은 **선택한 설치 가상환경을 준비한 뒤 저장소 루트에서 실행기의 계획을 확인할 때** 사용합니다.

```bash
PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python"  # CPU 프로필
# GPU 프로필: PY="$PWD/scripts/common/bootstrap/.venv/bin/python"
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --wg RAN1
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --check-scope
```

첫 명령은 실행 계획을 조회하고, 둘째 명령은 선택 경로의 범위·선행 조건을 읽기 전용으로 확인합니다.
TS의 부분 실행은 `--until bounded.ts.transform`·`bounded.ts.load`·`bounded.ts.cq`로
원문 변환·KG 적재·VDB와 범위 검증까지 고릅니다. TR은 `bounded.tr.transform`·`bounded.tr.load`·
`bounded.tr.cq`를 사용합니다. 실제 실행은 설치기에 같은 프로필·범위·자원 한도와 `--until`을
전달하며, 패키지·고정 모델 준비와 로컬 환경 점검도 수행합니다. TS/TR 혼합 실행은 TS 뒤에 TR이
이어지므로 `--until` 앞의 작업도 포함하고, 뒤의 작업은 이어서 수행할 단계로 남습니다.
상세 예시는 [설치 안내의 부분 실행](../../../docs/common/process/internal_install_guide.md#부분-실행과-계획-조회를-구분한다)을 따릅니다.
기능별 실행은 [사용자 매뉴얼](../../../docs/common/process/internal_user_manual.md)에서 이어갑니다.

첫 준비에서는 `--scope`와 구축 모드를 함께 명시합니다. 이후 범위 인자를 생략하면 저장 범위를
이어 사용합니다. 신규 범위에서 모드가 빠지면 설치 준비 전에 선택 안내와 함께 종료합니다.
기존 전체 구축을 재개할 때는 저장된 전체 범위가 유지됩니다. 제한 구축으로 바꾸려면
별도 작업 사본에서 새 범위를 준비하고, 기존 `scope.json`·`state.json`은 보존합니다.
범위 문법과 적용 규칙은 `prepare_scope.py`의 docstring에서 확인합니다. `--build-mode full`의 회의 번호 범위는
회의 문서·TDoc 목록과 그 자료에서 만드는 그래프·벡터에 적용합니다. TS·TR·CR·메일은 선택 WG의
해당 원본 자료 전체를 받습니다. 제한 구축에서 `--document WG:종류:규격:Release`로 여러 WG의
TS·TR과 규격별 Release를 고를 수 있습니다. 각 WG도 `--scope`로 명시하며, `--document`는
`--spec`·`--release`와 별도로 사용합니다. 생략한 `--data-kind`는 자료 목록에서 추론하고 명시하면
그 목록과 대조합니다. TDoc는 TS/TR과 별도 실행에서 `--scope RAN1:120-121`처럼
번호 범위를 지정하거나 `--meeting WG:폴더`로 정확히 선택합니다. 번호 범위는 같은 번호의
bis·전자회의도 포함하므로 `-e`·`_e`·bis를 포함한 실제 폴더 이름을 미리보기에서 확인합니다.
선택 TR은 검증한 원문에서 제목·Release 등의 문서 KG와 본문 VDB를 구축합니다. 본문 청크에는
기존 파서가 읽는 절 텍스트·표 셀·캡션·수식의 선형 텍스트를 담으며, 그림 내용은 원문의 이미지와
대조합니다. 영향·WorkItem·결정 판정은 전체 구축의 별도 근거·승인 경로를 따릅니다. 구축은 새 소스 사본과 별도 빈 DB 환경에서 시작하며,
선택 조건·범위 manifest·원문·파생 자료를 함께 대조합니다. RAN별 선행 입력과 지원 조건은
[설치 안내 5.2절](../../../docs/common/process/internal_install_guide.md#52-실제-업무용-구축-범위를-선택한다)을 따릅니다.

개인 PC의 첫 TDoc 구축은 설치 안내의 `PROFILE_ARGS`·`SCOPE_ARGS`·`RESOURCE_ARGS`를 준비한 뒤 다음 명령으로
목록 생성까지 진행하고 실제 다운로드 건수를 확인하는 것을 권장합니다. 패키지·고정 모델과
로컬 환경을 먼저 점검하고 선택 회의의 원문을 받기 전에 멈춥니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" \
  "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --until bounded.meetings.urls
```

목록 생성이 중단되면 [설치 안내 8절](../../../docs/common/process/internal_install_guide.md#retry-work-build)에 따라
원래의 `--until`을 유지해 재시도합니다. 목록이 완성되고 대상 건수와 자원 한도를 확인한 뒤
원문을 받으려면 위 명령에서 `--until bounded.meetings.urls`만 뺍니다. 완료한 TDoc 구축에 회의를
추가할 때는 [갱신 안내](../../../docs/common/process/internal_update_guide.md#14-회의tdoc-선택-구축에-다음-회의를-추가하기)의
전용 실행기를 사용합니다. `--status`는 추가 실행의 저장된 완료 세대와 현재 단계도 함께 표시합니다.

회의 번호 범위는 부분 수집·파싱 시험에도 사용할 수 있습니다. 회의 자료 경로에 CQ가 있으면 실행기는
질문의 Meeting·AgendaItem이 참조하는 회의를 초기 목록과 대조합니다. 필수 회의가 빠지면 단계 실행·
네트워크·DB 접근 전에 중단합니다. 예를 들어 `RAN1:110-120`에는 #121을 묻는 기존 CQ 세 문항에
필요한 회의가 빠집니다. 실행기의 `--from`·`--until`로 해당 CQ 앞에서 끝내는 부분 가공을 선택할 수 있으며,
계획 출력에서 누락 문항을 확인할 수 있습니다. 회의 목록 준비가 끝나면 실제 원문·식별정보·
CQ 판정은 해당 단계의 원래 검증 절차로 확인합니다.

실제 부분 실행은 설치기의 `--until <단계>`로 모델 준비·프로필·자원 한도를 함께 유지합니다.
`--from`은 실행기 전용입니다. 준비된 기존 구축에서 `run_bootstrap.py`를 직접 사용할 때는
기본 계획 조회·`--check-scope`와 실제 실행인 `--execute`를 구분하고 원래 모델·프로필·자원 환경을 확인합니다.

각 RAN WG는 독립적으로 선택합니다. 회사 노드 생성 기준은 기본적으로 회사별 기고 10건이며,
최초 설치 시 `--min-company-tdocs 1`처럼 조정할 수 있습니다. 이 기준은 `scope.json`에 기록되어
실제 회사 생성과 기대 식별정보 계산에 함께 적용되며, 구축 시작 후에는 고정됩니다.
TSG_RAN의 영향 계산에는 RAN1~5를 함께 선택합니다.

[설치 안내 2.2절](../../../docs/common/process/internal_install_guide.md#22-docker를-연결한다)의
패키지 목록에 따라 aria2c·7z(또는 7za)·LibreOffice·Pandoc·Docker Compose를 준비하세요.
Ubuntu에서는 Python에서 LibreOffice를 호출하는 `python3-uno`와 압축을 푸는 `libarchive13`도 필요합니다.
RAN1·RAN4의 Phase 2 보고서 파서가 수식을 처리하도록 pandoc을 필수로 준비합니다.
CPU 프로필은 CPython 3.10·Linux x86_64·glibc 2.28 이상에서 지원하며,
`doctor.py`가 공식 CPU torch와 CPU 장치 조건을 확인하면 OK로 기록합니다.

`run_bootstrap.py` 옵션:

| 옵션 | 뜻 |
|---|---|
| `--execute` | 단계를 실제로 실행합니다. 기본 모드는 계획 조회입니다 |
| `--status` | 저장된 실행·다운로드 기록을 짧게 조회합니다. 단계 실행·네트워크·DB 접근·파일 쓰기를 수행하지 않습니다 |
| `--check-scope` | 선택 CQ의 필수 회의를 읽기 전용으로 확인합니다. `--retry-step`과 함께 쓰면 저장된 종료 단계도 읽습니다. 모델·DB 접근은 없으며 `--execute`와 별도로 사용합니다 |
| `--wg RAN1` | 지정 WG를 실행합니다. 여러 번 지정할 수 있으며 WG 공통 단계는 항상 포함합니다. 저장 범위 밖의 WG는 거절합니다 |
| `--from <단계>` · `--until <단계>` | 실행할 단계 범위를 선택합니다 |
| `--allow-open` | open 항목이 있는 단계의 실행을 허용합니다 |
| `--retry-step <단계@WG>` | checkpoint가 일치하는 부분 실패 단계를 재시도합니다. 여러 번 지정할 수 있습니다 |

## 실행기의 규칙

- 단계는 `stages.yaml` 순서로, 같은 단계에서는 WG 순서로 하나씩 실행합니다. 3GPP FTP와 메일 목록
  서버에도 WG별로 순차 요청합니다.
- `prepare_scope.py`로 선택한 WG를 실행합니다. 실제 실행(`--execute`)에는 저장된 범위가 필요합니다.
- 종료 코드가 0이 아니면 해당 단계에서 멈춥니다. 재개할 때 코드·scope·초기 입력·모델·저장소 식별정보·
  산출 내용을 대조하고, 검증을 마친 완료 단계를 재사용합니다.
- GPU 단계의 대기 시간은 적재기가 배치마다 적용합니다(`scripts/common/common/gpu_duty.py`). 실행기는
  단계 사이에 추가 대기 시간을 두지 않습니다.
- 최초 구축은 빈 Neo4j·Qdrant에서 시작합니다. 기존 데이터가 있거나 실행 중인 서비스의 빈 상태를
  확인할 수 없으면 중단합니다. 새 구축의 결과를 선택 원문과 대조할 수 있도록 독립 환경을 준비하세요.
- 단계를 호출할 때 저장소 루트 `.env` 값을 하위 프로세스 환경에 전달합니다. 이미 선언된 환경변수가
  우선합니다. Neo4j를 시작하는 `provision_neo4j_instance.py`는 환경변수에서 설정을 읽습니다.
- 적재기는 컬렉션이 없으면 새로 생성하고, `--resume`으로 이미 적재한 포인트를 재사용합니다.
  실행기는 적재기에 `--recreate`를 전달하지 않습니다.

상태는 `logs/common/bootstrap/state.json`, 단계별 출력은
`logs/common/bootstrap/steps/<단계>@<WG>.log`에 기록합니다.

현재 에이전트가 지속 실행을 지원하는 명령 도구로 구축을 시작하고 아래 명령으로 필요한 시점에
상태를 확인합니다. 해당 도구에서 긴 프로세스를 유지할 수 없을 때는 사용자에게 일반 터미널의
실행을 요청하고 결과 확인을 이어갑니다. 전체 로그나 다운로드 목록은 필요한 부분만 읽습니다.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --status
```

대화가 요약되거나 도구 호출이 종료되면 실제 구축 프로세스의 종료 여부를 따로 확인합니다.
저장된 `running`은 마지막 기록이며 프로세스 생존을 뜻하지 않습니다. 같은 구축 명령을
동시에 다시 실행하거나, 에이전트 도구 안에서 임의로 `&`를 붙여 실행하지 않습니다.

`--from`이 `--until`보다 뒤인 범위는 실행 전에 거부합니다. 설치 준비부터 구축까지 하나의 잠금을
공유하고 범위 준비를 단독 호출해도 같은 잠금을 사용합니다. 이전 형식의 상태 파일은 식별정보를 확인할
수 없어 자동 재개하지 않습니다. 정상 종료한 단계는 선택한 파티션의 파일 SHA와 DB checkpoint를
대조합니다. 뒤 단계가 같은 파일을 갱신하면 가장 최근에 그 파일을 만든 단계의 SHA가 기준입니다.

처음 실행한 작업 폴더와 코드 버전에서 `--retry-step 단계@WG`로 실패·중단된 단계를 재시도합니다.
실행기는 `--status`에 표시된 `--until`을 자동으로 적용하고 다른 값은 거절합니다. 종료 단계가
기록되지 않았다면 원래 명령의 `--until`을 직접 지정합니다. `run_bootstrap.py`에서 따로 지정한
`--wg`와 `--from` 조건은 재시도할 때도 유지합니다. 강제 종료 후 파일·DB가 마지막 checkpoint와 달라지면 자동 재시도를 거부합니다.
DB 검사는 store ID·labels/counts·컬렉션 설정과
count를 읽습니다. 이 DB checkpoint의 확인 범위는 저장소·스키마·건수이며, 같은 건수의 본문·벡터
변경은 별도 내용 대조가 필요합니다. 첫 실행과 재개 시 파일 해시 비용은 선택한 파티션의 데이터 크기에 비례합니다.
회의 파일 다운로드도 이미 완료된 파일의 길이·SHA를 다시 확인한 뒤 일치하는 파일은 전송을
생략합니다. 미완료 파일만 새로 수신하더라도 기존 자료를 검사하는 시간은 필요합니다.
HTTP 상태·시간 초과 등 기록된 실패 종류를 먼저 확인하고 재개 여부를 판단합니다.

입출력 검사는 저장소 안의 실제 경로와 파일 내용을 함께 확인합니다. 파일과 부모 디렉터리의 각 경로
구성 요소를 확인하며, 생성 산출물의 루트에도 같은 검증을 적용합니다.

모델 선언은 `common/local_model.py`에 고정한 revision과 파일 해시입니다. doctor·다운로드·
tokenizer·encoder가 같은 revision을 사용하고 필수 파일 누락·해시 불일치는 FAIL로 판정합니다.
새 Neo4j·Qdrant의 이미지 digest는 `../infra/images.lock.json`, 포트는 loopback 선언을 따릅니다.
`incremental_state.json`·`phase11_state.json`은 각 PC의 실행 이력으로 관리합니다.
배포본에는 코드·설정을 포함하며, 새 PC의 증분 실행기가 자신의 최초 상태를 생성합니다.

<a id="이-컴퓨터에서-시범-실행하지-않는다"></a>
## 격리 환경에서 시범 실행하기

적재기와 검사기 다수는 Neo4j·Qdrant 주소로 `bolt://localhost:<포트>`·`localhost:6333`을
사용합니다. 따라서 `--execute`는 실행 환경의 해당 주소에 있는 DB에 접근합니다.
시범 실행에는 격리된 컨테이너 또는 별도 컴퓨터를 사용하세요. 컨테이너의 localhost가
시범용 DB를 가리키도록 준비하면 운영 중인 로컬 구축본과 분리해 확인할 수 있습니다.
실행기는 최초 실행에서 기존 데이터를 발견하면 중단합니다.

## 아직 정하지 못한 점(open)

`stages.yaml`의 `open`은 해당 단계에서 추가로 확인할 항목입니다. 실행기는 선택 단계에
open이 있으면 멈추며, `--allow-open`을 지정하면 그 단계의 실행을 허용합니다.
현재 항목과 사유는 `run_bootstrap.py`의 계획 출력과 `check_stage_graph.py`의 검사 결과에서 확인하세요.

## 검사

```bash
PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python"  # CPU 프로필
# GPU 프로필: PY="$PWD/scripts/common/bootstrap/.venv/bin/python"
if [ -f internal_release_manifest.json ]; then
  "$PY" scripts/common/bootstrap/check_stage_graph.py --all --source-manifest internal_release_manifest.json
else
  "$PY" scripts/common/bootstrap/check_stage_graph.py --all
fi
"$PY" scripts/common/bootstrap/check_input_stage_order.py
"$PY" -m unittest discover -s scripts/common/bootstrap -p 'test_*.py'
```

이 검사는 `install.sh --plan`으로 패키지 준비를 마친 환경에서 실행합니다. 소스 묶음의
manifest 검사와 개발 저장소의 Git 추적·HEAD 검사를 위 명령에서 구분합니다.

Phase-10·11의 회의 ID·회의록 판정·임베딩 공간 회귀는 기본 실행에서 임시 합성 입력을
사용합니다. 기존 구축본의 처리 이력이나 코퍼스까지 감사하려면 해당 검사에 `--audit-local`을
추가하세요. 이 모드는 필요한 실제 입력의 존재와 내용을 확인하며, 자료가 없으면 실패로
알립니다. 합성 회귀의 통과와 실제 코퍼스 감사의 결과를 각각 기록합니다.

`stages.yaml`을 바꾸면 위 검사를 다시 실행하세요. 초기 입력은 `seeds/`의 기준 파일과 대조합니다.
Git clone 검사는 추적된 import 의존 범위와 HEAD 일치를, 로컬 소스 후보 검사는 manifest의
파일 목록과 SHA를 확인합니다. 정적 검사로 확인한 소스 구성, 선택 원본 자료의 실제 구축,
단계별 데이터 검사·CQ, 사내 Windows·WSL2 실행 결과는 각각 기록합니다.

외부 패키지 검사는 단계 스크립트와 그 파일이 import하는 코드에서 외부 패키지를 찾아
`requirements.txt`와 대조합니다. 새 패키지를 사용하면 이 목록에 판본도 등록하세요.
함수 안에서만 import하는 패키지도 검사하며, 그 함수를 실행할 때 필요한 의존성으로 표시합니다.
검사 대상은 코드의 import 문입니다. 간접 의존이나 문자열로 여는 모듈은 해당 경로의 실행 검증으로
확인하고, 설치된 패키지 판본은 `doctor.py`로 점검합니다.

로컬 소스 후보에서는 `check_stage_graph.py --source-manifest internal_release_manifest.json`으로
포함 파일과 실제 SHA를 대조합니다. 기본 모드는 로컬 Git 색인과 HEAD의 파일 포함 여부를 검사합니다.
실제 배포 버전 확인은 [설치 안내](../../../docs/common/process/internal_install_guide.md#release-source-check)를 따릅니다.
소스 선별기의 정적 error 수, 추가 검토 항목, stage graph 검사, 실제 구축 결과를 각각 확인합니다.

소스 후보 생성과 승인 에이전트 사용은 [배포 점검 안내](../../../docs/common/process/internal_deployment_readiness.md)와
[승인 에이전트 안내](../../../docs/common/process/internal_agent_guide.md)를 따릅니다.

배포 담당자는 검토한 새 후보를 다음과 같이 압축할 수 있습니다.
`--source`에는 **이미 선별한 후보 폴더**를 지정하세요. 기존 압축본은 보존하며 새 파일을 생성합니다.

```bash
python3 -B scripts/common/bootstrap/prepare_internal_release.py \
  --source logs/publication/internal-release/candidate \
  --archive logs/publication/internal-release/spectra-internal-candidate.tar.gz
```

`--output 새_후보 --archive 새.tar.gz`로 선별과 압축을 연속 수행할 수도 있습니다.
포장은 manifest의 파일·SHA·크기, 추가 파일, 유효한 빈 Git 구성을 확인합니다.
압축본은 [배포 점검 안내](../../../docs/common/process/internal_deployment_readiness.md#작업-5-전달하고-작업-자료-정리하기)의
명령으로 만든 `.sha256` 파일과 함께 전달합니다.
빈 `objects`·`refs` 디렉터리도 압축에 보존하며, 원래 파일 모드를 유지하고 소유자·시간·gzip 헤더를 정규화합니다.
같은 후보를 다른 압축 파일명으로 포장해도 바이트가 같습니다. `.git`을 파일 두 개만 남기거나
압축에서 빈 디렉터리를 제거하면 Git이 상위 저장소를 발견할 수 있으므로 생성 구조를 유지합니다.
