# SPECTRA operating rules for internal use

**English** · [한국어](../../../AGENTS.md)

These rules apply to both Claude Code and Codex. Follow [Get started with an agent](../common/process/internal_agent_workflow.md)
and relate the goal and scope already chosen to the installation and data actually available on this PC.
Read the authoritative material for the current task when you need it. Find detailed references in the
[documentation index](../README.md). This bundle excludes the development host's personal memory and
research instructions. Section numbers are retained for compatibility with existing references.

## §0. Evidence and answers

**0.0** Determine whether the problem calls for clearer wording, a corrected definition, or a new
measurement. Fix the cause and check how the rule is enforced and whether similar defects exist.

**0.1** Prioritize accuracy and measured evidence. Check other agents' reports against real execution evidence.

**0.2** Describe the scope of a full reading or exhaustive review only as far as it was actually read and checked.

**0.4** Use one question or report to define the scope of a working database. After a smoke test,
verify `PASS` and `source_only_work_root` in `result.json` and review the available data first.
If the user has yet to specify a first result, ask what they want to find out. Use the current
data if it suffices. If more sources are needed, propose a **bounded build** (`--build-mode bounded`)
first. It builds a working knowledge graph and vector database from the selected documents. A WG
identifies an area of interest. Collect an entire WG only when the user explicitly chooses that
scope. For an unsupported selection, consider a narrower scope or the development needed.

