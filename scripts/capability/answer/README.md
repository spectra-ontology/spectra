# scripts/capability/answer/ — 기능 B(질의응답) 코드

**답변 작성에 필요한 검색 · 근거 검증 · 평가 도구를 둔다.** 기능 폴더를 나누는 기준은
`axis.FUNCTIONAL_AXES["capability"]` 에, 그 아래에 어떤 기능 폴더가 있는지는
`axis.KINDS_BY_PATH["capability"]` 에 있다. 이 폴더에 두는 기준은 **"답변 작성 · 검색에만 쓰이는가"** 다.
특정 TSG 에 매이지 않으므로 `scripts/tsg/` 가 아니라 기능별 폴더 [`../`](../) 아래에 둔다.

같은 기능의 문서는 `docs/capability/answer/`, 실행 기록은 `logs/capability/answer/` 에 있다.

**답변 합성은 작업 세션(Claude 또는 Codex)이 수행하며**, 검색·근거 보존·검증 도구가 이를 지원합니다.
`reports/` 생성기는 승인된 로컬 에이전트 CLI를 통한 보고서 합성 경로도 제공합니다. 호출 여부와
허용 범위는 `AGENTS.md` §1.2 및 해당 작업의 명시적 권한을 따릅니다. 임베딩은 로컬 인코더를 사용합니다.
🔴 이미 확정한 답변을 **나중에 손으로 고치지 않는다.** 고칠 방법은 다시 생성하는 것뿐이다(규칙 Rule 35).

## 폴더 구성

| 폴더 · 파일 | 내용 |
|---|---|
| `answer_pipeline/` | 답변 작성 · 검증 · 평가 도구와 답변 규칙 기준 문서 `system_prompt.md` |
| `reports/` | 보고서 생성 스크립트 — 회의(meeting) · 동향(trend) · CSI port · 블록(block) 보고서와 블록 보고서 검증 · feature/modulation 결정 보고서 · 회의 전 검토(premeeting review). 출력은 `logs/capability/answer/reports/` 에 쓴다 |
| `check_answer_flywheel_store.py` | 답변 교훈 저장소의 선언된 항목 총계·사이클 계수를 대조한다. 대조할 선언이 없으면 실패하며, 교훈의 효과·진위는 판정하지 않는다 |

## `answer_pipeline/` 도구별 역할

역할 표는 구현이 수행하는 검색·형식 검사·프롬프트 생성 범위를 설명합니다.
인용의 진위·의미적 지지와 실행 결과의 완전성은 원문·입력·실행 기록·산출물을 함께 대조해 판단합니다.

