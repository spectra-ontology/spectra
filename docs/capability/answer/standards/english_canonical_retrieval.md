# English-Canonical Retrieval 표준 (Query-Language Canonicalization)

> 답변 파이프라인의 검색어는 **질문 언어와 관계없이 검색 의도를 옮긴 영문으로 작성**한다.
> 본 문서가 이 정책의 정본이며, `system_prompt.md §0.4 item 0`의 규칙과
> `§0.6` 체크리스트가 이를 적용한다.

---

## 1. 원칙 (PRIMARY)

corpus(Qdrant spec/CR/TDoc/TR 본문, Neo4j section title)는 **영문**이다. 따라서 인덱스에 닿는 **모든 질의**
— 의미 임베딩 probe text, IE/section enumeration, ToC sweep 용어, Cypher 문자열 필터 —
는 **영문 canonical 형**이어야 한다.

**기존 인코더 정책 변경과 측정 기록.** 초기 정책은 영문 전용 인코더를 근거로 삼았다.
현재 인코더는 `embedding_registry`의 선언을 따르며 다국어로 훈련된 모델이다.
§1.2의 기존 재측정에서는 영문 검색어의 순위가 더 높은 사례가 많아 영문 검색어 정책을 유지했다.

질문이 영어가 아니면(한국어, 그 외 어떤 언어든) 답변 세션이 **먼저 질문의 검색 의도를
영어로 번역**하고, retrieval·context 빌드 단계 **전체**를 그 영문 형으로 수행한다.
**최종 답변은 사용자가 요청한 언어로 작성한다.** 별도 지정이 없으면 질문의 언어를 따른다(§0.0).

```
질문(임의 언어)
  └─▶ [번역: 검색 의도 → 영문 canonical]   ← Claude Code·Codex 작업 세션 직접 수행 (AGENTS.md §1.2)
        └─▶ Qdrant 의미검색 + Neo4j 구조질의 (영문)
              └─▶ retrieval context (영문)
                    └─▶ 답변 작성 (요청한 언어, 지정이 없으면 질문의 언어)
```

### 1.1 왜 영문 canonical인가 (root cause)

비영어 검색어와 영문 본문의 언어 차이가 회수 결과에 미치는 영향을 기존 실행에서 확인했다.
실측 사례(이전 원격 공간에서 측정): 순우리말 조어 "비지상"은 "non-terrestrial"과 어휘중첩이 0이라
당시 인코더가 정렬하지 못해 NTN 문서(38.811)를 회수하지 못했다
(영어 "non-terrestrial network"는 38.811을 dominant 0.573으로 정상 회수).

답변 파이프라인에서는 **비영어 질문의 검색 의도를 영문으로 옮긴 뒤 임베딩**한다.
이 절차는 영문 본문을 검색할 때 사용할 질의 언어를 통일한다.

### 1.2 기존 공간 측정 기록

다섯 WG 와 TSG_RAN 의 phase-7/9 CQ 에서 한국어가 들어 있는 질의 59건(RAN4 와 RAN5 phase-9 에는
없다)을 골라, 같은 CQ 의 기대 절이 dense 검색 몇 위에 오는지를 세 형태로 측정했다 — 한국어 원문(KO) ·
한국어 원문과 FLOOR 확장어 하나하나를 따로 검색해 절마다 가장 높은 점수로 합친 것(FLOOR) ·
영문 검색어(EN). 측정 스크립트와 행별 순위는
`logs/common/reembedding/local-space-migration/english-canonical/` 에 있다.

| 비교 | 결과 |
| --- | --- |
| recall_at 안에 든 행 (59) | EN 48 · KO 46 |
| 행별 순위 EN vs KO (이김:짐) | 23 : 8 |
| 행별 순위 KO vs FLOOR (사전이 있는 32행) | 19 : 4 |
| recall_at 안에 든 행 (사전이 있는 32행) | EN 23 · KO 22 · FLOOR 15 |

