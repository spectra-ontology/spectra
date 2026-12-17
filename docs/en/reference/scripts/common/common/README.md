# Shared modules in `scripts/common/common/`

**English** · [한국어](../../../../../../scripts/common/common/README.md)

Scripts elsewhere import the shared modules in this directory. List **every** file in the table below and update the list whenever a file is added, moved, or deleted.

Section 1.1 of `docs/common/standards/record_keeping_standard.md` determines which files to keep. Record a concrete reason to run the file again. For files without such a use, follow the cleanup criteria in §2 Q4.

## File inventory

The table records each module's role and why it may need to be rerun. Counts of consumers change with the code and are not fixed in this inventory. Before removing a file, check all Python files under `scripts/` for both direct imports and `common.X` references.

| File | Why it is kept |
|---|---|
| `__init__.py` | Marks the directory as a package so that modules can be imported as `common.X`. |
| `answer_maintenance.py` | Compares the previous and new sources against the complete saved answer and coordinates the order of the workflow. Checks changed rows, quotations, required content, and preservation of still-valid content. The caller supplies file, database, and model operations. Used by the maintain mode of `evidence_workflow.py`. |
| `archive_head.py` | Provides `sniff`, which classifies file headers as empty, ZIP, 7z, RAR, web response, or unsigned, and `download_failure`, which explains failed downloads. Meeting and CR downloaders and Phase 0 and 10 extractors share these checks. `rar_readable` returns `None` when no RAR tool is available. |
| `archive_resume.py` | Lets WG-specific Phase 10 extractors compare the existing output against the full extracted source tree, reuse identical files, and publish only missing files. Reports content, file-type, and symlink conflicts as failures. Applies the same procedure to nested ZIPs and nesting limits. |
| `backfill_provenance.py` | Determines source and Phase 1 index evidence, anchor keys, and duplicate-meeting relationships for TDoc backfills. The knowledge graph identity check and `prune_stale_backfill.py` use the same rules. |
| `axis.py` | **Source of truth for directory layout.** Defines `TREE_LAYOUT` (path segment order), `FUNCTIONAL_AXES`, `KINDS_BY_PATH`, `FLAT_EXEMPT_BY_PATH`, and `tree_path()`. AGENTS.md §5.3 assigns this file sole responsibility for these rules. |
| `asn1_fragments.py` | Splits ASN.1 definitions that exceed the encoder limit at complete outer-field boundaries and reassembles them after checking source spans, hashes, order, and inheritance scope. Shared by Phase 7 generation and the entity, answer, and source validators. |
| `chunker.py` | Splits text at the actual encoder token limit and preserves superscript and subscript roles with source character spans. |
| `capability_members.py` | Checks that a capability's name, cell, text, version, and hash refer to the same source row. Returns names that belong to the actual definition. Search, feature planning, and answer validation share this check. |
| `script_markup.py` | Parses opening and closing `<sup>` and `<sub>` tokens and completes tags at cut boundaries while preserving source character positions and nesting. |
| `credentials.py` | **Shared access point for secrets.** Reads process environment variables first and then `.env` in the repository root. Keep file-based secrets in that one location. No default value is accepted, so missing values stop execution. Uses `axis.PROJECT_ROOT`. |
| `condition_recovery.py` | Records conditions, qualifications, roles, and permissions from versioned sources and validates the answer's coverage and bounded follow-up retrieval. Applies Unicode character limits to quotations, independently prepared stage inputs, and additional source text. Used by the recover mode of `evidence_workflow.py`. |
| `docx_reader.py` | Shared reader for body text in 3GPP `.docx` files. Called by `docx_text.py` and `pool_run.py` in `scripts/tsg/RAN/formal/common`. |
| `embedding_registry.py` | Defines each collection's embedding space in `COLLECTION_ENCODER`, which also inventories the collections maintained by this repository. Ingestion and search use this mapping to agree on the embedding space. |
| `document_assets.py` | Uses a hit's document ID and source path to find existing table, figure, and equation indexes and local source files. Returns per-document paths, SHA values, and JSON locations. Downloading, re-extraction, and model calls are outside this module. |
| `email_vectors.py` | Shares message-chunk payload construction and Qdrant generation, lookup, and parent-level cleanup across WG E-2 loaders. Each entry point retains its own sources, chunker, encoder, and sequence, and passes the current configuration and retry function to the shared controller. |
| `qdrant_retry.py` | Shares retry handling for transport failures and HTTP 408, 429, and 503 across formal and email loaders. The caller supplies the cumulative wait limit and clock. Other failures are propagated immediately. |
| `test_qdrant_retry.py` | Uses synthetic exceptions to check classification, wait limits, call arguments, and timing settings passed by the WG-specific formal connectors. |
| `test_qdrant_generation.py` | Uses synthetic pages to test generation replacement and email cleanup, including repeated-cursor rejection, deletion boundaries, final-page checks, and preservation of staging on failure. Runs without live services or a model. |
| `evidence_workflow.py` | Validates and resumes maintain/recover stage inputs and current-agent decisions. Automated CLI execution is optional and uses the selected runner. Hash-links input, initial output, failures, and stage records. Replays saved responses to verify that registered results match the answer. `../bootstrap/run_evidence_workflow.py` launches it. Answer and feature planning generators and validators check the registered result. |
| `ftp_listing.py` | Cross-checks official FTP listing entries and their source verification records. Meeting link collectors and bootstrap downloaders share rules for remote identity, local names, and collection scope. |
| `gpu_duty.py` | Pauses after bulk embedding batches for a fraction of the compute time. The default is 0 on CPU and 0.5 on CUDA. Set `SPECTRA_GPU_REST` to tune work builds. Search queries run without a pause. |
| `atomic_io.py` | Completes text, JSON, and copies in temporary files before replacing or publishing them. Preserves existing permissions and provides an inode lock for repository writers. The caller sets permissions for private state and validation records. `publish_json_set` and `publish_text_set` prepare a set in the same directory, apply replacements in sequence, restore prior files on failure, and retain recovery copies if restoration fails. The caller owns sequential visibility, writer coordination, and crash-durability requirements. |
| `http_json.py` | Sends JSON POST requests using the standard library. Shares HTTP handling for chunk lookups, semantic search, specification existence checks, and WG entity lookup without initializing encoders or loading secrets. |
| `local_model.py` | Declares the local BGE-M3 repository, pinned revision, and file hashes. Model preparation, environment checks, and the actual tokenizer and encoder use the same snapshot. |
| `qdrant_generation.py` | Shares `--recreate` generation replacement. When vector settings match, loads the new points before pruning those outside the new generation (`prune_outside` rejects an empty generation for pruning). Otherwise, loads into `__replace_staging`, checks point counts, and replaces the collection with `promote_staging`. Used by formal Phases 6–9, TSG_RAN Phase 9, and email Phases 2 and 3. |
| `os_residue.py` | Defines a common list of extraction residue, including AppleDouble `._X`, Word owner files `~$X`, and `.DS_Store`, and removes those files. Residue checks and extractors share this list. |
| `rar_archive.py` | Uses libarchive to unpack RAR contributions uploaded with `.zip` names when 7z cannot extract them. `extract` writes files and `reads` checks readability without writing. Used after 7z by meeting, CR, and Phase 10 extractors. `../data-integrity/check_unextracted_inputs.py` shares the readability check. On destination replacement failure, restores the prior directory. If restoration also fails, retains the original in a sibling backup directory. |
| `resolution_vectors.py` | Shares text projection, generation checks, vector reuse, pre-change copies, and readback between WG-specific resolution loaders and the common reconciliation runner. Formal source reconciliation also uses its vector validity check. |
| `review_artifacts.py` | Selects current inputs for common and WG-specific review and resolves older paths in retained records after migration. Verifies identity against the recorded SHA and byte count. The caller specifies input generation and resume conditions. |
| `tls_policy.py` | Validates certificate verification settings for incremental collection and supplies the company CA file to aria2. Phase 10 and 11 collectors share this transport configuration. |
| `tdoc_number.py` | Extracts a TDoc number from its directory name using `tdoc_number_of`. Identification and validation scripts use the same rule. |
| `tdoc_ownership.py` | Records the owning meeting when a TDoc number appears at several meetings. `drop_misplaced()` omits chunks from other meetings at load time and returns the exclusions. |
| `approved_cli_process.py` | Shares subprocess execution, timeouts, interruption, and cleanup of child processes in the same group. Used by bootstrap CLI adapters, runtime reports, and the integrated integrity runner. Each caller owns CLI arguments, model selection, and permission policy. |
| `test_approved_cli_process.py` | Uses local synthetic processes to test results, signal handling restoration, and cleanup of child processes on interruption. `../bootstrap/test_approved_cli_runner.py` covers adapter JSON, permissions, and nested process cleanup. |
| `test_answer_maintenance.py` | Standalone test using synthetic versions and deterministic callbacks to check changed rows, source-first stage isolation, full-answer preservation, uncertainty, and fresh QA after failure. |
| `test_archive_head.py` | Standalone manual test using synthetic files. Checks rejection of empty files, web responses, and unsigned archive bytes. Checks split markers, ZIP, 7z, and RAR signatures after preceding bytes, filenames that do not promise a ZIP, and indeterminate validity without a RAR tool. CRC and `7z t` content checks have separate coverage. |
| `test_axis.py` | Tests path round trips for numeric and extended phase identifiers and rejects phase values that would escape their path. |
| `test_asn1_fragments.py` | Uses synthetic sources to test field boundaries, extension groups, exact reassembly, rejection of missing or changed parts, and sharing the primary chunk with entity and catalog consumers. |
| `test_script_markup.py` | Uses an independent grammar check for text and role preservation at source boundaries, nesting, newlines, overlaps, and long superscripts or subscripts. |
| `test_chunker_script_markup.py` | Uses the actual tokenizer at the pinned revision to check preservation of characters and script roles across lines, character boundaries, forced splits, paragraph overlaps, and token limits. |
| `test_chunker_identity.py` | Standalone manual test with `main()` and `__main__`. Checks that `chunkIndex` values remain unique within a document after `chunker.py` changes. Duplicate indexes can overwrite earlier chunks and leave text out of search. Exercises the previous pattern to confirm that the test catches duplicates. |
| `test_credentials.py` | Standalone manual test checking that the function signature forbids defaults and missing `.env` values cause execution to stop instead of falling back to other values. Exercises the previous pattern to confirm detection. |
| `test_condition_recovery.py` | Standalone synthetic test for condition sets, quotations, stage input isolation, Unicode budgets, tampering, and preservation of uncertainty. Runs without a model or database. |
| `test_docx_reader.py` | Uses synthetic in-memory DOCX documents to test encoded body paths and Strict XML conversion. Also checks preservation of URIs in comments, CDATA, and text. |
| `test_embedding_cardinality.py` | Uses a synthetic tokenizer and encoder to test rejection of implicit model prompts, too few token or vector results, and skipping model initialization for empty input. |
| `test_evidence_workflow.py` | Uses temporary directories to check per-stage submission and resumption from the current agent session, plus optional CLI responses. Verifies records, replay, candidate and answer hashes, tamper rejection, and retention of failure and timeout output. Runs without a live approved CLI. |
| `test_http_json.py` | Uses synthetic HTTP responses to check request format, time limits, failure propagation, and import isolation for chunk and WG entity lookup. Twelve offline tests cover WG lookup scope, failure classification, and page-one counts. |
| `test_rar_archive.py` | Standalone manual test checking rejection of ZIP, damaged RAR, and escaping entry names. Uses a simulated decoder and real temporary directories to test replacement and retention of the original on move or recovery failures. Valid RAR codec behavior is tested separately. |
| `test_review_artifacts.py` | Uses temporary files to test WG path declarations and recorded SHA and size matches. Rejects paths that escape, symlinks, simultaneous old and new locations, and changed bytes. |
| `test_zip_names.py` | Standalone manual test with synthetic ZIPs. Checks recovery of names, discrepancies between central and local entry names, and CRC failures. Rejects bundles truncated at the end of an inner ZIP and concatenations of different ZIPs. Checks that intact ZIPs and repeated copies of an identical ZIP remain readable. `--source` applies the same tests to a selected module. |
| `zip_names.py` | Restores original ZIP entry names, including UTF-8 names in archives missing the UTF-8 flag that the standard library would decode as CP437. Handles name mismatches between the central directory and local headers while checking content CRCs with `members()` and `testzip()`. |
| `chunk_projection.py` | Checks complete document generations for expected text, owning document, `chunkId`, and point ID. Rejects the entire generation on omissions, duplicates, or collisions. Shared by pre-load identity and content checks. |
| `company_scope.py` | Shares company inclusion rules between initial builds and incremental meeting processing. Validates integer criteria in saved scope and defines the default for runs without a scope record. |
| `email_fetch_status.py` | Maps stored mail fetch states to known classifications and marks damaged or unknown states for retry. Shared by collectors and validators. |
| `email_message_index.py` | Validates ETSI list HTML, WG identity, archive dates, and duplicates. Compares the saved index with collection completion records. Callers perform HTTP requests and writes. |
| `markdown_structure.py` | Pure parser that identifies Markdown code fences and lines inside them. Used where prose checks must distinguish code examples from surrounding text. |
| `operation_targets.py` | Checks that update preflight queries and the loaders they precede use the same Neo4j and Qdrant targets. Leaves credential values out of diagnostics. |
| `payload_text.py` | Chooses the first nonempty text string in priority order from payload fields. Preserves characters and line breaks, and does not coerce structured objects or numbers to text. |
| `test_atomic_io.py` | Tests replacement, publication, copies, permissions, failure cleanup, competing writers, and lock-inode contracts with synthetic temporary files. |
| `test_chunk_projection.py` | Uses synthetic document generations to test rejection of empty or invalid text, incorrect owner IDs, chunk and point ID collisions, and retention of valid generations. |
| `test_email_fetch_status.py` | Uses synthetic mail and a temporary directory to test classification of damaged and unknown states, validator failure exits, and revalidation. |
| `test_ooxml_relationship_parts.py` | Uses in-memory ZIPs to resolve DOCX package relationships to actual body parts and check relative path and URI handling. Verifies rejection of external, missing, and escaping paths. |
| `collection_sources.py` | Validates paths, sizes, and SHA-256 for selected meeting files and specification archives. Atomically replaces files fetched within the configured download limit. |
| `metadata_filter_scope.py` | Uses actual payload samples and WG-specific checks to construct positive and negative metadata filter cases. |
| `phase1_identity.py` | Reads only TDoc IDs from source index parsers. Later stages handle company-name normalization and output generation. |
| `rdf_terms.py` | Normalizes plain RDF literals and `xsd:string` for SHACL value comparisons, preserving language tags and other datatypes. |
| `search_evidence.py` | Identifies results that merely refer to another section and selects substantive evidence. Preserves source text, scores, IDs, and valid short definitions. |
| `section_spec_number.py` | Shares how a Section derives `specNumber` from its owning Spec. Ingestion, audits, and backfills use the same logic and Cypher. |
| `service_endpoints.py` | Supplies the common Qdrant endpoint and per-WG Neo4j endpoints. Rejects a Neo4j environment port that does not match the selected WG before making a connection. |
| `test_embedding_consumers.py` | Checks auxiliary collection names against registered encoders with synthetic inputs, replacing source extraction, database, and model operations. |
| `test_document_assets.py` | Uses temporary files to test per-document table, figure, and equation locations, suffixed TDoc numbers, file hashes, and safe path and size bounds. |
| `test_search_evidence.py` | Uses synthetic inputs to distinguish cross-references from short definitions and test candidate limits and selection rules in search consumers. |
| `test_service_endpoints.py` | Checks default and custom Neo4j endpoints and WG-specific ports. Tests rejection of another WG's environment setting and malformed addresses. |
| `update_finalization.py` | Shares post-update CQ validation, completion recording, report persistence, and run history housekeeping for TS and TR updates. |
| `update_runtime.py` | Locks updates to the same repository and WG and checks that another process has not changed the state file since it was read before writing it. |

