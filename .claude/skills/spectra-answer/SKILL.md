---
name: spectra-answer
description: 게시판·사내 질문에 로컬 검색과 Knowledge Graph로 답변하고, 명시적 요청에서는 원문 판본별 답변 유지보수와 조건 진단을 수행한다. 근거 기록 → 작성·검토 → 감사 → 독립 검토 → 답변 경로·해시 기록 순서로 진행한다.
---

# /spectra-answer

질문 하나를 받아 케이스 디렉토리에 답변 본문·감사 기록·조회 기록과 본문 sidecar를 만든다. 이 문서는 **실행 순서와 도구 호출**만 적는다. 답변을 어떻게 써야 하는지에 대한 규칙은 복제하지 않고 정본을 가리킨다.

| 무엇 | 정본 |
|---|---|
| 답변 작성 규칙 (골격 · 분류 · 검색 의무 · 판정 규율 · Rule 1~35) | `scripts/capability/answer/answer_pipeline/system_prompt.md` §0 · Critical rules |
| 결함 분류와 교훈 (R · P · FR) | `docs/capability/answer/flywheel/lessons/taxonomy.yaml` 외 |
| 케이스 디렉토리 규약 · 파일 등재 | `docs/capability/answer/cases/README.md` |
| 질문별 작업팩 · 승인 에이전트 연결 | `scripts/common/bootstrap/prepare_agent_task.py` · `docs/common/process/internal_agent_guide.md` |
| 게이트 구현 | `scripts/capability/answer/answer_pipeline/audit_answer.py` |
| 명시적 판본 유지보수·조건 진단 | `scripts/common/bootstrap/run_evidence_workflow.py` · `docs/common/process/internal_user_manual.md` §6.1 |

이 문서와 정본이 어긋나면 정본을 따르고, 이 문서를 고친다.

