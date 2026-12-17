# Getting started with SPECTRA through Claude Code and Codex

**English** · [한국어](../../../common/process/internal_agent_workflow.md)

SPECTRA downloads official standards, meeting materials, and email to build a knowledge graph (KG) and vector database (Vector DB) on a personal PC or an assigned server.
The default workflow uses the current Claude Code or Codex conversation, opened in an editor such as VS Code, to read the repository and run installation and build commands.
Use this material to find evidence, answer questions, and write feature plans and reports. For a separate CLI connection, follow the [agent guide](internal_agent_guide.md).
This document is **the starting point for choosing your current task and finding the appropriate instructions**.

In this guide, **WG means working group**, **bootstrap means the initial build**, **CQ means competency question**,
**probe means a semantic search request**, and **gate means a check performed before moving to the next stage**.
`source_only_work_root` is the path to the executable source folder created by the small validation run.
It contains the `.env` and validation materials for that run's DB. For Python, use `PY`, the absolute path to the original installation virtual environment.

Start with representative materials to check installation, parsing, search, evidence links, and updates, and practice your first question. Then
compare the results with the materials needed for your work to decide whether to build additional data. Keep source documents, databases, local models, and work products
in your own environment. You can adapt the
code, configuration, and skills obtained from the repository to your work and use them as the basis for new features.

```mermaid
flowchart TD
  A["Check the personal PC or server"] --> B["First installation<br/>Small validation with representative materials"]
  A --> C["Existing build<br/>Check WG, editions, and model"]
  B -->|Practice a first question with representative materials| F
  B -->|Additional materials are needed| D["Choose a supported small scope<br/>Build in a separate empty DB"]
  C --> E{"Current task"}
  D --> E
  E -->|Use work features| F["Questions and planning<br/>Reports<br/>User manual"]
  E --> G["Additional meetings and editions<br/>Update guide"]
  E --> H["Personal features<br/>Extensions: Section 7"]
```

Follow the guides linked in the table below for commands and completion criteria for each path.
Section 4 explains how to practice the first feature in the small validation run's executable source folder.

## Your first instruction

Claude Code opened at the repository root imports the common rules through `@AGENTS.md` in `CLAUDE.md`.
Codex reads the canonical `AGENTS.md` directly. In Claude Code, `/memory` shows the loaded instructions.
If the loaded instructions are difficult to confirm, have the agent read the repository's `AGENTS.md` directly.
Make a request such as the following in the current conversation. Reuse any requirements you have already provided.

```text
Read docs/en/common/process/internal_agent_workflow.md in this repository and carry out my task.
My goal is [standards Q&A / feature planning / meeting report / data build and update / development of a new analysis feature],
and my topic of interest is [a topic such as CA and what it means in this task].
I need [meeting contributions and decisions / TS / CR / TR / email],
within [WG, meetings, period, specifications, and Release].
My environment is [personal PC / server], and existing services or other users' work are [present / absent / unknown].
The first result is [one question to check or one report].
The resources allowed for this task are [RAM / disk usage growth / execution time]; unknown values are unknown.
Check the current memory, disk, CPU/GPU, installation, and data state, and read only the relevant sections of the necessary guides.
Reuse decisions already made and ask about missing choices together. The WG identifies my area of interest; it is not a request to download the whole WG.
For a first installation, run a small validation with the fixed representative TS, meeting, TDoc, CR, TR, and email inputs, then practice the first question.
For additional work materials, propose the smallest supported build path first, and proceed after the materials and resource limits are settled.
If a small scope is unsupported, propose a narrower scope or the required development rather than substituting a whole-WG build.
Use a separate empty DB environment for a new build, and record actual execution results and where to resume.
```

For the first request, you can choose a purpose and first result as follows.

| Purpose | Example request to the agent |
|---|---|
| First installation and a standards question | “First run the small validation with fixed representative materials on Windows, WSL2, and Docker. In the resulting work folder, create a question about PUSCH resource mapping in TS 38.211, and check actual search, source citations, and validation.” |
| Analysis of a specific meeting | “I want to see the decisions and discussion history of a technology of interest at RAN1 #115. First check what is possible with the current data and small validation materials. For additional work materials, choose either a TDoc build for contribution bodies or a final meeting report build focused on decisions, according to the goal. Confirm the exact meeting folders, actual collection scope, and resource limits.” |
| Product feature planning | “My feature of interest is [feature name], and the related specification is [specification and Release]. Check the actual loaded edition and relevant WGs, then connect the roles of the device and network, inputs, outputs, and prerequisites to evidence in the plan.” |
| Extending to a topic and another WG | “My topic of interest is CA. First help define what I mean and the analysis goal, then design the required meeting, TS, CR, TR, and email materials and the related WGs, period, and editions. Check the currently registered scope and distinguish where existing paths can be reused from where processing code for a new WG or material type must be developed.” |

