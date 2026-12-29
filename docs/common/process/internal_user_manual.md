# SPECTRA 사용자 매뉴얼

구축한 자료에서 **근거를 찾고, 질문에 답하고, 기능을 기획하거나 보고서를 만드는 방법**을
안내합니다. 처음 설치한다면 [시작 안내](internal_agent_workflow.md)와 [설치 안내](internal_install_guide.md)를 따르세요.

<a id="first-question"></a>

**소량 검증을 마쳤다면 현재 Claude Code 또는 Codex 대화에 질문 하나만 보내세요.**
업무 질문을 바로 쓰거나 아래 예시로 시작할 수 있습니다.

> TS 38.211에서 PUSCH의 물리 자원 매핑을 어떻게 정의하나요? 지금 있는 자료에서 판본과 근거 조항을 찾아 설명해 주세요.

에이전트가 먼저 보유한 규격 판본·회의와 원문을 확인합니다. 자료가 충분하면 해당 근거로 답합니다.
자료가 더 필요하면 받을 자료와 자원 한도를 함께 정한 뒤 **업무용 DB에 필요한 범위만 구축**합니다.
[설치 위치](internal_install_guide.md#installation-target)는 개인 PC(`--target pc`) 또는
실제로 작업할 서버(`--target server`)입니다. 에이전트에게는 어느 환경을 쓸지 알려주면 됩니다.

| 알고 싶은 내용 | 먼저 확인할 자료 |
|---|---|
| 규격에서 정한 동작 | [TS 한 규격과 Release 하나](internal_install_guide.md#bounded-specs)를 고르고, 받은 문서의 실제 판본을 확인합니다. |
| 특정 회의에서 내린 결정 | 해당 회의의 [최종 회의록](internal_install_guide.md#bounded-reports)을 확인합니다. |
| 회의에서 제안한 내용 | [기고문(TDoc) 목록](internal_install_guide.md#bounded-tdocs)에서 건수와 자원 한도를 먼저 확인합니다. 본문을 받기로 하면 선택한 회의 폴더의 기고문 전체를 처리합니다. |

아래 절차는 에이전트가 수행하거나 직접 실행할 때 참고할 수 있습니다.

| 하고 싶은 일 | 읽을 절 |
|---|---|
| 현재 데이터와 DB 연결 확인 | 1~2절 |
| 관련 원문을 직접 검색하고 읽기 | 3절 |
| 따로 구축한 작은 자료 묶음을 함께 검색 | 3절의 [여러 구축본 조회](#workspace-queries) |
| 검색에서 찾은 표·그림·수식을 원본과 대조 | 3절의 [원본 요소 확인](#source-assets) |
| 첫 질문을 승인 에이전트에 맡기고 답변 확인 | 4~6절 |
| 기능 구현 기획 시작 | 7절 |
| 회의·기술 분석 보고서 시작 | 8절 |
| 오류 해결과 자신의 PC에서 최종 확인 | 9~10절 |

명령은 WSL2 또는 Linux Ubuntu의 Bash에서 **현재 데이터와 `.env`가 있는 실행용 코드 폴더**를 기준으로 실행합니다.
소량 검증을 마쳤다면 설치 안내 5.1절에 따라 `result.json`의
`source_only_work_root`를 기준으로 실행하고, 설치한 배포본의 절대 Python 경로 `PY`를
유지하세요. 자세한 준비는 2절에서 확인합니다.

예시는 RAN1 TS 자료가 있는 환경을 기준으로 합니다. WG는 관심 분야이고 실제로 받을 자료는
[설치 안내 5.2절](internal_install_guide.md#52-실제-업무용-구축-범위를-선택한다)에서 선택합니다.
TS/TR은 `--document WG:종류:규격:Release`로 여러 WG·자료 종류를 함께 선택하고 규격마다
Release 한 개를 정합니다. 회의 TDoc는 별도 실행에서 회의 번호 범위나 정확한 폴더를 지정해
본문·그래프·벡터를 구축합니다. 최종 회의록은 회의 조건으로, CR은 공식 팩·WG·Release로,
이메일은 정확한 메시지 ID로 선택합니다. TDoc·회의록·CR·이메일은 자료 종류별 별도 빈 DB에서
시작하고 선택한 원문·KG·VDB의 검사를 수행합니다. 전체 자료의 연결·영향·최종 판정은 선행
입력과 전체 검사를 갖춰 확인합니다. 고정 소량 검증에는
회의·기고문·CR·TR·메일의 대표 입력도 포함됩니다. 회의 결정이나 보고서까지 분석하려면 실제 필요한
자료와 검토 입력을 추가로 확인하세요. 기고문에 참조된 다른 규격·회의는 자동 수집 범위에 포함되지 않습니다.
메일 기간 등 지원되지 않는 작은 범위는 필요한 처리 경로를 검토하고 전체 WG 수집으로 대신하지 않습니다.
질문과 기능 이름은 사용 예시입니다.
답변·검색 건수·검사 결과는 자신의 실제 실행에서 확인합니다.

## 1. 무엇을 어디에서 처리하는가

| 구성 | 역할 | 사용자가 확인할 것 |
|---|---|---|
| 원문·파싱 파일 | 내려받은 판본과 추출된 본문을 보관 | 자신이 선택한 WG·회의·release와 원문 출처 |
| Neo4j Knowledge Graph(KG) | 회의·기고문·회사·표준·절 사이의 식별정보와 관계 조회 | 연결뿐 아니라 필요한 노드·관계의 실제 적재 |
| Qdrant Vector DB(VDB) | 본문을 의미로 검색 | 필요한 컬렉션의 존재와 포인트, 검색된 본문 |
| 등록한 로컬 임베딩 모델(기본 bge-m3) | 적재 본문과 질의를 같은 임베딩 공간에 놓음 | 고정 모델 파일 검증과 해당 컬렉션의 모델·처리 규칙 선언 |
| 사내 승인 에이전트 | 근거를 읽고 답변·기획·보고서의 판단과 문장을 작성 | 회사 인증, 필요한 도구, 감사와 독립 검토 |

KG(지식 그래프)는 자료의 구조·관계를, VDB(벡터 DB)는 관련 본문 검색을 담당합니다.
임베딩 모델은 본문과 질의를 검색용 벡터로 바꿉니다. 승인 에이전트는 찾은 근거를 읽고
판단과 문장을 작성합니다. 따라서 DB 연결, 검색된 본문, 최종 답변의 근거를 차례로 확인합니다.

질문·기획·보고서는 현재 열린 회사 승인 에이전트 대화에서 진행할 수 있습니다. 별도 CLI 자동 위임을
선택한 경우에는 해당 CLI의 계정·서비스 제공자(provider)·통신 경로에 회사 설정을 적용합니다.

첫 사용은 기본 모델과 원래 컬렉션으로 진행합니다. 다른 로컬 모델의 비교·전환은
[임베딩 안내](internal_embedding_guide.md)의 모델 프로필·별도 컬렉션 검증·검색 연결을 따릅니다.
현재 기능이 조회하는 컬렉션과 질의 인코더를 함께 확인한 뒤 적용합니다.

## 2. 설치 환경과 구축 범위 확인

### 소량 검증을 마친 경우

[설치 안내 5.1절](internal_install_guide.md#51-대표-자료로-소량-구축을-검증한다)에 따라
`source_only_work_root`에서 설치한 배포본의 **절대 Python 경로 `PY`**를 사용합니다.
아래 명령은 사용자 터미널의 전용 하위 셸이나 에이전트의 일회성 명령 예제로 실행할 수 있습니다.
검증 Neo4j 계정·비밀번호는 **해당 실행의 `<실행폴더>/source/.env`**에 있습니다.
설치 안내의 실행 명령이 이전 DB 환경변수를 분리해 이 파일의 설정을 사용합니다.

입력 범위는 이 실행용 코드 폴더의 `.smoke-work.json`, `.smoke-feature-scope.json`과
`scripts/common/bootstrap/config/smoke_manifest.json`으로 확인합니다. `result.json`의
종료 코드·입력 SHA·DB 식별정보를 대조한 뒤 아래 KG·VDB 조회와 3절로 진행하세요.

### 업무용 범위를 구축한 경우

아래 범위·환경 점검은 `prepare_scope.py`로 업무 범위를 준비한 저장소에서 실행합니다.
`PY`는 설치할 때 지정한 Python의 절대 경로를 유지합니다. 새 셸에서 아직 지정하지 않았다면
**설치한 배포본의 루트**에서 설치 프로필에 맞게 지정하세요. CPU는 `.venv-cpu`, GPU는
`.venv`를 사용합니다.

```bash
PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python" # CPU 프로필
# GPU 프로필로 설치했다면 위 명령 대신 다음 명령을 사용합니다.
# PY="$PWD/scripts/common/bootstrap/.venv/bin/python"
```

```bash
test -f scripts/common/bootstrap/install.sh
: "${PY:?설치한 Python의 절대 경로를 먼저 지정하세요}"
test -x "$PY" || { echo "설치한 Python 경로를 확인하세요: $PY" >&2; exit 1; }
"$PY" --version
"$PY" scripts/common/bootstrap/prepare_scope.py --show
"$PY" scripts/common/bootstrap/doctor.py --no-network
```

**결과 확인:** 첫 명령이 실패하면 저장소 루트로 이동하세요. Python 파일이 없으면
설치 안내에서 가상환경 준비를 먼저 마칩니다. `prepare_scope.py --show`에 나온 WG와
회의 범위가 자신의 구축 범위인지 확인합니다. 제한 TS/TR 구축이면 `bounded` 모드와 각 자료의
WG·종류·규격·Release를 대조합니다. 제한 TDoc이면 실제 선택된 회의 폴더와 추가 회의 기록을 확인합니다.
새 자료가 필요할 때는 추가 입력과 자원 한도를 정하고 별도 범위를 계획합니다.

최초 구축의 RAN·회의 선택과 자료 유형별 적용 범위는
[설치 안내 5.2절](internal_install_guide.md#52-실제-업무용-구축-범위를-선택한다)을 따릅니다.
제한 TDoc DB에는 [선택 회의 추가 절차](internal_update_guide.md#14-회의tdoc-선택-구축에-다음-회의를-추가하기)로,
전체 업무 구축본에는 [Phase-10 회의 갱신 절차](internal_update_guide.md#2-회의-자료-갱신)로 회의를 추가합니다.

bootstrap 실행 시 생성되는 상태 파일은 `logs/common/bootstrap/state.json`이며, 단계별 출력은 `logs/common/bootstrap/steps/`에 저장됩니다.
실행한 단계·종료 코드와 gate/CQ 결과를 함께 확인하세요. gate는 단계별 진행 검사이며, CQ는 구축한 지식으로 답해야 할 검증 질문입니다.

`doctor --no-network`는 외부 사이트 접속을 생략하고 패키지·도구·자격증명 존재·고정 모델
파일 등을 검사합니다. 모델 파일 해시도 읽으므로 단순 포트 점검보다 작업량이 큽니다.

| doctor 결과 | 다음 행동 |
|---|---|
| `FAIL` | 표시된 원인을 해결한 뒤 다시 확인합니다 |
| `WARN` | CPU 실행·디스크·포트 등 표시된 조건을 읽습니다. 이미 구축한 서비스가 포트를 사용 중이면 아래 조회로 서비스와 데이터를 확인합니다 |

구축 완료는 doctor 결과에 더해 실제 단계 상태와 원래 CQ 결과로 확인합니다.

### KG 조회

RAN1 연결과 실제 적재 항목을 확인합니다. 다음 명령은 `.env`의 비밀번호를 표시하지 않고
읽기 전용으로 회의 목록과 절 식별자를 각각 다섯 건까지 조회합니다.

```bash
"$PY" -B - <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd() / "scripts/common"))
from common import axis, credentials
from neo4j import GraphDatabase, READ_ACCESS

with GraphDatabase.driver(axis.bolt_uri("RAN1"), auth=credentials.neo4j_auth()) as driver:
    driver.verify_connectivity()
    with driver.session(default_access_mode=READ_ACCESS) as session:
        rows = session.run("""
            MATCH (m:Meeting)
            RETURN m.meetingNumber AS meeting
            ORDER BY m.meetingNumberInt DESC LIMIT 5
        """).data()
        sections = session.run("""
            MATCH (s:Section)
            RETURN s.sectionId AS section
            ORDER BY s.sectionId LIMIT 5
        """).data()
    print({"wg": "RAN1", "connection": "ok", "meetings": rows, "sections": sections})
PY
```

**결과 확인:** 기본 소량 검증을 완료했다면 지정 회의 `RAN1#115`의 Meeting과 TS 38.211의 절을 확인합니다.
`meetings`·`sections`의 실제 식별자를 `result.json`의 단계별 KG·검색 결과와 대조하세요.
회의 데이터를 구축한 업무 범위에서는 완료한 단계와 회의 목록을 대조합니다.

### VDB 조회

```bash
curl --noproxy localhost,127.0.0.1 --fail --silent --show-error http://localhost:6333/collections
curl --noproxy localhost,127.0.0.1 --fail --silent --show-error http://localhost:6333/collections/ran1_ts_sections
```

**결과 확인:** 두 번째 응답에서 컬렉션과 `points_count`를 읽습니다. 컬렉션은 같은 처리
규칙의 벡터와 본문을 묶어 저장하는 단위이며, `ran1_ts_sections`는 RAN1 TS 절 컬렉션입니다.
해당 WG의 벡터 단계를 먼저 완료한 뒤 조회하세요. 다른 WG는
[온톨로지·데이터 안내](internal_ontology_guide.md)와 실제 컬렉션 목록에서 대상을 고릅니다.

## 3. 첫 의미검색과 전체 본문 읽기

먼저 관련 구간을 찾고, 반환된 식별자로 본문을 가져와 읽습니다. 여기서는 검색 도구를
직접 연습합니다. 정식 답변은 4~6절의 작업팩과 해당 규칙 전체에 따라 진행하세요.

**준비:** 아래 `manual_search`는 이 PC에서 새로 만드는 실행 폴더입니다.
예제를 반복할 때는 새 폴더 이름을 사용하고 모든 명령의 경로를 함께 바꾸세요.
검색 요청 한 건을 probe, 반환된 검색 항목을 hit, 본문을 나눈 검색 단위를 chunk라고 부릅니다.

```bash
mkdir -p logs/capability/answer/manual_search
cat > logs/capability/answer/manual_search/probes.json <<'JSON'
[
  {"name":"pusch_mapping", "collection":"ran1_ts_sections",
   "query":"PUSCH physical resource mapping", "spec_filter":"38.211", "top":5},
  {"name":"pusch_resource_elements", "collection":"ran1_ts_sections",
   "query":"Mapping PUSCH symbols to resource elements", "spec_filter":"38.211", "top":5}
]
JSON
"$PY" -B scripts/capability/answer/answer_pipeline/board_semantic_probe.py \
  --probes logs/capability/answer/manual_search/probes.json \
  --out logs/capability/answer/manual_search/probe_results.json
```

**검색 결과 확인:** `name`·`collection`·`hit_count`와 각 hit의
`chunkId`·`score`·`spec`·`section`을 읽습니다. `text_head`는 본문 앞 280자까지이므로
아래 명령으로 본문을 가져옵니다. 유사도 점수는 후보를 고르는 데 쓰고, 규범적 정확성은
원문을 읽어 판단하세요. 검색 0건은 해당 조건의 결과로 기록합니다.

주 TS·TR 컬렉션은 기본으로 각 구축 환경의 대표 본문을 검색합니다. 선택 구축에서는 고른
판본이 대표 본문이며, `latest_body`는 이 본문 층을 조회하는 정책 이름입니다. 특정 Release가 필요한 probe에는
`"release_filter":"Rel-16"`처럼 지정합니다. 해당 Release를 포함하는 본문을 가져오며,
`release_policy`와 hit별 `specReleases`·`isLatest`·`releaseAware`에서 실제 판본 범위를 확인합니다.

선택 구축의 검색·답변은 그 환경에 실제 적재한 자료를 근거로 합니다. 전체 구축과 비교할 때는
`spec_filter`·`release_filter`, 질문·모델·검색 설정을 맞추고 실제 hit와 인용 절을 대조합니다.
부분 corpus와 전체 corpus의 후보 집합 차이는 검색 순위와 답변의 근거 범위에 영향을 줄 수 있습니다.

TR은 `collection`에 자신이 구축한 `ranN_tr_sections`를, `spec_filter`에 TR 번호를 지정합니다.
기본 검색은 다른 절을 참조하라는 문장만 있는 결과를 구분해 실제 설명 본문을 찾습니다.
참조 문장 자체를 조사하려면 probe에 `"include_references":true`를 추가하세요.
결과의 `evidence_kind`와 `reference_targets`에서 본문·참조문 구분과 대상 절을 확인할 수 있습니다.

다음 명령은 **실제로 반환된 첫 hit**의 식별자로 본문 조회 입력을 만듭니다. hit가 없으면 종료하므로, 가상의 chunkId를 보충하지 않습니다.

```bash
"$PY" -B - <<'PY' &&
import json
from pathlib import Path
p = Path("logs/capability/answer/manual_search")
results = json.loads((p / "probe_results.json").read_text())
items = [{"collection": probe["collection"], "chunkId": hit["chunkId"]}
         for probe in results for hit in probe.get("hits", []) if hit.get("chunkId")]
if not items:
    raise SystemExit("검색 결과 0건: 컬렉션 내용·spec 필터·검색어를 확인하세요")
(p / "fetch_spec.json").write_text(json.dumps(items[:1], ensure_ascii=False, indent=2))
PY
"$PY" -B scripts/capability/answer/answer_pipeline/board_fetch_chunks.py \
  --spec logs/capability/answer/manual_search/fetch_spec.json \
  --out logs/capability/answer/manual_search/chunks.json
```

**본문 확인:** `chunks.json`의 `text`를 끝까지 읽고 규격·절·Release가 질문에 맞는지
확인하세요. `text: null` 또는 `MISS`는 본문을 가져오지 못한 상태입니다. 조회 자체에 오류가 없으면
본문을 가져오지 못한 항목이 있어도 종료 코드 0을 반환하므로 파일 내용까지 확인합니다.

정식 답변에서는 채택·기각한 hit의 처리 이유, 목차를 통한 관련 절 점검(ToC sweep),
KG 조회와 외부 원문 확인도 조회 기록(`retrieval_log.json`)에 남깁니다.

`provenance.infra`는 새 probe 결과에 담긴 임베딩 모델·판본을 보존합니다. 구형 결과에 모델
정보가 없으면 현재 컬렉션 레지스트리의 선언을 기록하고, 과거 실행 모델은 확인되지 않았음을
`embedding_profiles`의 `source`에 표시합니다. Neo4j 접속 설정도 함께 기록합니다.
Neo4j 주소는 환경변수의 `NEO4J_URI`·`NEO4J_BOLT`를 먼저 확인하고, 없으면 현재 실행용 코드 폴더의
`.env`에 명시한 값을 읽습니다. smoke는 해당 실행의 `source/.env`를 사용합니다.
업무용 DB는 선택한 WG의 실제 주소를 명시하세요. 이 주소는 접속 설정의 기록이므로 실제
KG 조회 여부는 별도의 질의·결과 기록으로 확인합니다. 여러 임베딩 모델을 사용하는 검색은
컬렉션별 모델 정보를 함께 확인합니다. 다음은 `provenance.infra`의 일부 필드를 보여주는
예시입니다. 주소는 실제 실행 대상, 모델은 해당 probe에 기록된 값으로 확인하세요.

```json
{
  "qdrant": "http://localhost:6333",
  "neo4j": "bolt://localhost:7687",
  "embedding_model": "BAAI/bge-m3",
  "embedding_profiles": {
    "ran1_ts_sections": [
      {"model": "BAAI/bge-m3", "source": "probe_result"}
    ]
  }
}
```

<a id="workspace-queries"></a>

### 여러 작은 구축본을 함께 조회하기

TS/TR, 회의 TDoc, 이메일을 별도 환경에 구축했다면 `board_workspace.py`에서 조회 대상을
한 파일에 지정할 수 있습니다. 각 구축본의 코드·데이터 루트, 접속할 Qdrant 주소, 실제
컬렉션 이름을 기록합니다. 아래 예시의 경로와 주소는 자신의 값으로 바꾸세요. 두 주소는
이미 접근 가능한 독립 서비스의 HTTP 포트를 가리킵니다. 예시는 두 번째 서비스의 HTTP 포트를 `16333`에
연결한 경우입니다. 조회 도구는 서비스를 기동하거나 설정을 바꾸지 않습니다.

설정은 개인 실행 파일이므로 Git에서 제외하는 `logs/` 아래에 둡니다.

```json
{
  "schema": 1,
  "workspaces": [
    {
      "id": "specs",
      "root": "/absolute/path/to/spec-work-root",
      "qdrant": "http://localhost:6333",
      "collections": {"ran1_ts_sections": "ran1_ts_sections"}
    },
    {
      "id": "meetings",
      "root": "/absolute/path/to/meeting-work-root",
      "qdrant": "http://localhost:16333",
      "collections": {"ran1_tdoc_chunks": "ran1_tdoc_chunks"}
    }
  ]
}
```

`logs/common/workspaces.json`으로 저장한 뒤 조회합니다. `collections`의 왼쪽은 자료 유형을
나타내는 논리 이름이고 오른쪽은 해당 Qdrant의 실제 이름입니다. 새 모델로 만든 컬렉션을
연결할 때도 이 표를 사용하며, 실제 이름은 **해당 구축본의 임베딩 레지스트리에 등록**해야 합니다.
TS/TR은 실제 이름에도 `_ts_sections`·`_tr_sections` 접미사를 유지합니다.

```bash
"$PY" -B scripts/capability/answer/answer_pipeline/board_workspace.py inventory \
  --config logs/common/workspaces.json
"$PY" -B scripts/capability/answer/answer_pipeline/board_workspace.py search \
  --config logs/common/workspaces.json --profile cpu \
  --query 'PUSCH physical resource mapping' --top 5
```

`inventory`는 저장된 범위·manifest의 경로와 SHA, 등록 모델의 선언, 현재 Qdrant의
포인트 수·벡터 설정을 구분해 보여줍니다. `declared`는 로컬 선언, `observed`는 조회한 값이며,
`unconfirmed`는 확인 근거가 없는 상태입니다. `complete`는 요청한 조회의 완료 여부입니다.
구축 전체의 완료·CQ 통과나 저장 벡터의 실제 생성 모델은 해당 구축 실행 기록으로 확인합니다.

`search`는 구축본별 설치 Python과 등록 모델을 사용해 컬렉션을 하나씩 검색합니다.
`--profile cpu`는 각 구축본에 CPU 환경을 준비한 경우의 예시입니다. 필요한 모델 파일도
해당 환경에 미리 준비합니다. 검색 중 모델을 내려받지는 않습니다. 결과는 구축본·컬렉션별로
묶으며 서로 다른 모델의 유사도 점수를 합산해 전체 순위로 만들지 않습니다. TS/TR만 조회하는
설정에는 `--spec 38.211 --release Rel-19` 같은 조건을 추가할 수 있습니다.

본문은 실제 hit의 `workspace_id`·`chunkId`와 그 결과 묶음의 `logical_collection`으로 회수합니다.
다음 명령의 `실제_chunkId`를 검색 결과로 바꾸세요. `--assets`는 다음 절의 원본 요소 위치도
함께 확인합니다. 원본 요소 확인이 일부 실패해도 회수한 `chunk` 본문은 결과에서 읽을 수 있습니다.

```bash
"$PY" -B scripts/capability/answer/answer_pipeline/board_workspace.py fetch \
  --config logs/common/workspaces.json --workspace meetings \
  --collection ran1_tdoc_chunks --chunk-id '실제_chunkId' --assets
```

본문 식별에는 구축본·실제 컬렉션·chunkId를 함께 사용합니다. 접속·모델·범위 확인 오류는
검색 0건과 구분하고, 일부 조회가 실패하면 `complete: false`와 종료 코드 1을 반환합니다.
기존 정식 답변의 `retrieval_log.json`은 구축본마다 따로 작성합니다. 이 도구의 합친 결과를
기존 조회 기록 형식으로 그대로 넘기는 대신 각 원문·KG 조회와 판본을 해당 구축본에서 확인하세요.
이 설정의 적용 범위는 위 읽기 도구입니다. 신규 자료의 적재 목적지까지 전환할 때는
[임베딩 안내의 기능 연결 절차](internal_embedding_guide.md#5-새-모델로-실제-검색하고-필요한-기능에-연결)를 따릅니다.

<a id="source-assets"></a>

### 표·그림·수식이 필요한 질문

검색 결과에 표·그림 캡션이나 수식이 나오면 해당 요소의 문서·절·판본도 확인합니다.
캡션이 검색됐다는 사실과 그림 내용까지 읽었다는 판단을 구분하세요. 저장하는 파일과
WG별 처리 차이는 [구성 안내](internal_components.md#document-assets)에 정리되어 있습니다.

앞의 `board_fetch_chunks.py` 명령에 `--assets`를 추가하면 `document_assets`에 문서 단위
원본 요소의 위치를 함께 반환합니다. TDoc는 기존 표·그림·수식 색인을 읽고, TS/TR·CR·메일은
payload에 명시된 로컬 원본 경로를 확인합니다. 파일 경로·SHA-256·바이트 수, 색인의 JSON 위치,
수식의 LaTeX 유무와 저장 형식을 확인할 수 있습니다.

이 조회의 범위는 `scope: "document"`입니다. 청크와 특정 그림의 의미적 대응은 원본에서
대조합니다. SHA는 현재 로컬 파일의 내용이며 원본 사실의 진위를 판정하는 값과 구분합니다.
`resolved`·`partial`·`unresolved`와 사유 코드를 확인하세요. 색인·출처 경로가 없거나 안전하게
읽을 수 없는 경우에는 그 상태를 기록합니다. 조회는 기존 파일만 읽으며 다운로드·재추출은
다음 절차에서 필요한 문서에 한해 수행합니다.

회의 문서의 `.docm` 변환은 본문·그림·스타일·삽입 개체를 보존하고 VBA 매크로를
제거한 `.docx`를 만듭니다. 기존 `.docx`는 이 변환 결과와 전체 구성 파일의 이름·내용이
일치할 때 재사용합니다. 같은 이름의 다른 문서는 보존하고 `.docm.docx` 이름을 사용하므로,
원본과 변환본을 대조할 때 실제 처리 결과의 파일 경로를 확인하세요.

1. 앞의 검색·본문 회수로 실제 문서 식별자와 관련 절을 찾습니다. 필요한 KG 관계도
   조회하고 질문에 맞는 판본인지 확인합니다.
2. TDoc이면 `vectordb/parsed/tdocs/<WG>/<meetingId>/<tdocNumber>/`의
   `figures/index.json`·`tables/index.json`·`equations.json`에서 해당 캡션·객체와
   로컬 파일을 찾습니다. TS·TR·회의 보고서는 해당 단계의 추출 결과와 같은 판본의
   원본을 사용합니다. 이메일 첨부는 메시지·스레드에 연결된 보관 원본을 확인합니다.
3. 표는 열 제목·단위·합친 셀·주석을 함께 읽고, 그림은 캡션과 주변 설명을 함께
   대조합니다. 수식은 원래 기호·첨자·괄호·적용 조건을 확인합니다. 텍스트 추출만으로
   필요한 구조를 판단하기 어렵다면 원본 문서를 열어 해당 부분을 확인합니다.
4. 조회 기록에는 문서·절·판본, 실제로 확인한 표·그림·수식의 번호나 위치, 사용한
   로컬 파일과 확인 방법을 남깁니다. 해석이 불확실한 부분은 그 상태를 밝혀 작성합니다.

처음에는 본문·캡션을 검색하고 필요한 원본 요소를 추가로 확인하는 혼합 방식으로
시작할 수 있습니다. 같은 자료를 자주 읽는 업무라면 필요한 범위의 요소를 미리 파싱하는
방식으로 확장하세요. 사전 파싱·필요 시 추출·혼합 방식의 선택 기준과 캐시 확장 조건은
[구성 안내](internal_components.md#document-assets)를 따릅니다.

<a id="single-tdoc-reextract"></a>
#### TDoc 한 건의 표·그림·수식 다시 추출하기

RAN1~RAN5의 Phase 6 파싱·보강 도구는 `--tdoc`로 문서 한 건을 선택합니다.
`--limit 1`은 수집 순서상 첫 문서를 고르는 수량 제한이므로, 특정 문서를 다시 처리할 때는
회의와 TDoc 번호를 함께 지정하세요. 원본 Word 파일과 해당 회의의 KG가 준비돼 있어야 합니다.

아래는 저장소 루트에서 실행하는 RAN1 예시입니다. 다른 WG는 `TDOC_PARSER`의 WG와
회의·TDoc 번호를 함께 바꿉니다. `PY`는 설치한 Python의 절대 경로를 사용합니다.
03의 `--meetings`에는 실제 원본 폴더 이름을, 04~07의 `--meeting`에는
03이 출력하는 해당 WG의 회의 ID를 사용합니다. 전자회의·`bis` 표기는
[회의 ID 정규화 기준](../../tsg/build/standards/meeting_id_normalization.md)을 확인합니다.

```bash
MEETING_FOLDER='실제 원본 회의 폴더 이름'
MEETING_ID='실제 정규화한 회의 ID'
TDOC_NUMBER='실제 TDoc 번호'
TDOC_PARSER='scripts/tsg/RAN/formal/RAN1/phase-6/tdoc-parser'

(
set -e
"$PY" -B "$TDOC_PARSER/03_parse_full_scope.py" \
  --meetings "$MEETING_FOLDER" --tdoc "$TDOC_NUMBER" --workers 1
for step in 04_enhance_figures 05_enhance_equations 06_update_chunks; do
  "$PY" -B "$TDOC_PARSER/$step.py" \
    --meeting "$MEETING_ID" --tdoc "$TDOC_NUMBER" --workers 1
done
"$PY" -B "$TDOC_PARSER/07_rechunk_all.py" \
  --meeting "$MEETING_ID" --tdoc "$TDOC_NUMBER" --workers 1 --force
)
```

`--tdoc`에는 회의 한 개를 함께 지정합니다. WG가 다른 번호·회의, 없는 번호,
03의 파싱 결과가 없는 04~07 입력은 오류로 끝납니다. 03은 같은 회의의 다른 문서와
소유권을 대조하지만 선택 문서의 산출물·소유권 기록만 갱신합니다.
`--resume`은 이미 처리한 문서를 건너뜁니다. 원본이나 파서가 바뀐 문서를 다시 읽으려면
03부터 `--resume` 없이 실행하고, 07의 `--force`로 기존 재청킹 결과도 갱신합니다.

오류가 발생하면 위 명령 묶음은 그 단계에서 멈춥니다. 선택한 문서가 없으면 입력 오류로
종료하고, 그림이 없는 문서는 그림 처리 0건으로 기록합니다. 위 명령은 로컬 파싱 산출물을
갱신하므로, 검색에 반영할 때는 [재임베딩 안내](internal_embedding_guide.md)에 따라
해당 문서의 청크와 참조가 함께 갱신되는지 확인합니다. Phase 6 적재기의 `--tdocs`는
선택 문서의 청크를 추가·덮어쓰는 upsert입니다. 재청킹으로 사라진 청크 ID까지 삭제하지는
않으므로, 새 시험 컬렉션에서 구축·검증한 뒤 검색 대상을 전환하는 절차를 사용합니다.
선택한 문서의 청크가 없거나 본문이 모두 공백이면 모델·DB 클라이언트를 만들기 전에
입력 오류로 종료합니다. 유효한 입력이 중복 문서의 소유 회의 규칙에 따라 모두 제외된
경우에는 정상적인 건너뛰기로 기록합니다.
다른 WG는 해당 WG의 진입점과
`--help`를 사용하세요. `--wg` 지원 여부는 진입점마다 다릅니다.

## 4. 첫 질문 파일과 작업팩 만들기

작업팩은 입력·수행 지시·참조 문서를 모은 폴더입니다. [대화에서 질문을 보냈다면](#first-question)
에이전트가 질문 파일과 작업팩을 준비합니다. 직접 준비할 때는 아래 순서를 따르세요. 입력에는 질문만 넣고 기존 답변이나
기대 정답을 붙이지 않습니다.

```bash
mkdir -p logs/capability/answer/manual_inputs
cat > logs/capability/answer/manual_inputs/first_question.md <<'QUESTION'
TS 38.211에서 PUSCH의 physical resource mapping을 어떻게 정의하는지 설명해주세요.
관련 절과 원문을 근거로 제시하고, 로컬에 적재된 release 판본을 명시해주세요.
판본별 차이는 실제로 확인한 범위만 설명하고, 확인하지 못한 부분을 밝혀주세요.
QUESTION

"$PY" -B scripts/common/bootstrap/prepare_agent_task.py \
  --kind answer \
  --input logs/capability/answer/manual_inputs/first_question.md \
  --case-id first_question \
  --output logs/capability/answer/agent_tasks/first_question
```

작업팩 `--output`과 보고서 호출 기록의 `SPECTRA_REPORT_AGENT_LOG_DIR`는 저장소 `logs/`
아래에 지정합니다. 실행 입력과 응답을 운영 소스와 구분해 보관하며, 정상 준비 시 아래 파일
세 개를 만듭니다.

| 파일 | 확인 내용 |
|---|---|
| `logs/capability/answer/agent_tasks/first_question/input.md` | 예제 실행 시 생성하는 질문 사본 |
| 같은 폴더의 `task.md` | 적용 규칙, 사용할 Python, 검색·검토·최종 해시 기록 지시 |
| 같은 폴더의 `task.json` | 입력·규칙 SHA, `case_dir`, `status: prepared` |

**결과 확인:** 세 파일이 생성되면 작업팩 준비를 마친 것입니다.
실제 검색·작성은 5절에서 수행하고, 최종 답변은 6절에서 확인합니다.
`case-id`와 `output`은 기존 케이스와 겹치지 않는 새 이름을 사용하세요.
예제를 반복할 때는 `--case-id`와 `--output`에 쓰인 `first_question`을 함께 바꿉니다.

## 5. 승인 에이전트에서 실행

처음 답변을 만드는 전체 순서는 다음과 같습니다. 현재 대화에서 수행하거나 별도 CLI에
맡기더라도 같은 검색·검토 절차를 따릅니다.

```mermaid
flowchart TD
  A["4절: 질문·작업팩 준비"] --> B["5절: 승인 에이전트 실행"]
  B --> C["KG 조회·의미검색<br/>본문 조회"]
  C --> D["원문 대조·답변 작성<br/>조회 기록"]
  D --> E["감사·독립 검토와 쟁점 처리"]
  E --> F["최종 본문 해시 기록"]
  F --> G["6절: 해시 기록 후 감사·완료 확인"]
```

*첫 답변의 흐름입니다. 작업팩 준비, 실제 작성, 검토와 최종 파일 확인을 순서대로 수행합니다.*

### 준비한 작업팩 전달

현재 Claude Code 대화에 다음처럼 요청합니다.

```text
logs/capability/answer/agent_tasks/first_question/task.md를 읽고 그대로 수행해줘.
연결된 기능 규칙과 지정된 Python 환경을 사용하고, 실제 검색·작성·감사·독립 검토·최종 해시 기록 결과를 확인해줘.
```

현재 대화가 검색·작성과 해당 기능의 검토 절차를 이어갑니다. 별도 승인 CLI에 맡기려면 다음 명령으로
기존 작업팩을 전달합니다. 이 명령은 실제 에이전트를 호출하고 작업 영역에 파일을 작성할 수 있습니다.

**준비:** 회사 계정으로 인증을 마친 뒤 실행하세요. 조직에서 허용한 CLI가 다른 경우
[에이전트 안내](internal_agent_guide.md)에 따라 연결을 선택합니다.
명령을 수행하는 에이전트도 작업팩에 기록된 Python 가상환경을 사용해야 합니다.

```bash
"$PY" -B scripts/common/bootstrap/approved_cli_runner.py --agent claude --mode task \
  < logs/capability/answer/agent_tasks/first_question/task.md
```

### 새 작업을 준비와 동시에 실행

새 작업을 준비하면서 바로 실행하려면 `prepare_agent_task.py --run`을 사용합니다.
아직 없는 새 `output`이 필요하므로 아래 예시는 다른 새 ID를 사용합니다.
기존 작업팩을 실행할 때는 위의 전달 명령을 사용하세요.

```bash
"$PY" -B scripts/common/bootstrap/prepare_agent_task.py \
  --kind answer \
  --input logs/capability/answer/manual_inputs/first_question.md \
  --case-id first_question_next \
  --output logs/capability/answer/agent_tasks/first_question_next \
  --runner-config scripts/common/bootstrap/config/approved_agent_claude_task.json \
  --run
```

`--run`에는 `--runner-config`가 필요합니다. 작업팩은 CLI 실행 전에 생성됩니다. 자동 위임이
실패한 뒤 기존 `task.md`가 남아 있으면 현재 대화에 전달해 작업을 이어갈 수 있습니다.

**결과 확인:** CLI 종료 코드 0은 호출이 성공했다는 뜻입니다.
실제 답변과 검토 결과는 다음 절에서 확인합니다.

### Claude Code와 Codex에서의 스킬

| 환경 | 시작 방법 |
|---|---|
| Claude Code | 선별본의 `.claude/skills/spectra-answer/` 사용. 질문 파일이 있는 케이스에 `/spectra-answer <케이스 경로>` 적용 |
| Codex | 선별본의 `.agents/skills/spectra-answer/` 사용. 작업팩의 `task.md`와 스킬 절차로 수행 |
| 다른 승인 에이전트·스킬 수동 로딩 | `task.md`와 `.claude/skills/spectra-answer/SKILL.md`를 직접 읽고 같은 절차 수행 |
| 공통 | 검색 도구·규칙·gate·독립 검토·최종 해시 기록은 같은 기준 절차를 사용 |

스킬의 원본·생성 관계와 도구별 연결 설정은 [에이전트 연결 안내](internal_agent_guide.md#준비)를 참조합니다.

Claude 스킬을 직접 시작하려면 새 케이스를 만들고 질문 파일을 놓습니다. 이 예제는 앞의 `first_question`과 별도 작업입니다.

```bash
mkdir -p docs/capability/answer/cases/first_claude_question
cp logs/capability/answer/manual_inputs/first_question.md \
  docs/capability/answer/cases/first_claude_question/00_original_question.md
```

그다음 Claude Code에 예제 명령 `/spectra-answer docs/capability/answer/cases/first_claude_question`을 전달합니다.
스킬의 `ToolSearch`·`WebSearch`·`WebFetch`는 각 승인 에이전트의 실제 도구에 대응시킵니다.

결과를 개선할 때는 [flywheel 스킬](../../../.claude/skills/flywheel-cycle/SKILL.md)에 따라
원인을 분석하고 재생성·재감사합니다. 본문을 바꿀 때는 원인이 있는 입력·규칙을 고친 뒤
재생성해 최종 답변과 생성 이력을 함께 유지하세요.

## 6. 답변 산출물과 완료 조건

`first_question` 예제 작업의 최종 산출물은 `docs/capability/answer/cases/first_question`에
생성됩니다. 에이전트가 완료를 보고하면 다음 파일을 열어 내용을 확인하세요.

| 산출물 | 읽는 방법 |
|---|---|
| `01_spectra_answer.md` | 사용자가 읽을 표준 설명과 인용 |
| `01_spectra_answer_audit_trail.md` | 주장별 근거, 해석, 검토 결과와 미결 항목 |
| 조회 기록 `retrieval_log.json` | 실제 probe·hit·본문 조회·외부 확인·답변 해시 |
| `retrieval_log.json`의 `full_chunk_reads.bodies_ref`가 가리키는 `*_bodies.jsonl` | 별도 파일에 보관하는 조회 본문. `retrieval_log.json`과 함께 보존 |

목차 확인, 검색 결과별 처리, 자료 보유 여부, 재생성 내역은
[조회 기록 옵션](../../../scripts/capability/answer/README.md#retrieval-records)으로 추가합니다.
최종 해시는 검토가 끝난 뒤 `--seal-answer`로 기록합니다.

**근거와 조건을 함께 확인하기:** 답변 감사는 인용을 실제로 조회한 본문과 조회 기록에 대조합니다.
조회 기록에 등록한 본문은 규범 문장의 사용 여부와 별도 검토 사유도
확인합니다. 예를 들어 적용 조건 뒤의 동작만 인용했다면, 원문 전체를 읽고 그 전제와
예외가 답변의 설명 범위에 반영됐는지 확인하세요. 조건 시작어와 생략 부호를 확인하는
인용 절단 검사는 참고용(advisory) 휴리스틱이며, 의미 검토는 원문 대조와 독립 검토에서 수행합니다.

아래첨자 `K<sub>1</sub>`는 `K₁`처럼 표기할 수 있습니다. 인용에서 구절을 생략한 자리는
`[…]`로 표시하고, 조건이나 예외가 빠져 뜻이 바뀌지 않았는지 독립 검토에서 확인하세요.
수식·표의 배치를 확인할 때는 원본 PDF를 열거나 선택 도구 `pdftoppm`(Ubuntu의 `poppler-utils`)으로
해당 쪽을 이미지로 변환합니다.

구현을 확장할 때는
[답변 감사 코드](../../../scripts/capability/answer/answer_pipeline/audit_answer.py)의
`check_answer_quote_provenance`·`check_fetched_body_consumption`·`check_verbatim_completeness`와
[감사 코드 안내](../../../scripts/capability/answer/README.md)를 함께 읽으세요.

다음 감사 명령은 해당 산출물이 생긴 뒤 실행합니다.

```bash
A=scripts/capability/answer/answer_pipeline/audit_answer.py
C=docs/capability/answer/cases/first_question
"$PY" -B "$A" --answer "$C/01_spectra_answer.md" --strict --verbose
"$PY" -B "$A" --answer "$C/01_spectra_answer_audit_trail.md" --strict
"$PY" -B "$A" --doctrine-scan
"$PY" -B "$A" --code-neutrality
```

**검사 결과 확인:** 네 명령의 실제 종료 코드와 내용을 읽습니다. 실패하면 조회 기록과 근거
본문 조회 단계로 돌아가 수정·재생성하세요. 검사와 기준은 유지합니다.

감사의 `n/a`(적용 대상 아님)·advisory(참고)·판정 불가 항목도 확인합니다.
`--strict`는 진행을 차단하는 검사의 결과를 종료 코드에 반영합니다. 초안은 아직 최종 해시가 없어
종료 코드가 0이어도 `HAND-PATCH`(R50)가 `unknown`일 수 있습니다.
주장의 의미적 타당성은 원문 대조와 독립 검토로 함께 확인하세요.

**TS 한 건만 구축했다면** WG별 `domain_synonyms.json`이 없거나 질문과 일치하는 기능이 없어
어휘 확장이나 카탈로그 결과가 0건일 수 있습니다. TS 38.331·ASN.1 근거가 필요한 질문은
규칙 16·19·20의 참고 결과와 미확인 항목을 함께 기록합니다. `probe_entity_partitions.py`는
선택한 WG의 `tdocNumber`·`crNumber`·`specNumber`·`sectionId`를 정확히 대조합니다.
규격 번호나 CR 번호는 `--wg 1 --id 38.214`처럼 WG 번호를 함께 지정합니다. 검색 결과가
없으면 적재한 범위와 식별자를 확인하고, 필요한 규격과 판본을 다음 조회 대상으로 남기세요.

최종 완료는 다음을 함께 만족할 때 기록합니다.

1. 질문·케이스·규칙과 실제 원문이 연결되어 있고 검색·전체 본문·KG·외부 확인 기록이 있습니다.
2. 현재 규칙의 blocking 감사가 통과하고, 서로 다른 검토자가 독립 재유도와 반박 검토를 각각 수행했습니다.
3. 검토에서 나온 쟁점을 새 근거로 처리했으며, 남은 불확실성은 답변에 반영했습니다.
4. 규칙 절차의 `board_write_retrieval_log.py --seal-answer`로 최종 본문 해시를 기록하고 해시 기록 후 감사를 다시 확인했습니다.

최종 감사에서 `HAND-PATCH`가 `unknown`이면 본문 파일과 `provenance.answer_sha256`을
확인하고 다시 검사합니다. `generate_answer.py`는 검색 맥락과 근거 검증을 돕고,
최종 문장은 승인 에이전트가 작성합니다. 세부 순서는
[spectra-answer 기준 절차](../../../.claude/skills/spectra-answer/SKILL.md)를 따르세요.

<a id="evidence-workflows"></a>
### 6.1 기존 답변 유지보수와 조건 진단을 실행하기

같은 질문의 근거 판본이 바뀌었다면 **유지보수(`maintain`)**, 작성한 답변에서 적용 조건이나
예외가 충분히 전달됐는지 확인하려면 **조건 진단(`recover`)**을 선택합니다. 두 모드는
조회한 원문 패킷을 현재 대화의 에이전트가 단계별로 읽고 판단해 후보를 만듭니다. 새 개정은 새 케이스와 새 실행
폴더에서 준비하고, 이전에 해시를 기록한 결과·조회 기록·실행 기록은 당시 판본의 기록으로 보존합니다.
결과는 `candidate.md`(수정 후보), `result.json`(판정 결과), `receipt.json`(실행 기록),
`calls/`(단계별 입력·응답)에서 확인합니다. 아래 JSON 항목과 명령은 이 입력을 준비하고 실행하는
에이전트를 위한 상세 절차입니다.

현재 에이전트는 단계 계약에 따라 판단을 나눠 진행합니다. 기존 답변을 보지 않는 기준 작성과
독립적인 새 답변 작성은 **해당 `task.json`의 payload만 받은 새 문맥의 에이전트·대화**에 맡깁니다.
이전 답변을 읽은 대화는 새 문맥을 대신할 수 없습니다. 새 문맥을 준비할 수 없으면 해당 단계의
대기를 유지하고, 최종 후보의 독립 검토도 원래 절차에 따라 별도로 수행합니다.

먼저 현재 에이전트에 다음과 같이 요청하세요.

> 이 질문의 조회한 원문과 판본·위치를 확인하고, 아래 필수 입력 항목에 맞는 JSON을 `logs` 아래에
> 만들어줘. 유지보수라면 기존 답변과 OLD/NEW 원문을 같은 단위로 짝지어줘. 조건 진단이라면
> 원문과 실제 작성에 제공한 문맥을 구별하고, 추가로 읽을 수 있는 원문 단위와 Unicode 문자 수 상한을
> 정해줘. 입력을 검증하고 새 케이스에서 각 단계의 판단·응답 작성·검증을 이어가줘.

입력 파일은 실제 원문으로 채웁니다. 필수 항목의 정본은
[`answer_maintenance.validate_request`](../../../scripts/common/common/answer_maintenance.py)와
[`condition_recovery.validate_request`](../../../scripts/common/common/condition_recovery.py)입니다.

| 모드 | JSON 필수 항목 | 준비할 내용 |
|---|---|---|
| `maintain` | `schema: 1`, `question`, `context`, `old_answer`, `old_units`, `new_units` | 같은 질문·적용 범위, 기존 답변 전체, OLD/NEW 원문 단위 |
| OLD/NEW 단위 | `unit_id`, `text`, `provenance` | 양쪽 `unit_id` 집합을 맞추고 각 단위의 전체 본문을 보존 |
| `provenance` | `source_id`, `edition`, `locator`, `sha256` | 문서·판본·위치와 `text`의 UTF-8 바이트 SHA-256 |
| `recover` | `question`, `initial_answer`, `source_units`, `initial_unit_ids`, `added_unicode_character_budget` | 현재 답변, 검토할 원문 풀, 실제 제공한 단위 ID, 추가 문맥의 Unicode 문자 상한 |
| `source_units` 단위 | `unit_id`, `document_id`, `version`, `locator`, `native_text`, `text` | `native_text`는 상위 원문, `text`는 작성자가 실제 읽을 본문 표현 |

유지보수의 추가·삭제 단위는 반대편에 빈 본문과 그 해시·명시적 위치를 둡니다.
문자 변경 목록은 엔진이 전체 단위에서 계산합니다. 조건 진단의 `initial_unit_ids`는
`source_units` 안의 ID를 사용하고, 추가 문맥의 Unicode 문자 수 상한은 0 이상의 정수로 지정합니다.

저장소 루트에서 설치한 가상환경의 Python(`$PY`)으로 먼저 입력만 검증합니다. 아래는 유지보수 예시이며,
조건 진단은 `MODE=recover`로 바꾸고 해당 입력과 새 출력 경로를 지정합니다.

```bash
MODE=maintain
INPUT=logs/capability/answer/manual_inputs/maintain.json
WORKFLOW=logs/capability/answer/review_runs/revision_01
"$PY" -B scripts/common/bootstrap/run_evidence_workflow.py \
  --mode "$MODE" --input "$INPUT" --validate-only
"$PY" -B scripts/common/bootstrap/run_evidence_workflow.py \
  --mode "$MODE" --input "$INPUT" --output "$WORKFLOW"
```

`--validate-only`는 입력만 검사합니다. 두 번째 명령은 다음 단계의 판단 입력을 준비하고
`awaiting_session_result`와 종료 코드 `4`로 대기합니다. **현재 에이전트는 출력된 `task.json`을
읽고 `response_template`의 식별정보를 유지한 응답을 작성**합니다. 실제 `agent`·`execution_id`와
판단 `result`를 채운 파일의 경로를 `RESPONSE`에 지정한 뒤 재개합니다.

```bash
"$PY" -B scripts/common/bootstrap/run_evidence_workflow.py \
  --mode "$MODE" --input "$INPUT" --output "$WORKFLOW" \
  --resume --response "$RESPONSE"
```

다음 단계가 준비되면 같은 절차를 반복합니다. 최초로 수용한 응답과 요청·원문·코드의 해시를
대조한 뒤 다음 단계로 진행하므로, 같은 개정의 대기는 같은 폴더에서 이어갑니다. 입력·원문·코드를
바꾸는 새 개정은 새 폴더를 사용합니다. 현재 대화 경로의 별도 CLI 호출 수는 `0`으로 기록합니다.
자동 위임을 선택할 때만 최초 실행에 `--runner-config <승인_JSON_설정_경로>`를 더합니다.
그 경로의 `--max-calls`는 실제 CLI 호출 상한, `--timeout`은 호출별 초 단위 제한입니다.

유지보수는 원문의 요구 내용을 먼저 정한 뒤 기존 답변의 주장·변경·계속 유효한 내용을
검토합니다. 조건 진단은 원문·제공 문맥·답변을 대조해 다음 중 한 행동을 선택합니다.

| 행동 | 다음 처리 |
|---|---|
| `Stop` | 현재 답변의 검토 결과를 유지 |
| `Uncertain` | 미결 사유를 남기고 원문·본문 표현·적용 범위를 재검토 |
| `Ask` | 이미 제공한 원문 단위를 다시 읽고 한 번 다시 작성 |
| `Acquire` | 준비한 원문 풀에서 Unicode 문자 수 상한에 맞는 추가 단위를 제공해 한 번 다시 작성 |

`Acquire`의 자료는 입력 패킷에 담아 둔 단위입니다. 새 DB 조회나 다운로드가 필요하면 먼저
조회 기록에 근거를 추가하고 새 패킷·실행 폴더를 준비합니다. 이 모드의 후속 작성은 한 번이며,
더 검토할 내용은 다음 개정의 입력으로 정리합니다.

**결과 확인:** `candidate.md`, `result.json`, `receipt.json`, `calls/`를 읽습니다.
종료 코드 0은 독립 검토를 진행할 후보, 3은 추가 처리가 필요한 후보, 4는 현재 대화의 단계 응답
대기, 2는 입력·실행 오류입니다.
후보를 새 케이스의 원문·조회 기록에 연결하고 위 §6의 감사와 독립 검토를 수행하세요.
독립 재유도 검토자는 질문과 원문에서 시작합니다. 후보를 확정한 뒤 해당 케이스의 최종 본문 해시를 기록합니다.

```bash
C=docs/capability/answer/cases/revision_01
"$PY" -B scripts/capability/answer/answer_pipeline/board_write_retrieval_log.py \
  --log "$C/retrieval_log.json" --seal-answer --evidence-workflow "$WORKFLOW"
```

기록된 해시 검사는 현재 본문과 검토한 후보의 바이트가 같은지, 요청·응답·원문 패킷 기록의 해시가
유지되는지 확인합니다. 해시 기록 뒤 원래 감사를 다시 실행합니다. 후보를 수정하면 새 패킷·실행으로
최종 본문을 다시 검토하고, 이전 최종 해시 로그는 보존합니다. 해시는 제공한 원문 패킷과 실행 결과를
연결하며, 실제 DB의 동일성과 원문의 완전성·판본·권위는 조회 기록 및 독립 원문 대조로 확인합니다.

## 7. Feature 기획 시작

기획할 기능(Feature)과 독자·범위·구현 관점을 입력 파일로 만듭니다.
CR 검색을 함께 사용할 때는 해당 범위의 CR 수집·파싱·적재를 마친 뒤
[CR 검색 캐시의 최초 구축](../../../scripts/tsg/RAN/formal/common/README.md#cr-cache-first-build)을 진행합니다.
소량 시험용 캐시와 대량 구축의 실행 조건, 새 회의 추가 시 갱신 방법도 이 절에서 안내합니다.
아래 LTM 예제는 관련 규격·WG 자료를 갖춘 업무용 범위에서 사용하세요.

**소량 검증을 마친 경우:** TS 38.211 한 개로 시작한다면 아래 입력의 주제를
`PUSCH physical resource mapping`으로 바꾸고 해당 판본의 근거로 기획합니다.
LTM을 조사하려면 필요한 규격·WG 자료를 먼저 준비합니다.

```bash
mkdir -p logs/capability/feature-planning/manual_inputs
cat > logs/capability/feature-planning/manual_inputs/first_feature.md <<'FEATURE'
Feature: LTM
독자: 단말 프로토콜 구현 담당자
로컬 표준과 회의 근거에서 LTM의 적용 조건, 레이어별 변경, 구현 전제와 검증 항목을 조사해주세요.
다른 mobility feature와의 구분과 release 범위는 근거로 확인하고,
근거가 없는 판단은 미결 상태로 남겨주세요.
FEATURE
"$PY" -B scripts/common/bootstrap/prepare_agent_task.py \
  --kind feature-planning \
  --input logs/capability/feature-planning/manual_inputs/first_feature.md \
  --case-id first_feature \
  --output logs/capability/feature-planning/agent_tasks/first_feature
```

생성된 `task.md`를 현재 대화의 에이전트가 읽고 수행합니다. 별도 CLI 실행은
[5절](#5-승인-에이전트에서-실행)의 기존 작업팩 전달 방식을 사용합니다.

에이전트는 `run_case.py`의 Step 0~6을 수행하고, Step 4에서 찾은 근거 공백을 실제 웹
원문으로 보강합니다. 최종 판단은 `synthesis.json`에 저장해 기획 문서를 재생성합니다.
생성된 `PENDING` 자리를 채운 뒤 각 판단과 근거를 대조합니다.

| 단계 | 수행하는 일 |
|---|---|
| Step 0 | 기능의 의미와 관련 Work Item(WI)을 확인합니다. |
| Step 1 | 레이어별로 관련 자료를 검색합니다. |
| Step 2 | 레이어 사이의 근거를 연결합니다. |
| Step 3 | WI별 기고·CR 활동을 집계합니다. |
| Step 4 | 스터디 자료와 추가 확인할 근거를 정리합니다. 필요한 웹 원문은 에이전트가 별도로 확인합니다. |
| Step 5a·5b | 파라미터 범위·제약과 제어 항목의 정의 위치를 다시 조회합니다. |
| Step 6 | 조회 결과와 판단을 기획 문서로 구성합니다. |

각 단계의 입력·결과·검사는 [기능 기획 절차](../../capability/feature-planning/steps/process.md)를 따릅니다.

**조건·제약을 보존하는 기획:** Step 5a는 파라미터 범위를, Step 5b는 정의 위치를 추가로
조회합니다. 합성 단계는 조회 결과와 기획의 주장을 대조해, 조회한 범위가 있는데도
본문을 가져오지 못했다고 적었거나 조회 오류를 부재로 처리한 경우 발행을 중단합니다. 근거 기록에는
규범 조건 트리의 상위 조건까지 함께 담고, 감사에서는 그 구간이 실제 원문의 연속 줄과
일치하며 조건 트리의 최상위 조건을 포함하는지 확인합니다. 청크 경계에서 조건이 잘리면 해당 공백을
확인하고 앞선 원문을 추가로 조회하세요. 적용 판본과 주장별 근거도 함께 대조합니다.

예를 들어 여러 조건 아래에서만 허용되는 동작은 상위 조건과 함께 검토해야 합니다.
이 검사는 원문의 구조와 근거 위치를 확인하며, 최종 해석과 구현 판단은 에이전트의
원문 대조·독립 검토에서 확인합니다. 상세 구현은
[조건·원문 대조 코드](../../../scripts/capability/feature-planning/check_feature_span_provenance.py)와
[합성 절차](../../capability/feature-planning/steps/step_5_synthesis.md)를 참고하세요.

**예제 산출물 확인:** 실행 시 생성되는 최종 케이스는 `docs/capability/feature-planning/cases/first_feature`,
단계 로그의 예제 경로는 `logs/capability/feature-planning/first_feature`입니다.
케이스에서 `00_feature_scope.md`·`01_feature_plan.md`·`02_evidence_ledger.md`·
`retrieval_log.json`을 읽으세요. 단계 로그의 완료와 기획 본문의 완성은 각각 확인합니다.

합성·근거 대조·필요 검사·독립 검토를 마쳤다면 아래 순서로 **본문 해시 기록 → 웹 뷰
생성 → 최종 감사**를 수행합니다. 웹 뷰(UI)의 생성 경로는 콘솔에 표시됩니다.

```bash
F=docs/capability/feature-planning/cases/first_feature
"$PY" -B scripts/capability/feature-planning/run_case.py \
  --case-id first_feature --case-dir "$F" --close
"$PY" -B scripts/capability/feature-planning/build_feature_ui.py --case-dir "$F"
"$PY" -B scripts/capability/feature-planning/audit_feature_plan.py --case-dir "$F"
```

첫 케이스는 기본 옵션으로 `cases/index.html`도 생성합니다. `--no-index`는 기존 전체 색인을 보존할 때만 선택합니다.

`--close`는 본문 해시를 기록합니다. UI는 이 해시와 본문이 일치할 때 생성됩니다.
해시 기록 전의 진단 감사에서는 해시 미기록·UI 검사 실패가 나올 수 있습니다. 최종 완료 여부는
위 순서의 마지막 감사로 확인하세요. 이 순서에서는 원래 gate를 유지하며 `--no-gates`를
사용하지 않습니다.

이후 본문을 수정하면 실제 근거·필요 검토를 다시 확인하고 `--close` → UI 생성 → 최종 감사를 다시 실행합니다.

단계 재개·새 판본 생성·전체 기획 검사는
[기획 코드 안내](../../../scripts/capability/feature-planning/README.md)와
[기획 기준 절차](../../capability/feature-planning/steps/process.md)를 따릅니다.

기존 기획의 판본별 유지보수와 조건 진단에도 [§6.1의 공통 실행기](#evidence-workflows)를
사용합니다. `initial_answer` 또는 `old_answer`에는 검토할 기획 본문을 넣고 요구사항·조건과
근거 위치를 원문 패킷에 연결하세요. `run_case.py --evidence-mode maintain|recover`는
같은 공통 실행기를 호출하는 기획 진입점입니다.

기획 개정은 **새 케이스의 `synthesis.json` 수정 → 필요한 Step 5a/5b 추가 조회 → Step 6 재렌더링
→ 최종 렌더 본문의 조건 진단·독립 검토 → close** 순서로 진행합니다. 수정 후보는 구조화
입력을 고치는 데 사용하고, 본문은 합성기로 다시 만듭니다. 최종 검토 후보와 렌더 본문이
같을 때 다음과 같이 검토 기록과 최종 본문을 해시로 연결합니다. 둘이 다르면 입력 수정과 재합성을 이어갑니다.

```bash
C=docs/capability/feature-planning/cases/feature_revision_01
WORKFLOW=logs/capability/feature-planning/review_runs/feature_revision_01
"$PY" -B scripts/capability/feature-planning/run_case.py \
  --case-id feature_revision_01 --case-dir "$C" --close \
  --evidence-workflow "$WORKFLOW"
"$PY" -B scripts/capability/feature-planning/build_feature_ui.py --case-dir "$C"
"$PY" -B scripts/capability/feature-planning/audit_feature_plan.py --case-dir "$C"
```

각 개정에서 새 케이스·새 조회 기록·새 workflow 폴더를 사용합니다. 확정 후 UI도 다시 만들고
위 기획 감사와 독립 검토 결과를 확인합니다. 기존 최종 해시 로그에 기록된 workflow와 본문의 해시 연결은 당시 결과와
함께 보관합니다.

## 8. 보고서 시작

먼저 [보고서 카탈로그](../../capability/answer/reports/report_catalog.md)에서 회의·추이·변경
영향·블록 등 목적에 맞는 유형을 고르세요.

**준비:** 회의 KG와 유형별 VDB를 갖춘 업무용 코드 폴더에서 실행합니다. 소량 검증에서 넘어왔다면 TDoc 본문은 한 개만 준비된 상태입니다.
 [보고서의 선행 조건](../../capability/answer/reports/report_catalog.md#회의-보고서의-선행-조건)을
확인하고, 필요한 회의 자료를 구축한 업무 소스로 이동하세요. 그곳의 `.env`와 설치 안내에서
설정한 절대 `$PY`를 사용합니다.

첫 예제는 **RAN1#115를 실제 구축한 PC**의 회의 분석 요청입니다.
다른 회의를 구축했다면 입력의 회의 번호를 자신의 데이터에 맞게 바꾸세요.

```bash
mkdir -p logs/capability/answer/manual_inputs
cat > logs/capability/answer/manual_inputs/first_report.md <<'REPORT'
보고서 유형: RAN1 회의 기술 분석
회의: RAN1#115
독자: PHY 개발팀
회의의 결정·미결 항목과 참조 기고문을 실제 KG에서 조회해주세요.
먼저 해당 회의의 적재 여부를 확인하고 데이터·표·부록을 생성한 뒤,
조회한 원문으로 서술을 작성하고 검토 범위와 남은 공백을 남겨주세요.
REPORT
"$PY" -B scripts/common/bootstrap/prepare_agent_task.py \
  --kind report --input logs/capability/answer/manual_inputs/first_report.md \
  --case-id first_report --output logs/capability/answer/agent_tasks/first_report
```

생성된 `task.md`를 현재 대화의 에이전트가 읽고 수행합니다. 별도 CLI 실행은
[5절](#5-승인-에이전트에서-실행)의 기존 작업팩 전달 방식을 사용합니다.
이 예제의 최종 출력 폴더는 `logs/capability/answer/reports/first_report`입니다.
에이전트는 `SPECTRA_REPORT_AGENT_MODE=session`과
`SPECTRA_REPORT_AGENT_LOG_DIR=logs/capability/answer/reports/first_report/agent-calls`를 지정하고
선택한 생성기를 `--no-llm` 없이 실행합니다. 기본 모드도 `session`입니다. 판단 입력이 준비되면
종료 코드 `4`로 대기합니다. 출력된 폴더의 `request.json`·`prompt.txt`를 읽고
`response_template`에 실제 `agent`와 판단 `text`를 채워 같은 폴더의 `response.json`으로 저장합니다.
같은 생성기 명령을 다시 실행하면 응답을 검증해 중간 판단·서술을 기존 계산·렌더링에 반영합니다.
다음 판단이 준비되면 같은 절차를 반복합니다. 입력 해시가 같은 수용 응답은 재사용하고,
기록된 응답을 고칠 때는 이전 기록을 보존하며 새 `SPECTRA_REPORT_AGENT_LOG_DIR`에서 검토합니다.
별도 CLI 자동 위임은 `SPECTRA_REPORT_AGENT_MODE=cli`와 `SPECTRA_AGENT_RUNNER_CONFIG`를
명시한 경우에 사용합니다. 설정 구분은 [에이전트 안내](internal_agent_guide.md#승인-cli-연결)를 따릅니다.
카탈로그의 9유형 중 구축한 데이터에 맞는 유형을 사용하며, 해당 선행 입력·검증 절차와
원문·독립 검토로 결과를 확인합니다.

**데이터 초안만 확인하는 별도 경로:** 아래 명령은 앞의 완성 보고서 실행과 달리
`--no-llm`을 사용해 서술 전 데이터를 확인합니다. 에이전트가 고른 생성기의 현재 `--help`를
확인한 뒤 실행하세요. 회의 보고서 생성기의 예시는 다음과 같습니다.

```bash
"$PY" -B scripts/capability/answer/reports/generate_meeting_report.py \
  'RAN1#115' --no-llm \
  --output-dir logs/capability/answer/reports/first_report_data
```

**초안 결과 확인:** 위 명령은 `meeting_report_RAN1_115.md`를 작성합니다.
`--no-llm`에서는 이 생성기의 최종 서술 검사도 생략되므로 데이터 초안으로 읽으세요.
BW/SCS·변조 유형은 중간 포지션 JSON 판단도 생략합니다. 따라서 그 판단에 의존하는
빈 결과·수렴도·권고는 미완료 상태로 기록합니다.

**완성 보고서 확인:** 판단 대기를 모두 처리한 뒤 생성기의 최종 검사를 확인합니다.
원문·근거·미완료 표시를 확인하고 독립 검토를 수행하세요. 블록 보고서는
`validate_block_report.py`를 실제 DB에 적용합니다. 전용 검증기가 없는 유형은
독립 검토 범위와 최종 파일 SHA를 기록합니다.

## 9. 문제를 만났을 때

| 증상 | 확인과 다음 행동 |
|---|---|
| Python·패키지 import 오류 | `PY`가 설치 가상환경인지 확인하고 설치 안내의 패키지 점검 수행 |
| `MissingCredential` | 현재 실행용 코드 폴더의 `.env` 또는 환경변수에 `NEO4J_PASSWORD`가 있는지 확인. smoke는 해당 실행의 `source/.env` 사용. 비밀번호를 작업팩·로그·질문에 복사하지 않음 |
| Neo4j `authentication failure`·인증 실패 | 설정한 값과 접속 대상 DB의 일치 여부 확인. **smoke는 해당 실행의 `source/.env`**, 업무용 DB는 해당 업무 소스의 루트 설정 사용. 이전 환경변수가 우선할 수 있으므로 설치 안내 5.1절의 기능 실행 절차로 검증 DB 재확인 |
| KG 연결 실패·빈 회의 목록 | 선택 WG·포트·서비스와 완료한 구축 단계를 확인. 사용 중인 다른 DB를 초기화하거나 재구축 명령을 실행하기 전에 대상 확인 |
| 컬렉션 없음·포인트 0 | 구축 범위·벡터 단계를 확인. 설정한 컬렉션과 로컬 임베딩 모델의 연결을 확인 |
| 모델 파일·해시 불일치 | 설치 안내의 고정 모델 받기·점검 절차로 복구. 새 모델을 임의 지정해 기존 벡터와 혼합하지 않음 |
| 검색 0건·본문 `MISS` | 실제 컬렉션·판본·spec 필터·검색어를 확인하고 실패 기록 유지. 표준의 부재로 단정하지 않음 |
| 작업팩이 이미 존재함 | 새 ID·output 사용. 실행만 실패했다면 기존 `task.md`를 전달 |
| 판단 응답 대기·종료 코드 4 | 보고서는 출력된 요청의 `response.json`을 작성하고 같은 생성기를 재실행. 유지보수·조건 진단은 단계 응답을 작성해 같은 workflow에 `--resume --response`로 제출 |
| 별도 CLI 자동 위임 실패 | 현재 대화에서 계속하려면 만들어진 `task.md`를 전달합니다. 파일이 아직 없으면 [4절](#4-첫-질문-파일과-작업팩-만들기)에서 작업팩을 만듭니다. 자동 위임을 계속 쓰려면 [별도 CLI 점검](internal_install_guide.md#agent-connection-recovery)을 따릅니다 |
| 회사 인증서 오류 | 설치 안내의 표준 CA 환경변수 적용. 인증서 검증을 끄는 옵션을 추가하지 않음 |
| 답변·기획 감사 실패·본문 `PENDING` 잔존 | 검사에서 실패한 근거 기록·판단·원문을 읽고 해당 단계에서 재생성. 게이트·질문·임계값은 유지 |
| 역할 적재 결과의 `deferredIds` | [온톨로지 안내](internal_ontology_guide.md)의 미확정 의제 후보를 확인. 원문 근거는 `role_agenda_evidence.jsonld`에 보존되며 실제 대상이 준비되면 역할 산출물 재생성·적재로 다시 평가 |
| 본문과 해시 불일치 | 해시 기록 후 수작업 변경 여부 확인. 규칙의 재생성·검토·최종 해시 기록 절차 사용 |

장애를 전달할 때에는 작업 ID, 선택 WG·회의 범위, 실행 명령, 종료 코드, 비밀값을 뺀 오류, 실제 산출물 경로를 함께 제공합니다. 자료 다운로드·DB 수정과 일상 검색·답변 작업의 범위를 구분합니다.

<a id="10-자신의-pc에서-사용-인수하기"></a>
## 10. 자신의 PC에서 사용 완료 확인하기

마지막으로 자신의 PC와 선택한 데이터 범위에서 다음 결과를 확인하고 기록하세요.

1. 구축 gate/CQ와 실제 KG 조회가 선택 범위에 맞습니다.
2. 고정 로컬 모델로 VDB를 검색하고 실제 본문을 가져왔습니다.
3. 첫 답변의 감사·독립 검토·해시 기록 후 감사를 수행했습니다.
4. 기능 기획·보고서를 사용할 경우 필요한 데이터 계층과 전용 검사도 확인했습니다.

배포 소스의 정적 검사와 합성 입력(fixture) 검증은 프로그램의 처리 규칙을 확인한 결과입니다.
실제 PC의 구축·기능 완료는 위 실행 결과로 확인합니다. 기존 검증과 전체 WG·회사망·
Windows/WSL2 설치의 점검 항목은 [배포 점검 안내](internal_deployment_readiness.md)에 있습니다.
각 결과는 실제로 사용한 자료·모델 판본·범위와 함께 읽으세요. 이 조건이 달라지면
검색 결과와 포인트 수가 달라질 수 있습니다.

이후 필요한 변경은 해당 안내에서 이어가세요. 새 회의·판본은
[회의·규격 갱신](internal_update_guide.md), 새 속성·관계는
[온톨로지 확장](internal_ontology_guide.md), 모델 비교·전환은
[로컬 임베딩 안내](internal_embedding_guide.md)를 따릅니다. 공통 운영 기준은
[작업 규칙서](spectra_operations_rulebook.md)에 있습니다.