| 도구 | 역할 |
|---|---|
| `retrieve.py` | domain_synonyms 후보 매칭과 catalog enum 조회를 제공하고, 장(章) 문맥·다단계(multi-hop) 참조 추출을 보조한다. `search_with_catalog_enum`은 의미검색을 실행하지 않는다 |
| `generate_answer.py` | 검색 기록(retrieval log) 생성과 인용 식별자·절 번호 대조. `--validate <answer.md>`는 검색 기록을 다시 만들고 대조한다 |
| `catalog_helpers.py` | 필터를 적용한 scroll과 문자열 조건으로 IE · section · capability family 후보를 조회한다. 명시적 상한은 후보 수를 제한하며, 조회 오류는 예외로 전파한다. 완료된 0건 요청도 기록한다 |
| `spec_registry.py` | 공유 YAML의 spec 식별자·소유 WG·역할 선언을 조회한다 |
| `release_provenance_cache.json` | `system_prompt.md`가 지정한 검증 후 누적 메모다. 원문 출처와 함께 읽으며 자동 로더의 실측 결과와 구분한다 |
| `corpus_membership.py` | 주어진 컬렉션의 spec 식별 필드와 설정된 RAN TS/TR 디렉토리를 조회한다. 적중 없이 필드 조회가 실패하면 판정을 보류한다. 디렉토리 존재는 DB 적재 증명이 아니다 |
| `deliberation_context.py` | 이메일 토론 맥락(E 계층)을 답변 입력에 추가 — 결정의 이유(why)를 보충할 때만 쓰고, 규범 내용(what)의 근거로는 쓰지 않는다(Rule 32) |
| `board_fetch_chunks.py` | chunkId로 첫 payload 본문을 조회한다. `--assets`는 기존 문서 색인·로컬 원본 경로와 해시도 확인한다. 임베딩 설정 없이 공통 HTTP를 사용한다 |
| `board_semantic_probe.py` | 컬렉션 선언에 따른 질의 임베딩과 벡터 검색 probe를 기록한다 |
| `board_workspace.py` | 개인 설정에 명시한 구축본·DB·컬렉션을 읽기 전용으로 조회한다. 범위·모델 선언과 DB 관측을 구분하고, 구축본별 환경에서 순차 검색·본문 회수·원본 요소 위치 확인을 수행한다. [사용법](../../../docs/common/process/internal_user_manual.md#workspace-queries) |
| `board_write_retrieval_log.py` | 입력 JSON의 본문·해시·검색 파라미터 선언값을 기록한다. 미확인 검색 파라미터는 null과 사유로 남긴다. `--reference-receipt`는 기존 기록과 값·타입·키 순서가 같은 과거 실행 메타데이터를 원본 경로·크기·해시·JSON pointer로 참조한다 |
| `probe_entity_partitions.py` | 선택 WG의 `ran{wg}_*` 컬렉션에서 네 식별 필드를 조회한다. 건수는 첫 적중 페이지이며 0건은 전체 코퍼스 부재 증명이 아니다 |
| `complete_grounding_fullbody.py` | ledger의 인용 span을 감사 모듈의 조회 본문과 대조하고 필요한 본문을 로그에 추가한다. 본문 전체성·권위성·의미적 지지의 검증 완료를 보장하지 않는다 |
| `glossary_check.py` | 검색 기록 문자열과 용어 표기의 어휘 겹침을 검사한다. 용어의 실제 존재·표준 정의·의미적 지지를 판정하는 검사는 아니다 |
| `audit_answer.py` | 답변 규칙 자동 감사 — 현재 적용 규칙 27종(1·3~6·8·9·13·14·16~26·28~30·32~35). 규칙과 교훈 번호의 대응표는 `docs/capability/answer/flywheel/lessons/rule_registry.yaml` |
| `verifier_loop.py` | 인용 식별자별로 로그의 첫 비어 있지 않은 `text` 또는 `text_preview` 문자열을 원문 그대로 모아 검토 프롬프트를 만든다(본문별 앞 1,500자). 본문 누락은 `missing_chunk_ids`에, 일부 본문을 확보한 경우에는 프롬프트에도 표시하며 누락 시 CLI는 exit 2를 반환한다. 의미적 판정은 검토 세션에서 수행한다 |
| `score_answers.py` | 유일한 질문 정본과 답변 ID로 6축 채점 프롬프트 worksheet를 새 출력 경로에 만든다. 기존 파일을 보존하며 입력·prompt·rubric SHA를 기록한다. 실제 점수는 승인된 채점 세션의 결과로 연결한다 |
| `evaluate_evolution.py` | 유효한 이전·현재 디렉터리의 유일한 질문 키로 답변을 짝지어 문자열 지표와 등록 문자열 패턴을 비교한다. 답변·패턴이 없으면 회귀 검사 미실행으로 표시하며, 품질 개선은 별도 평가로 판단한다. 첫 cycle은 빈 이전 디렉터리를 준비하고 보고서는 답변 디렉터리 밖에 둔다 |
| `test_retrieve.py` · `test_audit_gates.py` | 검색 통합 시험 · 감사 검사 각각에 대응하는 시험 |
| `test_corpus_membership.py` | 합성 컬렉션 응답·임시 디렉토리로 존재 조회와 오류 시 receipt 발급 보류를 확인하는 오프라인 회귀 시험 |
| `test_board_write_retrieval_log.py` | 검색 파라미터·감사 입력 기록, 명시적 답변 봉인, 원본 복원·입력 보호·원자적 갱신을 확인하는 오프라인 회귀 시험 |
| `test_board_fetch_chunks.py` · `test_board_workspace.py` | TR 식별정보·전체 본문 회수, 구축본별 환경과 컬렉션 연결, 선언·관측 구분, 응답 상한과 시간 초과 정리를 합성 입력으로 검사한다 |
| `test_evaluate_evolution.py` | 합성 답변·패턴으로 비교 범위, 빈 패턴·모호한 질문 키·유효하지 않은 디렉터리 거부와 입력 보존을 확인하는 오프라인 회귀 시험 |
| `test_deliberation_context.py` | 합성 의존성으로 정상 드라이버 경로·직접 이메일 블록 보존·페이지 순회·본문과 식별자 검증·중복 충돌 거절·채널별 오류 격리를 확인하는 오프라인 회귀 시험 |
| `system_prompt.md` | 🔴 답변 작성 규칙의 기준 문서 (§0 + Critical rules 1~35, 27 은 빠진 번호) |
| `PROMPT_IMPROVEMENT_PRINCIPLES.md` | 답변 규칙을 고칠 때 지킬 원칙 |
| `testdata/` | 재현 시험 입력 |

정형 RAN 보조 컬렉션의 생성 코드와 회귀 시험은 [Phase-7 공용 도구](../../tsg/RAN/formal/common/README.md#phase-7-보조-컬렉션)에서 찾습니다.

## 사용

`generate_answer.py --ran-number 1..5`는 어휘 사전과 catalog 조회 후보를 만드는 WG 범위를
선택한다. 기본값은 RAN1이다. 활성 사전 그룹의 `related_ies_38_331` 및
`related_sections`에 선언된 RRC IE locator는 원래 필드·그룹·활성 용어와 함께
`_catalog_candidate_seeds`에 보존한다. 이 후보를 읽고 실제 원문이 질문을 지지하는지
답변 세션에서 판단한다. `expanded_queries`는 어휘 맥락으로 유지한다.

```bash
python3 scripts/capability/answer/answer_pipeline/generate_answer.py --q QUESTION_ID --validate answer.md
python3 scripts/capability/answer/answer_pipeline/generate_answer.py --q QUESTION_ID --ran-number 2 --question-text "English canonical question"
python3 scripts/capability/answer/answer_pipeline/audit_answer.py --all
python3 scripts/capability/answer/answer_pipeline/test_retrieve.py
python3 scripts/capability/answer/answer_pipeline/test_vocab_candidate_routing.py
python3 scripts/capability/answer/answer_pipeline/test_corpus_membership.py
python3 scripts/capability/answer/answer_pipeline/test_board_write_retrieval_log.py
python3 scripts/capability/answer/answer_pipeline/test_evaluate_evolution.py
python3 scripts/capability/answer/answer_pipeline/test_deliberation_context.py
```

<a id="retrieval-records"></a>
### 조회 기록과 답변 봉인

작업팩의 설치 해석기 `PY`를 사용한다. `C`는 실제 케이스, `D`는 해당 검색의 중간 파일 폴더로 바꾼다.
실제 조회한 자료에 해당하는 옵션만 사용한다. `--dry-run`을 추가하면 파일을 쓰기 전에 입력을 검사한다.

```bash
C=docs/capability/answer/cases/local_question
D=logs/capability/answer/local_question
W=scripts/capability/answer/answer_pipeline/board_write_retrieval_log.py
"$PY" -B "$W" --log "$C/retrieval_log.json" --chunks "$D/chunks.json" \
  --probes "$D/probes.json" --probe-results "$D/probe_results.json" \
  --toc-sweep "$D/sweep.json" --hit-dispositions "$D/hits.json" \
  --web-receipts "$D/web_receipts.json"
```

검색 요청과 결과는 `name`으로 연결한다. 같은 목록에서 조건을 바꿔 다시 검색할 때도 각각 다른 이름을
지정한다. 한 검색의 여러 결과는 해당 행의 `hits`에 담는다.

`--chunks`는 검색 원문과 해시를 저장하며 기존 답변 해시는 유지한다. 아래 네 옵션은
`--chunks`와 함께 쓰거나 기존 원장에 `--log`와 함께 따로 적용한다. 재생성 이력은 누적하고
나머지 항목은 지정한 것만 교체하므로 해당 항목의 전체 기록을 준다.

| 옵션 | JSON 입력 |
|---|---|
| `--toc-sweep` | 규격별 `spec`, `sections_enumerated`(열거한 절 수 또는 절 목록), `candidates_read`(본문을 읽은 후보 절 목록) |
| `--hit-dispositions` | `chunkId`, `reason`, `read_chars`를 담은 목록. 1순위 hit의 처분에는 열람량을 남긴다. 조회 실패는 0으로 기록한다 |
| `--corpus-membership-receipts` | `corpus_membership.py --out`이 만든 규격별 조회 범위와 판정 파일 |
| `--regenerations` | 재생성 후 `reason`, `reprobed`(다시 실행해 기록한 probe의 `name` 목록), `answer_sha256_after`(새 답변 원본의 SHA-256)를 담은 레코드 |

재생성 때는 `sha256sum "$C/01_spectra_answer.md"`의 첫 필드를 사용해 새 기록을 준비한다.
`"$PY" -B "$W" --log "$C/retrieval_log.json" --regenerations "$D/regen.json"`으로 추가한다.
[감사](../../../docs/capability/answer/flywheel/process/audit-tools.md#answer-audit-checks)와 독립 검토를 마치면
아래 명령으로 `provenance.answer_sha256`과 기록 시각을 저장한다. 재생성한 답변은 처음 해시를
저장할 때도 최신 재생성 기록의 해시와 다시 실행한 검색 이름을 대조한다. 저장 후 감사를 다시 실행한다.

```bash
"$PY" -B "$W" --log "$C/retrieval_log.json" --seal-answer
```

## 파일 이름

파일 이름에 `_v[N]` · 날짜 · `_FINAL` 을 붙이지 않는다. 버전은 `__version__`, docstring 의
`## Changelog`, git history 로 관리한다. 오래된 파일은 `git rm` 으로 지우고 `_archived/` 폴더를 만들지
않는다(지난 내용은 git history 에 남는다). 기준 문서는 `docs/common/standards/naming_conventions.md`.

## 관련 문서

- `docs/capability/answer/` — standards · cases · evaluation · flywheel · reports
- `docs/capability/answer/flywheel/lessons/taxonomy.yaml` — 교훈 분류(R1~)와 답변 규칙의 대응
- [extraction_policy.md](../../../docs/tsg/build/standards/extraction_policy.md) — P1.1b/1c 정책
- [reembedding_policy.md](../../../docs/tsg/build/standards/reembedding_policy.md) — P2b 정책