아래 Python 예제의 `$PY`는 작업팩에 기록된 설치 해석기의 절대 경로를 사용한다.
소량 검증의 실행용 코드 폴더로 이동한 뒤에도 그 값을 유지한다. 준비 방법은
[사용자 매뉴얼 2절](../../../docs/common/process/internal_user_manual.md#2-설치-환경과-구축-범위-확인)을 따른다.

## 사용법

```
/spectra-answer <케이스 디렉토리>
```

- 예: `/spectra-answer docs/capability/answer/cases/local_question`
- 케이스 디렉토리에는 질문 파일이 있어야 한다: `00_original_question.md` · `00_question_structured.md` · `00_question_only.md` 중 하나 이상. 사람 답변이 붙은 원문이 있으면 그 답을 보지 않는다(정답을 보며 맞추기 금지, AGENTS.md §0.5).
- 후속 질문은 원 케이스에 섞지 않고 `followup_NN_<슬러그>/` 를 새로 만든다(질문 하나 = 케이스 하나, system_prompt §0.10 item 4).

처음 설치하거나 데이터 범위를 정할 때는 [에이전트 작업 안내](../../../docs/common/process/internal_agent_workflow.md)를
먼저 따른다. 이 스킬은 준비된 로컬 자료로 질문 한 건을 처리한다. 필요한 WG·원문·판본이 부족하면
같은 안내의 구축·갱신 경로에서 범위를 준비한 뒤 돌아온다.

### 산출물

| 파일 | 독자 | 내용 |
|---|---|---|
| `01_spectra_answer.md` | 표준 엔지니어 | 도메인 설명만. 시스템 내부 용어를 쓰지 않는다 |
| `01_spectra_answer_audit_trail.md` | 시스템 검증자 | Operation × Layer Grid · Spec-structure axis derivation · Self-refutation log · Claim-Grounding Ledger · 회수 본문 소비 원장 · 검토 라운드 · Answer provenance |
| `retrieval_log.json` (+ `full_chunk_reads.bodies_ref`가 가리키는 `*_bodies.jsonl`) | 게이트 | 모든 probe 와 hit, ToC sweep, 회수 본문, 외부 출처 조회 기록, 답변 해시 |

답변 본문과 감사 기록의 파일명은 위 표를 따른다. 본문 sidecar의 SHA256·실행 식별자는
원장과 본문을 안전하게 연결하기 위해 기록 도구가 부여한다.

<a id="넘지-말아야-할-선"></a>
## 실행 기준

- 🔴 **파이프라인을 거치지 않은 답에 "SPECTRA 답변" 라벨을 붙이지 않는다** (AGENTS.md §0.6). corpus docx 를 직접 열어 읽는 것은 검증용 spot-check 에만 쓴다. 답변 근거는 반드시 `retrieval_log.json` 에 남은 실제 검색 결과여야 한다. 실제 검색 로그와 필수 산출물·감사 결과로 완료 여부를 확인한다.
- 🔴 **경로·해시를 기록한 최종 답변 본문은 손으로 고치지 않는다** (Rule 35). 지적을 받으면 아래 "재생성" 절차로 새로 만든다.
- 모델 호출과 임베딩 정책은 AGENTS.md §1.2를 따른다. 임베딩은 등록된 로컬 모델을 사용하며
  기본은 고정 `BAAI/bge-m3`다. GPU 또는 설치 안내의 CPU 경로에서 검색 대상 컬렉션과 같은
  모델·판본·처리 규칙을 적용한다. 모델 전환은 [임베딩 안내](../../../docs/common/process/internal_embedding_guide.md)를 따른다.

## 절차

각 단계 끝의 **확인** 항목을 채우지 못하면 다음 단계로 가지 않는다.

### Stage 0 — 규칙서 로드와 질문 분류

1. `system_prompt.md` §0 을 읽는다. 특히 §0.1(분류) · §0.2(케이스 분해) · §0.4(검색 의무) · §0.8~§0.11(판정 · 문체 · 검토 · 재생성)은 이번 질문에 해당하는지 확인한다.
2. 질문 파일을 읽고 archetype 을 정한다 (§0.1). 이 분류가 답변 골격과 추가로 걸리는 판정 규율을 정한다.
   - 조건부 질문 → 용어 분해 후 MECE 케이스 분해 (§0.2). 특정 release 기준이면 §0.2b.
   - 구현 · 알고리즘 정합성 → §0.8. 두 규칙이 같은 값을 두고 경쟁하면 §0.8a. 표준이 허용하는 최악 조건을 단말이 처리할 수 있는지 묻는 질문 → §0.8b.
3. 질문의 핵심 개념마다 어느 RAT·series가 정하는지 분류하고 현재 PC의 실제 구축 범위와 대조한다 (§0.8c). NR 38 계열만 구축한 경우의 LTE 36 계열처럼 범위 밖의 표준에 속하거나 두 series 사이에서 모호하면, 두 해석을 구분하거나 Stage 3에서 해당 표준 원문을 가져올 대상으로 적어 둔다. ITU-T·ETSI·ISO/IEC·RFC 등도 같은 기준으로 분류한다. 자료가 구축되지 않았다는 사실과 해당 개념의 존재 여부를 구분한다.
4. 같은 메커니즘이 집합 수준과 개별 인스턴스 수준으로 다르게 읽히는지 확인한다 (§0.8d). 둘 다 성립하면 두 독해를 각각 다루거나, 판정이 어느 독해에 대한 것인지 밝힌다.

**확인**: archetype · (조건부면) 케이스 목록 · 개념별 RAT/series 분류 · 외부 표준 인출 대상 · 다중 독해 여부가 audit_trail 초안에 적혀 있다.

### Stage 1 — 인프라 점검

- 질문의 WG·규격·판본과 자료 종류를 현재 구축 범위 및 실제 적재 상태와 대조한다.
- Qdrant: 현재 설정의 서비스에서 필요한 컬렉션과 포인트를 확인한다. 기본 설정의 목록 조회는
  `curl --noproxy localhost,127.0.0.1 --fail --silent --show-error http://localhost:6333/collections`이다.
- Neo4j: 질문에 필요한 WG를 대상으로 연결과 적재 식별정보를 확인한다. 접속 주소는
  `scripts/common/common/axis.py`의 `bolt_uri(wg)`, 인증은 현재 실행용 코드 폴더의 `.env`와
  `scripts/common/common/credentials.py`의 `neo4j_auth()`를 사용한다. 자격증명 원문은 출력하지 않는다.
- 로컬 임베딩: `scripts/common/common/embedding_registry.py`와 추가 모델 프로필에서 컬렉션의
  선언과 필요한 모델 파일을 확인하고, GPU 또는 문서화된 CPU 경로에서 같은 모델을 사용한다.

중지되었거나 응답하지 않는 서비스는 현재 작업의 compose·마운트·DB 식별정보를 확인한 뒤
그 작업이 소유한 해당 서비스만 시작·복구하고 결과를 보고한다. 다른 작업의 DB·서비스를
일괄 재시작하거나 초기화하지 않는다.

**확인**: 질문에 필요한 WG의 KG·컬렉션과 로컬 모델이 준비되어 있다. 필요한 항목이 부족하면
검색 전에 원인을 해결하거나 구축·갱신 경로로 돌아간다. 모든 WG 서비스의 실행을 요구하지 않는다.

### Stage 2 — 검색어를 영어 기준으로 만들고 어휘·카탈로그 적용

1. **영어 기준 검색** (§0.4 item 0): corpus 는 영어다. 질문이 한국어든 다른 언어든, 검색에 닿는 모든 문자열(probe 문장 · 절 제목 검색어 · Cypher 문자열 조건)을 먼저 영어로 옮긴다. 답변은 사용자가 요청한 언어로 작성한다. 별도 지정이 없으면 질문의 언어를 따른다. 상세: `docs/capability/answer/standards/english_canonical_retrieval.md`.
2. 도메인 어휘 확장: `retrieve.expand_query_with_synonyms(q, ran)` · `build_vocab_snapshot` (§0.4 item 1, Rule 21/22).
3. Feature 카탈로그: `retrieve.identify_relevant_features(q)` (§0.4 item 2). 0건이면 질문을 지배하는 IE 의 `CHOICE`/`SEQUENCE` 구성원을 ASN.1 에서 전부 나열한다 (§0.4 item 6).

**확인**: 영어 검색어 · 어휘 스냅샷 · 카탈로그 결과(또는 0건 대체 나열)가 `retrieval_log.json` 에 기록돼 있다.

### Stage 3 — 검색

system_prompt §0.7 step 5 와 Rule 29 · 30 · 33 을 따른다.

아래 예시에서 `C`는 답변·감사 기록·조회 기록을 보관하는 케이스 폴더다.
`D`는 중간 입력과 검색 결과를 둘 별도 작업 폴더다. 현재 작업에 맞게 두 경로를 지정한다.

```bash
C=docs/capability/answer/cases/local_question
D=logs/capability/answer/local_question
```

1. **ToC sweep 먼저** (Rule 30): 지배 spec 의 절 트리(번호 + 제목)를 Knowledge Graph 에서 전부 나열하고, 제목으로 후보 절을 고른 뒤 본문을 끝까지 읽는다. 결과는 `toc_sweep` 으로 기록한다. "이런 조항은 없다"는 결론은 sweep 뒤에만 쓴다.
2. **의미검색 probe** (Rule 29): 핵심 개념마다 서로 다른 어휘로 probe 를 두 개 이상 만든다(질문 쪽 어휘 + spec 쪽 예상 어휘). payload 필터·키워드 매칭은 보조로만 쓴다.
   ```bash
   "$PY" -B scripts/capability/answer/answer_pipeline/board_semantic_probe.py \
       --probes "$D/probes.json" --out "$D/probe_results.json"
   ```
   각 검색에 `name`, `collection`, `query`를 지정한다. 같은 입력 목록에서 `name`은 고유해야 한다.
   검색 조건에 따라 `spec_filter`, `release_filter`, `top`을 추가한다. 결과가 0건인 검색도 기록한다.
3. **검색 범위 선택** (§0.0 규칙 3). 설계 의도·제한·합의의 근거를 묻는 질문은 TS 본문과 함께
   `ran*_cr_chunks`, `ran*_tdoc_chunks`와 변경 요청 자료도 확인한다.
   식별자는 관련 WG마다 따로 조회한다. 예를 들어 RAN1의 규격 번호는 다음과 같이 확인한다.
   ```bash
   "$PY" -B scripts/capability/answer/answer_pipeline/probe_entity_partitions.py --wg 1 --id 38.214
   ```
   `--wg`에는 1~5 중 하나를 지정한다. `R1-`~`R5-`로 시작하는 TDoc 번호는 접두사로 WG를 추론할 수 있다.
   0건이면 해당 WG의 조회 범위와 식별자 표기를 확인한다.
4. **Cross-WG** (§0.4 item 4): 주제가 여러 WG 에 걸치면 해당 WG 파티션도 찾는다. 기준표는 `docs/capability/answer/standards/cross_wg_retrieval.md`.
5. **전체 본문 가져오기**: probe 결과의 본문은 잘려 있다. 판정에 쓸 chunk 는 전체 본문을 가져와 끝까지 읽는다 (§0.4 item 5).
   ```bash
   "$PY" -B scripts/capability/answer/answer_pipeline/board_fetch_chunks.py \
       --spec "$D/fetch_spec.json" --out "$D/chunks.json"
   ```
   아래 8번의 기록 도구가 `chunks.json`의 본문을 케이스 폴더에 저장한다.
6. **기록된 hit마다 검토 결과를 남긴다** (Rule 33): 기록된 전체 hit의 본문 확보 여부 또는 기각 사유를 원장에 남긴다. 각 probe의 rank-1 hit는 본문 확보 여부 또는 사유와 열람 진술(`read_chars` 등, 본문 조회 실패 시 0)을 함께 기록한다. 전체 hit와 rank-1 hit 각각의 필수 항목은 정본 Rule 33을 따른다.
7. **외부 확인은 매 답변 한다** (§0.4 item 7):
   - 승인 에이전트의 실제 웹 검색·원문 읽기 도구를 확인한다. 지연 로드 환경이 `ToolSearch`를 제공하면
     `select:WebSearch,WebFetch`를 불러오고, 다른 환경에서는 그 에이전트의 대응 도구를 사용한다.
     사용 가능한 도구와 실제 접근을 확인한 결과로 외부 확인 상태를 기록한다.
   - Stage 0 에서 적어 둔 외부 표준 인출 대상은 정확한 위치(spec 번호 + 절/표)와 원문을 가져온다 (§0.4 7d, §0.8c). URL 만 적는 것은 인용이 아니다.
   - 핵심 판정은 공개 3GPP/ETSI 원문과 교차 확인한다 (§0.4 7b). 실패하면 시도한 출처와 실패 사유를 audit_trail 에 남긴다.
8. **기록 도구로 원장 작성**: 가져온 본문 · probe · 외부 출처 조회 기록을 손으로 옮겨 적지 않는다.
   [감사 입력 형식](../../../scripts/capability/answer/README.md#retrieval-records)에
   맞춰 실제 기록이 있는 옵션을 사용한다. `--dry-run`으로 입력을 먼저 검사할 수 있다.
   ```bash
   W=scripts/capability/answer/answer_pipeline/board_write_retrieval_log.py
   "$PY" -B "$W" --log "$C/retrieval_log.json" --chunks "$D/chunks.json" \
       --probes "$D/probes.json" --probe-results "$D/probe_results.json" \
       --toc-sweep "$D/sweep.json" --hit-dispositions "$D/hits.json" \
       --web-receipts "$D/web_receipts.json"
   ```
   본문 SHA256과 실행 식별자가 포함된 `*_bodies.jsonl`이 생기고, `retrieval_log.json`의
   `full_chunk_reads.bodies_ref`가 그 파일을 가리킨다. `full_chunk_reads` · `probes` · `web_verification` ·
   `provenance`도 채워진다. 조회 기록과 본문 파일을 함께 보존한다. `--chunks`는 기존 답변 해시를
   유지한다. 최종 답변 해시와 기록 시각은 Stage 9에서 `--seal-answer`로 저장한다.

**확인** (§0.6 게이트): `retrieval_log.json` 에 ① collection 과 chunkId 가 있는 실제 hit, ② 점수가 붙은 의미검색 결과가 있고, ③ docx · zipfile · grep 흔적이 없다. 이 셋을 직접 열어 확인하기 전에는 이 답을 SPECTRA 답변이라 부르지 않는다.

### Stage 4 — Operation × Layer grid 와 자기 반박

1. 질문이 이름 붙인 동작마다 PHY · MAC · RRC · capability · RAN4 요구사항 층을 모두 확인한다 (§0.2a). 빈 칸을 남기지 않는다.
2. 모든 잠정 판정(긍정·부정·값·범위·적용성)마다 그 동작을 정의하는 조항과 판정을 뒤집을 수 있는 층을 먼저 읽고 결론을 낸다 (§0.2a).
3. Stage 0 에서 걸린 판정 규율(§0.8 · §0.8a~d · §0.8 ROOT)을 적용한다. 규칙 본문은 system_prompt 에 있다. 요지는 하나다: 질문자가 제기한 경우(corner)나 전제를 검토 없이 단정하지 말고, 해당 쟁점에 대해 계산 · 두 갈래 제시 · 구속 조항 인용 중 하나를 수행한다.

**확인**: audit_trail 의 Operation × Layer Grid 에 빈 칸이 없고, 모든 판정의 반박 시도가 Self-refutation log 에 있다.

### Stage 5 — Claim-Grounding 원장과 본문 소비 원장

본문보다 원장을 먼저 쓴다. 본문은 원장에서 나온다 (§0.11).

1. **Claim-Grounding Ledger** (Rule 17): `| claim | chunkId | verbatim span | status |`. 답변이 기대는 주장마다 한 행을 쓴다.
   - `적재` — span 이 그 chunk 본문 안에 글자 그대로 있다.
   - `정황` — 관련은 있지만 다른 IE · 절의 본문이다. 이것을 `적재`로 적지 않는다.
   - `미적재` — corpus 밖 근거다. 규격별로 판정하기 전에 대상 규격 전체를
     `corpus_membership.py`로 조회해 `--out "$D/membership.json"`으로 저장한다.
     `"$PY" -B "$W" --log "$C/retrieval_log.json" --corpus-membership-receipts "$D/membership.json"`으로
     조회 범위와 판정을 원장에 기록한다. 한 파티션의 0건과 전수 판정을 구분한다.
   - `external-normative` — 공인 식별자가 있는 외부 표준 원문. 정확한 위치와 원문을 함께 적는다 (§0.4 7d). 판번호가 있는 외부 표준의 절 번호는 판(MM/YYYY)을 밝힌다 (§0.8a-vi).
   - 식별자의 위치 주장은 그 식별자 자신을 정의하는 chunk 로 뒷받침한다. 형제 필드나 다른 절에 이름만 나온 것을 근거로 쓰지 않는다 (Rule 31).
   - "반드시 · 항상 · 불가능" 같은 양태는 근거 조항이 그 양태를 가질 때만 쓴다 (§0.10 item 3).
2. **회수 본문 소비 원장** (`## 회수 본문 소비 원장`): `적재`로 쓴 본문의 규범 문장(전제 · 예외 포함)마다 사용했는지, 쓰지 않았다면 이유가 무엇인지 적는다 (R48).
3. 원장을 확정하면 인용한 chunk 의 전체 본문을 로그에 남긴다. Qdrant 없이도 게이트가 대조할 수 있게 된다.
   ```bash
   "$PY" -B scripts/capability/answer/answer_pipeline/complete_grounding_fullbody.py --case-dir "$C"
   ```

**확인**: 판정에 쓰인 주장이 모두 원장에 있고, `미적재` 행에는 corpus 적재 여부 조회 기록이 있다.

### Stage 6 — 답변 합성

1. 새 답변의 합성은 이 세션이 직접 한다. `generate_answer.py` 기본 모드는 검색 맥락 조립과 근거 검증을 돕는다. 명시적 `--evidence-mode`는 아래 유지보수·조건 진단의 공통 실행기를 호출한다.
2. §0.3에 따라 결론, 용어 설명, 사례별 분석, 비교표, 표준 구조와의 교차 검증, 확인하지 못한 사항 순으로 작성한다.
3. §0.0에 따라 제목 다음 줄에 검색 방식을 적는다. 한국어 예시는 `# SPECTRA 답변 — <주제>`와 `> 검색 방식: …`이다. 제목과 본문에 제품명(Qdrant · Neo4j)을 쓰지 않는다.
4. Stage 2에서 정한 언어로 결론을 한 문장에 요약하고 근거 조항을 이어서 제시한다(§0.9). 판정에 사용한 수량, 근거 연결 내역과 독립 재유도 과정은 `audit_trail`에 기록한다.
5. 청중 분리 (system_prompt "OUTPUT AUDIENCE & ARTIFACT SEPARATION"): 검색 과정 · 도구 · 컬렉션 · chunkId · Rule 번호 같은 내부 정보는 본문에 쓰지 않는다. 금지 어휘 목록의 정본은 `audit_answer.py` 의 `AUDIENCE-LEAK` 게이트다.
6. 외부 확인 결과(확인됨 · 정정 · 불일치 · 접근 불가)는 본문의 교차확인 절에 적는다.
7. 조건·예외 전달을 진단하도록 요청받았다면 초안과 실제 제공 문맥을 아래 `recover` 경로에 넣는다.
   후속 후보의 근거를 원장에 연결하고 Stage 7~9를 수행한다. 원문 조회와 독립 검토는 같은 절차로 유지한다.

### Stage 7 — 감사 게이트

Stage 3에서 지정한 케이스 폴더 `C`를 사용한다.

```bash
P=scripts/capability/answer/answer_pipeline/audit_answer.py
"$PY" -B "$P" --answer "$C/01_spectra_answer.md" --strict --verbose
"$PY" -B "$P" --answer "$C/01_spectra_answer_audit_trail.md" --strict
"$PY" -B "$P" --doctrine-scan
"$PY" -B "$P" --code-neutrality
```

- 네 명령이 모두 exit 0 이어야 한다. 실제 출력을 증거로 남긴다.
- 지금 걸리는 blocking 게이트 전체 목록은 `"$PY" -B "$P" --rule-inventory` 가 보여 준다. 이 문서에 목록을 복제하지 않는다.
- 게이트가 실패하면 해당 단계로 돌아가 원장부터 다시 쓰고 본문을 다시 합성한다. 실패 문장만 고쳐 게이트를 통과시키지 않는다.
- 첫 초안은 최종 해시가 없어 `HAND-PATCH`(R50)가 `unknown`일 수 있다. `--strict`가 성공해도
  해시 대조는 Stage 9에서 마친다. 판정의 정확성은 원문 대조와 독립 검토로 확인한다.

### Stage 8 — 별도 검토자의 반박 라운드

system_prompt §0.8의 완료 기준과 §0.10을 따른다. 하위 에이전트 도구가 없으면 회사에서 승인한
별도 새 대화를 각각 연다. 독립 검토자를 준비할 수 없으면 검토 대기 상태로 기록한다.

1. **독립 재유도**는 질문과 표준 본문만 전달하고, 판정과 핵심 수치를 처음부터 유도하도록 요청한다. 작성한 답변과 감사 기록은 이 검토자에게 전달하지 않는다.
2. **반박 검토**는 다른 검토자에게 작성한 답변을 전달하고, 각 판정의 근거 문장을 원문과 대조하도록 요청한다. 근거가 빠졌거나 판정을 뒷받침하지 않는 문장을 보고하게 한다.
3. 결과 처리:
   - 실제 오류 → 재생성 (아래 절차).
   - 검토자가 틀렸을 가능성 → 반박 근거를 audit_trail 에 적는다.
   - corpus 와 웹 어디에도 근거가 없음 → 단일 판정을 내리지 않고 결정 불가로 밝힌다.
4. 검토에서 제기된 항목은 그 항목을 위해 **새로 조회한 근거**(chunkId · 웹 조회/본문 디코드 기록 · 다단 절 번호 · probe 이름)로만 해소한다. 답변 본문이나 구조화 질문 문서를 근거로 "이미 반영됨"이라 적지 않는다. `REVIEW-INDEPENDENCE` 게이트가 audit_trail 에서 이를 검사한다.

### Stage 9 — 최종 답변의 경로·해시 기록

1. 본문을 확정한 뒤 파일 경로와 SHA-256을 조회 기록에 저장한다(규칙 35(d)). 재생성했다면 최신 재생성 기록의 해시와 다시 실행한 검색 이름이 현재 본문 및 조회 기록과 일치해야 한다.
   ```bash
   "$PY" -B "$W" --log "$C/retrieval_log.json" --seal-answer
   ```
2. 유지보수·조건 진단 후보를 채택한 새 케이스라면 `WORKFLOW`를 해당 실행 폴더로 지정하고
   위 명령에 `--evidence-workflow "$WORKFLOW"`를 추가한다. 최종 본문과 후보·요청·호출 기록이
   일치해야 한다. audit_trail 에 `## Answer provenance` 블록을 적는다.
3. Stage 7의 네 명령을 다시 실행한다. `HAND-PATCH`가 본문 해시를 대조했는지 확인한다. `unknown`이면 파일과 `provenance.answer_sha256`을 확인하고 다시 검사한다. 해시 대조가 끝나야 완료로 기록한다.

## 명시적 판본 유지보수·조건 진단

기존 답변을 OLD/NEW 원문에 맞춰 검토하라는 요청은 `maintain`, 원문·실제 제공 문맥·답변에서
조건 전달을 진단하라는 요청은 `recover`로 처리한다. `maintain`은 기존 답변을 명시적으로 읽는
유지보수 경로다. 아래 재생성과 새 답변의 독립 작성 경로에서는 해당 절의 기존 답변 분리 원칙을
그대로 적용한다. 두 경로 모두 독립 재유도 검토자는 질문과 원문에서 시작한다.

1. [매뉴얼 §6.1](../../../docs/common/process/internal_user_manual.md#evidence-workflows)의
   스키마에 맞춰 가져온 전체 원문 단위·판본·위치와 질문 범위를 `logs` 아래 JSON으로 준비한다.
   `maintain`은 짝지은 OLD/NEW 단위와 기존 답변을, `recover`는 상위 원문·실제 제공 문맥·현재
   답변과 추가 문자 예산을 사용한다.
2. 공통 실행기의 `--validate-only`로 입력을 확인한다. `--mode`에서 `maintain` 또는 `recover`를
   선택하고 `--input`에 JSON, `--output`에 새 logs 폴더를 지정해 실행한다. 기본은 현재 대화의
   에이전트가 단계별 판단을 작성하는 방식이다. 종료 코드 4이면 `receipt.json`의 `pending_task`를
   열고 `response_template`에 맞춰 실제 `agent`·`execution_id`·`result`를 담은 `submission.json`을
   작성한다. 같은 명령에 `--resume --response submission.json`을 추가해 검증하고 다음 단계로
   이어간다. 자동 CLI 실행을 선택할 때만 처음부터 `--runner-config`와 호출 예산을 명시한다.
   답변을 보지 않는 기준 작성과 독립적인 새 작성은 해당 task의 payload만 받은 새 문맥의
   에이전트·대화에 맡긴다. 새 문맥을 준비할 수 없으면 대기를 유지한다.
3. `recover`의 Stop·Uncertain·Ask·Acquire 판정과 조건별 검토를 읽는다. Ask는 기존 단위에
   주의를 재지정하고 Acquire는 준비한 원문 풀에서 예산 안의 단위를 추가해 한 번 다시 작성한다.
   새 다운로드·DB 조회는 원래 자료 조회 경로에서 수행한 뒤 새 패킷으로 준비한다.
4. `candidate.md`·`result.json`·`receipt.json`·`calls/`를 확인한다. 후보는 새 케이스의 원문·조회
   기록과 연결하고 Stage 7~9로 인수한다. CLI 종료 코드 0은 독립 검토할 후보, 3은 후속 처리가
   필요한 후보, 4는 현재 세션의 판단 결과 대기, 2는 입력·실행 오류다. 대기는 완료가 아니다.
5. 같은 실행의 단계별 대기는 기존 workflow 폴더에서 재개한다. 요청·원문·코드가 바뀐 개정은
   새 케이스·새 원장·새 실행 폴더를 사용한다. 이전 로그와 결과 파일의 경로·해시는
   당시 기록으로 보존하고, 최종 후보의 내용이 바뀌면 새 실행에서 다시 검토한다. 제공 패킷의 해시 대조와 실제
   DB 판본·출처의 확인을 구별하고, 원문의 완전성과 적용 범위는 조회 기록·독립 대조로 확인한다.

## 재생성 (지적을 받았을 때)

system_prompt §0.11 과 Rule 35 를 따른다. 지적은 맞춰야 할 답안이 아니라 새 검색의 입력이다.

1. **결함을 부류로 본다.** 이 답 하나의 문제인지, 규칙서 · 게이트 · 검색 도구의 문제인지 먼저 가린다. 뒤쪽이면 `/flywheel-cycle` 로 근본을 고친 뒤 이 절차로 돌아온다. 규칙 문구와 게이트는 항상 짝으로 바꾼다 (AGENTS.md §0.0).
2. **기존 답변을 활성 케이스 밖으로 옮긴다.** 재생성 중에는 열거나 입력에 포함하지 않는다(Rule 35 (b)). 이전 답변·조회 기록의 보존과 게이트 반례의 분리는 [케이스 안내의 재생성 절차](../../../docs/capability/answer/cases/README.md#답변-재생성과-반례-보존)를 따른다. 반례는 재생성 완료 후 별도 테스트 입력으로 관리한다.
3. **지적 항목마다 probe 를 새로 만든다.** 지적이 가리키는 조항 · 전제 · 예외를 corpus 에서 다시 찾고, corpus 가 담을 수 없는 것은 웹에서 원문을 가져온다. 다시 찾지 못한 지적은 아직 근거가 아니다.
4. Stage 3부터 새 조회 기록과 본문을 만든다. 본문이 없는 옛 로그를 의도적으로 갱신할 때만
   `--chunks`에 `--regenerate`를 추가한다.
5. Stage 7 전에 `$D/regen.json`에 `reason`, `reprobed`(재실행한 probe의 `name` 목록),
   `answer_sha256_after`(`sha256sum "$C/01_spectra_answer.md"`의 첫 필드)를 기록한다.
   `"$PY" -B "$W" --log "$C/retrieval_log.json" --regenerations "$D/regen.json"`으로
   이력을 추가한다. Stage 7~9에 따라 감사와 독립 검토를 마치고 최종 해시를 기록한 뒤 다시 감사한다(규칙 35).

## 보조 도구

모두 `scripts/capability/answer/answer_pipeline/` 에 있다. 각 파일 머리글에 사용법이 있다.

| 도구 | 쓰임 |
|---|---|
| `board_semantic_probe.py` | 의미검색 probe (Stage 3) |
| `board_fetch_chunks.py` | chunkId로 전체 본문 가져오기 (Stage 3) |
| `board_write_retrieval_log.py` | 가져온 본문 · probe · 외부 출처 조회 기록, 최종 답변 경로·해시 기록 (Stage 3 · 9) |
| `probe_entity_partitions.py` | 선택한 WG의 컬렉션에서 TDoc·CR·규격 번호 또는 절 ID 조회(Stage 3) |
| `corpus_membership.py` | spec의 corpus 적재 여부 조회·판정 기록 (Stage 5) |
| `complete_grounding_fullbody.py` | 인용 chunk 전체 본문을 로그에 보존 (Stage 5) |
| `retrieve.py` | 어휘 확장 · 어휘 스냅샷 · Feature 카탈로그 (Stage 2) |
| `generate_answer.py` | 기본 모드의 검색 맥락·식별자 검증, 명시적 evidence 모드의 공통 실행기 호출 |
| `verifier_loop.py` | 인용 chunk 본문으로 검증 프롬프트 작성 |
| `glossary_check.py` | 본문의 비표준 라벨 탐지 (Rule 4) |
| `deliberation_context.py` | 회의 숙의(메일) 맥락 주입 — 규범 본문이 결정 수량을 확정하지 않을 때의 라우팅은 Rule 34 |
| `audit_answer.py` | 감사 게이트 (Stage 7 · 9) |

<a id="이-절차가-보장하지-않는-것"></a>
## 기계 검사와 별도 검토의 역할

- 게이트는 원장의 span 이 해당 chunk 안에 있는지를 기계로 검사한다. 그 chunk 가 정말 질문 대상의 본문인지는 chunkId 로 드러낼 뿐, 판단은 승인 에이전트와 검토자가 한다.
- 파일을 재생성했는지 조심스럽게 다시 타이핑했는지는 어떤 게이트도 구별하지 못한다. 재생성 절차는 절차로 지킨다.
- 판정의 정확성은 여전히 추론의 책임이다. 완료 기준은 게이트 통과가 아니라 Stage 8 의 별도 검토자 재유도 일치다.
