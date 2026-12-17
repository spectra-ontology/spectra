# English-canonical retrieval standard (query-language normalization)

**English** · [한국어](../../../../capability/answer/standards/english_canonical_retrieval.md)

> Write search queries in **English that captures the user's search intent**, regardless of the language of the question.
> This document defines the policy. The rule in `system_prompt.md` §0.4 item 0 and the checklist in §0.6 apply it.

---

## 1. Primary policy

The indexed corpus is primarily English in these retrieval paths (spec, CR, TDoc, and TR text in Qdrant and clause titles in Neo4j). **Use canonical English for every query that touches the index**, including semantic embedding probes, IE and clause enumeration, table-of-contents sweeps, and Cypher text filters.

**How the encoder policy changed.** The original version of this policy was based on an English-only encoder. The encoder declared in `embedding_registry` was trained on multiple languages. The earlier remeasurement in §1.2 found that English queries ranked the expected clauses higher in more cases, so the query-language policy was retained.

For a question in Korean or any other non-English language, the answer session **first translates the search intent into English**. It uses that English form throughout retrieval and context building. **Write the final answer in the language the user requests.** If unspecified, use the question's language (§0.0).

```
Question in any language
  └─▶ Express its search intent in canonical English  ← active Claude Code or Codex session (AGENTS.md §1.2)
        └─▶ Qdrant semantic search and Neo4j structured queries (English)
              └─▶ Retrieval context (English)
                    └─▶ Answer in the requested language, or the question's language if unspecified
```

### 1.1 Why use canonical English

Earlier runs identified a mismatch between non-English queries and English source text. In one earlier remote embedding space, the Korean expression “비지상” had no lexical overlap with “non-terrestrial.” The encoder failed to align them and did not retrieve the NTN document 38.811. “Non-terrestrial network” retrieved it as the dominant result at 0.573.

The answer pipeline expresses non-English search intent in English before embedding the query. That gives retrieval over English text a consistent query language.

### 1.2 Measurements in the earlier embedding space

The comparison used 59 queries containing Korean from Phase 7 and 9 competency questions (CQs) in the five WGs and TSG_RAN. RAN4 and RAN5 Phase 9 had none. For the same CQ, each measurement recorded the dense retrieval rank of the expected clause under three conditions. KO used the original Korean query, FLOOR searched that query and each expansion term separately and kept the highest score per clause, and EN used an English query. The script and per-row ranks are under `logs/common/reembedding/local-space-migration/english-canonical/`.

| Comparison | Result |
| --- | --- |
| Rows meeting the `recall_at` cutoff (59) | EN 48, KO 46 |
| Per-row ranks, EN vs. KO (wins and losses) | 23 to 8 |
| Per-row ranks, KO vs. FLOOR (32 rows with a dictionary) | 19 to 4 |
| Rows meeting the `recall_at` cutoff (32 with a dictionary) | EN 23, KO 22, FLOOR 15 |

English ranked higher in more cases overall. Korean wins clustered in RAN5 Phase 7, where Korean beat English 3 to 1. Preserve the original search intent in translation instead of constructing a word-for-word query.

These are **provisional results for that measurement setup**. Only the RAN1 Phase 7 collection had been rebuilt at the time. The remaining Phase 7 and 9 collections were scheduled for rebuilding alongside corrections to the source CQs. To apply this comparison after a later rebuild, rerun the same script and update the figures here.

---

## 2. Three-layer architecture

| Layer | Where it runs | Role |
| --- | --- | --- |
| **PRIMARY** | Active answer session (rule in `system_prompt` §0.4 item 0) | The active Claude Code or Codex session expresses questions in English before retrieval |
| **FLOOR** | `scripts/capability/answer/answer_pipeline/retrieve.py` | The Korean activator maps Korean expressions in the question to English `ts_terms` through the domain dictionary. The resulting `expanded_queries` provide context in the vocabulary snapshot and **are not submitted as search queries** |
| **MEASUREMENT** | `scripts/tsg/RAN/formal/**/phase-{6,7,8,9}/validation/01_validate_search.py` (including TSG_RAN) | Embeds raw queries to measure the model's native cross-lingual retrieval. Translating them to English would change the measurement condition |

### 2.1 Why keep the FLOOR in retrieve.py

FLOOR records which dictionary entries (`ts_terms`) match Korean expressions in the question. This expansion does not feed retrieval. The only consumer of `expanded_queries` is `generate_answer.py`, which counts the entries.

