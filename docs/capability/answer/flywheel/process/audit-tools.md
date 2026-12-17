# 답변 개선 주기의 감사 도구

개선 주기의 ⑤ 자동 감사와 ⑦ 관련 문서 정합 단계에서 사용하는 도구입니다.
도구별 실행 단계와 검사 범위는 아래 표에서 확인합니다.

진행 순서와 완료 조건은 [표준 절차](flywheel-process.md)를 따릅니다.

---

## 1. 도구 매트릭스

| # | 도구 | 위치 | Cycle 단계 | 검증 영역 |
|---|---|---|---|---|
| 1 | `check_dead_code.py` | `scripts/common/data-integrity/` | ③ fix 후 | 정의됐지만 callee 0 함수 검출 (L1 layer) |
| 2 | `audit_domain_vocab_4_layer.py` | `scripts/common/data-integrity/` | ⑤ ⑦ | L1/L2 문자열 · L3 규칙 번호/키워드 · L4 사전 읽기/커버리지 조건 |
| 3 | `audit_capability_mapping_coverage.py` | `scripts/tsg/RAN/domain-vocab/` | ⑤ ⑦ | L4 사전 critical term coverage (12 critical term × 6 dict) |
| 4 | `audit_answer.py` | `scripts/capability/answer/answer_pipeline/` | ⑤ | 답변 본문·원장 Rule 자동 검증 (per answer — 검사하는 Rule 집합의 정본은 도구 자신의 `"rule"` 필드) |
| 5 | `test_retrieve.py` | `scripts/capability/answer/answer_pipeline/` | ⑤ | `--portable` 오프라인 검색 검사 또는 WG별 사전·기능 카탈로그·Qdrant 통합 검사 |
| 6 | `audit_classtype_coverage.py` | `scripts/tsg/RAN/formal/common/classification/` | ⑤ ⑦ | Qdrant classType + Neo4j label 회귀 0 + baseline 변동 감지 |
| 7 | `validate_feature_catalog.py` | `scripts/common/ontology/` | ③ ⑤ | Feature catalog IE/section/cap 항목 Qdrant cross-check (self-bias 통제) |
| 8 | `apply_base_to_ran.py` | `scripts/tsg/RAN/domain-vocab/` | ③ | BASE.json critical group → 5 RAN dict 동기화 (idempotent) |
| 9 | `audit_docs_consistency.py` | `scripts/common/data-integrity/` | ⑦ | 지정 파일의 `any_of` 키워드 존재 (12 check; 내용 정합·실제 KG 값은 보지 않음) |
| **10** | **`evaluate_evolution.py`** ⭐ | **`scripts/capability/answer/answer_pipeline/`** | **⑥a** | **prev vs curr 답변 정량 diff + 회귀 검출 + 진화 보고서** |
| 11 | `audit_entity_coverage.py` | `scripts/common/data-integrity/` | ⑤ ⑦ | v3.0 entity layer 커버리지 (E-01~E-07, 5 RAN) — cycle-03 신설 |
| 12 | `audit_script_header.py` | `scripts/common/data-integrity/` | ⑤ ⑦ | 신규 스크립트 헤더 규약 (S-01~S-06: shebang/docstring/Spec/Cycle/LLM 선언) — cycle-03 신설 |
| 13 | `test_audit_gates.py` | `scripts/capability/answer/answer_pipeline/` | ③ ⑤ | 게이트 **자신**의 회귀 fixture — 합성 원장(부류) + 사고 원장 replay. 판정뿐 아니라 "무엇을 지목했는가"까지 assert — cycle-32 신설 |

추가 보조 도구:
- `load_feature_instances_neo4j.py` — F-1.6 KG Feature 적재
- `classify_sections.py` / `classify_procedures.py` — v2.0+v2.1 Qdrant payload SET
- `add_neo4j_section_labels.py` — Neo4j label 적재

---

## 2. 단계별 실행 예시