전체 비교에서는 영문 검색어의 순위가 더 높은 사례가 많았다. 한국어 검색어의 순위가 더 높은
사례는 RAN5 phase-7에 집중됐다(3:1로 한국어 우세). 번역할 때는 질문의 검색 의도를 보존하며,
단어별 대응만으로 검색어를 만들지 않는다.

이 수치는 **해당 측정 시점의 잠정 결과**이다. 당시 RAN1 phase-7 컬렉션만 재구축이 끝났고 나머지
phase-7/9 컬렉션은 CQ 근원 수정 트랙의 재구축 대상이었다. 후속 재구축 결과에 이 수치를 적용할 때는
같은 스크립트로 다시 측정하고 이 절의 수치를 갱신한다.

---

## 2. 3-레이어 아키텍처

| 레이어 | 위치 | 역할 |
| --- | --- | --- |
| **PRIMARY** | 답변 세션(독트린 `system_prompt §0.4 item 0`) | 모든 언어의 질문을 검색 전 영문으로 번역 (Claude Code·Codex 작업 세션 직접 수행) |
| **FLOOR** | `scripts/capability/answer/answer_pipeline/retrieve.py` | korean-activator — 질문에 쓰인 한국어 표현을 도메인 사전으로 영문 `ts_terms` 에 잇는다. 결과(`expanded_queries`)는 vocab 스냅샷의 맥락 정보로만 쓰이고 **검색 질의로 쓰이지 않는다** |
| **MEASUREMENT** | `scripts/tsg/RAN/formal/**/phase-{6,7,8,9}/validation/01_validate_search.py` (incl. TSG_RAN) | 번역 전 raw 쿼리를 그대로 임베딩하여 모델의 native cross-lingual 검색 능력을 측정. 영문 canonicalization 미적용(적용 시 측정 조건 변경) |

### 2.1 FLOOR(retrieve.py korean-activator)는 왜 남기나

FLOOR 가 하는 일은 질문에 쓰인 한국어 표현이 어느 사전 항목(ts_terms)에 대응하는지를 vocab 스냅샷에
적는 것이다. 이 확장은 검색 질의로 들어가지 않는다 — `expanded_queries` 를 읽는 곳은 개수를 세는
`generate_answer.py` 한 곳뿐이다.

확장을 검색에 섞지 않는 것은 실측으로도 맞다. §1.2 에서 원문과 확장어를 각각 검색해 합친 결과는
사전이 있는 32행 중 19행에서 한국어 원문만 검색한 것보다 순위가 나빴고(나은 행 4), recall_at 안에
든 행도 15건에 그쳤다. 확장어는 질문마다 9~109 개가 나온다(어느 확장어가 순위를 밀어냈는지는
재지 않았다). 그래서 FLOOR 는 맥락
정보로만 남기고, 한국어 질문의 검색 품질은 PRIMARY(영문 canonical 질의)가 맡는다.
남기는 이유: ① 사전 적중 여부가 답변 세션의 용어 판단에 쓰인다 ② `korean` 부재 시 동작 불변
③ deterministic(LLM 호출 0).

korean-activator 구현: 도메인 사전(`ontology/config/tsg/RAN/formal/RAN{N}/domain_synonyms.json`)에
기존 `korean` 표기를 ts_terms와 함께 synonym **activator**로 읽되, 확장
**타깃은 영문 `ts_terms`로 유지**. `korean` 타입 분기(RAN1~4=list / RAN5=str →
`if isinstance(korean, str): korean = [korean]`). 상세 메모리
`lesson_cross_lingual_matcher_korean_activator`.

### 2.2 MEASUREMENT(validator)는 왜 raw인가

검증기는 raw 쿼리를 입력해 **인덱스가 속한 임베딩 공간의 인코더**의 cross-lingual 검색 능력을
측정한다(`feedback_fixes_must_generalize`). 영문 canonicalization을 적용하면 입력 조건이 바뀌므로
이 검증 경로에는 적용하지 않는다. 인코더가 바뀌면 같은 raw 입력으로 다시 측정하여 순위·판정을 기록한다.
기존 실행에서 관측한 CQ의 FAIL(예 **TSGTR-CQ-7-1** "비지상 네트워크")도 해당 조건과 함께 보존한다.
영문 canonical은 **production 답변 파이프라인에만** 적용된다.

