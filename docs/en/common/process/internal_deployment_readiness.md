# Internal Distribution Readiness Guide

**English** · [한국어](../../../common/process/internal_deployment_readiness.md)

SPECTRA is organized so that users download official source materials, build an ontology, Neo4j, and Qdrant on their own PC,
and use local retrieval and an approved agent to write answers, feature plans, and reports.
This document covers source selection by the distributor and checks for a user's first run.
The distributor maintaining the development repository performs Tasks 1, 2, and 5; the user on the installation PC performs Tasks 3 and 4.
First-time users should establish their objective and data scope through the [agent getting-started guide](internal_agent_workflow.md).

A CQ is a verification question that the constructed knowledge should answer. Email stages E0–E5 mean collection and normalization (E0),
email KG (E1), email VDB (E2), document linking (E3), link status and metrics (E4), and query context delivery and review (E5).
Check the prerequisites and actual inspection results for the selected path together.

## Task 1. Define What to Distribute

Select the files needed for operation from the development repository. Each PC downloads the required sources directly
and generates its own parsing results, graph, vectors, and source-review inputs.

| Category | Distribute | Manage locally |
|---|---|---|
| Executable code | Operational code, configuration, and reusable checks | One-off experiment and repair scripts and execution outputs |
| Ontology | Schema, SHACL, manual extraction rules, and empty review-input templates | Review records containing source quotations, parsed instances, and existing DBs |
| Initial inputs | Collection lists, pinned package and model declarations, and `.env.example` | Source materials, model weights, package caches, personal `.env` files, and credentials |
| Agent | Distribution `AGENTS.md`, `CLAUDE.md`, and operational skills | Personal settings, memory, and conversation history |
| Guides | Introduction, installation, usage, extension, update, and restoration documents | One-off inspection reports, handoff notes, and past candidates |
| Research materials | Implementation and explanation of methods needed for operation | Papers, patents, research materials, and the development repository's Git history |

See the [component guide](internal_components.md) for component origins and licenses and the scope of code use, modification, and sharing.
Body and parsing-output examples and regressions that run without source documents use synthetic inputs.
The [reviewed replacement policy](../../../../scripts/common/bootstrap/seeds/distribution_privacy.json)
checks the SHA of reviewed source blocks and replaces them with distribution examples. Review the rules again if the corresponding source changes.

## Task 2. Select the Distribution Source

Use the [source selector](../../../../scripts/common/bootstrap/prepare_internal_release.py) to inspect included files
and exclusion reasons, then create a new candidate directory. Run these commands from the development repository root.

```bash
python3 -B scripts/common/bootstrap/prepare_internal_release.py
python3 -B scripts/common/bootstrap/prepare_internal_release.py \
  --output logs/publication/internal-release/candidate
```

The first command produces a plan without writing files. Specify a new directory as the second command's output location.
`internal_release_manifest.json` contains the included files, SHAs, and exclusion reasons;
`internal_release_diagnostics.json` contains dependency checks and additional review items.
Check dynamic paths, personal information, and the capabilities to be used through actual execution and file contents.
If `reviewed_content_changed_requires_review` appears, review the corresponding file's distribution exclusion rules again.
These rules apply to the candidate after privacy, operational-reference, and document-link projections.
Compare the development file with the candidate immediately before the rules are applied, verify the body blocks to exclude and the input and output SHAs, and generate a new candidate.
When selecting from an existing distribution again, retain its existing manifest. The selector rechecks previously omitted development-script paths
against the current exclusion policy and preserves the reasons needed for stage checks.
Existing feature-planning distribution history is also checked against the manifest SHA and public format and retained byte-for-byte.
Keep personal feedback and execution records locally. Apply code and rule changes intended for sharing to the canonical distribution source
without local execution records, and create a new candidate.

The stage graph check needs PyYAML. From the development repository root, set `PY` to the absolute
path of a Python interpreter with the installation packages. The default below assumes a CPU
installation. For GPU, use `.venv/bin/python`. If needed, run Task 3 through `--plan` in a separate
copy and use its Python. Keep virtual environments, logs, and test reports outside the candidate.

The release tests run on the same candidate once the stage graph check passes.
To preview the test list, append `--list` to the last command.

```bash
(
  PY="${PY:-$PWD/scripts/common/bootstrap/.venv-cpu/bin/python}"
  cd "$PWD/logs/publication/internal-release/candidate" || exit 1
  "$PY" -B scripts/common/bootstrap/check_stage_graph.py \
    --all --source-manifest internal_release_manifest.json || exit 1
  "$PY" -B scripts/common/data-integrity/run_all_integrity_checks.py --release
)
```

