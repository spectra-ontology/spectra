# Audit tools for the answer improvement cycle

**English** · [한국어](../../../../../capability/answer/flywheel/process/audit-tools.md)

Use these tools for automated audits at step ⑤ and documentation consistency at step ⑦. The table shows when to run each tool and what it checks.

Follow the [standard procedure](flywheel-process.md) for the order of work and the completion criteria.

---

## 1. Tool matrix

| # | Tool | Location | Cycle step | What it checks |
|---|---|---|---|---|
| 1 | `check_dead_code.py` | `scripts/common/data-integrity/` | After the fix at ③ | Functions with no callers (layer L1) |
| 2 | `audit_domain_vocab_4_layer.py` | `scripts/common/data-integrity/` | ⑤ ⑦ | L1/L2 strings, L3 rule numbers and keywords, and L4 dictionary access and coverage conditions |
| 3 | `audit_capability_mapping_coverage.py` | `scripts/tsg/RAN/domain-vocab/` | ⑤ ⑦ | Coverage of 12 critical terms in all six L4 dictionaries |
| 4 | `audit_answer.py` | `scripts/capability/answer/answer_pipeline/` | ⑤ | Automated per-answer rule checks for the answer body and evidence ledger. The tool's own `"rule"` fields define which rules it checks |
| 5 | `test_retrieve.py` | `scripts/capability/answer/answer_pipeline/` | ⑤ | Offline retrieval checks with `--portable`, or integration checks against WG dictionaries, the feature catalog and Qdrant |
| 6 | `audit_classtype_coverage.py` | `scripts/tsg/RAN/formal/common/classification/` | ⑤ ⑦ | Regressions and baseline drift in Qdrant `classType` values and Neo4j labels |
| 7 | `validate_feature_catalog.py` | `scripts/common/ontology/` | ③ ⑤ | Checks Feature catalog IEs, clauses, and capability items against Qdrant to reduce self-confirmation bias |
| 8 | `apply_base_to_ran.py` | `scripts/tsg/RAN/domain-vocab/` | ③ | Idempotently synchronizes the critical group in `BASE.json` to all five RAN dictionaries |
| 9 | `audit_docs_consistency.py` | `scripts/common/data-integrity/` | ⑦ | Checks that at least one of the `any_of` keywords occurs in the specified files (12 checks). Content agreement and actual graph values are separate checks |
| **10** | **`evaluate_evolution.py`** | **`scripts/capability/answer/answer_pipeline/`** | **⑥a** | **Quantifies differences between previous and current answers, detects regressions, and writes an evolution report** |
| 11 | `audit_entity_coverage.py` | `scripts/common/data-integrity/` | ⑤ ⑦ | Coverage of the v3.0 entity layer (E-01 to E-07 across five RAN WGs). Added in Cycle 3 |
| 12 | `audit_script_header.py` | `scripts/common/data-integrity/` | ⑤ ⑦ | Header rules for new scripts (S-01 to S-06, including shebang, docstring, Spec, Cycle, and LLM declarations). Added in Cycle 3 |
| 13 | `test_audit_gates.py` | `scripts/capability/answer/answer_pipeline/` | ③ ⑤ | Regression fixtures for the audit gates themselves, including synthetic ledgers by defect type and replay of incident ledgers. Asserts both the verdict and what was flagged. Added in Cycle 32 |

Additional tools

- `load_feature_instances_neo4j.py` — Load Feature nodes in the F-1.6 knowledge graph.
- `classify_sections.py` and `classify_procedures.py` — Set the v2.0 and v2.1 Qdrant payload fields.
- `add_neo4j_section_labels.py` — Load Neo4j labels.

---

## 2. Example commands by step