아래 `$PY`는 작업팩에 기록된 설치 해석기의 절대경로입니다.
설정 방법은 [사용자 매뉴얼 2절](../../../../common/process/internal_user_manual.md#2-설치-환경과-구축-범위-확인)을 따릅니다.
`<사이클ID>`와 `<사이클 디렉토리>`는 실제 실행에 맞게 바꿉니다. 사이클 기록은
`docs/capability/answer/flywheel/cycles/cycle-{NN}-{슬러그}-{날짜}/`에 둡니다.

### 배포 직후 또는 TS 한 건만 구축한 환경

설치한 해석기로 배포본의 규격 선언과 합성 사례를 오프라인에서 검사합니다.
`test_retrieve.py`는 `unittest discover`에서도 `--portable`과 같은 범위를 실행합니다.

```bash
"$PY" -B scripts/capability/answer/answer_pipeline/test_retrieve.py --portable
"$PY" -B scripts/capability/answer/answer_pipeline/test_audit_gates.py --portable
```

검색 검사는 임시 WG 사전을 추가하기 전후에 같은 질문을 실행합니다.
`domain_synonyms.json`이 없으면 `generate_answer.py`는 `expanded_queries`에 원래 질문 한 건을
유지하고 `_domain_vocab.vocab_gaps`에 사전 공백을 기록합니다. 이때 카탈로그 합계가 0인 이유는
조회 후보가 생성되지 않았기 때문입니다. 조회 기록의 열거 목록이 비어 있으면 이 경우에 해당하며,
실제로 조회한 결과가 0건이면 해당 목록에 `status=completed`, `count=0`인 행이 남습니다.

### 전체 통합 검사와 개선 주기 감사

옵션 없이 실행하는 `test_retrieve.py`는 RAN1~5의 생성된 사전, 공통 기능 카탈로그,
ASN.1을 포함한 여러 WG의 Qdrant 컬렉션과 `logs/capability/answer/improvements/q1_retrieval_log.json`을
사용합니다. 실패·오류·건너뛴 검사가 있으면 이 스크립트의 종료 코드는 1입니다.
오프라인 검사와 통합 검사 결과는 구분해 기록합니다. 기본 `test_audit_gates.py`에는 개발 환경의 재현 사례도 포함됩니다.

```bash
# ⑤ 답변 자동 감사
"$PY" -B scripts/capability/answer/answer_pipeline/test_retrieve.py
"$PY" -B scripts/capability/answer/answer_pipeline/test_audit_gates.py
"$PY" -B scripts/capability/answer/answer_pipeline/audit_answer.py --all --strict
"$PY" -B scripts/capability/answer/answer_pipeline/audit_answer.py --code-neutrality
"$PY" -B scripts/capability/answer/answer_pipeline/audit_answer.py --doctrine-scan
"$PY" -B scripts/common/data-integrity/check_dead_code.py --strict

# ⑥a 로컬 케이스 회귀 검증
"$PY" -B scripts/capability/answer/answer_pipeline/evaluate_evolution.py \
    --prev-dir "logs/capability/answer/flywheel/<사이클ID>/previous/" \
    --curr-dir "logs/capability/answer/flywheel/<사이클ID>/current/" \
    --output "<사이클 디렉토리>/evolution-validation.md" \
    --strict   # 회귀 0건 의무

# ⑦ 관련 문서 정합 검증
"$PY" -B scripts/common/data-integrity/test_audit_domain_vocab_4_layer.py
"$PY" -B scripts/common/data-integrity/audit_domain_vocab_4_layer.py --strict
"$PY" -B scripts/tsg/RAN/domain-vocab/audit_capability_mapping_coverage.py
"$PY" -B scripts/tsg/RAN/formal/common/classification/audit_classtype_coverage.py
"$PY" -B scripts/common/ontology/validate_feature_catalog.py
"$PY" -B scripts/common/data-integrity/audit_docs_consistency.py --strict
```

회귀 비교 폴더에는 [표준 절차 ④·⑥a](flywheel-process.md#④-답변-재생성)에 따라
같은 질문의 답변 본문을 같은 파일명으로 둡니다. 개발 벤치마크를 별도로 운영한다면
`--prev-dir`·`--curr-dir`에 해당 답변 디렉토리를 지정합니다.

위 명령 중 진단 모드를 제공하는 도구는 실패를 출력한 뒤 종료 코드 0을 반환할 수 있습니다.
종료 코드와 개별 판정을 함께 확인하세요. 문서 키워드 감사는 지정한 표현의 존재를,
4-layer 감사는 등록된 문자열·규칙·사전의 조건을 검사합니다. 실제 문서 갱신과 내용 정합,
호출·모델 입력 전달·답변의 규칙 적용·별칭 정확성은 해당 코드와 결과를 별도로 대조합니다.
⑦의 검사나 실제 적용 확인이 끝나지 않았다면 완료로 기록하지 않고, 해당 항목을 해결한 뒤
다음 개선 주기를 시작합니다.

<a id="answer-audit-checks"></a>
### 답변 감사에서 확인할 세 가지

- **규격 번호**에 `38.331에`, `38.141-2에서는`처럼 조사가 붙어도 번호와 분책을 그대로 읽습니다.
  규격 미적재 주장은 `ABSENCE-RECEIPT`에서 해당 규격의 `corpus_membership_receipts` 판정과
  현재 코퍼스를 대조합니다. 조항 부재 주장은 Rule 30에서 같은 규격의 목차 조사와 후보 절 열람 기록을 확인합니다.
- **아래첨자 값**을 살려 인용하세요. R47은 `K<sub>1</sub>`, `K₁`, `K1`을 같은 값으로 대조합니다.
  구절을 생략할 때는 `[…]` 또는 `[...]`로 표시하세요. 답변 인용 속 `…`와 `...`은
  원문 문자로 대조합니다. 코퍼스 인용은 생략 전후가 한 번에 조회한 같은 본문과 근거 원장 한 행에
  원문 순서대로 있어야 합니다. 독립 검토에서는 생략한 조건과 해석까지 원문과 대조합니다.
- Rule 3·8·33의 **검색 건수**에는 `probes`나 `discovery_probes`의 검색 행과 다른 키에 라벨과 결과를
  함께 기록한 검색이 포함됩니다. 기존 기록에서 이름이 겹쳐도 행별로 셉니다. 새 검색은
  요청과 결과를 구분하도록 한 번에 실행하는 검색마다 고유한 `name`을 지정합니다.
  개별 hit, 본문 열람, hit 처분, 재생성 이력은 검색 건수에서 제외합니다.

---

## 3. Cycle별 baseline (회귀 비교 기준)

### 3.1 cycle-01 종료

| Indicator | Baseline |
|---|---|
| Integration tests | 16/16 PASS |
| 답변 audit (Rule 1-24) | 36/36 PASS |
| Dead code | 0건 |
| 4-layer domain vocab | 4/4 PASS |
| Critical term coverage | BASE + 5 RAN 모두 12/12 (100%) |
| capability_aliases total | 216 entries |
| Qdrant classType | 48,399 chunks |
| Neo4j v2 labels | 51,135 nodes |
| Feature catalog cross-check | IE 55/55 + Section 43/43 + Cap 18/18 = 100% |
| SHACL conformance | pyshacl Conforms: True |
| Docs consistency | 12/12 PASS |
| **Evolution validation (v3→v4.1)** | **0 regressions + 5 positive signals (Rule +88 / Feature +91 / 38.133 +16 / vocab gap +12 / self-bias +4)** |

### 3.2 cycle-02 종료 (Q4 LTM 결함 D-A/D-B fix)

| Indicator | 변화 |
|---|---|
| system_prompt rules | 24 → **26** (Rule 25 disjoint feature + Rule 26 items_extracted verbatim) |
| Feature catalog | 20 → **22** (CPC + CPAC 추가, disjoint_feature_groups 6 pair 정의) |
| Feature 인스턴스 (Neo4j) | 0 → **110** (22 × 5 WG, cycle-02 인스턴스화) |
| audit_answer Rule 25/26 추가 | (cycle-02 신규) |
| Evolution validation v5 | 0 regressions, Q4 D-A §3.6 disjoint separation + D-B §7 cap verbatim 모두 적용 |

### 3.3 cycle-03 종료 (Ontology v3.0 entity layer independence)

| Indicator | Baseline |
|---|---|
| Ontology version | v2.1 → **v3.0.0 (MAJOR — BREAKING)** |
| SHACL shapes | v2.1 → **v3.0.0 동기화** (5 entity shape + granularity/definedInSection/asn1ChunkId + Feature specialisation property + namespace 정정) |
| Neo4j entity item-level | 0 → **30,307** (RRCParameter 5,231 + CapabilityItem 86 + Procedure 220 + PerformanceRequirement 20,449 + ConformanceTest 4,211) |
| Neo4j v2.x section legacy (보존) | 51,135 → 50,878 (분류 재정렬) |
| definedInSection edges | 0 → **30,087** (RAN1 79 + RAN2 2,338 + RAN3 3,010 + RAN4 21,575 + RAN5 3,085) |
| disjointWith edges | 0 → **60** (30 pair × 양방향 symmetric) |
| audit 도구 | 10 → **12** (audit_entity_coverage + audit_script_header 신규) |
| audit_entity_coverage | 5 RAN **0 violations** (E-01~E-07) |
| Phase J finding | v3 entity-layer가 v2 prose hallucination 자동 검출: Q1 29→28 LTM items (-1), Q4 28→25 (-3) |

### 3.4 cycle 누적 정합

| Indicator | 누적 값 |
|---|---|
| 통합 무결성 게이트 | **7/7 PASS** (directory_policy / baseline_drift / backfill_patterns / spec_residue / broken_refs / entity_coverage / script_header) |
| 신규 영역 헤더 의무 (S-01~S-06) | **0% 위반** (59 파일) |
| 외부 LLM 자동 호출 가드 | **이 감사 도구의 호출 0건** — 모델 실행 주체·승인 범위는 현행 §1.2와 사용자 지시를 따른다. 실제 호출 경로가 없는 설정 항목이 다시 선언되는 것은 `check_config_knob_liveness.py` 가 거절한다 |
| Public mirror 누출 검사 | **CRITICAL 0건** (defense-in-depth 2단계 검증) |

다음 cycle ⑤/⑦ 단계 시 본 누적 baseline 대비 회귀 0건 의무.

---

## 4. 신규 audit 도구 추가 시 절차 (다음 cycle ③ 또는 δ 단계)

신규 결함 type 발견 시 audit 도구 신설:
1. 도구 작성 (해당 결함 type 자동 검출)
2. 본 catalog `audit-tools.md`에 등재 (위 표 추가)
3. cycle ⑤ 또는 ⑦ sequence에 추가
4. baseline 측정 + 본 §3에 기록
5. `audit_docs_consistency.py` CHECKS list에 필요한 파일·키워드 검사 추가 (내용 정합은 별도 대조)

---

## 5. 도구의 자기 검증 — meta-audit

위 catalog를 대상으로 하는 보조 검사:
- `audit_docs_consistency.py`의 12 check 중 2개 = "Flywheel 4 핵심 docs 존재" + "⑥a 진화 검증 도구 + 1차 cycle baseline"
- 본 catalog 추가/삭제 시 audit_docs_consistency.py CHECKS 동기화 의무
