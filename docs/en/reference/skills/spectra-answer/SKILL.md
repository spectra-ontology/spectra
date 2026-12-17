---
name: spectra-answer
description: Answer forum and internal questions with local retrieval and the knowledge graph. On explicit request, maintain answers across source revisions or diagnose how conditions were conveyed. Record evidence, draft and review, run audits, obtain independent review, and record the final answer's path and hash.
---

# /spectra-answer

**English** · [한국어](../../../../../.claude/skills/spectra-answer/SKILL.md)

For one question, create the answer, audit trail, retrieval log, and retrieved-text sidecar
in a case directory. This guide specifies the **execution order and tool calls**. Follow
the canonical references for the rules governing the answer itself.

| Subject | Canonical reference |
|---|---|
| Answer-writing rules (structure, classification, retrieval requirements, verdict rules, and Rules 1–35) | §0 and Critical rules in `scripts/capability/answer/answer_pipeline/system_prompt.md` |
| Defect classes and lessons (R, P, FR) | `docs/capability/answer/flywheel/lessons/taxonomy.yaml` and companion files |
| Case directories and file registration | `docs/capability/answer/cases/README.md` |
| Question task packs and approved agent connection | `scripts/common/bootstrap/prepare_agent_task.py` and `docs/common/process/internal_agent_guide.md` |
| Audit gate implementation | `scripts/capability/answer/answer_pipeline/audit_answer.py` |
| Explicit revision maintenance and condition diagnosis | `scripts/common/bootstrap/run_evidence_workflow.py` and §6.1 of `docs/common/process/internal_user_manual.md` |

If this guide and a canonical reference disagree, follow that reference and correct the guide.