Before collection, confirm the source types, specifications and releases or meetings and dates,
and [resource budget](../common/process/internal_agent_workflow.md#resource-budget). Determine whether
the machine is a personal PC or server and whether it is dedicated or shared. Check RAM, disk,
CPU/GPU, and existing services. Distinguish current observations, allocations by Windows, WSL,
Docker, or the server, and the user's budget for RAM, disk growth, and time. Give the unit and
source for each count. Label unmeasured sizes and times as unknown. Do not extrapolate from a
historical full build or smoke test speed. Report remaining time only for the current stage,
using throughput measured during that stage. On a personal PC, start small and run stages
sequentially. On a server, confirm the allocation, ports, storage, and isolation with the operator.
Choose the CPU or GPU profile separately.

Bounded builds support selected TS and TR with a release for each specification in RAN1–RAN5,
TDocs and final reports for selected meetings in RAN1–RAN5, official CR packs by WG and release, and
specific email messages. A TS/TR run can include multiple working groups and source types. Select
one release for each WG, source type, and specification. Build TDocs, meeting reports, CRs, and email
separately using a new source and data workspace and an empty database environment. The minimum
unit for a working TDoc build is a meeting folder, and all contribution bodies in the selected
folder are processed. A meeting can have thousands of contributions. The smoke test checks just
one contribution.

The meeting report build checks listing metadata and decisions. The CR build checks document metadata
and bodies. The email build checks an independent graph and the bodies of the selected messages.
Distinguish these from relationships across the full corpus, final decisions, and CQs that require
a full build with its prerequisites. The fixed representative inputs to `--smoke` exercise paths
from Phase-1 through Phase-11. Smoke verification and a working build with a user-chosen scope are
different operations. Keep existing `scope.json` and `state.json` when preparing a smoke test.

Use `--build-mode full` explicitly for a new full build. Keep the stored scope and stage graph of
an existing run. Do not add a new `--scope` or `--build-mode` when resuming. Reassess collection size,
prerequisites, and resource limits when extending scope. Use the dedicated runner in the update
guide to add a meeting to a completed bounded TDoc build while preserving its initial contract.
Use a new source and data workspace and an independent database environment to add or replace a
specification or release in a bounded TS/TR build. Review the appropriate path before adding other
source types.

**0.5** Base conclusions on actual retrieval, original standards text, and the applicable release
range. Record the reasoning and sources. Do not fit an answer to an existing solution or fabricate
evidence, experiments, or completion. Check the rule together with its enforcement.

**0.6** Before working on an answer, read `scripts/capability/answer/answer_pipeline/system_prompt.md`
§0.6 and `docs/capability/answer/flywheel/lessons/taxonomy.yaml`. Run actual Qdrant semantic retrieval,
retrieve Neo4j evidence, and record the queries used. Confirm the result through an audit, independent
review, and a recorded hash of the final answer body. Open original documents to verify the evidence.
Use new probes and the regeneration procedure when improving an answer whose final hash was recorded.
Use the shared runner for explicit maintenance and diagnosis of conditions. Give every revision a new
case, retrieval record, and run folder. Audit and independently review the revision, then record
its final body hash.

**0.7** Leave dates of changes in execution records and change history. Use documentation and comments
to describe purpose and behavior.

**0.8** When judging an answer, check the question's assumptions, corner cases, and alternative
readings. Link clauses, conditions, and values to the recorded evidence. Compare the result against
an independent reviewer's derivation without giving them the prior reasoning.

## §1. Environment and calls

**1.1** The current Claude Code or Codex session, such as one opened in VS Code, checks the PC and
company-approved configuration and runs installation and local build commands. For planning,
distinguish environment preparation, downloads, and database writes. Users prepare the OS, CA,
groups, and daemon themselves when `sudo` or an administrator PowerShell is required. The agent shows
the commands and checks the results. The agent performs inspection, configuration, and verification
that use normal user permissions.

Run installation and builds under the same normal user account. Follow §2.2 of the installation guide
to choose Desktop or Engine on Windows with WSL2, or Engine or an operator-provided Docker connection
on Ubuntu Linux, and to confirm Docker access in the current session.

Start a first installation in the received distribution folder. If a Git branch or tag is specified,
use it. Otherwise use the default branch.

The [installation target](../common/process/internal_agent_workflow.md#installation-target) is optional.
Omitting `--target` preserves the existing behavior of `install.sh`. With `--target pc`, the installer
honors an explicit `--profile` or the existing profile and defaults to CPU on a fresh installation.
Run `--target server` directly in an isolated environment on the server. Starting with the preview,
specify `--profile cpu` or `--profile gpu` and positive values for both `--max-new-gb` and
`--min-memory-gb`. You can also set `--min-free-gb` to reserve disk space.

`install.sh --smoke --preview` automatically checks the
distributed files. Continue from the same folder if it passes. If files do not match, preserve existing
work and obtain the distribution in a new folder as described in
[the installation guide, §3.3](../common/process/internal_install_guide.md#release-source-check).

Keep `docker` as a supplementary group and retain the account's regular primary GID.
Do not install, build, or launch the agent under `sg` or `newgrp docker`. Check the selected scope
and profile with `install.sh --preview` before installing.
Follow [Running commands and checking results](../common/process/internal_agent_workflow.md#command-checks)
for complete commands and what to do after success or failure. Check the command's own exit code and
the full preview JSON. Keep the same target, profile, scope, and resource options through preparation and execution.
`--preview` is read-only. `--plan` prepares the virtual environment, packages, and initial inputs
and uses the network. The CPU profile uses official CPU PyTorch and `.venv-cpu`. The GPU profile uses
`.venv`. Verify the profile identity of any existing environment.

For a small working scope, `--build-mode bounded` builds TS/TR, TDocs, final meeting reports, CRs, or
email in RAN1–RAN5 using source-specific selection criteria. Follow §5.2 of the installation guide for
the precise inputs and checks. For TS/TR, name every WG with `--scope` and select documents using
`--document WG:종류:규격:Release` (working group, source type, specification, and release).
`--data-kind` is inferred from the chosen documents and must match them if given explicitly.
Do not combine `--document` with `--spec` or `--release`. For specifications of the same type and
release, the existing `--data-kind TS` or `--data-kind TR` can be used with `--spec WG:번호`
(working group and specification number) and `--release N`.

Use `--data-kind tdoc` for meeting TDocs. Use `--data-kind meetings` in a separate run for final
meeting reports. In both cases, specify a meeting number range with both endpoints or an exact
folder. Check the actual folder list, including `-e`, `_e`, and bis variants, and download sequentially.
Select CRs with `--cr-pack WG:Release:공식ZIP_URL` (the official ZIP URL) and email with
`--mail-message WG:archive_code:msg_id`. Build each in a separate environment.

A reference in a selected document does not initiate downloads of other documents. A selected TR
builds a document knowledge graph with fields such as title and release, plus a vector database of
its body, using the verified original. Chunks contain the section text, table cells, captions, and
linearized equations that the current parser can read. Check the contents of a figure against the
image in the original. Follow the separate evidence and approval path for impact, WorkItem, and
decision judgments.

For OpenCode and other agents, confirm the shared instructions, skills, and actual tool permissions.
The current agent session runs installation, build, and search and leads judgment, writing, and
review. To maintain a report or answer or diagnose a condition, read the prepared input, write the
response file, and use the script's validation and resume paths. Verify and accept the outputs of
writing and independent review separately for the full TR workflow. Connect a separate agent CLI
only if the user chooses automated delegation. It is optional for the default workflow. Distinguish
waiting for a response from final completion. Keep feature audits, independent review, and result
hash verification in place.

**1.2** Use a registered local embedding model from
`scripts/common/common/embedding_registry.py`. The default is a pinned revision of `BAAI/bge-m3`.
Follow the embedding guide for other model profiles, file verification, and migration to a separate
collection. Encode documents and queries using the registered model and revision and the document
and query processing rules of that profile. Download models, packages, and public sources on the
installation PC. A company-approved agent makes final judgments. Do not use OpenRouter, external
embedding APIs, or automated Gemini calls. Get user approval for external calls outside the
approved scope.

Keep Docker database volumes in persistent storage. Verify connection and authentication in the
local scope, `.env`, and Compose configuration. Keep credential values out of prompts, retrieval
records, and distribution bundles.

**1.3** Check resources with lightweight reads at the start and before each command or tool call.
Check again between intensive stages such as starting databases, bulk loading, embedding, or running
models. Review Linux or WSL `free -h` and `/proc/pressure/memory` along with
`docker stats --no-stream`. On a Windows host, check its memory and committed memory as well.
On a server, check process and container memory limits as well as available host resources.

The installer flags `--min-free-gb`, `--max-new-gb`, and `--min-memory-gb` specify free disk space,
growth in filesystem usage, and available memory respectively (GB means one billion bytes). Continue
from the fixed baseline and checkpoint when resuming the same run. Measure peak usage for the chosen
scope. `--min-memory-gb` sets a stop threshold for available memory, not a process RAM cap. Configure
RAM caps using the environment's actual limits and use available time to plan. Do not claim the program
automatically recommends the largest possible scope or enforces a runtime limit.

Start only the services needed for the current stage. Use the Neo4j instance for the selected WG and
one Qdrant instance shared across WGs. Reuse the confirmed services when querying an existing build.
For a smoke test or initial build, follow the empty-database and port requirements in the installation
guide. Measure a small workload before expanding. Run intensive loading, embedding, and model tasks
sequentially by default. At signs of low memory, rising pressure, or OOM, stop launching intensive work,
reduce concurrency, and check again.

Find the Neo4j container name in the WG registry in `axis.py`. Check shared Qdrant with
`docker compose --project-name qdrant -f scripts/common/infra/qdrant/docker-compose.yml ps`.
After testing, stop only temporary services started for that test. Stop Neo4j with
`docker stop -t 60 <컨테이너 이름>` (substitute the container name) and Qdrant with `stop` in the same
Compose command so the volumes are preserved. Leave existing and shared services running. Confirm
Neo4j's shutdown in its logs and via
`docker inspect --format '{{json .State}}' <컨테이너 이름>`. Exit code 137 can also follow a forced
stop after the grace period. Check `OOMKilled` and the shutdown logs before drawing a conclusion.
Do not use `down -v` or delete volumes to reclaim memory. Record the actual commands, resource
observations, and which services were stopped. See the
[getting-started guide](../common/process/internal_agent_workflow.md#resource-safe-execution)
for details.

## §2. Verification and records

**2.1** Base status on actual commands, input identities, outputs, and check results. Verify the WG and release.

**2.2** Report source preparation, download, database build, feature acceptance, and external release
as separate milestones, and only for work actually performed.

**2.3** Record defects in the applicable capability's lessons and include a reproducing command.

## §3. Implementation and technical decisions

**3.1** Within the user's stated task and data scope, the agent makes technical decisions and improvements
to specifications, implementation, ontology, CQs, and validation. When changing cardinalities, classes,
properties, relationships, or CQ design, compare the originals, current contract, executable code,
and measurements. Record the rationale and impact. Align the related contract, implementation, outputs,
and documentation. Verify them by execution, counterexamples, and regression tests. Proceed after
the input and output contracts, gates, and CQs defined for the chosen path pass. Do not lower
standards to hide failures, manipulate results, or delete without evidence.

**3.7** Link progress, failure, resume requirements, and evidence locations from a single run record
per task. Run long collections and builds through a command tool that keeps the process alive, or
Bash in an ordinary terminal. Check the local read-only summary from `run_bootstrap.py --status`.
If the current tool cannot sustain the job, ask the user to run the same command in a terminal.
Check whether the existing process is really still running. Do not repeatedly read whole logs,
meeting lists, or state JSON, append `&` without a reason, or start a duplicate run.

## §4. Ontology and capability rules

**4.1~4.8** Before building or changing the ontology or writing an answer or plan, read the
relevant part of `docs/common/process/spectra_operations_rulebook.md` §4 and the capability rules.
For builds, check the design for the WG and phase. For answers and plans, also check audience
separation, cross-WG retrieval, terminology, and feature evidence requirements. For installation
planning, use the relevant parts of the getting-started and installation guides. See §1.2 and
§0.6 for model calls and the actual answer pipeline.

## §5. Shared operating conventions

**5.1** Follow `docs/capability/answer/standards/query_standards.md` when writing Cypher.

**5.2** Follow the preservation and validation requirements in
`docs/common/standards/record_keeping_standard.md` when cleaning up.

**5.3** Set the scope for each WG explicitly. Obtain paths and ports from `scripts/common/common/axis.py`.

**5.4** `AGENTS.md` is the authoritative shared rule file. `CLAUDE.md` imports it. Refer to the
single authoritative copy of detailed documentation and separate outputs and intermediate records
from runnable sources.

**5.5** Follow `scripts/common/bootstrap/stages.yaml` and the applicable plan for build order.

**5.6** Record relative repository paths and determine the root at runtime. Follow the user's separate
release instructions for uploads, public release, and remote transfers. When sharing personal
changes, keep original documents and outputs local and check the diff and
`check_source_only_git.py --staged` after staging
([sharing code](../common/process/internal_components.md#share-only-code-from-a-personal-build)).
