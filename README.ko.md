# SPECTRA

[English](README.md) · **한국어**

### 표준 원문에서 나의 업무 지식 기반으로

3GPP 표준과 기술 논의를 연결하고, **원문 근거를 확인하며 답변·기획·분석에 활용하는 프로젝트**입니다.
필요한 공식 자료를 개인 PC나 할당받은 서버 환경에 내려받아 지식 그래프와 벡터 DB를 구축하고,
Claude Code 또는 Codex와 함께 업무 범위와 분석 방법을 발전시킬 수 있습니다.

SPECTRA는 **삼성전자 System LSI 사업부의 사내 프로젝트**입니다.
이 GitHub 저장소는 [spectra-ontology](https://github.com/spectra-ontology) 조직이 소유합니다.
SPECTRA의 프로젝트 소유자이자 관리자는 삼성전자 System LSI 사업부 소속 Staff Engineer인 [@shychoi10](https://github.com/shychoi10)입니다.
SPECTRA는 삼성전자의 지원을 받아 개발되었습니다.

**필요한 규격·Release나 회의 한두 개를 골라 작게 시작합니다.** 첫 질문과 사용할 자원을
기준으로 자료를 선택하고, 결과를 확인하며 다음 구축 범위를 정합니다.

**[처음 시작하기](docs/common/process/internal_agent_workflow.md)** ·
**[도입·활용 가이드](docs/common/process/internal_distribution_guide.md)** ·
**[프로젝트 소개](docs/common/process/internal_project_overview.md)** ·
**[설치 안내](docs/common/process/internal_install_guide.md)** ·
**[사용자 매뉴얼](docs/common/process/internal_user_manual.md)**

![업무 목적과 개인 PC·서버의 자원에 맞춰 자료를 선택하고, 작은 구축 결과를 확인하며 다음 범위를 정하는 과정](docs/common/process/assets/distribution-guide/first-use.png)

*첫 질문에 필요한 자료부터 구축하고, 결과를 확인하며 범위를 넓힙니다.*

## 어떤 일에 활용할 수 있나요?

하나의 기술을 이해하려면 규격의 동작 조건뿐 아니라 제안·결정의 경위, 관련 계층의 요구사항,
판본별 변경을 함께 살펴봐야 합니다. SPECTRA는 흩어진 자료를 연결하고,
검색한 원문에서 최종 결과까지 근거를 따라갈 수 있도록 합니다.

| 활용 예시 | 시작할 수 있는 질문 | 확인할 결과 |
|---|---|---|
| **표준 질의응답** | 이 동작은 언제 적용되며, 예외와 파라미터는 무엇인가? | 규격·판본·절을 인용한 답변과 검토 기록 |
| **기능 구현 기획** | 단말·망에서 무엇을 구현하고, 어떤 입력과 선행 조건을 확인해야 하는가? | 역할별 요구사항·처리 흐름과 주장별 근거 |
| **회의·기술 분석** | 어떤 제안이 논의·결정되었고, 관련 규격에 어떤 영향을 주는가? | 회의 분석·브리핑·변경 영향 등 유형별 보고서 |

이 세 가지는 **공통 지식 기반을 사용하는 활용 예시**입니다. 자신의 질문과 결과 형식에 맞게
입력 자료·온톨로지·검색·스킬을 조정하고 새로운 분석 기능을 더할 수 있습니다.

## 어떻게 연결되나요?

![공식 문서와 이메일을 로컬 지식 그래프·의미 검색으로 연결하고 승인 에이전트가 답변·기획·분석에 활용하는 구조](docs/common/process/assets/project-overview/standards-knowledge.png)

*원문에서 문서·절·판본과 관계를 보존하고, 같은 근거를 여러 업무에서 활용합니다.*

| 구성 | 담당하는 일 |
|---|---|
| **온톨로지와 Neo4j** | 항목의 종류·속성·관계를 정의하고, 문서·회의·규격·기술 요소 사이의 연결을 저장·조회합니다. |
| **로컬 임베딩과 Qdrant** | 원문 구간과 질문을 벡터로 바꾸고, 의미가 가까운 구간을 찾습니다. 기본 모델은 로컬 `BAAI/bge-m3`입니다. |
| **회사 승인 에이전트** | 관계 조회와 의미 검색으로 찾은 원문을 대조하고, 조건·예외·판본을 확인해 결과를 작성합니다. |
| **검사와 검토 기록** | 인용·원문·주장을 대조하고 감사·독립 검토·최종 본문 해시를 기록해 결과와 근거를 연결합니다. |

**Git으로 받는 것은 재구축 방법과 실행 소스입니다.** 코드·스키마·수동 설정·초기 수집 목록·
에이전트 지침·스킬·문서를 전달합니다. 공식 원문, 모델, 파싱 결과, DB, 개인 설정과 업무 결과는
각 PC에서 준비하고 관리합니다. 임베딩은 로컬에서 수행합니다. 판단과 작성에는 회사가 승인한
계정·모델을 사용하고, 에이전트에는 승인된 범위의 자료를 전달합니다.

이 구조에 연결할 자료와 수집 조건은 [자료·범위 선택](#어떤-자료와-범위를-선택하나요)에서 정합니다.

## 처음 받았다면 여기서 시작하세요

소스는 [SPECTRA 공개 저장소](https://github.com/spectra-ontology/spectra)에서 받습니다.
회사에서 별도 Git 저장소를 운영한다면 배포 담당자가 안내한 주소를 사용하세요.

**소량 검증을 마쳤다면** [첫 질문 안내](docs/common/process/internal_agent_workflow.md#after-smoke)를
따르거나 아래 문장에서 질문만 바꿔 Claude Code 또는 Codex에 입력하세요.

> 소량 검증을 마쳤어요. [첫 질문]에 지금 자료로 답할 수 있는지 확인하고, 자료가 더 필요하면 업무용 DB에 넣을 자료와 자원 한도를 저와 먼저 정해 주세요.

| 실행 위치 | 시작 방법 |
|---|---|
| 개인 PC | `--target pc`를 선택합니다. 새 설치의 기본값은 CPU입니다. 첫 업무용 DB는 규격 한 판본이나 회의 한 건으로 시작합니다. |
| 할당받은 서버 | **서버 안의 독립 환경**에서 `--target server`로 실행합니다. 운영자와 [장치·디스크 증가 한도·가용 RAM 하한](docs/common/process/internal_install_guide.md#installation-target)을 정합니다. |

1. **목표와 실행 환경을 정하고 소스를 받습니다.** 첫 질문이나 보고서 한 건을 정하고,
   [이번 작업에 쓸 자원](docs/common/process/internal_agent_workflow.md#resource-budget)을 확인합니다.
   아래 예시는 개인 PC 기준입니다. Windows + WSL2 Ubuntu + Docker와 Linux Ubuntu 직접 설치를
   안내합니다. [소스 받기](docs/common/process/internal_install_guide.md#3-전달-파일을-받고-저장소-루트로-이동)와
   [환경 준비](docs/common/process/internal_install_guide.md#2-windows와-ubuntu-준비)를 따르고,
   CPU/GPU에 맞는 설치 프로필을 고릅니다. `sudo`가 필요한 준비는 사용자 또는 운영자가 실행하고,
   에이전트는 명령 제시와 결과 확인을 맡습니다.

2. **대표 자료로 연결을 확인하고 첫 질문을 해봅니다.** 미리보기에서 설치기가 배포 파일을 자동 검사합니다.
   저장소 루트의 Bash에서 다음 명령을 실행합니다. 이 명령은 파일을 쓰거나 네트워크에 접속하지 않습니다.

   ```bash
   PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target pc --smoke --profile cpu --preview
   ```

   [설치 안내 5.1절](docs/common/process/internal_install_guide.md#51-대표-자료로-소량-구축을-검증한다)의
   고정 TS·회의 목록·TDoc·최종 회의록·CR·TR·메일을 소량 수신해 파싱·Neo4j·로컬 임베딩·Qdrant·검색과 갱신을
   확인합니다. [Phase-1~11의 대표 검증 범위](docs/common/process/internal_install_guide.md#smoke-phase-coverage)와
   `result.json`의 단계별 검사 결과·추가 검토 항목을 확인한 뒤,
   [사용자 매뉴얼 2~6절](docs/common/process/internal_user_manual.md#2-설치-환경과-구축-범위-확인)로 첫 질문을 연습합니다.

   첫 질문은 `result.json`의 `source_only_work_root`에서 이어갑니다.
   검증 DB에 맞는 `.env`와 최초 설치 가상환경의 `PY`를 사용하는 전환 절차는
   [설치 안내 5.1절](docs/common/process/internal_install_guide.md#51-대표-자료로-소량-구축을-검증한다)에 있습니다.

3. **질문에 필요한 자료만으로 업무용 DB를 만듭니다.** [CPU 검증 사례](docs/common/process/internal_deployment_readiness.md#bounded-cpu-example)에서는
   TS 38.201 Release 18 한 건으로 그래프에 절 28개, 벡터 DB에 청크 21개를 적재했습니다.
   자신의 범위로 디스크 사용량·RAM·처리 시간을 확인하고,
   추가 자료는 아래 [자료·범위 선택](#어떤-자료와-범위를-선택하나요)에서 고릅니다. RAN1~5의
   TS/TR 규격·Release, 회의의 TDoc·최종 회의록, CR 팩 또는 메일 메시지 중 필요한 자료와 자원 한도를 정한 뒤
   **별도 빈 DB 환경에 최초 구축**합니다. 결과를 확인하며 다음 자료와 자신의 분석 기능을 계획합니다.
   전체 WG 구축은 실제 수집량과 자원을 확인한 뒤 별도로 선택합니다.

   회의 업무는 [기고문 본문](docs/common/process/internal_install_guide.md#bounded-tdocs)과
   [최종 회의록의 결정](docs/common/process/internal_install_guide.md#bounded-reports) 중 필요한 경로를 고릅니다.
   TDoc 구축을 완료한 뒤 다음 회의는 [전용 추가 실행기](docs/common/process/internal_update_guide.md#14-회의tdoc-선택-구축에-다음-회의를-추가하기)로 이어갑니다.

설치 전 `--preview`로 선택 범위·현재 자원을 조회합니다. `--plan`은 가상환경·패키지·초기 입력을
준비하며 다운로드와 파일 쓰기를 수행합니다. 실제 명령은 [설치 안내 5.2~7절](docs/common/process/internal_install_guide.md#52-실제-업무용-구축-범위를-선택한다)을 따릅니다.

> **적재와 임베딩은 자원을 확인하며 순차 실행합니다.** 호스트와 Docker의 메모리를 함께 확인하고,
> 현재 단계에 필요한 서비스만 기동합니다. 소량 검증과 최초 구축은 설치 안내의 빈 DB·포트 조건을
> 따르며, 기존 구축본을 조회할 때는 확인한 서비스를 재사용합니다.
> [공통 실행 지침 §1.3](AGENTS.md#1-환경과-호출)에 자원 확인·정지·볼륨 보존 규칙이 있습니다.

Claude Code 또는 Codex로 저장소 루트를 열고,
[에이전트에게 첫 지시 전달하기](docs/common/process/internal_agent_workflow.md#첫-지시)를 따라 진행합니다.
현재 대화의 에이전트가 로컬 설치·구축 명령과 검색·판단·작성·검토를 진행합니다.
보고서와 단계별 판단은 작업팩의 입력·결과 파일로 이어가며, 별도 CLI는 자동 위임을 선택할 때 연결합니다.
목적·첫 결과·알고 있는 자료 범위를 알려주면 됩니다. 모르는 항목은 `모름`으로 남기면
에이전트가 환경과 지원 범위를 확인하고, 수집 전에 필요한 선택을 함께 정합니다.

<details>
<summary><strong>에이전트에 전달할 첫 요청 양식</strong></summary>

아래 요청의 대괄호를 자신의 업무에 맞게 바꿔 전달하세요.

```text
이 저장소의 docs/common/process/internal_agent_workflow.md를 읽고 내 작업을 진행해줘.
목표는 [규격 질의응답 / 기능 기획 / 회의 보고서 / 데이터 구축·갱신 / 새 분석 기능 개발]이고,
관심 주제는 [CA 등 주제명과 이 업무에서 뜻하는 대상]이야.
필요한 자료는 [회의 기고문·결정 / TS / CR / TR / 이메일]이고,
관심 범위는 [WG·회의·기간·규격·Release]야.
사용 환경은 [개인 PC / 서버]이고, 기존 서비스나 다른 사용자의 작업은 [있음 / 없음 / 모름]이야.
첫 결과는 [확인할 질문이나 보고서 한 건]이야.
이번 작업에 허용할 자원은 [RAM / 디스크 사용 증가량 / 실행 시간]이고, 모르는 값은 모름이야.
현재 환경의 메모리·디스크·CPU/GPU와 설치·데이터 상태를 확인하고 필요한 안내의 해당 절만 읽어줘.
이미 정한 사항은 활용하고, 빠진 선택지만 묶어서 확인해줘. WG는 관심 분야이며 전체 다운로드 요청이 아니야.
첫 설치라면 고정 TS·회의·TDoc·CR·TR·메일의 대표 입력으로 소량 검증하고 첫 질문을 연습해줘.
추가 업무 자료는 지원되는 가장 작은 구축 경로부터 제안하고, 받을 자료와 자원 한도를 확정한 뒤 진행해줘.
작은 범위가 지원되지 않으면 범위를 줄이거나 필요한 개발을 제안하고, 전체 WG 구축으로 대신하지 마.
새 구축은 별도 빈 DB 환경에서 진행하고 실제 실행 결과와 이어갈 위치를 남겨줘.
```

</details>

## 어떤 자료와 범위를 선택하나요?

현재 중심 범위는 **RAN1~RAN5의 공식 문서·이메일·도메인 어휘**, 그리고 **TSG_RAN의 TR**입니다.
공식 자료는 기고문(TDoc), 최종 회의록의 결정, 기술 규격(TS), 변경 요청(CR), 기술 보고서(TR)를
포함합니다. 이메일은 메시지·스레드·문서 연결과 로컬 벡터 검색으로 활용합니다.
개발 환경의 자료 종류별 구축 기록은 프로젝트 소개에서 확인하며, 자신의 실제 근거 범위는
해당 PC에서 받은 자료와 적재 결과로 확인합니다.

**워킹그룹(WG)은 관심 분야를 정하는 선택입니다.** 실제 다운로드는 첫 질문에 필요한 자료 유형과
규격·Release 또는 회의 범위, 디스크 사용 한도를 정한 뒤 시작합니다.

| 시작 방법 | 구축 범위 | 다음 자료 반영 |
|---|---|---|
| **고정 소량 검증** `--smoke` | 정해진 TS·회의 목록·TDoc·최종 회의록·CR·TR·메일 대표 입력 | 추가 업무 자료는 별도 구축 |
| **TS/TR 선택** `--build-mode bounded` | RAN1~5의 지정한 규격·Release. 여러 WG의 TS·TR을 함께 선택 가능 | 새 규격·Release는 새로 받은 소스와 별도 데이터·DB 환경에 구축 |
| **회의 TDoc 선택** `--build-mode bounded` | RAN1~5의 선택 회의 폴더에 있는 기고문 본문 전체. 최소 단위는 회의 폴더 | 완료한 환경에 전용 실행기로 회의 추가 |
| **최종 회의록 선택** `--build-mode bounded` | 선택 회의의 공식 목록 메타데이터·최종 회의록 결정과 벡터 | 추가 회의는 별도 데이터·DB 환경에 구축 |
| **CR 팩 선택** `--build-mode bounded` | 공식 팩에서 지정 WG·Release의 CR 문서·본문과 벡터 | 추가 팩은 별도 데이터·DB 환경에 구축 |
| **메일 메시지 선택** `--build-mode bounded` | 지정 메시지의 메타데이터·독립 메일 그래프·본문 벡터 | 추가 메시지는 별도 데이터·DB 환경에 구축 |
| **WG 전체 구축** `--build-mode full` | 회의·TDoc는 회의 조건을 적용하고, TS·TR·CR·메일은 선택 WG에 설정된 전체 수집 범위 사용 | Phase-10 회의 갱신·Phase-11 TS·CR·TR 갱신 |

처음 업무 자료를 구축할 때는 [설치 안내의 목적별 예시](docs/common/process/internal_install_guide.md#bounded-examples)에서
한 가지를 고릅니다. 규격 질의응답은 TS 한 규격·Release, TR 분석은 TR 한 규격·Release,
회의 분석은 정확한 회의 폴더 한 개, 이메일 분석은 메시지 한 개부터 계획할 수 있습니다.
회의 결정만 필요하면 최종 회의록을 선택합니다. CR은 공식 팩 안의 대상 WG·Release와 문서 수를 확인합니다.

다음 두 미리보기 중 목적에 맞는 한 가지를 고릅니다. Ubuntu/Linux의 Bash에서 업무용으로
받은 소스의 저장소 루트로 이동한 뒤 실행합니다. **규격 질의응답**은 RAN1의 TS 38.214,
Release 18 한 규격을 선택하는 예시입니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --preview --target pc --profile cpu --build-mode bounded --scope RAN1 \
  --data-kind TS --spec RAN1:38.214 --release 18 \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

**회의 기고문 분석**은 RAN1의 `TSGR1_121` 폴더 한 개를 선택하는 예시입니다.
해당 폴더의 기고문 본문 전체를 처리하므로 한 회의에도 수천 건이 있을 수 있습니다.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --preview --target pc --profile cpu --build-mode bounded --scope RAN1 \
  --data-kind tdoc --meeting RAN1:TSGR1_121 --min-company-tdocs 1 \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

첫 기고문 구축은 [목록 확인 절차](docs/common/process/internal_install_guide.md#bounded-tdocs)에 따라
`--until bounded.meetings.urls`로 파일 목록까지만 실행합니다. 건수와 디스크 여유를 확인한 뒤 본문을 받습니다.
**회의 결정만 확인**하려면 [최종 회의록 선택 예시](docs/common/process/internal_install_guide.md#bounded-reports)의
`--data-kind meetings` 경로를 사용합니다.

자료와 자원 값은 예시입니다. 자신의 목적과 허용 예산으로 바꾸고,
[종료 코드·선택 범위·자원 결과](docs/common/process/internal_install_guide.md#preview-results)를 확인합니다.
미리보기는 Docker 연결 전에 실행할 수 있으며 파일 쓰기·네트워크 호출이 없습니다.
환경 준비와 실제 구축은 같은 프로필·범위·자원 값을 유지해 설치 안내 6~7절을 따릅니다.

각 경로에 `--build-mode bounded`를 함께 지정합니다. **TS/TR은 함께 선택할 수 있으며,
TDoc·회의록·CR·이메일은 자료 종류별로 별도 실행과 빈 DB 환경에서 구축합니다.** 선택 자료가
참조하는 다른 문서·메일은 다음 수집 범위로 직접 정합니다.
TS/TR은 WG·자료 종류·규격마다 Release 한 개를 선택합니다. 여러 규격과 판본을 조합하려면 `--document`를 사용합니다.
회의 번호 범위에는 같은 번호의 bis·전자회의도 포함하므로 `-e`·`_e`·bis가 붙은 실제 폴더를 확인합니다.
**TDoc 업무 구축은 회의 폴더 단위이며 한 회의에도 수천 건이 있을 수 있습니다.** smoke의
기고문 한 건 검증과 구분하고, 결정만 필요하면 최종 회의록 경로를 검토합니다.
`--min-free-gb`·`--max-new-gb`·`--min-memory-gb`로 디스크 여유·사용 증가량·메모리 여유의
중단 기준을 정합니다. `--min-memory-gb`는 남길 메모리이며 RAM 사용 상한은 아닙니다.
다운로드 목록과 예산을 확인하고, 재개할 때도 같은 기준과 자료를 사용합니다.

고정 대표 입력의 소량 검증과 직접 선택한 업무 범위의 구축은 각각 해당 범위의 검사 결과로
확인합니다. 회의록·CR·이메일 경로는 선택 자료의 원문·그래프·벡터를 검사합니다. TS 절의 변경
관계·기고문별 후속 최종 판정·메일의 교차 문서 연결은 필요한 선행 자료를 갖춘 전체 경로에서 확인합니다. TSG_RAN의 제공
지식 그래프·벡터 DB 구축 경로는 TR이며, 해당 이메일의 수집 기록과 구분합니다.

## 내 업무에 맞게 발전시키기

먼저 에이전트에 **원하는 결과와 관심 주제가 뜻하는 대상**을 알려주세요. CA 같은 주제도
관련 WG·규격·회의·메일을 함께 고르고, 확인할 수 있는 작은 결과부터 만듭니다.
등록된 WG의 범위 조정에는 기존 설정을 활용하고, 새로운 WG·자료 유형은 수집·파싱·적재·검색·검증을
연결하는 개발 작업으로 확장합니다.

| 하고 싶은 일 | 이어서 읽을 안내 |
|---|---|
| **선택 TDoc에 다음 회의 추가** | [선택 회의 추가 구축](docs/common/process/internal_update_guide.md#14-회의tdoc-선택-구축에-다음-회의를-추가하기): 완료한 환경에 명시한 회의 한 개 또는 번호 범위 추가 |
| **선택 TS/TR의 새 규격·Release 준비** | [선택 계약과 갱신 경로](docs/common/process/internal_update_guide.md#1-실행-전에-대상과-선행-상태-확인): 새로 받은 소스와 별도 데이터·DB 환경에서 구축 |
| **전체 업무 구축본의 회의·판본 갱신** | [갱신 안내](docs/common/process/internal_update_guide.md): Phase-10으로 새 회의, Phase-11로 TS·CR·TR 갱신 |
| **용어·동의어·추출 키워드 조정** | [수동 편집 설정](ontology/config/README.md): 변경 위치와 사전 재생성·검증 |
| **속성·클래스·관계 추가** | [온톨로지 안내](docs/common/process/internal_ontology_guide.md): 의미 정의부터 추출·적재·검색·검증까지 연결 |
| **다른 로컬 임베딩 모델 사용** | [임베딩 안내](docs/common/process/internal_embedding_guide.md): 모델 프로필·파일 검증과 별도 컬렉션 비교·전환 |
| **입력·보고서·분석 스킬 확장** | [사용자 매뉴얼](docs/common/process/internal_user_manual.md): 입력·작업팩·완료 조건. [확장 예시](docs/common/process/internal_agent_workflow.md#7-제공된-예시에서-자신의-기능으로-발전시킨다): CA 분석과 변경·검증·공유 순서 |
| **표·그림·수식 확인과 재추출** | [사용자 매뉴얼](docs/common/process/internal_user_manual.md#source-assets): 검색 결과에서 원본 요소 확인·TDoc 한 건 재처리. [구성 안내](docs/common/process/internal_components.md#document-assets): 사전 파싱·필요 시 추출·혼합 방식의 선택 |
| **기존 답변의 판본별 유지보수·조건 진단** | [사용자 매뉴얼 6.1절](docs/common/process/internal_user_manual.md#evidence-workflows): 단계별 입력·판단 결과·후보 검토·최종 본문 해시 기록 |
| **개인 변경을 보존하며 코드 갱신** | [갱신 안내](docs/common/process/internal_update_guide.md#7-배포-소스-갱신과-개인-변경을-함께-유지하기): 개인 브랜치·소스 변경 검토 절차 |
| **구축본 백업·복원** | [백업 안내](docs/common/process/internal_backup_guide.md): 같은 시점의 원문·코드·설정·KG·벡터 DB 보관 |

## 안내 문서 찾기

| 지금 필요한 내용 | 문서 |
|---|---|
| 도입 목적·전달 방식·첫 사용과 유지보수 | [도입·활용 가이드](docs/common/process/internal_distribution_guide.md) |
| 설계 철학·전체 구성·근거 활용 사례 | [프로젝트 소개](docs/common/process/internal_project_overview.md) |
| 설치 명령·프록시·인증서·Docker·문제 해결 | [설치 안내](docs/common/process/internal_install_guide.md) |
| 에이전트 작업·선택형 자동 위임 | [에이전트 작업 안내](docs/common/process/internal_agent_guide.md) |
| 지원 경로·사내 인수 확인·전달 준비 | [배포 점검 안내](docs/common/process/internal_deployment_readiness.md) |
| 기능별 설계와 기준 문서 전체 | [문서 색인](docs/README.md) |

<details>
<summary><strong>저장소 구성과 코드 공유 기준</strong></summary>

| 위치 | 역할 |
|---|---|
| `scripts/common/bootstrap/` | 설치·범위 준비·단계 실행·검증과 에이전트 작업팩 |
| `scripts/tsg/` · `scripts/capability/` | 자료 종류별 구축·갱신과 검색·답변·기획·보고서 도구 |
| `ontology/schema/` · `ontology/config/` | 온톨로지 정의·SHACL 제약·수동 편집 설정 |
| `.claude/skills/` · `.agents/skills/` | 같은 지침으로 준비한 Claude Code·Codex 작업 절차 |
| `docs/` | 설치·사용·설계·운영의 작업별 기준 문서 |

공통 실행 규칙의 정본은 `AGENTS.md`이며, `CLAUDE.md`는 이를 가져오는 진입 파일입니다.
`internal_release_manifest.json`은 포함 파일의 SHA와 제외 정책을,
`internal_release_diagnostics.json`은 정적 의존 검사와 추가 검토 항목을 담습니다.
각 PC의 실제 구축·기능 완료는 그 PC의 실행 결과와 검사 기록으로 확인합니다.

공유 대상은 선별한 운영 소스입니다. 원본·파싱 결과·DB·모델·개인 설정·업무 산출물과
논문·특허 관련 자료는 로컬에서 관리합니다. 원문 인용을 포함한 검토 입력은 각 PC에서 생성하고,
저장소의 `.example.json`은 빈 양식으로 사용합니다. 실제 입력은 Git 제외 경로에 둡니다.
코드 변경을 공유할 때는 [소스 업로드 점검](docs/common/process/internal_components.md)의 Git 검사와
파일 검토를 수행합니다. 압축 묶음의 `.git`은 위치 탐색을 위한 빈 저장소이며, Git 배포에는
검토한 선별 소스를 사용합니다.

</details>
