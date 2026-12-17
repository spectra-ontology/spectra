<a id="사내-실행-구성과-원천-고지"></a>

# 사내 실행 구성과 출처·라이선스 안내

[English](../../en/common/process/internal_components.md) · **한국어**

이 문서는 **저장소로 전달하는 소스**, **각 PC에서 준비할 실행 구성요소**, **개인 구축 후
공유할 파일**을 확인할 때 사용합니다. 설치 명령은 [설치 안내](internal_install_guide.md),
개인 변경을 유지하며 새 코드를 받는 방법은 [소스 갱신 안내](internal_update_guide.md#7-배포-소스-갱신과-개인-변경을-함께-유지하기)를
따르세요.

저장소에는 운영 코드·온톨로지 스키마·설정·초기 수집 목록·안내를 담습니다. 각 PC에서는
공식 원문을 받고, 파싱 결과와 DB를 직접 구축합니다. Python wheel(설치 패키지), 컨테이너
이미지와 모델 가중치도 각 PC에서 준비합니다. 첫 소량 검증의 미리보기에서 설치기가
[포함된 파일 목록과 내용을 자동으로 검사합니다](internal_install_guide.md#release-source-check).

공통 실행 규칙의 정본은 `AGENTS.md`입니다. `CLAUDE.md`는 별도 규칙 사본 대신
`@AGENTS.md`를 가져오는 작은 진입 파일이며, Codex는 `AGENTS.md`를 직접 읽습니다.
두 도구는 같은 `AGENTS.md` 규칙을 사용하며, 해당 규칙을 읽는 경로가 다릅니다.
이는 [Claude Code의 파일 import](https://code.claude.com/docs/en/memory#import-additional-files)를
사용하므로 Windows·WSL·압축 배포에서도 일반 파일로 전달할 수 있습니다.
규칙 변경은 `prepare_internal_release.py`의 정본 템플릿에 반영해 재생성합니다.
코드 공유 검사는 정본·진입 파일을 각각 생성 결과와 대조하고, `CLAUDE.md`에 규칙 본문을
다시 복사하거나 import를 바꾼 경우도 거절합니다. 사내 Claude Code에서는 `/memory`로
불러온 지침을 볼 수 있습니다. 확인이 어려우면 에이전트가 `AGENTS.md`를 직접 읽습니다.

### 안내와 실행 규칙의 편집 위치

| 바꿀 내용 | 수정할 위치 |
|---|---|
| `README.md`와 `README.ko.md`, `AGENTS.md`, `CLAUDE.md`, 한국어 색인 `docs/README.md` | [소스 선별기](../../../scripts/common/bootstrap/prepare_internal_release.py)의 `generated_files()` 템플릿 |
| 영어 색인·실행 규칙 번역 | `docs/en/README.md`와 `docs/en/reference/`의 `AGENTS.md`·`CLAUDE.md`를 직접 편집 |
| 설치·사용·갱신 등 개별 가이드 | `docs/common/process/`와 `docs/en/common/process/`에서 같은 이름의 문서를 함께 편집 |
| 기능별 스킬 | `.claude/skills/`의 `SKILL.md`와 `docs/en/reference/skills/`의 번역. 선별기가 Codex용 `.agents/skills/`에 실행용 사본을 생성 |
| 구축 단계·선행 조건·처리 범위 | `scripts/common/bootstrap/stages.yaml`과 해당 실행 코드 |
| 배포 파일 목록·SHA | 소스 선별기를 다시 실행해 생성한 `internal_release_manifest.json` |

템플릿을 수정한 뒤 새 후보를 생성하세요. 선별기는 한영 문서의 경로 대응을 검사합니다.
두 언어의 설명·명령·링크가 일치하는지는 편집한 문서에서 확인하세요.

따로 구축한 자료를 조회할 때는 `board_workspace.py`의 개인 설정에 실행용 코드 루트·Qdrant
주소·컬렉션 연결을 모읍니다. 이 도구는 범위와 등록 모델의 선언을 현재 DB 조회 결과와 구분하고,
구축본별 환경에서 순차 검색·본문 회수를 수행합니다. 설정과 조회 결과의 해석은
[사용자 매뉴얼](internal_user_manual.md#workspace-queries)을 따릅니다.

### WG별 기능을 수정할 때

실행 명령은 각 WG의 `phase-{N}` 진입점을 사용합니다. 날짜·수식 처리, CR 다운로드,
TS 본문 판독, 회의록 판독과 일부 증분 갱신은 `formal/common/phase-{N}`의 공통 구현을
호출합니다. 이메일의 KG·벡터 적재, 의미 앵커 후보, 분포 계산과 맥락 주입은
`email/common/phase-{N}`의 구현을
사용합니다. [정형 파이프라인 공용 도구](../../../scripts/tsg/RAN/formal/common/README.md)와
[이메일 공통 구현](../../tsg/RAN/email/README.md#wg별-진입점과-공통-구현)에서 공유하는
처리와 WG별 설정을 확인할 수 있습니다.

여러 WG에 같은 기능을 추가할 때는 공통 구현 한 곳을 수정하고, WG별 차이는 진입점의
설정이나 명시적 판정 함수에 반영하세요. 회의록의 초안 상태, 문서 선택과 CR 입력 형식처럼
WG마다 다른 조건은 해당 WG의 검사로 확인합니다. 이메일의 컬렉션·문서 번호 접두사·검사
기준도 각 WG에서 지정합니다. 임베딩 모델·DB를 쓰지 않는 회귀 검사를
먼저 순차 실행한 뒤, 데이터 경로나 적재 동작이 달라진 부분만 소량 구축으로 확인하세요.

Phase-10의 압축 해제 재개는 `scripts/common/common/archive_resume.py`를 공유합니다.
원본 ZIP과 기존 추출물의 같은 경로를 대조하며, 내용이 다른 파일은 보존하고 실패를
보고합니다. 누락 파일만 추가하므로 중단 후 재실행도 같은 검사 경로를 사용합니다.

## 구축 순서와 회귀 검사

CQ는 구축한 지식으로 답해야 할 검증 질문입니다. 단계별 CQ는 해당 입력·관계·조회 결과를
선언된 판정 조건과 대조합니다.

작은 업무 범위는 [설치 안내 5.2절](internal_install_guide.md#52-실제-업무용-구축-범위를-선택한다)의
`bounded` 경로에서 필요한 자료만 선택합니다. RAN1~5의 TS/TR은 규격마다 Release 하나를
정하며 여러 WG·TS/TR을 함께 선택할 수 있습니다. TDoc는 선택 회의의 기고문 KG·본문 VDB를
구축합니다. 다음 자료는 TDoc와 별도로, 유형마다 새 소스·데이터와 빈 독립 DB 환경에 구축합니다.

| 선택 자료 | 처리·검사 범위 |
|---|---|
| 최종 회의록(`meetings`) | 공식 TDoc 목록의 문서·회의·안건 메타데이터, 최종 회의록의 결정 그래프와 결정 본문 VDB |
| CR 팩(`--cr-pack WG:Release:HTTPS_URL`) | 선택 팩에서 해당 WG·Release의 실제 CR 표지 정보로 문서 KG를, 본문으로 VDB를 구축. TS 절의 수정·영향 관계, WorkItem·최종 판정은 해당 선행 근거를 갖춘 전체 구축에서 확인 |
| 이메일 메시지(`--mail-message WG:archive_code:msg_id`) | 선택 메시지의 본문·발신자·스레드 메타데이터와 메일 전용(E-only) KG·VDB. TDoc 그래프(D)는 빈 상태로 유지하며 부분 스레드의 맥락은 선택 메시지 범위에서 확인 |

제한 구축에서는 원래 파서·적재기를 사용하고, 선택 자료별 CQ로 KG·벡터와 로컬 검색 결과를
확인합니다. 최종 회의록·CR·메일에서는 저장된 벡터로 계산한 코사인 유사도 순위와
검색 결과를 대조합니다. 검색 관련성 평가는 별도입니다. 전체 WG 구축에서는 전체 자료와
선행 관계를 요구하는 기존 gate와 CQ를 사용합니다.
TDoc의 추가 회의는 [전용 추가 절차](internal_update_guide.md#14-회의tdoc-선택-구축에-다음-회의를-추가하기)를
따릅니다. TS/TR의 새 규격·Release와 회의록·CR·이메일의 새 선택 자료는 새 독립 환경에 구축합니다.
실행 명령과 자원 한도는 설치 안내 5.2절에서 확인합니다.

`stages.yaml`의 모든 단계는 `requires`로 선행 단계를 선언하거나,
`dependency_root`에 외부 입력·독립 인프라를 사용하는 이유를 적습니다.
실행기는 `--from`·`--until`로 구간을 고르기 전에 전체 선언과 순서를 검사합니다.
같은 파일의 `resource_catalog`는 실제 파일 경로·Neo4j 라벨과 관계·서비스의 정본이고,
`stage_io`는 각 단계가 읽고 쓰는 자원을 그 별칭으로 연결합니다. 모든 단계에 읽기·쓰기
선언이 필요하며 후속 단계가 읽는 데이터 산출물이 없으면 `no_output`에 이유를 적습니다.
설치 전에 준비하는 scope·seed·저장소 설정과 공식 다운로드 대상은 `external` 사유로 구분합니다.

기존 `inputs`·`outputs`의 파일 snapshot과 Qdrant `produces`·`consumes`도 같은 순서 검사에
합칩니다. 여러 WG·생성 단계를 포괄하는 집계 glob은 `snapshot_reads`에 실제 입력 묶음을
명시합니다. 선언을 지우거나 파일·KG·컬렉션을 읽는 단계를 생성 단계보다 앞으로 옮기면 검사가
실패합니다. `/**`는 생성 단계가 관리하는 파일 묶음이며 가능한 모든 파일의 존재를 뜻하지는
않습니다. 파일 내용·구조·참조와 DB 제약은 각 단계의 입력 계약과 structure·SHACL·CQ 검사가
확인합니다. 단계를 추가하거나 입출력을 바꿀 때는 실행 코드와 이 선언을 함께 고치세요.

Docker 이미지 재시도·오류 메시지의 자격증명 제거는 `infra/test_provision_neo4j_instance.py`,
TLS·회사 인증서는 `bootstrap/test_local_security.py`, Docker 접근과 소량 검증의 선행 조건은
`bootstrap/test_run_smoke.py`에서 검사합니다. 파일 수나 코드량 비율로 통과 여부를 판단하기보다
변경한 동작의 정상·실패 조건을 해당 검사에서 확인하세요.

설치한 Python으로 다음 명령을 실행하면 DB를 시작하거나 모델을 불러오지 않고
단계 순서와 소스 경계 검사를 확인할 수 있습니다. 저장소 루트에서 설치 Python의
절대 경로를 `PY`로 지정합니다. 아래는 CPU 설치 예시입니다. GPU 설치는 `.venv` 경로를 사용합니다.

```bash
PY="${PY:-$PWD/scripts/common/bootstrap/.venv-cpu/bin/python}"
"$PY" -B scripts/common/data-integrity/run_all_integrity_checks.py --release --list
"$PY" -B scripts/common/data-integrity/run_all_integrity_checks.py --release
```

`--release`는 선별한 합성 입력 기반 회귀 검사와 단계 순서 검사를 순차 실행합니다. manifest의
`files`와 `generated_files`를 모두 대조하고, 검사 전후 후보의 내용이 같을 때 결과를 기록합니다.
검사 실패·시간 초과·실행한 테스트 0건(전체 생략 포함)은 완료로 처리하지 않습니다. 매 검사 전 가용 메모리를
출력하며, 모델 로드·운영 DB 기동·원문 다운로드는 별도의 소량 구축에서 확인합니다.
검사 목록은 설치·공통 입출력·TS/CR 처리 경계·증분 갱신·이메일·기능 기획의 배포 이력·답변 감사로 구성합니다.
WG별 공통 구현의 날짜·역할·TS 파싱, CR 다운로드 재개, 회의록 판독과 이메일 E-1~E-5
회귀 검사도 이 프로필에 포함합니다. 회의 보고서의 여러 그림 파일·게시 실패 복구,
TDoc 한 건 선택, 답변용 카탈로그의 항목 추출도 합성 입력으로 검사합니다.
이메일 단계의 번호와 처리 범위는
[이메일 구축 안내](../../tsg/RAN/email/README.md)에서 확인합니다.
개인 원본을 대조하는 개발 회귀와 실제 토크나이저의 분할 품질 검사는 해당 입력을 준비한 뒤
별도로 실행합니다. `--list`에서 실행할 모듈과 테스트를 확인하세요.
코드를 수정하는 중에는 아래의 개별 회귀 검사로 확인하고, 새 배포 후보를 생성한 뒤 그 후보에서
`--release`로 파일 일치와 통합 검사를 확인합니다.

```bash
"$PY" -B scripts/common/bootstrap/check_input_stage_order.py
"$PY" -B scripts/common/data-integrity/test_check_stage_dataflow_order.py
"$PY" -B scripts/common/bootstrap/test_check_source_only_git.py
"$PY" -B -m unittest discover -s scripts/common/infra -p 'test_*.py'
```

<a id="document-assets"></a>

## 표·그림·수식의 저장과 활용

파서는 본문 검색에 쓸 텍스트와 원본 요소를 확인할 파일을 구분해 저장합니다. 표의 셀을
텍스트로 읽는 것, 그림 파일을 보관하는 것, 수식을 표시하는 것은 각각 다른 처리입니다.
현재 검색은 텍스트 임베딩을 사용하며, 아래 저장 범위에 맞춰 필요한 원본을 함께 확인합니다.

| 자료와 단계 | 저장하거나 검색에 사용하는 정보 | 원본과 대조할 때 확인할 것 |
|---|---|---|
| TS 구조 KG / TR 문서 KG | TS는 해당 WG 파서의 규격·판본·절 및 표·그림 식별정보·캡션, TR은 문서 번호·제목·Release 등의 문서 정보 | TS 구조 노드와 원본의 실제 표 셀·그림 내용을 구분합니다. 본문 검색은 후속 VDB 단계를 사용합니다. |
| TS·CR·TR VDB(Phase 7·8·9) | 표 셀과 판독 가능한 수식을 포함한 본문 텍스트. CR 본문은 삭제된 부분도 변경 표시와 함께 보존합니다. | 표의 텍스트 표현과 원래 배치를 구분하고, 이미지 안에만 있는 정보는 원본에서 확인합니다. |
| 회의 보고서 Phase 2 | 표 HTML, 그림 파일·캡션 등 WG별 추출 결과. RAN1·RAN2·RAN4는 변환 가능한 수식의 LaTeX도 생성합니다. | RAN3·RAN5 보고서의 수식 자리는 `[EQUATION]` 자리표시자와 원본으로 확인합니다. 차트 XML·도형 XML은 원본과 함께 읽을 자료이며 독립된 렌더링 결과와 구분합니다. |
| TDoc Phase 6 | 본문 청크, 표 HTML과 색인, 그림 파일과 색인, 보강 단계의 수식 목록 | 검색 hit의 문서·회의 식별자로 로컬 문서 폴더를 찾고, 아래 색인에서 필요한 파일을 선택합니다. |
| 이메일 | 선택 메일은 본문과 첨부 링크를 저장합니다. 전체 수집에서 받은 첨부 파일은 원본으로 따로 보관합니다. | 선택 구축은 첨부 파일을 다운로드하지 않습니다. 그림·표 내용은 해당 첨부 원본을 확인합니다. |

TDoc의 파일 위치는 `vectordb/parsed/tdocs/<WG>/<meetingId>/<tdocNumber>/`입니다.
`figures/index.json`의 `filePath`·`moreFilePaths`는 `figures/`를 기준으로,
`tables/index.json`의 `filePath`는 `tables/`를 기준으로 읽습니다. `equations.json`에서는
수식의 `source`·`text`·`latex`·`context`를 함께 확인합니다. 일부 수식의 `mathml` 필드는
원래 OMML을 감싼 저장 표현이므로 MathML 변환 결과로 해석하지 않습니다.

`common/document_assets.py`는 실제 hit의 문서 식별자로 이 색인과 로컬 원본 경로를
확인하는 읽기 전용 모듈입니다. `board_fetch_chunks.py --assets` 또는 여러 구축본을 위한
`board_workspace.py fetch --assets`에서 사용합니다. 문서 단위 위치·파일 해시·JSON 위치를
반환하며, 추출이나 그림 해석은 해당 원본과 처리 도구에서 수행합니다.

본문의 수식은 검색을 위해 아래첨자·분수 등을 선형 텍스트로 읽기도 합니다. 이 표현과
원래 수식의 조판을 구분하세요. 보고서의 LaTeX 표시 변환도 지원하는 구문을 텍스트로 바꾸는
기능이며, 해석하지 못한 명령은 원문을 유지합니다. 일반 그림의 시각적 의미나 스캔 이미지의
글자를 분석할 때는 원본 파일을 읽을 수 있는 승인된 도구를 별도로 연결해야 합니다.

### 업무에 맞춰 추출 시점 정하기

| 방식 | 활용하기 좋은 경우 | 구성 방법 |
|---|---|---|
| 미리 파싱 | 같은 자료를 반복 조회하거나 표·수식까지 일괄 검사할 때 | 필요한 문서 범위를 정하고 파싱·보강 결과와 원본을 함께 보관합니다. |
| 필요할 때 원본 확인·추출 | 가끔 보는 그림이나 큰 첨부 파일을 확인할 때 | 먼저 텍스트 검색과 KG로 문서·절·판본을 찾고, 해당 원본 요소만 추가로 읽습니다. |
| 혼합 | 본문 검색을 빠르게 유지하면서 세부 요소도 정확히 확인할 때 | 본문·캡션·식별정보를 먼저 구축하고, 부족한 표·그림·수식은 해당 원본에서 보충합니다. 반복되는 보충 처리는 별도 캐시로 확장할 수 있습니다. |

현재 구조에서는 혼합 방식을 본문 검색과 연결하기 쉽습니다. SPECTRA 답변은 기존 검색·KG
조회 절차를 유지하고, 원본 확인을 추가 근거로 기록합니다. 원본을 직접 읽은 내용만으로
파이프라인을 실행한 답변을 대신하지 않습니다. 반복 추출 캐시를 개발할 때는 문서·판본·원본
SHA-256·객체 위치·파서 구현 식별정보를 키로 삼고, 원본이나 파서가 바뀌면 다시 추출하세요.
이 캐시 설계는 개인 확장 방법이며 현재 검색의 자동 캐시 설정과 구분합니다.

실제 검색과 원본 확인 순서는
[사용자 매뉴얼](internal_user_manual.md#source-assets)을 따릅니다.

## 각 PC에서 준비할 구성요소

아래 표에서 고정 판본과 출처를 확인하세요. 이미지 **digest**는 특정 컨테이너 이미지의 내용을,
모델 **revision**은 사용할 모델 파일의 판본을 가리킵니다.

| 구성 | 고정 입력 | 출처와 라이선스 |
|---|---|---|
| Neo4j Community | 5.26.0, 이미지 digest는 `images.lock.json` | [해당 버전 GPL v3 원문](https://raw.githubusercontent.com/neo4j/neo4j/5.26.0/LICENSE.txt) |
| APOC Core | 5.26.0, JAR SHA-256 | [해당 버전 Apache 2.0 원문](https://raw.githubusercontent.com/neo4j/apoc/5.26.0/LICENSE) |
| Qdrant | v1.16.3, 이미지 digest | [해당 버전 Apache 2.0 원문](https://raw.githubusercontent.com/qdrant/qdrant/v1.16.3/LICENSE) |
| BAAI/bge-m3 | revision `5617a9f61b028005a4858fdac845db406aefb181`, 필수 10파일의 실제 내용 해시 | [고정 revision 모델 카드의 MIT 표기](https://huggingface.co/BAAI/bge-m3/raw/5617a9f61b028005a4858fdac845db406aefb181/README.md) |
| Python 패키지 | bootstrap `requirements.txt`, CPU torch의 URL·SHA는 `python_profiles.py`, 설치 pip 26.2.2 | 공통 고정 판본을 공유하고 CPU/GPU 환경을 분리. CPU torch는 PyTorch 공식 CPU index의 고정 휠, 나머지는 PyPI 또는 회사가 지정한 저장소에서 설치. 판본·라이선스는 설치 메타데이터로 기록 |
| OS 도구 | Ubuntu 22.04의 LibreOffice·pandoc·aria2·p7zip·libarchive | Ubuntu 패키지 저장소의 각 패키지 고지와 설치 판본을 기록 |
| Docker·작업 에이전트 | 승인된 Docker Desktop 또는 WSL2 Ubuntu Engine·Compose V2, 현재 사용하는 승인 에이전트와 회사 계정. 별도 CLI는 자동 위임 시 선택 | [설치 안내 2.2절](internal_install_guide.md#22-docker를-연결한다)의 경로 선택과 해당 구성요소의 공급자 고지·사내 사용 설정을 적용 |
| 3GPP·ETSI 자료 | 공식 목록·원문 URL·UTC·SHA·다운로드/변환 기록 | [3GPP 공식 파일](https://www.3gpp.org/ftp/)과 [ETSI 목록](https://list.etsi.org/)에서 직접 수신 |

이미지·APOC 식별정보는 [images.lock.json](../../../scripts/common/infra/images.lock.json),
모델 식별정보는 [local_model.py](../../../scripts/common/common/local_model.py)를 기준으로 확인하세요.
자료와 파싱 결과의 연결 방법은 [온톨로지 안내](internal_ontology_guide.md),
패키지·회사 인증서(CA)·프록시 설정은 [설치 안내](internal_install_guide.md)를 따르세요.

## 설치한 패키지를 기록하기

설치 후 현재 작업 루트에서 다음 명령을 실행하세요. inventory는 실제 설치된 패키지의 목록입니다.
`PY`는 설치 안내에서 지정한 절대 경로를 유지합니다. 소량 검증의 실행용 코드 폴더에서도
설치 배포본의 Python을 사용하세요. 아래 예시는 설치 배포본 루트에서 CPU 프로필로 설치한 경우입니다.
GPU 프로필은 경로를 `.venv/bin/python`으로 바꿉니다.

```bash
PY="${PY:-$PWD/scripts/common/bootstrap/.venv-cpu/bin/python}"
"$PY" scripts/common/bootstrap/collect_python_inventory.py \
  --output logs/common/bootstrap/python-package-inventory.json
```

출력 파일에는 배포 이름·판본·`License-Expression`·라이선스 분류·고지 파일 이름을 기록합니다.
다운로드 계획과 실제 설치 목록을 구분하여 보관하세요.

자신의 PC에 설치된 패키지 수·판본은 위 inventory 출력으로 확인하고,
원문·모델 수신과 구축 결과는 해당 단계의 실행 기록으로 확인합니다.
[배포 점검 안내](internal_deployment_readiness.md#새-가상환경의-설치통합-검증)에 따라
새 가상환경 설치·로컬 인코딩·소량 구축을 점검합니다.

<a id="소스와-원천의-고지-확인하기"></a>

## 코드와 자료의 라이선스 확인하기

프로젝트의 적용 범위와 조건은 [LICENSE](../../../LICENSE)의 구성요소별 고지에서
확인합니다. 운영 코드의 사내 수정·공유 범위는
배포 책임자가 권리 소유자와 정해 함께 고지해야 합니다. 이 문서는 구성 안내이며 별도의
오픈소스 라이선스나 법률 검토를 대신하지 않습니다. 사내 실행 코드에 관한 문의는
[설치 안내 10절](internal_install_guide.md#10-문제를-만났을-때)에 따라 정리해 배포 담당자가
지정한 승인 채널로 전달하세요.

다운로드한 표준 원문의 저작자·출처·적용 고지는 원문과 함께 보관하세요. 각 구성요소의
라이선스와 회사 승인 CLI의 사용 조건도 각각 적용합니다. PyTorch가 의존하는 CUDA
구성요소에는 공급자별 고지가 적용됩니다.
[NVIDIA CUDA 고지](https://docs.nvidia.com/cuda/eula/index.html)와
[cuSPARSELt 배포 고지](https://pypi.org/project/nvidia-cusparselt-cu13/0.8.0/)를 함께 확인합니다.
메타데이터의 라이선스 필드가 빈 경우에는 해당 배포의 공식 고지를 대조합니다.

## 개인 구축본에서 코드만 공유하기

개인 원문·파싱 결과·DB·임베딩·업무 질문·생성 답변·기획·검토 기록은 로컬에서 관리하세요.
공유할 새 기능의 코드·스키마·수동 규칙은 해당 운영 디렉토리에 두고 내용과 출처를 검토합니다.
`.gitignore`는 기본 입력·산출 경로와 개인 사례·파생 어휘·모델·백업을 추가 대상에서 제외합니다.
이미 추적 중인 파일의 수정과 `git add -f`는 이 규칙을 우회할 수 있으므로 별도로 확인하세요.

커밋할 파일의 경로를 명시해 스테이징(커밋 대기 목록에 추가)한 뒤 다음 검사를 실행하세요.
검사는 커밋 예정 내용을 보관하는 Git index를 읽으며, 파일 삭제·다운로드·DB 변경·원격 전송을
수행하지 않습니다. `PY`는 위에서 지정한 설치 Python을 사용합니다.

```bash
"$PY" -B scripts/common/bootstrap/check_source_only_git.py --staged
git diff --cached --stat
git diff --cached
```

`--staged`는 커밋 대기 중인 추가·수정 파일을, `--tracked`는 현재 index 전체를 검사합니다.
한영 문서 경로의 대응 여부는 두 모드 모두 index 전체를 기준으로 확인합니다.
`empty`는 검사 대상이 0개라는 뜻입니다. 경고가 있다면 출력된 경로·종류·줄을 확인하세요.
검사는 발견한 인증 값 자체를 출력하지 않습니다.

도구는 배포 경로, 빈 검토 양식, 명확한 인증정보 패턴과 고정 런타임 메타데이터를 점검합니다.
업무 내용·원문 인용의 공유 여부는 `git diff --cached`로 직접 함께 검토하세요. 개인 피드백으로
바뀐 반복 개선(flywheel) 통계와 기록은 로컬에 보관하며, 공통 교훈으로 공유할 때에는 내용 검토와
소스 선별을 거칩니다.

승인 에이전트가 외부 모델을 쓰면 조회한 근거·질문이 해당 서비스로 전달될 수 있습니다.
회사에서 승인한 모델·계정·전송 범위로 실행하고, 임베딩은 등록된 로컬 모델을 사용합니다.
