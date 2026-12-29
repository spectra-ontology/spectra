<a id="scriptscommonbootstrap--빈-환경에서-처음부터-짓기"></a>
# scripts/common/bootstrap — Build data in a fresh environment

**English** · [한국어](../../../../../../scripts/common/bootstrap/README.md)

This directory provides tools to collect and parse original materials on a fresh setup and build a Neo4j graph and a Qdrant database using local embeddings. It uses the registered build paths for RAN1–RAN5 and TSG RAN.

Begin with the [agent workflow](../../../../common/process/internal_agent_workflow.md) to choose a setup, build scope, and workflow for your goal and environment. On your first installation, use the [installation guide](../../../../common/process/internal_install_guide.md) to prepare Windows with WSL2 or Linux Ubuntu as appropriate. Verify a small build and update with representative data before choosing a work scope. This README is the **technical reference for tools, stage execution rules, and check commands**. The [distribution readiness guide](../../../../common/process/internal_deployment_readiness.md) explains what is included in the release and how the verification status is recorded.

When [choosing an installation target](../../../../common/process/internal_agent_workflow.md#installation-target), check memory, disk space, and existing services. A fresh `--target pc` setup defaults to CPU. Run `--target server` in the isolated environment assigned on the server. Starting with the preview, specify `--profile cpu` or `--profile gpu` and positive values for `--max-new-gb` and `--min-memory-gb`. Select data separately for either target. After a successful smoke test, follow `next_action` in `result.json` to [try your first question](../../../../common/process/internal_agent_workflow.md#after-smoke).

A WG identifies an area of interest. Choose the actual download separately using source type, specification, Release, and meeting filters. Start a new work build with a supported bounded scope and choose the full path explicitly with `--build-mode full`. `--scope RAN1` alone does not request a full collection. Bounded work builds support **individual TS and TR selections for RAN1–RAN5**, **meeting TDocs and final meeting reports**, **official CR packs**, and **individual email messages**. Combine TS and TR selections across WGs, with one Release per WG, source type, and specification. For other source types, follow the matching installation guide section for selection and environment requirements.

Before running, check usage and limits for the host, processes, and containers following the [memory and service checks](../../../../common/process/internal_agent_workflow.md#resource-safe-execution). Use only the selected WG's Neo4j and the shared Qdrant instance. Test a small run sequentially before increasing the number of database, load, or embedding jobs running together. Claude Code, Codex, and subagents should check resources when running commands and tools. When the check is complete, stop only temporary services started by that run. Preserve existing databases and permanent volumes.

`stages.yaml` defines **which Phase scripts run, in which order, and with what prerequisites**. Parsing, loading, and CQs are implemented in their Phase directories. The runner calls that code in the declared order.

## Files and why they are needed

| File | Role | Related checks and details |
|---|---|---|
| `stages.yaml` | Declares stage kind, WGs, script location (axis coordinates), arguments, initial inputs, environment variables, and unresolved points (`open`) | Both the runner and checker read it. Record in `excluded` why an executable script does not belong to a stage |
| `install.sh` | Prepares the virtual environment, packages, `.env`, and selected scope, then runs checks and execution | Use the installation guide's smoke and work-build commands. Resumes compare saved identities and outputs |
| `preview_install.py` and `python_profiles.py` | Inspect scope and resources before installation and choose the CPU or GPU package profile | `--preview` only reads, using the standard library. CPU uses `.venv-cpu`, and GPU uses `.venv` |
| `resource_budget.py` and `resource_preflight.py` | Track filesystem growth limits and available disk and memory | Installer, downloader, and runner subprocesses inherit the same limits, and resume compares the saved resource policy |
| `prepare_scope.py` | Selects WG and meeting filters or supported specification and Release selections, and prepares initial inputs | Stores the selection in `logs/common/bootstrap/scope.json`. The runner, doctor, and validator read the same scope |
| `bounded_scope.py`, `bounded_ts.py`, and `bounded_tr.py` | Collect, parse, load, and validate selected RAN1–RAN5 TS/TR documents and their Release by specification | Check source-specific selection, hashes of original and derived files, and the actual specification and Release |
| `bounded_meetings.py` | Collects selected RAN1–RAN5 meeting TDocs and builds the Phase 1 graph and Phase 6 body text and vectors | Check actual folder names, TDoc identities, source hashes, and correspondence between KG and VDB |
| `bounded_meeting_update.py` | Adds explicitly named meetings to a completed bounded TDoc build | Keeps the initial contract and existing originals and validates cumulative KG, body text, and vectors in a separate run record |
| `seeds/` | Tracked copies of the five meeting lists (`meeting_list_ran1.txt` through `_ran5.txt`) and WG-to-specification mapping (`wg_spec_mapping_ran.json`) | Compare initial scope and download results against these inputs |
| `stage_graph.py` | Expands `stages.yaml` into stage/WG pairs, constructs script paths with `axis.tree_path()`, and interprets meeting filters with shared code | Scope preparation and CQ preflight reproduce the same meeting selection |
| `check_stage_graph.py` | Checks declaration format, existing and tracked files, imports, arguments, initial inputs, omissions, open points, HEAD agreement, and external packages | Checks the stages and dependencies runnable from distributed source. Exits 1 on a problem |
| `doctor.py` | Checks package versions, external tools, CPU/GPU devices, disk, memory, ports, `NEO4J_PASSWORD`, model hashes, and network | `--profile cpu` checks CPU packages and device support, `--fetch-model` downloads bge-m3 after prerequisite checks, and `--no-network` skips network checks |
| `manage_embeddings.py` | Checks local encoder declarations, readiness, and retrieval, and plans and applies migration to an explicit separate collection, then reads it back for verification | Follow the [embedding guide](../../../../common/process/internal_embedding_guide.md). Preserve original IDs, payloads, and the existing retrieval path |
| `download_pinned_model.py` and `bounded_download.py` | Resume pinned model downloads from verified ranges and check the hash of the complete input | `doctor --fetch-model` and direct downloads share the same model requirements |
| `install_python_packages.py` and `prefetch_python_wheels.py` | Check source and SHA for official PyPI packages and pinned official PyTorch CPU wheels before installation | Resume with the verified wheelhouse and transfer records |
| `collect_python_inventory.py` | Records installed packages, explicit pins, pip dependencies, and license metadata | Compare the download plan and actual installed environment |
| `requirements.txt` | Specifies Python packages and versions for the build environment | `doctor.py` checks installed versions, and `check_stage_graph.py` checks external stage imports. Prepare the build virtual environment from this list |
| `run_bootstrap.py` | Runs stages in `stages.yaml` order. Defaults to inspecting the execution plan | Use it for builds and brief status checks with `--status` |
| `run_smoke.py` and `config/smoke_manifest.json` | Verify first construction and updates using fixed representative TS, meeting, TDoc, CR, TR, and email inputs | Define the inputs and execution scope for the first small integration test |
| `bootstrap_runtime.py` | Provides shared locking, file hashing, and input/output validation | Protects the same state throughout setup, scope changes, and resume |
| `prepare_inputs.py` | Prepares meeting lists and reports for builds and verifies TR inputs, titles from original cover pages, and initial CR collection | Builds initial inputs using existing Phase tools |
| `download_meetings.py` | Checks selected meetings against remote and local files and verifies HTTP length, ZIP CRC, and SHA before publishing to final paths | Resume verification and download from per-file records |
| `prepare_tr_mappings.py` | Validates authored and independently reviewed TR, CR, and meeting material, then creates CSV and causal evidence records | Accepts outputs from the current conversation and independent review session, or optionally automates drafting with an explicit CLI. Checks quotations, identities, and edited outputs, and downstream tools recheck the source |
| `materialize_formal_cq.py` and `seeds/formal-cq/` | Prepare CQ definitions with source information and question SHA in the expected input paths | Preserve question, `expected`, and judgment conditions separately from historical execution results |
| `cq_scope_preflight.py` | Compares meetings referenced by CQs with seeds, build input lists, and scope | The runner calls it in planning, execution, and `--check-scope` to detect missing required meetings before network or database access |
| `prepare_phase1_counts.py` | Computes expected Phase 1 identities from selected originals and organization normalization, then records them with build, scope, source, and rule hashes | `p1.prepare.counts` runs before JSON-LD generation. Expected counts from newly downloaded material are distinct from counts in existing outputs |
| `seeds/input_provenance.json` | Records generating code and unresolved attribution for structured inputs and derived settings | Verify the sources used for the initial seeds |
| `check_input_stage_order.py` | Checks prerequisite order for inputs, JSON-LD, Neo4j, and domain indexes | Verifies when files and infrastructure are handed off between stages |
| `prepare_internal_release.py` | Shows a source selection plan by default and creates a new local candidate with `--output` | Records files, hashes, exclusion reasons, static dependencies, and items for further review |
| `prepare_agent_task.py` | Creates task packs for questions, feature planning, reports, explicit answer maintenance, and condition diagnosis | Records hashes of inputs and applicable rules |
| `run_evidence_workflow.py` | Reviews source packets by stage and verifies or resumes outputs. Separate CLI automation is optional | [Stage decisions, candidate review, and result records](../../../../common/process/internal_user_manual.md#evidence-workflows) |
| `approved_cli_runner.py` and `config/approved_agent_*.json` | Connect JSON and task execution to the Codex and Claude CLIs | Report failure categories rather than raw output that may include account details. Only the doctor readiness probe makes up to two requests within its 180-second wait budget for transient communication failures |
| `isolated_smoke.py` | Prepares an Ubuntu test environment with a fresh Docker daemon, volumes, and network | Verifies results apart from host databases, source materials, and caches |
| `test_*.py` | Checks setup, resume, security, and source selection for normal and counterexample inputs | Record synthetic tests separately from actual downloads, work builds, and verification on a company PC |

The TR causal evidence record includes quotes from original DOCX or UTF-8 TXT/CSV and independent review. It follows the same output agreement as the CSV and is re-verified against it. Keep ZIP, XLSX, and converted copies as supporting or WorkItem evidence.

The [shared process runner](../../../../../../scripts/common/common/approved_cli_process.py) is responsible for approved CLI subprocess execution, time limits, interruption, and child reaping. This directory integrates Codex and Claude arguments, JSON responses, authentication, and permission rules. Reports use the same shared runner.

## Usage

For a fresh setup, package installation, a smoke test, and a work-scope build, follow the [installation guide](../../../../common/process/internal_install_guide.md). Inspect your choices and current resources before installation. This example selects RAN1 TS 38.214 Release 18.

```bash
bash scripts/common/bootstrap/install.sh --profile cpu --build-mode bounded --scope RAN1 \
  --data-kind TS --spec RAN1:38.214 --release 18 --preview
```

Use `--document` to select mixed TS and TR inputs and choose a Release for each. This is an example of selection syntax. The later official archive listing and download steps check that requested versions exist.

```bash
bash scripts/common/bootstrap/install.sh --profile cpu --build-mode bounded \
  --scope RAN1 --scope RAN3 \
  --document RAN1:TS:38.211:18 --document RAN1:TS:38.214:19 \
  --document RAN3:TR:38.743:19 --preview
```

`--preview` inspects without installing packages, downloading, or writing files. For a first smoke test, use `--smoke --preview` to verify the source release files automatically. Replace `--preview` with `--plan` while preserving the selection to prepare the virtual environment, packages, `.env`, initial inputs, and scope, and show planned stages. This preparation uses the network. `--profile cpu` uses official CPU PyTorch and `.venv-cpu`. The GPU profile uses `.venv`. If the profile is omitted, the installer chooses the active or sole existing environment. A fresh setup defaults to the GPU profile.

`--min-free-gb`, `--max-new-gb`, and `--min-memory-gb` set minimum disk headroom, maximum filesystem growth, and minimum available memory respectively. GB means one billion bytes. The installer defaults to a minimum of 2 GiB of memory headroom. A resumed run inherits checkpoints and pinned baselines. Measure peak resource use against the selected scope.

Use the following commands from the repository root **after preparing the selected installation environment**, to inspect the runner's plan.

```bash
PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python"  # CPU profile
# GPU profile: PY="$PWD/scripts/common/bootstrap/.venv/bin/python"
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --wg RAN1
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --check-scope
```

The first command displays the plan. The second checks the selected path's scope and prerequisites without writing. For partial TS execution, use `--until bounded.ts.transform`, `bounded.ts.load`, or `bounded.ts.cq` to stop after source transformation, KG loading, or VDB and scope validation respectively. For TR, use `bounded.tr.transform`, `bounded.tr.load`, or `bounded.tr.cq`. For actual execution, pass the same profile, scope, resource limits, and `--until` to the installer. This also prepares packages and the pinned model and checks the local environment. For mixed TS/TR runs, TS precedes TR. Any task before the `--until` stage is included, and tasks after it remain to be run. See [partial execution in the installation guide](../../../../common/process/internal_install_guide.md#distinguish-partial-execution-from-inspecting-a-plan) for examples. The [user manual](../../../../common/process/internal_user_manual.md) covers individual workflows.

For initial setup, pass both `--scope` and the build mode. When you omit scope arguments on a later run, the saved scope is reused. If you request a new scope without specifying the mode, the installer stops before setup and explains the choice. Resuming a full build preserves its saved full scope. To switch to a bounded build, set up a separate work copy with a new scope and retain the existing `scope.json` and `state.json`.

See the `prepare_scope.py` docstring for selection syntax and application rules. Under `--build-mode full`, meeting-number filters apply to meeting documents, TDoc lists, and graphs and vectors derived from those materials. TS, TR, CR, and email collect their entire original material types for the chosen WGs. In a bounded build, `--document WG:KIND:SPEC:Release` selects TS and TR inputs from one or more WGs and specifies each Release. Name each WG with `--scope`. Use `--document` separately from `--spec` and `--release`. An omitted `--data-kind` is inferred from the document list. An explicit value is checked against it.

Use a separate run to select TDocs, either by a meeting-number range such as `--scope RAN1:120-121` or by exact folder with `--meeting WG:FOLDER`. The numeric range can include bis or electronic meetings with the same number. Check actual folder names, including `-e`, `_e`, and bis variants, in the preview. A selected TR build extracts the title, Release, and other document KG fields from the verified original, and indexes body text in the VDB. Chunks include clause text, table cells, captions, and linear equation text handled by the existing parser. Inspect figures against the original images. Impact, WorkItem, and decision assessments follow the separate evidence and approval path for a full build. Start with a new source copy and an independent empty DB environment. Compare the conditions selected, scope manifest, original files, and derived files together. See [section 5.2 of the installation guide](../../../../common/process/internal_install_guide.md#52-select-the-data-for-your-work) for supported scope and prerequisites by RAN WG.

For a first TDoc build on a personal PC, set `PROFILE_ARGS`, `SCOPE_ARGS`, and `RESOURCE_ARGS` as described in the installation guide. Then run through list generation and check how many files will actually be downloaded. This checks packages, the pinned model, and the local environment, then stops before fetching the meetings' original files.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh "${PROFILE_ARGS[@]}" \
  "${SCOPE_ARGS[@]}" "${RESOURCE_ARGS[@]}" --until bounded.meetings.urls
```

If list generation stops early, keep the original `--until` and retry as described in [§8 of the installation guide](../../../../common/process/internal_install_guide.md#retry-work-build). Once the list is ready, check the count and resource limits. To fetch the originals, remove only `--until bounded.meetings.urls` from the command above. To add meetings to a completed TDoc build, use the dedicated runner in the [update guide](../../../../common/process/internal_update_guide.md#14-add-meetings-to-a-bounded-meeting-tdoc-build). `--status` also displays the committed generation and current stage of the meeting update.

Use meeting-number ranges for partial download and parsing checks as well. When there are CQs for a meeting-data path, the runner compares the meetings referenced by `Meeting` and `AgendaItem` with the initial list. If a required meeting is missing, it stops before executing stages or accessing the network or databases. For example, `RAN1:110-120` excludes #121, which is required by three existing CQs. Use the runner's `--from` and `--until` to process through an earlier stage before those CQs. The plan identifies the affected questions. After the meeting list is prepared, verify actual originals, identities, and CQ judgments with the original checks for each stage.

Use the installer's `--until <stage>` for actual partial execution so that model setup, profile, and resource limits remain in effect. `--from` applies only to the runner. When calling `run_bootstrap.py` directly on an existing prepared build, distinguish its default read-only planning mode and `--check-scope` from execution using `--execute`. Verify the original model, profile, and resource settings first.

Choose each RAN WG independently. By default, an organization needs at least ten TDocs to get a company node. When first installing, adjust it with an argument such as `--min-company-tdocs 1`. The threshold is recorded in `scope.json` and used for both actual company generation and expected identity calculations. It is fixed once a build starts. For TSG_RAN impact calculations, select all five RAN WGs together.

Follow the package list in [§2.2 of the installation guide](../../../../common/process/internal_install_guide.md#22-connect-docker)
to install aria2c, 7z or 7za, LibreOffice, Pandoc, and Docker Compose. On Ubuntu, include
`python3-uno` for Python access to LibreOffice and `libarchive13` for archive extraction.
Pandoc is required for the RAN1 and RAN4 Phase 2 report parsers to handle equations. The CPU profile supports CPython 3.10, Linux x86_64, and glibc 2.28 or later. `doctor.py` reports `OK` after checking official CPU PyTorch and CPU device requirements.

**`run_bootstrap.py` options**

| Option | Meaning |
|---|---|
| `--execute` | Executes stages. The default mode only displays the plan |
| `--status` | Shows a short summary of saved run and download records without running stages, using the network or DBs, or writing files |
| `--check-scope` | Checks required meetings for selected CQs in read-only mode. With `--retry-step`, it also reads the saved stop stage. It does not access the model or DBs. Use it separately from `--execute` |
| `--wg RAN1` | Runs the specified WG. Repeat to select multiple WGs. Shared stages are always included. WGs outside the saved scope are rejected |
| `--from <stage>` and `--until <stage>` | Select a range of stages |
| `--allow-open` | Allows execution of stages with unresolved `open` items |
| `--retry-step <stage@WG>` | Retries a partially failed stage when its checkpoint matches. Repeat for multiple stages |

## Runner rules

- The runner processes one stage at a time in `stages.yaml` order and follows WG order within a stage. It also makes requests to the 3GPP FTP and mail-list servers sequentially by WG.
- The runner executes the WGs selected in `prepare_scope.py`. Actual execution with `--execute` requires a saved scope.
- A nonzero exit code stops the run on that stage. Resumes compare code, scope, initial inputs, model, database identity, and outputs. A completed stage is reused after verification.
- The loader sets the wait per GPU batch through `scripts/common/common/gpu_duty.py`. The runner does not add waits between stages.
- A first build starts with empty Neo4j and Qdrant databases. The runner stops if it finds existing data or cannot confirm that running services are empty. Use an independent environment to compare the result of a new build with the selected originals.
- Each stage subprocess receives values from the repository-root `.env`. Existing environment variables take precedence. `provision_neo4j_instance.py` reads its configuration from the environment.
- The loader creates a collection when needed and reuses loaded points with `--resume`. The runner never passes `--recreate` to the loader.

State is recorded in `logs/common/bootstrap/state.json`. Individual stage output goes to `logs/common/bootstrap/steps/<stage>@<WG>.log`.

Let the current agent start the build with a command tool that can keep the process alive, and use the command below to check status as needed. If the tool cannot keep long-running processes alive, ask the user to start the command in an ordinary terminal and continue checking results. Only read the relevant parts of full logs or download lists.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --status
```

If the conversation is summarized or the command tool exits, separately check whether the real process ended. A saved `running` value is the last recorded status and does not prove that the process is alive. Avoid concurrent copies of the same build command or using `&` inside an agent command tool as a substitute for process supervision.

A range with `--from` after `--until` is rejected before execution. One lock covers preparation through build, including when scope setup is called on its own. Older state files are not automatically resumed because they cannot prove runtime identity. When a stage finishes normally, verify file hashes and DB checkpoints for the selected partition. If a later stage updates the same file, the stored hash from the most recent writer is the reference.

Retry a failed or interrupted step with `--retry-step stage@WG` in the original working directory using the original code version. The runner automatically uses the `--until` shown by `--status` and rejects a different value. If no stop stage was recorded, pass the original `--until` explicitly. Keep any `--wg` and `--from` filters you set when calling `run_bootstrap.py` directly.

If a forced shutdown leaves files or databases different from the last checkpoint, automatic retry is refused. DB checks read the store ID, labels and counts, and collection settings and counts. This checkpoint covers storage identity, schema, and counts. Use a separate content comparison to detect changes to text or vectors that leave counts unchanged. File hashing time for initial runs and resumes grows with the amount of data in the selected partition. For meeting downloads, the runner rechecks lengths and hashes of completed files and skips transferring verified matches. Verification still takes time when only incomplete files are downloaded. Check the recorded HTTP status, timeout, or other reason for failure before resuming.

Input and output checks verify file contents and the actual paths inside the repository. They check every component of file paths and their parent directories, and use the same validation for generated output roots.

The embedding model declaration in `common/local_model.py` pins the revision and file hashes. Doctor, download, tokenizer, and encoder use the same revision. Missing required files or hash mismatches are failures. Use `../infra/images.lock.json` for the pinned Neo4j and Qdrant images and the loopback port bindings in the service declarations. Keep `incremental_state.json` and `phase11_state.json` in the runtime history for each PC. Distribute code and settings. The incremental runner creates its own first state on a new PC.

<a id="이-컴퓨터에서-시범-실행하지-않는다"></a>
## Test in an isolated environment

Many loaders and checks access Neo4j and Qdrant at `bolt://localhost:<port>` and `localhost:6333`. `--execute` therefore connects to the database running at those addresses in its environment. For a trial build, use isolated containers or a separate PC. Make sure the container's loopback points to the test databases, so your active local deployment stays separate. The runner stops if it detects data from an earlier build during initial execution.

## Outstanding items

The `open` field in `stages.yaml` lists additional checks for a stage. The runner stops on a selected stage with open items unless you explicitly allow it with `--allow-open`. Check current items and reasons in the `run_bootstrap.py` plan and `check_stage_graph.py` results.

## Checks

```bash
PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python"  # CPU profile
# GPU profile: PY="$PWD/scripts/common/bootstrap/.venv/bin/python"
if [ -f internal_release_manifest.json ]; then
  "$PY" scripts/common/bootstrap/check_stage_graph.py --all --source-manifest internal_release_manifest.json
else
  "$PY" scripts/common/bootstrap/check_stage_graph.py --all
fi
"$PY" scripts/common/bootstrap/check_input_stage_order.py
"$PY" -m unittest discover -s scripts/common/bootstrap -p 'test_*.py'
```

Run these checks in an environment prepared with `install.sh --plan`. The example distinguishes checking a source bundle against its manifest from checking Git-tracked files and HEAD in a development checkout.

The default Phase 10 and 11 regression tests for meeting IDs, meeting report decisions, and embedding space use temporary synthetic inputs. To audit actual build history and corpus, pass `--audit-local` to those checks. This mode checks that real inputs exist and verifies their contents. It reports failure when inputs are missing. Record synthetic regression results separately from actual corpus audits.

Rerun the checks above after editing `stages.yaml`. Check initial inputs against the reference files in `seeds/`. The Git clone checks verify the tracked import closure and HEAD agreement. Local candidates are checked against the manifest file list and hashes. Record the source manifest checks, actual builds from selected originals, stage data and CQ checks, and company Windows with WSL2 results separately.

External package checks inspect imports in stage scripts and their imported files and compare them with `requirements.txt`. Add new package versions there. Imports inside functions are checked too, and are marked as dependencies required to execute those functions. The check covers code import statements. Verify transitive dependencies and modules opened by string through runtime tests, and use `doctor.py` to check the installed package versions.

In a local source candidate, use `check_stage_graph.py --source-manifest internal_release_manifest.json` to verify included files and actual hashes. The default mode checks file inclusion against the local Git index and HEAD. Follow the [installation guide](../../../../common/process/internal_install_guide.md#release-source-check) to verify a distributed version. Check the source selector's static error count, remaining review items, stage graph, and actual build outcome separately.

The [distribution readiness guide](../../../../common/process/internal_deployment_readiness.md) and [approved agent guide](../../../../common/process/internal_agent_guide.md) cover candidate creation and use of approved agents.

The distribution coordinator can archive a reviewed candidate as shown below. Set `--source` to an **already selected candidate directory**. The command produces a new archive and leaves existing ones untouched.

```bash
python3 -B scripts/common/bootstrap/prepare_internal_release.py \
  --source logs/publication/internal-release/candidate \
  --archive logs/publication/internal-release/spectra-internal-candidate.tar.gz
```

You can use `--output NEW_CANDIDATE --archive NEW.tar.gz` to select and archive in one operation. Packaging checks the files, hashes, and sizes against the manifest, detects extra files, and validates the empty Git structure. Include the archive's `.sha256` file from the [distribution readiness guide](../../../../common/process/internal_deployment_readiness.md#task-5-deliver-and-clean-up-working-materials).

Archiving retains empty `objects` and `refs` directories and original file modes and normalizes owners, timestamps, and gzip headers. Packaging the same candidate under a different archive filename produces identical bytes. Retain the generated `.git` directory structure. If only two files remain or empty directories are stripped from the archive, Git may discover an unintended parent repository.