`--release` runs selected synthetic and static tests sequentially, checking the manifest and file
hashes before and after the tests. It runs all `test_*.py` directly under `formal/common`.
CQ tests use the distributed seeds. Document evidence tests use synthetic inputs generated during
the tests. Run development tests for existing DB migrations and other email analyses separately in
their respective directories.
To save the results and the candidate manifest SHA, use `--report /path/to/new-local-report.json`.
Review this record alongside the installation, model, and DB checks below when deciding what to distribute.

Keep the development repository’s Git history local because it can contain research materials.
For Git delivery, create the distribution history in a separate copy and run the
[code-sharing checks](internal_components.md#share-only-code-from-a-personal-build).
Keep the archive candidate’s `.git` empty so tools can locate the project root.

<a id="새-가상환경의-설치통합-검증"></a>

## Task 3. Verify a Small Build in a New Virtual Environment

Prepare Docker on Ubuntu in WSL2 on Windows or on a Linux Ubuntu host.
From the root of a separate installation copy, run the preview, plan, and execution commands in
[installation guide §5.1](internal_install_guide.md#51-verify-a-small-build-with-representative-data) in order.
Keep the [installation target](internal_install_guide.md#installation-target), profile and resource limits
the same across all three commands. On a server, use the isolated environment the operator assigned to you.

When verifying installation for a first-time recipient, check before the first `install.sh` call that the new code copy has no virtual environment,
and configure package-download and model-cache locations as empty dedicated paths.
Check the actual paths and mounts for the pip cache (`PIP_CACHE_DIR`, for example) and Hugging Face caches
(`HF_HUB_CACHE`, `HF_HOME`, and `HUGGINGFACE_HUB_CACHE`).
The package installer stores wheels under `logs/common/bootstrap/python-download/` in
`wheels-cpu/` for CPU and `wheels/` for GPU. Package download mode `bounded` uses these directories.
In `auto` mode, CPU uses the wheel cache immediately and GPU uses it if the direct pip install fails.
Check any overrides supplied with `--cache-root` or `--wheelhouse`.
Reuse packages installed by `--plan` for the rest of the same installation.

Execution downloads small TS, meeting, TDoc, CR, TR, and email inputs, then performs initial construction and retrieval followed by Phase 10 and 11 updates.
At each stage, verify the original processing path and the identities of the actual inputs and outputs.

During setup, the installer checks the [pinned BGE-M3 revision and file hashes](../../../../scripts/common/common/local_model.py).
A fresh model download prints the revision, file count, and total bytes in the terminal.
If setup fails before the result file exists, check the terminal for the error.

After the run, open `logs/common/bootstrap/smoke-<UTC-timestamp>/result.json` and check these fields.

- Check the final `status`, each step’s `steps[].exit` and `steps[].log`, the distribution’s `source.manifest_sha256`, and the TS source’s `official_source.sha256`.
- Review the inputs in `coverage` and results in `phase_coverage`, including the final cross-source check `formal.integration`.
- Check `original_gates` and `bounded_gates`. In the `p7.check.relevance` step, compare `evidence.hits` with `evidence.actual_KG_section_ids`.
- Inspect `steps[].evidence` where present, including any `full_cq` verdict. `component_only` means the check covered an individual component.
- Identify the Docker daemon in `namespace.daemon_id`, containers and volumes in `created_services`, and the working directory in `source_only_work_root`.

When `status` is `PASS`, read `next_action` and try your [first question](internal_user_manual.md#first-question) in `source_only_work_root`.
Keep `$PY` set to the absolute path of the Python interpreter in the original installation’s virtual environment.

Record the distribution commit or manifest SHA, OS and Python, virtual-environment and cache state before installation, actual package, source, and model downloads,
Docker daemon ID and empty-DB verification, execution commands, and exit codes.
If checking a separate CLI too, record its executable installation, company-account preparation, and actual connection result separately.
Record a run using existing package or model caches as processing-path integration verification;
judge first-installation verification from a run beginning with the empty environment above.
Measure the time, memory, and disk requirements of the full working materials within the selected scope.

### Verified First-Installation Path

The following path was measured after receiving selected source `f5553ed` into a new environment with no virtual environment, package cache, or model cache.
The Codex installation and connection in the table were measured alongside that run.
For the current small verification, use the commands in installation guide §5.1.
Package installation counts and model download sizes are listed in
[installation guide §2.3](internal_install_guide.md#23-check-resources-and-storage).

| Item | Verified conditions and results |
|---|---|
| Execution environment | New isolated Ubuntu 22.04 container, Python 3.10.12, 4 CPUs, independent Docker daemon |
| Starting state | No virtual environment or personal `.env`, zero package or model cache entries, no DB containers or volumes |
| Command | `PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --smoke --allow-cpu --agent codex` |
| Packages and model | Fresh package downloads, pinned-version comparison, and `pip-check` passed; fresh BGE-M3 download, pinned sizes, and file-hash comparison passed |
| Codex CLI checked alongside the run | Newly installed Codex 0.169.0, prepared only `auth.json` from the existing subscription account, and observed `ready=true` in the actual connection check |
| Small build | All 57 stages, including TS, meeting, TDoc, CR, TR, email, Phase 10 selected meetings, and a Phase 11 TS update, exited with code 0; installer exit code 0 |

This measurement covers those 57 stages at that time. It does not include execution results for the final cross-source integration check
(`formal.integration`) added afterward.
Email E3–E5 in this result are `component_only`; the original full CQs recorded `FAIL` diagnostics because prerequisite outputs were absent.
The Phase 11 comparison against the FTP version list at collection time, `CQ-TS-C2`, is `SKIP`.
Verify full meeting and multi-specification CQs and approved-agent generation of working result bodies using the selected materials and prerequisites in Task 4.
Verify Windows and WSL2 preparation and the internal Claude-account connection on the installation PC according to the installation guide.

The improvement that cleans temporary files from earlier transfers after successful model reception was verified separately in the same new Python environment
with 18 [downloader regression tests](../../../../scripts/common/bootstrap/test_download_pinned_model.py).
Resume files for failed or interrupted transfers, other models, and lock files are preserved.

<a id="bounded-cpu-example"></a>

### Building one specification release on CPU

The CPU-only profile was verified in a separate new Python 3.10.12 virtual environment with an empty package cache.
It downloaded 76 wheels totaling 337,614,717 bytes and installed 28 pinned packages and their dependencies,
passing `pip check`, version comparison, and CPU computation.
This measurement had 77 installed packages including pip; the allocated total for the venv, wheels, and pip cache was approximately 1.86 GB.

During the same first-installation process, 10 BGE-M3 files totaling 2,293,315,801 bytes were downloaded afresh and checked for size and hash.
Then one `bounded` RAN1 TS 38.201, Release 18 build was performed on Ubuntu 22.04 with an independent Docker daemon.
All 13 stages from source download through ontology, Neo4j, Qdrant, and retrieval passed;
28 KG clauses and 21 vector chunks were verified.
The connected SHACL checks and five selected-scope CQs covering source identity, the Release hub, KG clauses, vector links, and local retrieval passed.
These CQs inspect the selected materials and are distinct from full-corpus CQs.
Verification containers and volumes were removed, and the existing host's container-ID list was checked for preservation.

Loading the model into a new process with two CPU threads and embedding one query had a measured maximum RSS of 1,923,524 KiB.
This is a measurement of that model process.
Check total resource use, including DBs and work batches, separately for the scope and environment to be executed.
Verify Windows, WSL2, and the company-account connection on the installation PC.

<a id="최신-작업-소스의-최종-인수-조건"></a>
<a id="최신-작업-소스의-최종-완료-확인-조건"></a>

## Task 4. Confirm Completion of the Selected Work

After small installation verification, select the WGs, meetings, specifications, releases, and materials to use.
Check download conditions, source-specific applicability, and CQ prerequisite inputs together in
the [installation guide's support table](internal_install_guide.md#52-select-the-data-for-your-work).

| Path to use | What to verify |
|---|---|
| Selected TS/TR build | WG, type, specification, and Release for each material; source and body SHAs and identity and content checks in KG and VDB; selected and remaining stages; scope gates, CQs, and actual retrieval |
| Selected meeting TDoc build and additions | Actual meeting folders and source SHAs, preservation of the initial contract, accumulated KG, VDB, and retrieval, and scope-specific checks |
| Selected final meeting reports | Official TDoc list metadata, the decision graph, vectors for decision text, and search results |
| Selected CR packs | Official ZIP SHA, CR cover fields and pack links for the selected WG and Release, vectors for the changed text, and search results |
| Selected email | Original and normalized messages, the email-only graph, text vectors, and search results |
| Meetings, TS, TR, and CR through the full path | Selected materials, versions, identifiers, generated results, and original gates and CQs |
| Email through the full path | Download, normalization, source checks, and prerequisites for the selected E0–E5 stages |
| Review inputs such as Feature and Procedure | Inputs validated against your source SHAs, quotations, and actual entities at both ends of each relationship |
| Retrieval, answers, plans, and reports | Evidence actually retrieved, deliverable inspection results, and independent content review |
| Meeting and specification updates to a full working build | Target-specific Phase 10 and 11 states, reports, exit codes, and rerun results |
| Property, relationship, and model extensions | Connected meaning, extraction, loading, and checks; retrieval results in the new collection |
| Backup and restoration | Code, configuration, sources, and DBs from the same point in time, and actual query results after restoration |

Empty `.example.json` files are templates for review inputs. Fill them from the source material you will use, validate them, and then load them.
Distinguish awaiting-review and completed states, and assess a new build from its own inputs rather than treating a previous PC's totals as its answer key.

For construction and extension, follow the [ontology guide](internal_ontology_guide.md);
for email, the [email Phase 0 guide](../../tsg/RAN/email/RAN1/phase-0/README.md);
for model changes, the [embedding guide](internal_embedding_guide.md);
and for updates and restoration, the [update guide](internal_update_guide.md) and [backup guide](internal_backup_guide.md).

## Task 5. Deliver and Clean Up Working Materials

Run the entire block from the development repository root. Choose unused names for the archive and
its `.sha256` file. If either exists, change `archive` and run the block again.

```bash
(
  set -o noclobber
  release="$PWD/logs/publication/internal-release"
  archive=spectra-internal.tar.gz
  if [[ -e "$release/$archive.sha256" || -L "$release/$archive.sha256" ]]; then
    printf '%s already exists\n' "$release/$archive.sha256" >&2
    exit 1
  fi
  python3 -B scripts/common/bootstrap/prepare_internal_release.py \
    --source "$release/candidate" --archive "$release/$archive" || exit 1
  cd "$release" || exit 1
  sha256sum "$archive" > "$archive.sha256" || exit 1
  sha256sum -c "$archive.sha256"
)
```

The packager checks the file list, sizes and hashes recorded in the manifest, and the empty Git
repository configuration. Review read, write, and execute permissions before distribution because
the archive preserves them from the candidate.
Deliver both files only when the block exits with code 0 and the checksum check prints `OK`.
The checksum file uses the archive’s filename, so recipients can verify it from the folder containing
both files as described in the installation guide.

The distributor downloads the published source or archive again and verifies the actual small installation path.

Candidate copies and archives can be regenerated when needed.
After delivery, clean up old candidates, temporary downloads and logs, one-off inspection materials, and handoff materials.
Retain code, schema, rules, reusable checks, and user guides; protect your sources, configuration, DBs, and essential recovery materials.
Follow the [record-keeping standard](../standards/record_keeping_standard.md) for execution-record lifetimes.

## Review Criteria for Code Changes

| Item | What to verify |
|---|---|
| Structure and duplication | Responsibilities of common processing and WG-specific interpretation; existing call and output contracts |
| Efficiency and recovery | Unnecessary downloads and recomputation; preservation of materials on failure, interruption, and resume |
| Comments and guides | Agreement between actual behavior and documented options, defaults, prerequisites, and error handling |
| Build conditions | Consistent selected scope from download and parsing through KG and VDB |
| Verification evidence | Normal and counterexample regressions for the changed path; consistency of claims with actual inputs and results |

**Revise material after reading it in full, run normal and counterexample checks, and reread the changed portions to confirm them.**
When changing shared implementation, check other call paths of the same type together.
Use the minimum required inputs for verification, and distinguish the scope of use from the results actually measured.

## What to Prepare for Actual Internal Users

| Preparation item | What to verify |
|---|---|
| Repository access and usage scope | Repository access for the receiving account and notices covering code use, modification, and sharing |
| Company network and approved agent | Company CA; source, package, and model downloads; the current agent's file and command tools and context-processing settings. Check a separate CLI when automatic delegation is selected |
| First task | Objective, materials, WGs, and versions; a small installation check and first capability execution |
| Personal changes and recovery | Preservation of personal code, adoption of new source, and backup and restoration of sources, configuration, and DBs |
| Questions and incorporation of fixes | Contact and reporting location; source commit, selected scope, command, exit code, and errors with secret values removed |

On the installation PC, verify **access, installation and a small build, the first working result, and any required updates, restoration, or model migration** in order.
Include the necessary identifiers and errors in shared support requests, while managing source materials, credentials, and working result bodies as protected materials on each PC.