---

## 3. 적용 범위 (전수조사 결과)

질문이 인덱스에 닿는 진입점을 전수 분류:

| 카테고리 | 스크립트 | 정책 |
| --- | --- | --- |
| **C. Production answer pipeline** | `scripts/capability/answer/answer_pipeline/{generate_answer,retrieve}.py` | **PRIMARY 적용** — 영문 canonical 질의. FLOOR(retrieve.py) 보유 |
| **A. Validators (측정)** | `scripts/tsg/RAN/formal/**/phase-{6,7,8,9}/validation/01_validate_search.py`, phase-6 `04/05`, TSG_RAN phase-9 `01` | **raw 유지** — 번역 전 쿼리로 모델의 cross-lingual 검색 능력 측정 |
| **B. Report generators** | `scripts/capability/answer/reports/generate_*.py` | **이미 영문** — 하드코딩 영문 seed query 상수 사용(de facto 영문 canonical) |
| **D. 기타 평가** | `scripts/common/cq/data-quality/llm_relevance_eval.py` 등 | 해당 시 측정 의미면 raw, production 의미면 영문 |

> 답변 합성은 작업 세션(Claude 또는 Codex)이 직접 수행(`board_semantic_probe.py` 등 타 세션 자산 불간섭).

---

## 4. 작업 세션과 호출 권한

영문 검색 의도의 번역은 **답변 작업 세션(Claude 또는 Codex)이 inline으로** 수행합니다.
`AGENTS.md` §1.2에 따라 임베딩은 로컬 `BAAI/bge-m3`를 사용합니다. Codex의 직접 연구·모델 호출은
승인 범위 안에서 가능하며, OpenRouter와 gemini 자동 호출은 사용하지 않습니다. 승인 범위 밖의
외부 호출에는 명시적 허락이 필요합니다. 영문 canonical 질의는 작업 세션이 작성합니다.
과거 근거 기록의 `claude-direct` 값은 당시 producer/validator 식별자로 보존합니다.

---

## 5. Enforcement & 검증

- **독트린**: `system_prompt.md §0.4 item 0`(PRIMARY 선언 + FLOOR/MEASUREMENT 구분).
- **체크리스트**: `system_prompt.md §0.6` — 비영어 질문 시 검색 전 영문 번역 여부 self-check.
- **회귀 가드**: `scripts/capability/answer/answer_pipeline/test_retrieve.py` —
  cross-lingual 메커니즘 테스트(특정 용어 아닌 **메커니즘** 검증 +
  RAN5 str-typed `korean` 비충돌). FLOOR가 backward-compatible함을 보장.
- **domain-vocab 4-layer L4** 게이트(critical 12/12)는 korean-activator와 직교 → 영향 0.

---

## 6. 관련 문서

- 독트린: `scripts/capability/answer/answer_pipeline/system_prompt.md` §0.4 item 0 / §0.6
- FLOOR 구현: `scripts/capability/answer/answer_pipeline/retrieve.py`
  (`expand_query_with_synonyms` / `identify_activated_groups`)
- 번역 전 쿼리의 평가 기록: `docs/tsg/RAN/formal/TSG_RAN/phase-9/README.md`, 동 `design-spec/tr_vectordb_spec.md`
- domain-vocab 통합: `docs/capability/answer/standards/cross_wg_retrieval.md`,
  `scripts/capability/answer/answer_pipeline/system_prompt.md` Rule 21·22
- 에이전트·로컬 임베딩 정책: `CLAUDE.md` §1.2. 영어 검색 정규화·한국어 activator·RAW 검증 구분은 이 문서와 `scripts/capability/answer/answer_pipeline/system_prompt.md` §0.4 item 0의 계약을 따릅니다