Choose the first task around the work you need and one small result. If the current materials can answer it,
use that scope. If additional materials are needed, first check the supported build path and actual collection size.

## 1. Choose the guide for your current task

| Current task | Guide to read |
|---|---|
| Prepare a PC for the first time and check a small input | [Installation guide, Sections 2–4 and 5.1](internal_install_guide.md#2-prepare-windows-and-ubuntu) |
| Select only the required materials and build a small work scope | Start with the [bounded build in installation guide Section 5.2](internal_install_guide.md#52-select-the-data-for-your-work). Choose RAN1–5 TS/TR specifications and Releases, meeting TDocs, final meeting reports, CR packs, or exact email messages |
| Explicitly choose a whole-WG build | The `full` path in installation guide Sections 5.2–9 and [the final completion criteria for that path](internal_deployment_readiness.md#%EC%B5%9C%EC%8B%A0-%EC%9E%91%EC%97%85-%EC%86%8C%EC%8A%A4%EC%9D%98-%EC%B5%9C%EC%A2%85-%EC%9D%B8%EC%88%98-%EC%A1%B0%EA%B1%B4) |
| Search and answer questions using built materials | [User manual, Sections 2–6](internal_user_manual.md#2-check-your-installation-and-build-scope) |
| Feature planning / meeting and technology reports | User manual [Section 7](internal_user_manual.md#7-start-feature-planning) / [Section 8](internal_user_manual.md#8-start-a-report). Check the environment using Section 2 of the same document |
| Prepare or change authentication and connection for an approved CLI | [Agent connection guide](internal_agent_guide.md) |
| Update your existing KG and VDB | The relevant meeting, TS, CR, or TR section of the [update guide](internal_update_guide.md) |
| Obtain new source while preserving personal changes, or restore a build | The source update section of the update guide and the [backup guide](internal_backup_guide.md) |
| Adjust terms of interest, synonyms, and extraction keywords | [Manual configuration](../../reference/ontology/config/README.md) and [vocabulary regeneration and validation](../../reference/scripts/tsg/RAN/domain-vocab/README.md) |
| Extend properties, relationships, and classes | The schema and validation procedures in the [ontology guide](internal_ontology_guide.md) |
| Change or compare local embedding models | Model profiles, validation, and migration to a separate collection in the [embedding guide](internal_embedding_guide.md) |

Read the [project overview](internal_project_overview.md) for the design background and the
[components guide](internal_components.md) for the components and editions. The distribution's `manifest` records included files and
content identifiers (SHA-256), and `diagnostics` records check results. Use measurements from the existing development environment as a reference, and confirm completion of
builds and features on the current PC through actual execution on that PC.
See the [project overview](internal_project_overview.md#%EA%B5%AC%EC%B6%95%ED%95%9C-%EB%B2%94%EC%9C%84-ran1ran5%EB%A5%BC-%EC%9E%87%EB%8A%94-%ED%91%9C%EC%A4%80-%EC%A7%80%EC%8B%9D)
for the official materials and email built in the development environment.
On each PC, download the selected official materials directly and check the correspondence between messages, threads, documents, editions, and the KG and VDB.

## 2. Connect the goal to a data scope

The agent checks the following using the conversation and saved configuration. Reuse established values,
and gather only the questions needed to define the execution scope into one request.

<a id="installation-target"></a>

### Choose a build approach for a personal PC or server

First check **whether this is a personal PC or a server**, and whether the environment is dedicated or hosts other users' services.
Base the decision on actual memory and disk headroom, CPU/GPU resources, and existing service usage rather than the environment's label.

| Environment | Check first | Recommended start and expansion |
|---|---|---|
| Personal PC | Memory and disk available alongside the editor and other work, CPU/GPU, existing Docker and databases | Define supported small work materials and usage limits, then run collection, loading, and embedding sequentially. Check a small result before planning a separate additional scope |
| Server | Whether Windows/WSL2 or Linux Ubuntu is used directly; administrator and user permissions; actual allocated resources; existing services, ports, and storage | Choose the required work scope in an isolated environment allocated by the administrator. Plan larger collection after checking usage and throughput, and assign update and backup owners and schedules |

On a Windows PC or server, follow WSL2 preparation in installation guide Section 2.1 and the Docker path in Section 2.2.
For direct installation on Linux Ubuntu, skip the Windows and WSL setup and check the common Ubuntu tools and
Docker Engine preparation in Section 2.2. Package examples use Ubuntu 22.04; apply the Python and CPU/GPU
profile support conditions in Section 2.3 of the same guide. The CPU profile uses CPython 3.10, Linux x86_64,
and glibc 2.28 or later.

A whole-WG build is a separate choice on a server as well. Abundant resources do not automatically select `full`.
Choosing personal PC/server and choosing CPU/GPU with `--profile cpu|gpu` are separate decisions. The administrator prepares the server's `sudo`, daemon,
and storage requirements; the build user uses the confirmed ordinary-user permissions and connection.
On a shared server, the administrator first allocates isolated source, data, DB, ports, storage, and permissions.
If existing services are present, check the conditions in installation guide Section 1. The agent does not copy service or daemon
restart commands directly from the installation procedure to propose or execute them against running services.
If the environment or scope is undecided, clarify the necessary questions together and wait before downloading actual work materials.

<a id="resource-budget"></a>

### Distinguish observed resources from this task's budget

Define the installation scope using **currently visible headroom, actual allocation, and the budget allowed by the user** together.
On a personal PC, first reserve resources for the editor and other work. On a shared server, first confirm the resources
allocated to this task by the administrator. Record unclear values as `unknown` and start by considering the smallest supported materials.

| Category | What to check | Meaning when choosing a scope |
|---|---|---|
| Current observations | `free -h`, free disk, CPU/GPU, running databases and processes | The state at the time of inspection. Concurrent work can change it. |
| Actual allocation | Windows, WSL, and Docker limits, or RAM, storage, and CPU/GPU allocated by the server administrator | May differ from total host resources visible in the current shell. Check administrator settings alongside readable container limits. |
| Budget for this task | Allowed RAM, disk usage growth, and waiting time until the first result | Planning criteria set by the user. Choose a small scope including the costs of the installation environment, fixed model, and images. |
| Stop criteria during execution | `--min-free-gb`, `--max-new-gb`, `--min-memory-gb` | Respectively: disk headroom to retain, usage growth on the checked filesystem, and available memory to retain. Distinguish these from a RAM usage cap. |

`--min-memory-gb 2.5` is **a stop threshold when available memory falls below 2.5 GB**.
It does not limit the process to using 2.5 GB of RAM. If a RAM cap is needed,
agree on an actual WSL, container, or similar limit with the administrator. Execution time is a planning criterion;
the installer does not enforce a time budget or automatically calculate the maximum material size for the resources.

**After defining the goal and budget, check the choices with `--preview` and prepare the environment with `--plan`.**
Use actual size, memory, and throughput from the first run to choose the next scope. Distinguish the baseline cost of packages, models, images, and databases
from the incremental cost of added materials. Do not estimate this run's size or completion time using only historical full-build sizes or document counts.
Follow the [installation guide](internal_install_guide.md#52-select-the-data-for-your-work)
for the calculation scope and resume conditions of each option.

### Set the first result and actual inputs

- **Goal:** What is the first question or single result? Can the current materials produce it?
- **Area of interest:** What does the topic mean, and which WGs are relevant?
- **Actual inputs:** Which material types, TS/TR specification numbers and Releases, meeting number ranges and exact folders, official CR pack URLs and Releases, or email message IDs are required?
- **Build state:** Will this be a new build, or will materials be added to the current DB?
- **Resource budget:** What resources are actually allocated, and how much RAM, disk usage growth, and execution time are allowed for this task? What headroom should remain for other work?
- **Environment:** Is this a personal PC or server, dedicated or shared, and what are its actual memory, disk, and CPU/GPU resources? If installation is required, what are the ordinary user, administrator, Docker connection, and download path?

**WG selection identifies the area of interest.** The agent begins downloading work materials only after the actual materials and resource limits
have been set. First propose a currently supported small work build.
The fixed small validation of meetings, TDocs, and email checks connections. For a bounded work build, the user directly chooses
the materials needed. If the requested small scope has no build path, propose a result possible with current materials, a narrower scope, or
the required implementation. Do not automatically substitute a whole-WG build.

The user runs preparation requiring `sudo` directly in a terminal, including OS packages, corporate CA installation,
group changes, and daemon startup. The agent provides the necessary commands and checks the results; passwords
are not supplied in the conversation. The agent performs ordinary-user inspection, configuration, and validation, and installation and builds use
the same ordinary user. Check the WSL2 Desktop/Engine path in [installation guide Section 2.2](internal_install_guide.md#22-connect-docker)
or the administrator-prepared Docker connection. Both `docker info` and `docker compose version` must succeed
in **the ordinary-user session where the agent will run the installer**. If both commands work with Desktop
integration, you can proceed without registering a supplementary group. If you registered the `docker` group
for socket access, start the agent in a new login session and confirm the group with `id -nG`. If a new terminal still has the old group list,
terminate and restart that WSL distribution as described in the installation guide. `sg docker -c` and `newgrp docker`
change the primary GID, so do not use them for installation, builds, or agent startup. Also check that the running user's primary GID
matches the account's default GID in installation guide Section 2.2. The daemon downloads images separately from
the agent shell, so prepare the Engine proxy and CA using installation guide Sections 4.1–4.2 as well.

To start with a few required materials,
choose the `--build-mode bounded` path in
[installation guide Section 5.2](internal_install_guide.md#52-select-the-data-for-your-work). For RAN1–5 TS/TR, explicitly include each WG in `--scope`
and select documents with `--document WG:kind:specification:Release`. You can select TS and TR from multiple WGs together and choose
a different Release for each specification; use one Release per WG, material type, and specification.
To select specifications of the same type and Release, use the existing `--data-kind TS` or `--data-kind TR`
with `--spec WG:number` and `--release N`. Use `--document` separately from `--spec` and `--release`; omitted material types
are inferred from the document list. For RAN1–5 TDocs, run separately from TS/TR using `--data-kind tdoc`
and a meeting number range or exact folders. **The smallest selection unit for a work TDoc build is a meeting folder.**
All contribution bodies in the selected folder are processed, so even one meeting can contain thousands of documents. Distinguish this from
the single-TDoc smoke check. For decision analysis that does not need contribution bodies, consider the final meeting report path first.
For example, `--scope RAN1:120-121` includes bis and electronic meeting folders with those numbers. To select only two folders,
use options such as `--meeting RAN1:TSGR1_120 --meeting RAN1:TSGR1_121` and check the actual folder names,
including `-e`, `_e`, and bis, in the preview. Compare the Release of interest with the actual loaded edition and search filters.

Final meeting reports, CRs, and email can also be selected individually across RAN1–5. TS/TR can be selected together in one run;
build TDocs, meeting reports, CRs, and email by type in new source/data and empty isolated DB environments.

| Required materials | Selection and build scope |
|---|---|
| Final meeting reports | `--data-kind meetings` with meeting number ranges or exact folders. Builds document, meeting, and agenda metadata from official TDoc lists, plus a decision graph and decision-body VDB from final meeting reports. |
| CR | Select an official pack with `--cr-pack WG:Release:HTTPS_URL`. Builds the document KG from actual CR cover information for that WG and Release, and the VDB from the body. Check TS clause modification and impact relationships, WorkItems, and final judgments in a full build with the required prerequisite evidence. |
| Email | Select messages with `--mail-message WG:archive_code:msg_id`. Builds an email-only (E-only) KG and VDB from the selected message bodies, senders, and thread metadata. The TDoc graph (D) remains empty; check partial-thread context within the selected messages. |

Check the integrity of the downloaded sources, then use material-specific CQs to verify the graph, vectors, and search results for the selected scope.
Whole-WG builds retain the existing gates and CQs requiring complete inputs and prerequisite relationships.
Follow installation guide Section 5.2 for each selection's preview, resource limits, and execution commands.

When choosing a whole-WG build, explicitly use `--build-mode full` in the new preparation command.
Do not start a new full build with `--scope WG[:start-end]` alone. In `full`, meeting conditions
apply to meeting/TDoc inputs and their derived KG/VDB, including bis meetings with the same number.
TS, TR, CR, and email use the corresponding full materials for the selected WG.
Follow installation guide Section 5.2 for WG prerequisite inputs, initial lists, CQ meeting conditions, and current Feature loading requirements.

To distinguish plenary and bis meetings, or select nonconsecutive meetings, use `--meeting WG:folder` and
`--exclude-meeting WG:folder` in the same section. Use the bounded build above to build from selected TS/TR source documents
through to the KG and VDB. For an independent collector that only downloads source documents,
follow the [specification collection guide](../../tsg/build/phase-0/step_3_specs_download.md). Check the scope of each collection and
build condition before choosing a path. A selected TR builds a document KG with its title, Release, and other metadata from validated source documents,
and a VDB from its body. Body chunks contain linear text from clause text, table cells, captions, and formulas
read by the existing parser. Compare figure content with the original document images. Impact, WorkItem, and decision judgments follow separate evidence and approval procedures.

Check the following three scopes even when analyzing one meeting. Choose contribution bodies with `bounded --data-kind tdoc`
or final meeting report decisions with `bounded --data-kind meetings`. In `full`, `RAN1:115`
selects meeting inputs but also requires TS, TR, CR, email, and prerequisite meetings for the full CQs.
For a small meeting task, propose the TDoc or meeting report path needed for the first question.

| Category | What to check |
|---|---|
| Analysis scope | Meetings and topics covered by this question or report |
| Collection scope | Materials the installer actually downloads for each material type |
| Validation scope | Prerequisite meetings and materials required to run the corresponding CQs |

To add meetings to the DB of a full work build, preserve its saved scope and use Phase-10 in the update guide.
For additional meetings in a bounded TDoc DB, use the [dedicated addition procedure](internal_update_guide.md#14-add-meetings-to-a-bounded-meeting-tdoc-build)
and preserve the initial bootstrap contract.
To add or change specifications or Releases in a bounded TS/TR build, prepare new source/data and an isolated DB environment.
Build additions or changes to selected meeting reports, CR packs, and email in new source/data and an empty isolated DB environment as well.
Source documents for other meetings or specifications are not automatically collected merely because selected TDocs reference them.

Set question scope through task pack inputs and the search probe's `spec_filter` and `release_filter`; feature planning through its inputs and
`run_case.py --feature` and `--anchor`; and reports through their inputs and the actual arguments of the relevant generator.
Choose registered RAN1–RAN5 WGs from the existing configuration and collection lists. Supporting a new WG, TSG, or material type requires
connecting storage-path registration through collection, parsing, schema, loading, search, and validation. The agent identifies steps
where existing code can be reused and steps requiring new material-processing code. Distinguish scope selectable through existing configuration
from extensions requiring collectors, parsers, or validators; begin the latter with implementation and validation on small inputs. Follow Section 7 below to check this path
with small inputs before expanding to the desired scope.

## 3. Check what configuration and planning mean

Follow the installation guide for commands and stage selection. `prepare_scope.py --show`, run with the installed `$PY`, shows the saved
scope. In its default mode, `run_bootstrap.py` displays the current stage plan. `--from`, `--until`, and
`--wg` belong to this runner; check `stages.yaml` for actual stage IDs.
Use `install.sh` for normal installation and resumption. Direct `run_bootstrap.py --execute` is a lower-level path
for use after completing the installer's package, model, and resource checks in the same environment.
To run an initial build only through an intermediate stage, use `install.sh --until` in the installation guide
to retain package/model preparation and profile/resource settings together.

Before installation, **`install.sh --preview`** uses only the Python standard library to inspect the scope and current resources,
so it can run before Docker or the virtual environment is ready. For a first installation or a new distribution,
`--smoke --preview` also [automatically checks the distribution files](internal_install_guide.md#release-source-check).
It writes no files and makes no network calls.
**`install.sh --plan` prepares the virtual environment, packages, `.env`, and selected inputs, and uses the network.**
The next installation command printed at the end of the plan retains the same profile, selection, and resource options. Resolve FAIL items
required for execution, then run the command at the root of the installed repository. Reapply any environment variables
that were set temporarily before the command.
Treat this separately from read-only inspection and execute within the requested scope. For first preparation, choose the build mode and inputs
together. Explicitly use `--build-mode full` for a full build, or `--build-mode bounded` with the required
selections for a bounded build. When resuming an existing run, reuse the saved contract rather than adding new
`--scope` or `--build-mode` options. Apply the same principle to older full builds without a mode field.
`--check-scope` checks the CQs' meeting prerequisites for full work builds, and material-specific selection conditions and
the dedicated DAG for bounded builds. Check actual CQ results in the validation stage of the selected path.

Use `--profile cpu` with `scripts/common/bootstrap/.venv-cpu/bin/python` or
`--profile gpu` with `scripts/common/bootstrap/.venv/bin/python`. Keep the selected absolute path as `PY`
when running later commands.
When storage is limited, do not assume that selecting one WG is sufficient; consider representative-input validation and
a bounded build first. Follow the installation guide for the meanings of `--min-free-gb`, `--max-new-gb`, and `--min-memory-gb`
and resumption after a resource stop. State when total usage has not been measured.

<a id="command-checks"></a>

### Run commands and check the results

1. **Check the working directory and inputs.** Use Bash at the root of the downloaded source repository,
   and confirm the location with `pwd` and `test -f scripts/common/bootstrap/install.sh`. Select the Python,
   CPU/GPU profile, material scope, and resource limits together.
2. **Use a complete example appropriate to the goal.** Choose one of the [goal-specific installation examples](internal_install_guide.md#bounded-examples)
   and run it with the common options in that section. Compare specification numbers, editions, and meeting folders against the user's choices
   and actual lists. Keep required options, and do not guess specification numbers or replace them with other materials.
3. **Check one command's result before proceeding.** Check previews using the
   [exit code and JSON interpretation criteria](internal_install_guide.md#preview-results).
   Retain the same scope, profile, and resource options for preview, preparation/planning, and execution. If the tool opens a new shell
   for each call, supply all options in each call rather than relying on Bash arrays. For actual execution,
   use the `next installation command` printed in the plan. For a first bounded TDoc build on a PC, keep
   `--until bounded.meetings.urls` in both commands. Review the [file list](internal_install_guide.md#bounded-tdocs)
   and resource limits before downloading documents.
4. **Check the command's own exit code and all required output.** Truncating output with a command such as `command | head`
   can show only the final pipeline command's success or conceal an interrupted run. Inspect
   all preview JSON fields. For long installation and collection logs, inspect the failed stage's error and the progress summary below.
   Briefly explain the executed command, selected scope, exit code, and next action to the user.
5. **Recheck the same scope according to the failure cause.** For working-directory or input errors, return to the relevant example.
   For Docker errors, check the connection and permissions in the failing session. Check daemon startup logs, ordinary-user access,
   and the empty-DB requirement for a new build separately. When administrator work is needed, provide the user or administrator with commands and
   success criteria; keep ordinary-user execution for the overall installation and build.
   For errors in a judgment stage that calls a separate CLI, check [installation guide Section 4.3](internal_install_guide.md#agent-connection-recovery)
   and resume with the same scope and stage records.

### Run long collections in a terminal and check summaries

The agent starts collection and build commands using the agreed scope and resource limits. Use
a command tool that can keep the process running, or Bash in a normal terminal, for long commands.
If the agent's tool cannot maintain long-running execution, ask the user to run the agreed command
in a terminal. The agent then continues checking state and diagnosing failures.

**For a fixed smoke run**, follow progress in its original terminal and check its own `result.json` at exit
as described in [installation guide §5.1](internal_install_guide.md#51-verify-a-small-build-with-representative-data).
**For a work build**, use the read-only summary below.

```bash
"$PY" -B scripts/common/bootstrap/run_bootstrap.py --status
```

Add `--json` for a structured summary. This query reads only local records; it does not contact the network or DB,
or update state. A `running` record alone does not establish that the process is still alive;
also check the original execution terminal. Do not restart a running command or arbitrarily
append `&`. Read only summaries and necessary error excerpts into the agent conversation rather than repeatedly loading complete logs,
meeting lists, or state JSON.

In a new session, check the selected scope, work folder and Python, last check results, and next execution location,
then continue the same run. Follow installation guide Section 8 for failure categories and retries. When sharing diagnostics, include the source commit,
selection conditions, failed stage, exit code, and necessary error excerpt, rather than `.env`, virtual environments, or full logs.

<a id="resource-safe-execution"></a>

### Check resources before commands and tools

Before each command or tool call, Claude Code, Codex, and all subagents briefly read Linux/WSL `/proc/meminfo` and
`/proc/pressure/memory` to check available memory and pressure.
Before starting or loading databases, running local models, or validating real services, also use `docker ps` and `docker stats --no-stream`
to check running services and container usage. On a Windows host, also check
host usage in Task Manager.
Inspect memory limits applied to individual processes and containers. Start only the services needed for the current stage.
When using an existing build, check and reuse the selected WG's Neo4j and the Qdrant shared by WGs, including their addresses, ports, and volumes.
For an initial build or small validation, start with the empty-DB and port conditions in the installation guide.
Multiple WG-specific Neo4j instances, duplicate Qdrant instances, and concurrent loading batches are not the default path.

Process small meeting/document batches one at a time. Compare memory, pressure, and responsiveness before and after each batch before
expanding the scope. If headroom shrinks or pressure and response latency increase, stop additional execution and settle the current batch first.
Use actual measurements and execution scope rather than inventing a minimum RAM figure for every PC.
For parsers using the shared `pool_run.run_all`, set a positive integer worker cap before execution, such as
`export SPECTRA_PARSE_WORKERS=2`. The actual worker count is the smaller of the caller's request and the configured cap;
without this setting, the caller's existing value is used. Zero, negative, and noninteger values produce an error before the pool is created.
Adjust this cap according to resource observations before and after batches as well.
Use appropriate fake inputs and services for unit checks; run checks requiring actual DB connection or loading
separately. After validation, confirm ownership of temporary services created by the run before stopping them,
and preserve existing databases, volumes, and data. Shut down Neo4j gracefully with `docker stop -t 60 <container name>`,
then check shutdown logs and container state. An exit code of 137 immediately after stopping can also indicate
forced termination after the grace period, so check `OOMKilled` and shutdown logs together. Follow the
[installation guide](internal_install_guide.md) for installation and small-validation commands.

## 4. Check connections with small inputs

For a first installation, use the fixed TS, meeting list, TDoc, final meeting report, CR, TR, and email in installation guide Section 5.1 to check download, parsing, KG,
local embedding, VDB, search, and the Phase-10 meeting and Phase-11 TS update paths in sequence. `--allow-cpu` is smoke-only; omit it for a GPU run.
Check small-validation results using the [representative Phase-1–11 validation table](internal_install_guide.md#smoke-phase-coverage)
and the exit codes, input SHAs, original checks, actual KG identifiers, and search identifiers in `result.json`.

After checking connections, practice the first feature with the commands in [installation guide Section 5.1](internal_install_guide.md#51-verify-a-small-build-with-representative-data).
The agent includes the actual feature command and **the `source_only_work_root` and
absolute installation Python path `PY` settings in the same tool call**.
To proceed to an initial work build, prepare the original distribution source and **a separate empty DB environment**.
This is the procedure when additional materials are needed and a supported build scope has been chosen. Practicing the first question
does not require switching to a whole-WG build afterward.

To continue meeting work, choose [TDoc bodies](internal_install_guide.md#bounded-tdocs) or
[decisions from final meeting reports](internal_install_guide.md#bounded-reports). Pass the chosen
`PROFILE_ARGS`, `SCOPE_ARGS`, and `RESOURCE_ARGS` consistently to preview, preparation in installation guide Section 6, and the actual build in Section 7.
After completing a TDoc build, check the next meeting with `bounded_meeting_update.py --plan` in the
[bounded TDoc addition procedure](internal_update_guide.md#14-add-meetings-to-a-bounded-meeting-tdoc-build), then use `--execute` with the same selection.

If several small builds are ready, use [queries across multiple builds](internal_user_manual.md#workspace-queries) to
check their execution roots, databases, and collections, and search them sequentially. Distinguish declarations of scope and model from actual DB observations,
and continue formal-answer source/KG queries and records within the corresponding build.

Record each stage's results with actual inputs, outputs, and processing scope. Distinguish items marked `component_only`
from full CQ judgments. Follow installation guide Section
5.1 to confirm that validation resources were created by the run before cleaning them up, and retain the minimum records needed to check the results.

## 5. Perform the required features with prepared data

Check the selected feature's inputs, commands, and completion criteria in the user manual. A task pack is a folder containing inputs, execution instructions,
and reference documents. First ask the current Claude Code or Codex conversation to read and carry out
its `task.md`. If separate execution is needed, delegate it to an approved CLI.
For full TR processing, outputs from [evidence packet preparation and independent review](internal_agent_guide.md#tr-evidence-packet) can be validated and accepted.
For reports, answer maintenance, and condition diagnosis, read the tool-prepared judgment inputs in the current conversation,
write response files, validate them, and resume. Connect a separate CLI when choosing automatic delegation. Follow the agent guide for feature-specific paths.

If additional materials are needed, specify the WG, meetings, and editions, choose a build or update path, and continue the feature task.
Compare editions of source documents, local models, and collections, and confirm results with feature-specific checks and independent review.
Record task pack preparation, acceptance of judgments, and feature completion separately.

## 6. Connect scope changes, failures, and the next session

Before a Git update of the distribution source, prepare a personal branch, review changes, and create a backup from the same point in time; follow the
source update section of the update guide. During initial bootstrap, finish with the pinned code and inputs before
updating source. When sharing code while protecting source documents, personal reviews, and work products,
run the [Git checks in the components guide](internal_components.md) and inspect the staged changes directly.

Preserve the scope used to start bootstrap. Use Phase-10 in the update guide for additional meetings in a full work build,
and Phase-11 for specification edition updates. Record added meetings in a bounded TDoc build separately using the update guide's dedicated procedure
while preserving the initial scope. Prepare additions or changes to specifications/Releases in bounded TS/TR builds, and new builds for other material types,
in new source/data and isolated DB environments.
When expanding scope, recheck the plan for additional materials, prerequisites, and resource limits;
do not continue by overwriting the existing scope.
After a failure, follow [installation guide Section 8](internal_install_guide.md#retry-work-build) to check input and output identifiers
and the failed `stage@WG` in `--status`. Keep the original `--until` when retrying a partial run.
Technical decisions about changes to classes (item types), properties, relationships, cardinality constraints, CQs, and gates
follow the delegated scope in [AGENTS.md §3.1](../../reference/AGENTS.md). The agent compares source documents, current contracts, code,
and measurements to make the decision and records its reason and impact. Align related criteria, implementation, outputs, and documents,
and verify through actual execution, counterexamples, and regression checks.

Start personalization from the authoritative files and guides for the intended change. Use the update guide for new meetings and specification editions,
manual configuration for terms of interest, the ontology guide for properties and relationships, and the embedding guide for embedding models. For example, request
“I want to derive [property/relationship] needed for our work from [source evidence]” or “I want to compare a new local model
in a separate collection.” The agent then checks and modifies the existing structure, code that produces values, tools that read them, and relevant checks together,
and records the applied results. Maintain input/output validation procedures for work questions and skill improvements as well.

Keep the following in one work record so that the next session can resume from the same state.
Link tool-generated scope, state, and result files to make the current state inspectable. Confirm ownership before cleaning up
temporary downloads, scripts, and intermediate logs created during the task, and retain records needed to resume and check results.

```text
Goal / selected WGs, meetings, specifications, and Releases:
Current work root / installation Python / scope, state, and result paths:
Actual PROFILE_ARGS and RESOURCE_ARGS / --until for a partial run / resource-budget checkpoint path:
Actual loaded editions / embedding profile and collection:
If queries across multiple builds were used, personal configuration path and build IDs used:
Services used / Windows and WSL memory and pressure / last batch scope and observations:
Completed stages and check evidence:
Remaining work and failures / next execution command:
Minimum retained records / temporary resources cleaned up in this task:
```

Update these fields in one record pointing to the tools' actual state. Pass that record's path to
the next conversation to continue while preserving the installation state and evidence scope.

## 7. Develop your own features from the provided examples

Q&A, feature planning, and reports are three implementation examples that use shared KG, semantic search, and evidence records.
Start by choosing the change needed for your own purpose.

| Desired change | Starting point and change scope | First completion criterion |
|---|---|---|
| Change the topic, question, or output format | Inputs, KG queries, search filters, and existing task packs in the [user manual](internal_user_manual.md) | Check the evidence and result required for the question in the selected edition |
| Add terms of interest, synonyms, or extraction criteria | WG-specific base/keywords in [manual configuration](../../reference/ontology/config/README.md) → vocabulary regeneration and validation | Confirm the new term in the vocabulary and its effects on search and reports |
| Add new properties or relationships to store repeatedly | Generation code, TTL/SHACL, loading, and CQs in the [ontology guide](internal_ontology_guide.md#extend-properties-and-relationships) | Check values, direction, source evidence, reruns, and updates on small inputs |
| Create a new analysis feature | Put execution and validation procedures in `scripts/capability/<feature-name>/` and reuse existing KG, search, and body queries | Produce sourced results and pass the feature's own checks for the defined input |
| Connect another WG, TSG, or new material type | Registration in `scripts/common/common/axis.py`, `scripts/common/bootstrap/stages.yaml`, scope configuration, and material-specific collection, parsing, loading, search, and CQ implementations | Check source → KG/VDB → search connections on small real inputs |

For analysis answerable with existing materials, adjust inputs, queries, and outputs first. If new materials, graph representations, or embedding
bodies become necessary, extend the changes to that path. Registering a new WG requires checking supported-WG restrictions,
DB ports, volumes, collections, and matching vector writes/reads alongside collection and parsers.

### Example: start with your own CA analysis

If the user confirms that CA means **Carrier Aggregation**, the first goal can be “tabulate applicability conditions and evidence clauses
in one selected specification and edition.” Start with currently loaded materials and the question task pack in the user manual,
and connect the actual specification, edition, clause, source location, and interpretation in the result.
Reviewing the condition table and remaining questions for that edition completes the first task. If proposals and decisions by meeting or
related emails are then needed, build or update materials for the required WGs, meetings, and period to extend the analysis.
Store new facts queried repeatedly through the ontology guide's extension procedure, and organize repeated work as skills.

```text
For this task, CA means Carrier Aggregation.
The first goal is a table of applicability conditions in the selected [specification and edition], with supporting clauses.
Start with currently loaded materials and existing search and question task packs.
Propose missing materials, manual vocabulary changes, or new properties and relationships together with their impact.
After checking the first result, develop it into execution/validation procedures and a skill for [the next goal, such as tracking changes by meeting].
```

### Connect implementation and skills

Use the following sequence to produce a small result and organize it as a repeatable feature.

1. Define what the topic means, the desired question, inputs, output format, and first completion criteria.
   Choose the required materials, such as meetings, TS, CR, TR, or email, and the WGs, meetings, period, and editions.
2. Check whether existing nodes, relationships, and search provide the required evidence. If new facts are needed,
   extend source/work inputs, value-producing code, schema, loading, and validation together using the ontology guide.
3. Implement the required flow using the user manual's KG queries, semantic search, body queries, and existing feature task packs
   as references. Place outputs under `logs/` and link source locations, editions, and judgment evidence.
4. Check normal inputs, counterexamples, and reruns on small inputs, then confirm results in actual work cases. Connect new-material updates through
   the [update guide](internal_update_guide.md) for the relevant build method, and check its CQs and search.
5. Document repeated work as skills and guides. Create personal execution skills in the project skill folder
   of the agent you use. For a new skill shared with the team,
   register it in `AGENT_SKILLS` in `scripts/common/bootstrap/prepare_internal_release.py`
   and prepare `.claude/skills/<name>/SKILL.md`. Put supporting code and references in
   the relevant operational paths under `scripts/` and `docs/`, and link them from the skill. The selector generates the same skill
   in `.agents/skills/`, so check dependencies, the manifest, and both copies in a new distribution candidate.

Currently, `prepare_agent_task.py --kind` supports `answer`, `feature-planning`, and `report`, plus
`answer-maintenance` and `condition-recovery` for reviewing existing answers. Follow [user manual Section 6.1](internal_user_manual.md#61-maintain-an-existing-answer-or-diagnose-missing-conditions)
for the inputs and completion criteria of the two review types.
Use an existing task pack when the result matches its contract; connect a separate analysis type through its own execution, validation, and skill.
When adding a new `--kind`, extend `REFERENCES`, the preparation branches in `prepare_agent_task.py`,
and `test_prepare_agent_task.py` together.

Reuse `scripts/capability/answer/answer_pipeline/board_semantic_probe.py` and
`board_fetch_chunks.py` in the same folder for search and body queries. Follow the actual inputs and options in
user manual Section 3, and implement semantic judgments, evidence review, and completion validation under the new analysis's own contract.
