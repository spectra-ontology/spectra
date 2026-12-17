# Answer pipeline code

**English** · [한국어](../../../../../../scripts/capability/answer/README.md)

This directory contains search, evidence checks, and evaluation tools for standards questions. `axis.FUNCTIONAL_AXES["capability"]` defines the categories of functional directories and `axis.KINDS_BY_PATH["capability"]` lists the directories for each capability. Code here serves answer writing and retrieval across TSGs, so it belongs under the [capability directory](../README.md) rather than `scripts/tsg/`.

See `docs/capability/answer/` for documentation and `logs/capability/answer/` for run records.

The active Claude or Codex session synthesizes the answer with the support of retrieval, evidence recording, and validation tools. The generators in `reports/` can also delegate synthesis to an approved local agent CLI. Use the policy in `AGENTS.md` §1.2 and the task's explicit permissions to decide whether to invoke it. Embeddings use a local encoder.
For an answer that has already been finalized, make corrections by regenerating it (Rule 35).

## Directory layout

| Directory or file | Contents |
|---|---|
| `answer_pipeline/` | Answer writing, validation, and evaluation tools, plus the rules in `system_prompt.md` |
| `reports/` | Meeting, trend, CSI port, block, feature and modulation decision, and premeeting review report generators, plus block report validation. Outputs are saved in `logs/capability/answer/reports/` |
| `check_answer_flywheel_store.py` | Checks declared counts of answer lessons and cycles. It fails when declarations are absent and does not assess whether lessons are true or effective |

## `answer_pipeline/` tools

The table describes the implemented search, format checks, and prompt generation. To assess whether evidence is real and supports a claim, or whether the run is complete, compare the sources, inputs, run records, and outputs.

| Tool | Purpose |
|---|---|
| `retrieve.py` | Matches domain synonyms and enumerates catalog candidates. Also helps identify chapter context and multi-hop references. `search_with_catalog_enum` performs no semantic search |
| `generate_answer.py` | Generates a retrieval log and compares citation identifiers and clause numbers. `--validate <answer.md>` rebuilds the log and checks it against the answer |
| `catalog_helpers.py` | Uses filtered scroll and string conditions to find IE, section, and capability family candidates. Explicit limits cap results. Errors propagate and successful requests returning zero are recorded |
| `spec_registry.py` | Reads shared YAML declarations for specification ID, owning WG, and role |
| `release_provenance_cache.json` | Cumulative notes from checks required by `system_prompt.md`. Read them with the sources, separately from measured loader results |
| `corpus_membership.py` | Checks specification fields in selected collections and configured RAN TS/TR directories. A failed field query with no match leaves membership unresolved. A directory alone does not prove database ingestion |
| `deliberation_context.py` | Adds the email deliberation layer (E) to explain why a decision was made. Normative requirements need separate evidence (Rule 32) |
| `board_fetch_chunks.py` | Fetches the first matching payload body by chunk ID. `--assets` also checks the existing document index, local source path, and hashes. Uses shared HTTP with no embedding setup |
| `board_semantic_probe.py` | Records query embedding and vector search probes under the collection declaration |
| `board_workspace.py` | Queries configured builds, databases, and collections read-only. Separates declared scope and model from database observations and runs search, text retrieval, and source element location checks in each build's environment. [Usage](../../../../common/process/internal_user_manual.md#workspace-queries) |
| `board_write_retrieval_log.py` | Records body text, hashes, and declared search parameters from input JSON. Unknown search parameters remain null with a reason. `--reference-receipt` references matching past run metadata with original path, size, hash, and JSON pointer, checking values, types, and key order |
| `probe_entity_partitions.py` | Queries four identifier fields in `ran{wg}_*` collections for the selected WG. Counts are scoped to the first matching page |
| `complete_grounding_fullbody.py` | Compares citation spans in the ledger with bodies retrieved by the audit module and adds bodies to the log as needed. Body completeness, authority, and semantic support still require review |
| `glossary_check.py` | Checks lexical overlap with retrieval log strings. Existence, standard definition, and semantic support for a term are separate checks |
| `audit_answer.py` | Runs automated checks for the 27 applied answer rules (1, 3–6, 8, 9, 13, 14, 16–26, 28–30, 32–35). See `docs/capability/answer/flywheel/lessons/rule_registry.yaml` for rule-to-lesson mapping |
| `verifier_loop.py` | Builds a review prompt with the first 1,500 characters of the first nonempty `text` or `text_preview` per citation ID. Missing bodies go in `missing_chunk_ids`, and in the prompt when other bodies were retrieved. The CLI returns exit 2 when bodies are missing. The review session assesses semantic support |
| `score_answers.py` | Creates a new scoring-prompt worksheet with six dimensions from the authoritative question and answer ID. Preserves existing files and records input, prompt, and rubric SHA values. An approved scoring session supplies actual scores |
| `evaluate_evolution.py` | Pairs previous and current answers by unique question key in valid directories to compare string metrics and registered patterns. Reports the regression check as unrun if answers or patterns are missing. Assess quality separately. Start the first cycle with an empty previous directory and put the report outside the answer directories |
| `test_retrieve.py` and `test_audit_gates.py` | Retrieval integration tests and audit check tests |
| `test_corpus_membership.py` | Offline regression tests for membership and withholding receipts on errors, using synthetic collection responses and temporary directories |
| `test_board_write_retrieval_log.py` | Offline checks for search parameters, audit inputs, explicit answer sealing, restoration of referenced records, input protection, and atomic updates |
| `test_board_fetch_chunks.py` and `test_board_workspace.py` | Synthetic tests for TR identity and full-body retrieval, per-build environments and collection routing, distinct declarations and observations, response limits, and timeout cleanup |
| `test_evaluate_evolution.py` | Offline tests with synthetic answers and patterns for comparison scope, preservation of inputs, and rejection of empty patterns, ambiguous question keys, and invalid folders |
| `test_deliberation_context.py` | Offline tests with synthetic dependencies for the normal driver path, preservation of direct email blocks, pagination, body and identity checks, rejection of conflicting duplicates, and isolation of channel errors |
| `system_prompt.md` | Authoritative answer rules, §0 and Critical Rules 1–35, with number 27 unused |
| `PROMPT_IMPROVEMENT_PRINCIPLES.md` | Principles for changing the answer rules |
| `testdata/` | Reproduction test inputs |