`$PY` is the absolute path to the installed interpreter recorded in the task pack. See [Section 2 of the user manual](../../../../common/process/internal_user_manual.md#2-check-your-installation-and-build-scope) for how to set it. Replace `<사이클ID>` (cycle ID) and `<사이클 디렉토리>` (cycle directory) with values from the actual run. Keep the cycle record under `docs/capability/answer/flywheel/cycles/cycle-{NN}-{슬러그}-{날짜}/`.

### Fresh checkout or a single TS

Use the installed interpreter. These commands check the distributed specification registry and synthetic examples offline. For `test_retrieve.py`, `unittest discover` selects the same tests as `--portable`.

```bash
"$PY" -B scripts/capability/answer/answer_pipeline/test_retrieve.py --portable
"$PY" -B scripts/capability/answer/answer_pipeline/test_audit_gates.py --portable
```

The retrieval test runs the same question before and after adding a temporary WG dictionary. When `domain_synonyms.json` is missing, `generate_answer.py` keeps the original question as the sole entry in `expanded_queries` and records the gap in `_domain_vocab.vocab_gaps`. The catalog totals are zero because the question produced no lookup candidates. An empty enumeration list distinguishes this case from a completed lookup with `status=completed` and `count=0`.

### Full integration and audit cycle

Run `test_retrieve.py` without flags for integration. It uses the generated RAN1–5 dictionaries, the shared feature catalog, cross-WG Qdrant collections including ASN.1, and `logs/capability/answer/improvements/q1_retrieval_log.json`. The script returns 1 for failures, errors or skipped checks. Record the offline and integration results separately. The default `test_audit_gates.py` also includes the development replay cases.

```bash
# ⑤ Automated answer audit
"$PY" -B scripts/capability/answer/answer_pipeline/test_retrieve.py
"$PY" -B scripts/capability/answer/answer_pipeline/test_audit_gates.py
"$PY" -B scripts/capability/answer/answer_pipeline/audit_answer.py --all --strict
"$PY" -B scripts/capability/answer/answer_pipeline/audit_answer.py --code-neutrality
"$PY" -B scripts/capability/answer/answer_pipeline/audit_answer.py --doctrine-scan
"$PY" -B scripts/common/data-integrity/check_dead_code.py --strict

# ⑥a Regression check for local cases
"$PY" -B scripts/capability/answer/answer_pipeline/evaluate_evolution.py \
    --prev-dir "logs/capability/answer/flywheel/<사이클ID>/previous/" \
    --curr-dir "logs/capability/answer/flywheel/<사이클ID>/current/" \
    --output "<사이클 디렉토리>/evolution-validation.md" \
    --strict   # Requires zero regressions

# ⑦ Documentation and vocabulary checks
"$PY" -B scripts/common/data-integrity/test_audit_domain_vocab_4_layer.py
"$PY" -B scripts/common/data-integrity/audit_domain_vocab_4_layer.py --strict
"$PY" -B scripts/tsg/RAN/domain-vocab/audit_capability_mapping_coverage.py
"$PY" -B scripts/tsg/RAN/formal/common/classification/audit_classtype_coverage.py
"$PY" -B scripts/common/ontology/validate_feature_catalog.py
"$PY" -B scripts/common/data-integrity/audit_docs_consistency.py --strict
```

For regression comparison, put the answer bodies for the same question in both directories under the same filename, as described in [steps ④ and ⑥a of the standard procedure](flywheel-process.md#%E2%91%A3-regenerate-answers). If you maintain a separate development benchmark, point `--prev-dir` and `--curr-dir` at its answer directories.

Some tools offer a diagnostic mode that can report failures and still exit with code 0. Check both the exit code and the individual verdicts. The documentation audit checks for specific text. The four-layer audit checks the configured strings, rules, and dictionary conditions. Separately compare the code and results to confirm that the changes reached the documents, the contents agree, the caller and model receive the intended inputs, answers follow the rules, and aliases are correct. If the checks at ⑦ or the verification of the actual changes are unfinished, resolve them before recording completion or starting another cycle.

<a id="answer-audit-checks"></a>
### Three checks for an answer audit

- The audit recognizes **specification and part numbers** before a Korean particle, as in `38.331에` and `38.141-2에서는`. For a claim that a specification is outside the corpus, `ABSENCE-RECEIPT` checks its `corpus_membership_receipts` verdict against the live corpus. For a claim that a clause is absent, Rule 30 checks the table of contents and the record of candidate clauses read for that specification.
- Keep the **subscript value** in a quotation. R47 treats `K<sub>1</sub>`, `K₁`, and `K1` alike. Mark an omitted passage with `[…]` or `[...]`. The audit treats bare `…` and `...` in the answer as source text. For a corpus quotation, the retained passages must appear in order in a single retrieved body and a single evidence ledger row. Independent review checks omitted conditions and the interpretation against the source.
- **Probe counts** in Rules 3, 8, and 33 include search records in `probes` or `discovery_probes` and searches logged under other keys with both a label and a result. Existing records with repeated names count separately. Give each new probe in a batch a unique `name` to match requests with results. The total excludes individual hits, body reads, hit dispositions, and regeneration history.

---

## 3. Baselines by cycle

### 3.1 At the end of Cycle 1

| Indicator | Baseline |
|---|---|
| Integration tests | 16/16 PASS |
| Answer audit (Rules 1–24) | 36/36 PASS |
| Dead code | 0 findings |
| Four-layer domain vocabulary | 4/4 PASS |
| Critical term coverage | 12/12 (100%) in BASE and all five RAN dictionaries |
| `capability_aliases` total | 216 entries |
| Qdrant `classType` | 48,399 chunks |
| Neo4j v2 labels | 51,135 nodes |
| Feature catalog cross-check | IE 55/55 + Section 43/43 + Cap 18/18 = 100% |
| SHACL conformance | pyshacl Conforms: True |
| Documentation consistency | 12/12 PASS |
| **Evolution validation (v3 to v4.1)** | **0 regressions and 5 positive signals (Rule +88, Feature +91, 38.133 +16, vocabulary gap +12, self-bias +4)** |

### 3.2 At the end of Cycle 2 (Q4 LTM defects D-A and D-B)

| Indicator | Change |
|---|---|
| `system_prompt` rules | 24 to **26** (Rule 25 on disjoint features, Rule 26 on verbatim source through `items_extracted`) |
| Feature catalog | 20 to **22** (CPC and CPAC added, six pairs in `disjoint_feature_groups`) |
| Feature instances (Neo4j) | 0 to **110** (22 × 5 WGs, instantiated in Cycle 2) |
| Rules 25 and 26 in `audit_answer` | Added in Cycle 2 |
| Evolution validation v5 | 0 regressions. Q4 incorporates D-A in §3.6 (separating disjoint features) and D-B in §7 (verbatim capability evidence) |

### 3.3 At the end of Cycle 3 (independent entity layer in Ontology v3.0)

| Indicator | Baseline |
|---|---|
| Ontology version | v2.1 to **v3.0.0 (major, breaking)** |
| SHACL shapes | v2.1 to **alignment with v3.0.0** (five entity shapes, `granularity`, `definedInSection`, `asn1ChunkId`, Feature specialization property, and corrected namespace) |
| Neo4j item-level entities | 0 to **30,307** (RRCParameter 5,231, CapabilityItem 86, Procedure 220, PerformanceRequirement 20,449, ConformanceTest 4,211) |
| Neo4j legacy v2.x clauses (retained) | 51,135 to 50,878 after classification was revised |
| `definedInSection` edges | 0 to **30,087** (RAN1 79, RAN2 2,338, RAN3 3,010, RAN4 21,575, RAN5 3,085) |
| `disjointWith` edges | 0 to **60** (30 symmetric pairs, stored in both directions) |
| Audit tools | 10 to **12** (added `audit_entity_coverage` and `audit_script_header`) |
| `audit_entity_coverage` | **0 violations** across five RAN WGs (E-01 to E-07) |
| Phase J finding | The v3 entity layer detected unsupported content in v2 prose automatically. LTM items went from 29 to 28 in Q1 (−1) and from 28 to 25 in Q4 (−3) |

### 3.4 Cumulative consistency across cycles

| Indicator | Cumulative result |
|---|---|
| Integrated integrity gates | **7/7 PASS** (`directory_policy`, `baseline_drift`, `backfill_patterns`, `spec_residue`, `broken_refs`, `entity_coverage`, `script_header`) |
| Required headers for new areas (S-01 to S-06) | **0% violations** across 59 files |
| Guard against automatic external LLM calls | **0 calls from these audits**. Follow current §1.2 and the user's instructions on who runs models and what is approved. `check_config_knob_liveness.py` refuses a setting that is declared again without a real execution path |
| Public mirror disclosure check | **0 CRITICAL findings** in two layers of historical validation |

Require zero regressions against this cumulative baseline at steps ⑤ and ⑦ of the next cycle.

---

## 4. Adding a new audit tool at step ③ or δ

When discovering a new type of defect calls for an audit tool, work through the following steps.

1. Write a tool that detects that defect type automatically.
2. Register it in the table above in `audit-tools.md`.
3. Add it to the step ⑤ or ⑦ sequence.
4. Measure the baseline and record it in §3.
5. Add any required file and keyword checks to `CHECKS` in `audit_docs_consistency.py`. Verify the actual contents separately.

---

## 5. Auditing the audit tools

Two of the 12 checks in `audit_docs_consistency.py` cover this catalog. One checks that the four core Flywheel documents exist. The other checks that the step ⑥a evolution validation tool and the Cycle 1 baseline are present.

When adding or removing a tool in this catalog, update `CHECKS` in `audit_docs_consistency.py` at the same time.