The measurements in §1.2 support keeping expansions out of retrieval. Merging the separately searched original query and expansions reduced the rank compared with using Korean alone in 19 of the 32 rows with a dictionary, improved 4, and brought just 15 within the `recall_at` cutoff. Different questions produced 9 to 109 expansion terms. The measurement did not isolate which expansions reduced the ranks. FLOOR remains contextual information, while PRIMARY uses English queries to retrieve evidence for Korean questions.

The answer session uses dictionary matches to judge terminology. When the `korean` key is absent, behavior is unchanged. The expansion is deterministic and makes zero LLM calls.

The implementation reads existing `korean` forms alongside `ts_terms` as synonym activators from `ontology/config/tsg/RAN/formal/RAN{N}/domain_synonyms.json`. The expansion targets are still English `ts_terms`. It handles `korean` as a list for RAN1–4 and a string for RAN5 with `if isinstance(korean, str): korean = [korean]`. The development record uses the key `lesson_cross_lingual_matcher_korean_activator`.

### 2.2 Why measurement validators use raw queries

Validation scripts send raw queries to measure cross-lingual retrieval for **the encoder used to build that index's embedding space** (`feedback_fixes_must_generalize`). English normalization would change the test input, so these scripts keep the query untouched. If the encoder changes, run the same raw inputs again and record the new ranks and verdicts. Keep earlier CQ failures, such as **TSGTR-CQ-7-1** (“비지상 네트워크”), with the conditions under which they were observed. English normalization is for the production answer pipeline.

---

## 3. Where the policy applies

The following inventory classifies the entry points where queries reach the index.

| Category | Scripts | Policy |
| --- | --- | --- |
| **C. Production answer pipeline** | `scripts/capability/answer/answer_pipeline/{generate_answer,retrieve}.py` | **PRIMARY** uses canonical English. FLOOR is available in `retrieve.py` |
| **A. Validators (measurement)** | `scripts/tsg/RAN/formal/**/phase-{6,7,8,9}/validation/01_validate_search.py`, Phase 6 `04/05`, TSG_RAN Phase 9 `01` | **Raw queries** measure native cross-lingual retrieval |
| **B. Report generators** | `scripts/capability/answer/reports/generate_*.py` | **Already English** because their seed query constants are in English |
| **D. Other evaluations** | `scripts/common/cq/data-quality/llm_relevance_eval.py` and related scripts | Use raw queries for measurements of native behavior and English for production use |

> The active session (Claude or Codex) writes the answer directly and leaves other sessions' assets, such as `board_semantic_probe.py`, unchanged.

---

## 4. Active session and authorization for calls

The active Claude or Codex session expresses the search intent in English inline. Under `AGENTS.md` §1.2, embeddings use the local `BAAI/bge-m3` model. Codex can do research or make model calls within the approved scope. OpenRouter and automatic Gemini calls are not used. External calls outside the approved scope require express permission. The active session writes the canonical English queries. The `claude-direct` value in older records remains the historical producer or validator ID.

---

## 5. Enforcement and verification

- **Authoring rule**: `system_prompt.md` §0.4 item 0 declares PRIMARY and distinguishes FLOOR from MEASUREMENT.
- **Checklist**: `system_prompt.md` §0.6 asks the session to confirm that it translated non-English search intent before retrieval.
- **Regression guard**: `scripts/capability/answer/answer_pipeline/test_retrieve.py` tests the cross-lingual mechanism rather than a chosen expression. It covers the string-valued `korean` field in RAN5 and protects FLOOR compatibility.
- The L4 domain vocabulary gate (12/12 critical terms) is independent of the Korean activator and is unaffected.

---

## 6. Related documents

- Authoring rules: `scripts/capability/answer/answer_pipeline/system_prompt.md` §0.4 item 0 and §0.6.
- FLOOR implementation: `scripts/capability/answer/answer_pipeline/retrieve.py` (`expand_query_with_synonyms` and `identify_activated_groups`).
- Evaluation record using raw queries: `docs/tsg/RAN/formal/TSG_RAN/phase-9/README.md` and its `design-spec/tr_vectordb_spec.md`.
- Domain vocabulary integration: `docs/capability/answer/standards/cross_wg_retrieval.md` and Rules 21 and 22 in `scripts/capability/answer/answer_pipeline/system_prompt.md`.
- Agent and local embedding policy: `CLAUDE.md` §1.2. The separation between English normalization, the Korean activator, and raw-query validation follows this document and `scripts/capability/answer/answer_pipeline/system_prompt.md` §0.4 item 0.