See the [shared Phase 7 tools](../../tsg/RAN/formal/common/README.md#phase-7-auxiliary-collections) for auxiliary formal RAN collection builders and regression tests.

## Usage

`generate_answer.py --ran-number 1..5` selects the WG for vocabulary dictionaries and catalog candidates. RAN1 is the default. `_catalog_candidate_seeds` keeps RRC IE locators declared in `related_ies_38_331` and `related_sections` for the active dictionary group, together with original fields, groups, and terms. The answer-writing session checks whether actual source text for these candidates supports the question. `expanded_queries` remains vocabulary context.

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
### Record retrieval evidence and seal the answer

Use the installed interpreter `PY` from your task pack. Set `C` to the case directory and `D` to the
working directory for this search. Include only options for evidence you collected. Add `--dry-run`
to validate inputs before writing.

```bash
C=docs/capability/answer/cases/local_question
D=logs/capability/answer/local_question
W=scripts/capability/answer/answer_pipeline/board_write_retrieval_log.py
"$PY" -B "$W" --log "$C/retrieval_log.json" --chunks "$D/chunks.json" \
  --probes "$D/probes.json" --probe-results "$D/probe_results.json" \
  --toc-sweep "$D/sweep.json" --hit-dispositions "$D/hits.json" \
  --web-receipts "$D/web_receipts.json"
```

Requests and results are matched by `name`. Use a distinct name for each probe in the batch,
including repeated queries with different settings. Keep all hits for one probe in its `hits` array.

`--chunks` stores source text and its hash, preserving any previous answer seal. Use these four
options with `--chunks` or separately with `--log` on an existing log. Regeneration records accumulate.
For other entries, supply the complete set for each key you want to replace. Other keys stay intact.

| Option | JSON input |
|---|---|
| `--toc-sweep` | Per specification, supply `spec`, `sections_enumerated` (count or list of sections), and `candidates_read` (list of candidate sections read in full) |
| `--hit-dispositions` | List of records with `chunkId`, `reason`, and `read_chars`. Include the number of characters read for rank-1 dispositions. Use 0 for a failed fetch |
| `--corpus-membership-receipts` | The file from `corpus_membership.py --out` with the lookup scope and verdict for each specification |
| `--regenerations` | After regeneration, supply a record with `reason`, `reprobed` (list of logged probe `name` values run again), and `answer_sha256_after` (SHA-256 of the new answer bytes) |

For a regenerated answer, use the first field from `sha256sum "$C/01_spectra_answer.md"` in the new record.
Append it with `"$PY" -B "$W" --log "$C/retrieval_log.json" --regenerations "$D/regen.json"`.
After [audit](../../../../capability/answer/flywheel/process/audit-tools.md#answer-audit-checks) and independent review,
record `provenance.answer_sha256` and the timestamp with the command below. For a regenerated
answer, even the first seal checks the latest regeneration hash and probe names against the
answer and retrieval log. Rerun the audit to verify the recorded hash.

```bash
"$PY" -B "$W" --log "$C/retrieval_log.json" --seal-answer
```

## File names

Keep file names stable without `_v[N]`, dates, or `_FINAL`. Use `__version__`, the docstring's `## Changelog`, and Git history for versioning. Use `git rm` for obsolete files and use Git history to recover previous content instead of creating `_archived/` folders. See `docs/common/standards/naming_conventions.md`.

## Related documents

- `docs/capability/answer/`: standards, cases, evaluation, flywheel, and reports.
- `docs/capability/answer/flywheel/lessons/taxonomy.yaml`: lesson classifications (R1 onward) and corresponding answer rules.
- [extraction_policy.md](../../../../tsg/build/standards/extraction_policy.md): P1.1b/1c policy.
- [reembedding_policy.md](../../../../tsg/build/standards/reembedding_policy.md): P2b policy.