## Test coverage and execution

`test_chunker_identity.py` needs a cached local BGE-M3 tokenizer. Use the package versions in `scripts/common/bootstrap/requirements.txt`. An environment installed only from the root `uv.lock` lacks `transformers` and may fail this test. A run that lacks the tokenizer does not verify the token limit.

`../data-integrity/run_all_integrity_checks.py --release` registers the directory's `test_*.py` files in `common_units`. `test_archive_head.py`, `test_rar_archive.py`, and `test_zip_names.py` report their result from `main()` and must be called separately. For `test_chunker_script_markup.py`, the suite registers only the seven designated checks that can run without the model.

`test_chunker_identity.py`, `test_credentials.py`, and `../llm_quality/validate_cache_sync.py` are outside this release test list. Run them directly after preparing the required local inputs and environment. Record the Python environment and exit status when documenting a manual run. It does not stand in for the integrated suite.

`test_answer_maintenance.py`, `test_condition_recovery.py`, and `test_evidence_workflow.py` are synthetic checks registered in `common_units`. Each can also be run directly with `python -B` in the same environment. These tests cover synthetic inputs, saved response structure, and hashes. Actual source collection and model judgment are assessed against the corresponding workflow's run and review records.

`test_http_json.py` is also registered in `common_units` and uses only the standard library and synthetic responses. It can also be run with `python3 scripts/common/common/test_http_json.py`. This checks transport behavior in isolation from Qdrant, corpus content, and the embedding model.

## What belongs elsewhere

- Use `axis.tree_path()` in place of **hand-assembled path strings**. `../data-integrity/check_tsg_axis_adoption.py` and `../data-integrity/check_axis_grammar.py` enforce this rule.