For the Python examples, set `$PY` to the absolute path of the installed interpreter recorded
in the task pack. Keep the same path after moving to the smoke run's source folder. See
[the user manual, §2](../../../common/process/internal_user_manual.md#2-check-your-installation-and-build-scope)
for setup.

## Usage

```
/spectra-answer <케이스 디렉토리>
```

- Pass the case directory. Example: `/spectra-answer docs/capability/answer/cases/local_question`.
- The case needs at least one question file: `00_original_question.md`, `00_question_structured.md`,
  or `00_question_only.md`. If the original contains a human answer, do not read it while trying
  to derive your own (AGENTS.md §0.5).
- Create a new `followup_NN_<슬러그>/` (with a slug) for a follow-up rather than mixing questions
  in the original case. Keep one question per case (system_prompt §0.10 item 4).

For a first install or to pick a data scope, follow the
[agent workflow guide](../../../common/process/internal_agent_workflow.md) first. This skill
answers one question using prepared local data. If a required WG, original, or revision is missing,
prepare it through that guide's build or update route and then return here.

### Outputs

| File | Audience | Contents |
|---|---|---|
| `01_spectra_answer.md` | Standards engineers | Domain explanation only, without internal system vocabulary |
| `01_spectra_answer_audit_trail.md` | System reviewers | Operation × Layer Grid, Spec-structure axis derivation, Self-refutation log, Claim-Grounding Ledger, retrieved-text usage ledger, review rounds, and Answer provenance |
| `retrieval_log.json` (plus the `*_bodies.jsonl` referenced by `full_chunk_reads.bodies_ref`) | Audit gates | All probes and hits, ToC sweep, retrieved text, records of external lookups, and answer hash |

Use these exact answer and audit file names. The recording tool writes the SHA256 and run
identifier for the text sidecar to associate it safely with the ledger.

<a id="넘지-말아야-할-선"></a>
## Operating requirements

- **Label an answer “SPECTRA” only when it went through the pipeline** (AGENTS.md §0.6). Opening a
  DOCX directly is allowed for validation spot checks only. Use actual search results recorded in
  `retrieval_log.json` as evidence, and verify completion from those results, required outputs,
  and audit results.
- **Do not edit the final answer by hand after recording its path and hash** (Rule 35). Follow the
  regeneration procedure below when feedback arrives.
- Follow AGENTS.md §1.2 for model calls and embeddings. Use a registered local embedding model,
  pinned `BAAI/bge-m3` by default. On GPU or the documented CPU path, use the same model, revision,
  and processing rules as the collection you search. Use the
  [embedding guide](../../../common/process/internal_embedding_guide.md) to switch models.

## Procedure

Complete the **check** at the end of a stage before continuing.

### Stage 0 — Read the doctrine and classify the question

1. Read §0 of `system_prompt.md`. In particular, check which of §0.1 (classification), §0.2
   (case decomposition), §0.4 (retrieval requirements), and §0.8–§0.11 (verdicts, writing,
   review, and regeneration) apply.
2. Read the question file and choose its archetype (§0.1). This determines the answer structure
   and additional verdict rules.
   - For a conditional question, decompose terms and then split into mutually exclusive,
     collectively exhaustive cases (MECE, §0.2). Use §0.2b for a specific release.
   - For implementation or algorithm conformance, use §0.8. If two rules compete over the
     same value, use §0.8a. If the question asks whether a device can handle the worst case
     allowed by the standard, use §0.8b.
3. For each central concept, identify the governing RAT and specification series and compare with
   the actual local build (§0.8c). For concepts outside scope, such as LTE series 36 in an NR
   series 38-only build, or ambiguous between series, keep interpretations separate or note that
   the relevant original must be fetched at Stage 3. Apply the same approach to ITU-T, ETSI,
   ISO/IEC, and RFC material. Absence from the build does not establish that a concept does not
   exist.
4. Check whether the same mechanism has different interpretations at set and instance level
   (§0.8d). If both apply, address both or state which interpretation the verdict evaluates.

**Check.** The audit trail draft records the archetype, cases if conditional, RAT and series by
concept, any external standards to fetch, and whether more than one interpretation applies.

### Stage 1 — Check infrastructure

- Compare the question's WG, spec, revision, and data types against the build scope and what is
  actually loaded.
- Qdrant: check the needed collections and points on the configured service. With the defaults,
  list collections using
  `curl --noproxy localhost,127.0.0.1 --fail --silent --show-error http://localhost:6333/collections`.
- Neo4j: check connectivity and loaded data identities for the WGs the question needs.
  Read the address from `bolt_uri(wg)` in `scripts/common/common/axis.py`. Authenticate from
  the current operational checkout's `.env` and `neo4j_auth()` in
  `scripts/common/common/credentials.py`. Do not print credentials.
- Local embeddings: check collection declarations and model files with
  `scripts/common/common/embedding_registry.py` and any additional model profiles. Use the same
  model on GPU or the documented CPU path.

If a service is stopped or unresponsive, identify the current operation's Compose configuration,
mounts, and DB before starting or recovering only the service it owns. Report the result. Do not
restart or reset services that belong to other work.

**Check.** The needed WG graphs, collections, and local model are ready. If something is missing,
resolve it before searching or return to the build or update route. Do not start all WG services.

### Stage 2 — Prepare English search terms, vocabulary, and catalog results

1. **Use English for retrieval** (§0.4 item 0). The corpus is in English. For questions in
   any language, translate every string sent to retrieval into English first, including probe
   text, section-title terms, and Cypher string conditions. Use the requested answer language, or the question's language if unspecified.
   See `docs/capability/answer/standards/english_canonical_retrieval.md`.
2. Expand domain vocabulary with `retrieve.expand_query_with_synonyms(q, ran)` and
   `build_vocab_snapshot` (§0.4 item 1, Rules 21 and 22).
3. Query the Feature catalog with `retrieve.identify_relevant_features(q)` (§0.4 item 2). If
   there are no results, enumerate every `CHOICE` or `SEQUENCE` member of the controlling ASN.1
   IE (§0.4 item 6).

**Check.** Record the English terms, vocabulary snapshot, and catalog results or fallback
enumeration in `retrieval_log.json`.

### Stage 3 — Retrieve evidence

Follow system_prompt §0.7 step 5 and Rules 29, 30, and 33.

Set `C` to the case directory for the answer, audit trail, and retrieval log.
Set `D` to a separate directory for intermediate inputs and search results.

```bash
C=docs/capability/answer/cases/local_question
D=logs/capability/answer/local_question
```

1. **Run the ToC sweep first** (Rule 30). Enumerate the controlling specification's section
   tree (numbers and titles) in the knowledge graph, use titles to choose candidates, and read
   every candidate's full text. Record the result in `toc_sweep`. Only conclude that a clause
   does not exist after the sweep.
2. **Run semantic probes** (Rule 29). Use at least two differently worded probes per key
   concept, one based on the question and the other on expected specification language.
   Use payload filters and keyword matches as secondary evidence only.
   ```bash
   "$PY" -B scripts/capability/answer/answer_pipeline/board_semantic_probe.py \
       --probes "$D/probes.json" --out "$D/probe_results.json"
   ```
   Give each probe a unique `name` within the batch and specify its `collection` and `query`.
   Add `spec_filter`, `release_filter`, or `top` as needed. Record probes with zero hits too.
3. **Choose partitions** (§0.0 Rule 3). TS text alone is insufficient for questions about
   reasons, design intent, limits, or agreements. Also search `ran*_cr_chunks`,
   `ran*_tdoc_chunks`, and the change-request corpus. Look up identifiers one WG at a time.
   For example, to check a specification number in RAN1, run
   ```bash
   "$PY" -B scripts/capability/answer/answer_pipeline/probe_entity_partitions.py --wg 1 --id 38.214
   ```
   Set `--wg` to a number from 1 to 5. The tool can infer it for TDoc IDs beginning with
   `R1-` through `R5-`. If no results match, check the WG's coverage and identifier format.
4. **Search across WGs** (§0.4 item 4). If the topic spans WGs, search each relevant partition.
   See `docs/capability/answer/standards/cross_wg_retrieval.md` for routing.
5. **Fetch full text.** Probe excerpts are truncated. Retrieve and read every chunk's full text
   if it will inform the verdict (§0.4 item 5).
   ```bash
   "$PY" -B scripts/capability/answer/answer_pipeline/board_fetch_chunks.py \
       --spec "$D/fetch_spec.json" --out "$D/chunks.json"
   ```
   The logging tool in item 8 saves the text from `chunks.json` in the case directory.
6. **Record a disposition for every logged hit** (Rule 33). Note whether you obtained its full
   text or why it was rejected. For each probe's rank-1 hit, also record the reading attestation,
   such as `read_chars` (0 if lookup failed), alongside the retrieval result or rejection
   reason. See Rule 33 for all required fields for ordinary and rank-1 hits.
7. **Make external checks for each answer** (§0.4 item 7).
   - Confirm availability and actual access to the approved agent's web search and source-reading
     tools. If the environment provides deferred `ToolSearch`, load `select:WebSearch,WebFetch`.
     Otherwise use the agent's equivalent tools. Record the status based on the available
     tools and observed access.
   - For external standards noted in Stage 0, fetch the exact location (spec plus clause or
     table) and original text (§0.4 7d and §0.8c). A URL alone is not a citation.
   - Cross-check decisive verdicts against public 3GPP or ETSI originals (§0.4 7b).
     Record attempted sources and reasons for failure in the audit trail.
8. **Use the recording tool to write the ledger.** Do not transcribe retrieved text, probes,
   or external lookup records by hand.
   Follow the
   [audit input formats](../../scripts/capability/answer/README.md#retrieval-records) and include
   only options for evidence you collected. Use `--dry-run` to check inputs first.
   ```bash
   W=scripts/capability/answer/answer_pipeline/board_write_retrieval_log.py
   "$PY" -B "$W" --log "$C/retrieval_log.json" --chunks "$D/chunks.json" \
       --probes "$D/probes.json" --probe-results "$D/probe_results.json" \
       --toc-sweep "$D/sweep.json" --hit-dispositions "$D/hits.json" \
       --web-receipts "$D/web_receipts.json"
   ```
   It creates `*_bodies.jsonl` with the text SHA256 and run identity and sets `full_chunk_reads.bodies_ref`
   in `retrieval_log.json` to reference it. It also populates `full_chunk_reads`, `probes`,
   `web_verification`, and `provenance`. Keep the ledger and the referenced text together.
   `--chunks` preserves existing answer seals. Only `--seal-answer` in Stage 9 records the final
   answer hash and seal time.

**Check (§0.6 gate).** Inspect `retrieval_log.json` directly for (1) actual hits with a collection
and chunkId, (2) scored semantic search results, and (3) no DOCX, zipfile, or grep traces. Use
the SPECTRA answer label only after checking all three.

### Stage 4 — Operation × Layer grid and self-refutation

1. For every operation the question names, check PHY, MAC, RRC, capability, and RAN4 requirements
   (§0.2a). Do not leave blank cells.
2. For each provisional verdict (positive, negative, value, range, or applicability), read
   the clause defining the operation and the layers that could overturn it before deciding
   (§0.2a).
3. Apply the verdict rules triggered in Stage 0 (§0.8, §0.8a–d, and §0.8 ROOT), as written in
   system_prompt. Test the user's particular case or premise by calculating the result,
   presenting both branches, or quoting the binding clause.

**Check.** The audit trail's Operation × Layer Grid has no empty cells, and the Self-refutation
log records an attempt to disprove every verdict.

### Stage 5 — Claim-Grounding Ledger and retrieved-text usage ledger

Write the ledgers before the body. The body is derived from the ledgers (§0.11).

1. **Claim-Grounding Ledger** (Rule 17): `| claim | chunkId | verbatim span | status |`.
   Add a row for every claim the answer relies on.
   - `적재` (“loaded”): the span occurs verbatim in that chunk.
   - `정황` (“contextual”): the text is relevant but belongs to a different IE or section.
     Do not label it `적재`.
   - `미적재` (“not loaded”) covers evidence outside the corpus. Before assigning this label,
     run `corpus_membership.py` for all relevant specifications with `--out "$D/membership.json"`.
     Record the scope and verdicts with
     `"$PY" -B "$W" --log "$C/retrieval_log.json" --corpus-membership-receipts "$D/membership.json"`.
     Distinguish a single partition returning zero hits from the full lookup.
   - `external-normative`: original text of an external standard with an official identifier.
     Record the exact location and the text (§0.4 7d). For a versioned external standard, give
     its edition (MM/YYYY) when citing a clause (§0.8a-vi).
   - Support a claim about the location of an identifier with the chunk that defines that
     identifier. A passing mention in a sibling field or another clause is insufficient (Rule 31).
   - Use modal language such as “must,” “always,” or “impossible” only if the supporting clause
     uses that modality (§0.10 item 3).
2. **Retrieved-text usage ledger** (`## 회수 본문 소비 원장`). For every normative statement
   in text marked `적재`, including conditions and exceptions, record whether you used it
   and why if you did not (R48).
3. Once the ledger is final, put the full text of every cited chunk in the log so the gate
   can check it without Qdrant.
   ```bash
   "$PY" -B scripts/capability/answer/answer_pipeline/complete_grounding_fullbody.py --case-dir "$C"
   ```

**Check.** The ledger contains every claim used in the verdict and records corpus membership
lookups for each `미적재` row.

### Stage 6 — Synthesize the answer

1. Synthesize a new answer directly in this session. The default mode of `generate_answer.py`
   helps assemble the retrieval context and verify evidence. Explicit `--evidence-mode` invokes
   the shared runner for revision maintenance and condition diagnosis below.
2. Follow the §0.3 structure: conclusion, term decomposition, analysis by case, comparison
   table, cross-check against standards structure, then Honest gap.
3. Follow the title with a retrieval note (§0.0). For example, in English use
   `# SPECTRA Answer — <topic>` followed by `> Retrieval method: …`.
   Keep Qdrant and Neo4j out of the title and body.
4. In the language selected in Stage 2, state the conclusion in one sentence and cite the
   supporting clause (§0.9). Put the quantities that determine the answer, evidence links,
   and independent derivation in the audit trail.
5. **Separate audiences** (system_prompt, “OUTPUT AUDIENCE & ARTIFACT SEPARATION”). Keep
   retrieval steps, tools, collections, chunkIds, and Rule numbers out of the body. The
   `AUDIENCE-LEAK` gate in `audit_answer.py` defines the canonical forbidden vocabulary.
6. In the answer's cross-check section, record the result of external verification (confirmed,
   corrected, disagreed, or inaccessible).
7. If asked to diagnose whether conditions or exceptions were conveyed, use the draft and
   actual supplied context in the `recover` path below. Connect candidate evidence to the
   ledger and run Stages 7–9. Use the same source lookup and independent review procedures there.

### Stage 7 — Run audit gates

Use the case directory `C` from Stage 3.

```bash
P=scripts/capability/answer/answer_pipeline/audit_answer.py
"$PY" -B "$P" --answer "$C/01_spectra_answer.md" --strict --verbose
"$PY" -B "$P" --answer "$C/01_spectra_answer_audit_trail.md" --strict
"$PY" -B "$P" --doctrine-scan
"$PY" -B "$P" --code-neutrality
```

- All four commands must exit 0. Keep their actual output as evidence.
- `"$PY" -B "$P" --rule-inventory` lists all blocking gates currently in effect. Do not
  duplicate the list here.
- If a gate fails, return to the relevant stage, rewrite from the ledger, then regenerate the
  body. Do not edit just the failing sentence to pass the gate.
- A first draft may have no final hash yet. In that case `HAND-PATCH` (R50) can be `unknown`
  even if `--strict` succeeds. Complete the hash check in Stage 9. Verify the conclusion
  against the source and through independent review.

### Stage 8 — Ask separate reviewers to challenge the answer

Follow the completion criteria in system_prompt §0.8 and the review rules in §0.10. If
subagent tools are unavailable, open separate new company-approved conversations.
If you cannot arrange independent reviewers, record that review is pending.

1. **Independent derivation.** Send only the question and standards text. Ask the reviewer to
   derive the verdict and key quantities from scratch. Do not send the drafted answer or
   audit trail to this reviewer.
2. **Counterargument review.** Send the drafted answer to a different reviewer. Ask them to
   check each verdict's evidence against the original and flag missing evidence or text
   that does not support the verdict.
3. Act on results:
   - If there is an actual error, regenerate using the procedure below.
   - If the reviewer may be mistaken, record the counterevidence in the audit trail.
   - If there is no evidence in the corpus or on the web, say it cannot be determined
     instead of giving a single verdict.
4. Resolve review findings only with **newly retrieved evidence for that finding**, such as
   chunkId, web lookup or text decoding record, hierarchical clause number, or probe name.
   Do not claim it is “already covered” based on the draft or structured question.
   The `REVIEW-INDEPENDENCE` gate checks this in the audit trail.

### Stage 9 — Record the final answer's path and hash

1. Record the final file path and SHA-256 in the retrieval log (Rule 35(d)). After regeneration,
   check that the latest regeneration record matches the current file hash and names probes
   present in the log.
   ```bash
   "$PY" -B "$W" --log "$C/retrieval_log.json" --seal-answer
   ```
2. For a new case adopting a maintenance or condition-diagnosis candidate, set `WORKFLOW`
   to its run directory and add `--evidence-workflow "$WORKFLOW"` to the command. The final body
   must match the candidate, request, and call records. Write a `## Answer provenance`
   block in the audit trail.
3. Repeat all four Stage 7 commands. Confirm that `HAND-PATCH` verified the answer hash.
   If it reports `unknown`, inspect the file and `provenance.answer_sha256`, then rerun the
   audit. Mark the task complete only after verifying the hash.

## Explicit revision maintenance and condition diagnosis

Use `maintain` for a request to review an existing answer against OLD/NEW originals.
Use `recover` when asked to diagnose how conditions were conveyed across the original,
the actual supplied context, and the answer. `maintain` explicitly reads the existing
answer. For regeneration and independent drafting of a new answer, keep the previous
answer separate as specified below. Independent derivation reviewers start with the
question and original text in either workflow.

1. Using the schema in [the manual, §6.1](../../../common/process/internal_user_manual.md#evidence-workflows),
   prepare JSON under `logs` with complete retrieved source units, revisions, locations,
   and question scope. `maintain` uses paired OLD/NEW units and the existing answer.
   `recover` uses the containing original, actual supplied context, current answer,
   and additional character budget.
2. Use `--validate-only` on the shared runner to check the input. Set `--mode` to
   `maintain` or `recover`, `--input` to the JSON, and `--output` to a new log folder.
   By default the active conversational agent writes judgments at each step. On exit code
   4, open `pending_task` in `receipt.json` and use the `response_template` to create
   `submission.json` with the actual `agent`, `execution_id`, and `result`. Add
   `--resume --response submission.json` to the same command to validate it and continue.
   Only when choosing automated CLI execution, specify `--runner-config` and a call budget
   from the start. Assign answer-blind reference work and independent new drafting to an
   agent or conversation in a new context given only the task payload. If a new context
   is unavailable, keep the task pending.
3. Read `recover` decisions (Stop, Uncertain, Ask, Acquire) and their condition-level reviews.
   Ask redirects attention to existing units. Acquire adds units from the prepared source
   pool within budget and drafts an answer again once. For new downloads or DB lookups,
   use the normal retrieval route first, then prepare a new packet.
4. Check `candidate.md`, `result.json`, `receipt.json`, and `calls/`. Link the candidate to
   the new case's originals and retrieval record, and accept it through Stages 7–9. CLI
   exit code 0 means a candidate for independent review, 3 a candidate requiring follow-up,
   4 a judgment pending from the current session, and 2 an input or execution error.
   Pending is not complete.
5. Resume pending stages for the same run in the existing workflow directory. If the request,
   source documents, or code change, use a new case, ledger, and run directory. Keep older
   result and log paths and hashes as historical records. If the final candidate changes,
   review it in the new run. Distinguish checking the supplied packet hash from checking
   the real database revision and sources. Verify source completeness and applicability
   through retrieval records and independent comparison.

## Regenerate an answer after feedback

Follow system_prompt §0.11 and Rule 35. Feedback is input to a new search, not an answer to match.

1. **Classify the defect.** Decide whether it affects only this answer or the doctrine,
   gates, or retrieval tools. For system defects, fix the cause with `/flywheel-cycle`
   and return to this procedure. Change rule wording and the enforcing gate together
   (AGENTS.md §0.0).
2. **Move the previous answer outside the active case.** Do not open it or use it as
   input during regeneration (Rule 35 (b)). Follow the [regeneration procedure in the case guide](../../../capability/answer/cases/README.md#regenerate-an-answer-and-preserve-counterexamples)
   for preserving the previous answer and retrieval record and separating gate counterexamples.
   After regeneration, manage the counterexamples as separate test inputs.
3. **Create a new probe for each feedback item.** Look up the clauses, premises, and exceptions
   in the corpus again. Retrieve originals from the web when the corpus cannot provide them.
   Feedback you cannot substantiate is not yet evidence.
4. Resume at Stage 3 to record fresh retrievals and regenerate the answer. Add `--regenerate`
   to `--chunks` only when intentionally rewriting an older log without body text.
5. Before Stage 7, create a record in `$D/regen.json` with `reason`, `reprobed` (list of probe
   `name` values run again), and `answer_sha256_after` (first field of
   `sha256sum "$C/01_spectra_answer.md"`). Append it with
   `"$PY" -B "$W" --log "$C/retrieval_log.json" --regenerations "$D/regen.json"`.
   Complete the audit, independent review, seal, and repeat audit in Stages 7–9 (Rule 35).

## Supporting tools

These tools are under `scripts/capability/answer/answer_pipeline/`. See each file's header
for usage.

| Tool | Purpose |
|---|---|
| `board_semantic_probe.py` | Run semantic probes (Stage 3) |
| `board_fetch_chunks.py` | Fetch full text by chunkId (Stage 3) |
| `board_write_retrieval_log.py` | Record retrieved text, probes, external lookups, and the final answer path and hash (Stages 3 and 9) |
| `probe_entity_partitions.py` | Look up a TDoc, CR, spec number, or section ID in the selected WG’s collections (Stage 3) |
| `corpus_membership.py` | Check whether a spec is loaded in the corpus and record the result (Stage 5) |
| `complete_grounding_fullbody.py` | Preserve cited chunks' full text in the log (Stage 5) |
| `retrieve.py` | Expand vocabulary, capture a vocabulary snapshot, and query the Feature catalog (Stage 2) |
| `generate_answer.py` | Verify retrieval context and identifiers by default, or call the shared runner in explicit evidence mode |
| `verifier_loop.py` | Prepare verification prompts from cited chunks' text |
| `glossary_check.py` | Detect nonstandard labels in the answer body (Rule 4) |
| `deliberation_context.py` | Supply meeting deliberation context (mail). Follow Rule 34 to route questions when normative text does not determine the decisive quantity |
| `audit_answer.py` | Run audit gates (Stages 7 and 9) |

<a id="이-절차가-보장하지-않는-것"></a>
## Roles of automated checks and independent review

- The gate checks whether a ledger span occurs in the claimed chunk. It exposes the chunkId
  for review, while an approved agent and reviewer determine whether that chunk actually
  addresses the question.
- Gates cannot distinguish regeneration from carefully retyping a file. Follow the
  regeneration procedure itself.
- Verdict accuracy still depends on reasoning. Completion requires agreement from independent
  derivation in Stage 8, not just a gate pass.
