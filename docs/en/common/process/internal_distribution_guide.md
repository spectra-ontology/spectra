# Adopting and using SPECTRA internally

**English** · [한국어](../../../common/process/internal_distribution_guide.md)

*Build a knowledge base from standards materials for your own work and use it with an approved agent*

The [spectra-ontology](https://github.com/spectra-ontology) organization owns this GitHub repository.
[@shychoi10](https://github.com/shychoi10), a Staff Engineer in Samsung Electronics’ System LSI Business, is the SPECTRA project owner and maintainer.
SPECTRA was developed with support from Samsung Electronics.

| Distribution details | Fill in before sharing |
|---|---|
| Internal Git URL | |
| Distribution branch or tag, if specified | |
| Contact for questions and suggestions | |

This guide introduces SPECTRA to new users and people coordinating an internal rollout.
It explains what the team distributes and how to get started and maintain your build.
The [detailed guide map](#8-detailed-guide-map) points to installation commands and checks for each workflow.
Run commands in the Git checkout or extracted distribution. If you are reading HTML or PDF, give your
agent the filename from the table or open it in the distribution.

## 1. What is SPECTRA for?

SPECTRA is **a working knowledge base that connects standards texts to technical discussions so you can trace and review the evidence**. Link meeting contributions and decisions, technical specifications, change requests, technical reports, and email to explore what a standard specifies, how a decision came about, and what an implementation needs.

The aim is to let **each user rebuild and extend this knowledge base on their own PC for the work they need to do**. The distribution contains shared code, ontology definitions, search tools, agent skills, and guides. Users download the relevant official materials and build their own knowledge graph and vector database.

The project includes three examples that use the same foundation.

| Example workflow | Use it when you want to… | What to check in the result |
|---|---|---|
| Standards Q&A | Understand conditions, exceptions, parameters, and the clauses that establish them | An answer and review record linked to the specification, version, and clauses |
| Feature implementation planning | Organize requirements by role, message flows, and prerequisites | A plan that links requirements and individual claims to supporting evidence |
| Meeting and technical analysis | Understand meeting decisions, proposals, and the impact of changes | A report in the selected format with links to the supporting materials |

You can adapt these examples by changing the inputs or the output format, or by adding the properties, relationships, and analysis steps you need. Existing settings cover questions, search scope, and output format. Adding a source type or a new analysis capability may involve extending collection, parsing, loading, retrieval, and validation. A new property or relationship also requires changes to the ontology, extraction, loading, and validation. Begin with **one work question and one small result you can verify**. Test code changes on a small input before expanding.

## 2. What is shared, and what do I build on my PC?

![Deployment diagram showing how shared source code and local downloads feed a local knowledge base used by an approved agent](../../../common/process/assets/distribution-guide/source-and-local.en.svg)

*Figure 1. The distribution shares the instructions and code needed to rebuild. Each PC prepares its own source materials, models, and database contents. Analysis and writing use an agent connection approved by the company. [Editable figure](../../../common/process/assets/distribution-guide/source-and-local.en.svg).*

| Component | What it includes or does |
|---|---|
| Shared through Git | Executable code, ontology schemas, hand-maintained rules and settings, starter collection lists, agent instructions and skills, and guides |
| Prepared locally | Official source materials, packages, container images and model files, parsed outputs, databases, personal settings and credentials, questions, work products, and review records |
| Ontology and knowledge graph (KG) | The ontology defines entity types, properties, and relationships. Neo4j stores the entities and relationships derived from source materials |
| Local embeddings and vector database (VDB) | Embedding turns text and questions into vectors for search. Qdrant stores vectors and source identifiers and retrieves relevant passages |
| Approved agent | Claude Code or Codex uses graph lookups, semantic search, and source text to check evidence and draft results |

The initial embedding model is the local `BAAI/bge-m3`. Source text and search queries are embedded locally. Use a company-approved account and model for the judgments involved in answering and planning, within the company rules for sending context. The setup assumes access to download the required materials, packages, and model.

Original and parsed materials, databases, model files, personal work products, and paper and patent research materials from the development environment remain local. The distribution coordinator publishes the **selected operational source files** to the internal Git repository.

**Can we build once on a shared server and connect from Claude Code on each PC?**
The documented setup runs Claude Code and SPECTRA together in an isolated environment allocated
by the server operator. By default, the databases listen on `localhost` in that environment.
[Querying multiple builds](internal_user_manual.md#workspace-queries) lets you search reachable
Qdrant services. A single DB address does not connect each PC to the entire source, graph, and answer workflow.

**Can I start with a colleague's database?**
A [personal backup](internal_backup_guide.md) includes authentication data and is for the owner's recovery.
Give new users the source distribution and help them build only the materials they need.

## 3. What materials and scope can I use?

The project primarily covers **3GPP TSG RAN working groups RAN1–RAN5**. Check both the types of source supported and what is actually built on the user's PC. WG means working group, Release denotes a feature generation, and a version is a specific edition of a specification. A CQ, or competency question, checks that the resulting knowledge graph can answer a required question.

| Material | What you can investigate |
|---|---|
| Meeting contributions and decisions | Proposals, agenda items, submitting organizations, and decisions recorded at meetings |
| TS, technical specifications | Version-specific requirements, clauses, tables, references, and operating conditions |
| CR, change requests | What was changed and why, and connections to meetings and versions |
| TR, technical reports | Study background and findings, and connections to related technologies and specifications |
| Email | Discussion by message and thread, and connections to related documents |

The development environment has records of builds of official materials and email graphs and vector databases for RAN1–RAN5. The evidence available to a user depends on **the WGs, meetings, specification versions, and email actually downloaded and loaded on that PC**. For the TSG_RAN group itself, the provided KG and VDB build covers TRs. The email collection record for that group is separate.

Narrow the scope in this order.

1. **Purpose.** Decide whether your first result will be an answer, a plan, or a report.
2. **Topic and materials.** Choose the technology you want to investigate and the materials likely to answer your question.
3. **Environment and budget.** Check the resources actually allocated to the PC or server and the RAM, additional disk usage, and time available for this run.
4. **Scope and supported workflow.** Choose the WG, meeting scope, specification, Release, version, and email IDs as relevant. Check their selection rules, prerequisite inputs, and CQs.

Begin with [the personal-PC or server decision](internal_agent_workflow.md#installation-target) and check available resources and whether the environment is shared. On a personal PC, prioritize a small work dataset and sequential execution. On a server, check with the operator, identify existing services and allocated resources, confirm that the database environment is independent, and plan the scope needed. A full-WG build remains a separate choice on servers. The [resource budget guide](internal_agent_workflow.md#resource-budget) explains how to distinguish current observations, actual allocations, and your budget for the run.

**Choose the relevant WG and the actual download scope separately.** Use `--build-mode bounded` to
select materials for RAN1–RAN5. Specify each WG with `--scope`.

- **TS and TR** can span multiple WGs in one build. Use `--document WG:KIND:SPEC:Release` to select
  one Release per combination of WG, material type, and specification.
- **TDocs and final reports** accept a meeting-number range or an exact folder. Review the download list.
  The smoke test checks one TDoc. A TDoc work build processes the full text in the selected folders,
  which can include thousands of files for one meeting.
- Select **CRs** by official pack, WG, and Release. Select **email** by WG, archive code, and message ID.

Use fresh source and data directories and empty independent databases for each of TDocs, final
reports, CRs, and email. For unsupported selections such as email by date range, determine what
existing sources can answer and what implementation would be needed.

A full-WG build is a separate path selected explicitly with `--build-mode full` after checking download sizes and resource limits. Meeting filters in this path apply to meeting materials, TDocs, and their derived outputs. TS, TR, CR, and email use the full set of each source type for the selected WGs. Check prerequisite meetings and CQ requirements in [section 5.2 of the installation guide](internal_install_guide.md#52-select-the-data-for-your-work).

## 4. How do I get started?

![First-use steps: choose a goal and resource budget, build only the materials you need, and expand when the results warrant it](../../../common/process/assets/distribution-guide/first-use.en.svg)

*Figure 2. Set the goal and resource budget, test with representative inputs, then select and build materials for your own work. [Editable figure](../../../common/process/assets/distribution-guide/first-use.en.svg).*

### 4.1 Prepare the repository and environment

The distribution coordinator includes the information from the opening table in the internal release announcement. Use the Git checkout as distributed. Follow [section 3 of the installation guide](internal_install_guide.md#3-obtain-the-distribution-and-enter-its-repository-root) to get the sources. During the first smoke preview, [the installer checks the distributed files automatically](internal_install_guide.md#release-source-check).

On Windows, use **WSL2 Ubuntu and Docker**, and keep your working folder on the WSL Linux filesystem. Use either Docker Desktop integration or Docker Engine inside WSL2 as described in [section 2.2 of the installation guide](internal_install_guide.md#22-connect-docker). On a Linux Ubuntu server, skip Windows and WSL preparation and use the operator's Engine connection and Linux work directory. The user or server operator performs OS, CA certificate, group, and daemon setup requiring `sudo`. The agent provides commands and checks the results. The same installation guide covers Python, conversion tools, company certificates, and resource checks.

Start the first build on a fresh PC or in an independent environment with isolated database networking and a separate Docker daemon. Check the actual daemon ID, `localhost` ports, containers, and volumes as described in [section 1 of the installation guide](internal_install_guide.md#prepare-a-new-db-environment). A separate directory or WSL distribution alone does not isolate the databases. Measure resource use on a small run.

Set the [installer target](internal_install_guide.md#installation-target) to `--target pc` on
a personal PC or `--target server` when running on an allocated server. A fresh PC environment
defaults to CPU. On a server, specify a CPU or GPU profile and positive limits for disk growth
and available memory to retain, starting with preview. Keep these settings through preparation,
execution, and resume.

### 4.2 Open an approved agent at the repository root

If you have already passed the smoke test, start with [one question](internal_user_manual.md#first-question).
Use the longer request below for a first installation or to specify a detailed work scope.

Open a company-approved Claude Code or Codex conversation in an editor such as VS Code. The agent in that conversation handles local setup, builds, judgment, writing, and review. Reports and decisions from individual stages are passed through task-pack input and output files. If you choose automated delegation via a separate CLI, see the [agent guide](internal_agent_guide.md#connect-an-approved-cli).

Claude Code imports the canonical `AGENTS.md` through `CLAUDE.md` and uses `.claude/skills/`. Codex reads `AGENTS.md` and uses `.agents/skills/` directly. In Claude Code, use `/memory` to see the loaded instructions. If needed, open `AGENTS.md` directly. Replace the brackets below with details for your work.

```text
Read docs/en/common/process/internal_agent_workflow.md in this repository and help me with this task.
My goal is [standards Q&A / feature planning / a meeting report / building or updating data / developing a new analysis].
My topic is [for example, CA, and what it refers to in this task].
I need [meeting contributions or decisions / TS / CR / TR / email].
The scope I am interested in is [WG, meeting, date range, specification, or Release].
I am on [a personal PC / a server]. Existing services or other users' work are [present / absent / unknown].
The first result I want is [one question to answer or report to produce].
My limits for this run are [RAM / additional disk usage / runtime]. Mark any unknown limits as unknown.
Check the memory, disk, CPU/GPU, and current installation and data. Read the relevant sections of the guides.
Use choices I have already made and ask together about any that remain. A WG is an area of interest, not a request for every file.
For a first installation, run the fixed small check with representative TS, meeting, TDoc, CR, TR, and email inputs, then try one question.
For additional work data, propose the smallest supported build. Confirm the files and resource budget before proceeding.
If the small scope is unsupported, propose reducing it or implementing what's needed. Do not substitute a full-WG build.
Start a new build in a separate, empty database environment. Record what actually ran and where to resume.
```

### 4.3 Go from a small smoke test to your first work result

The smoke test checks downloads, parsing, graph and vector search, and meeting and specification
updates on a fixed sample. After it passes, the agent checks the available sources for
[your first question](internal_user_manual.md#first-question). For a specification question, start
with one TS and one Release. For decisions, start with the meeting's final report. If you need
contribution text, [stop at the TDoc list](internal_install_guide.md#bounded-tdocs) to review the
count and resource limits first.

To query the smoke sample, the agent works in `source_only_work_root` from `result.json` and keeps
`PY` set to the absolute Python path from the original virtual environment. See
[section 5.1 of the installation guide](internal_install_guide.md#51-verify-a-small-build-with-representative-data)
for examples.

A task pack is a directory containing inputs, work instructions, and references. The agent reads `task.md` and carries out the instructions in your current session. The [agent guide](internal_agent_guide.md#connect-an-approved-cli) distinguishes **task settings** from **JSON settings** used for optional automated delegation.

Keep the smoke databases for further queries. If more sources are needed, agree on materials and
resource limits, then build the selection in a separate, empty database environment. To add
meetings to a bounded TDoc build, use the [dedicated update procedure](internal_update_guide.md#14-add-meetings-to-a-bounded-meeting-tdoc-build)
and keep a separate record. Keep the initial scope, examine the additional download size and prerequisites, and check the resource budget. Prepare and verify local source review inputs for relationship review, TR impact analysis, or email E5. Verify installation and the first work result separately.

**First-use completion.** Confirm the approved account connection, the small build's stage checks, actual KG and vector search and source-text retrieval, and the first work result's evidence comparison, audit, and independent review. A task pack is ready before its work result is complete.

## 5. How do I adapt SPECTRA to my work?

If the existing materials can answer your question, first adjust the **question, query scope, and output format**. When you need to store a new kind of fact repeatedly, extend the ontology and the process that creates its values. When you need a new source, connect every step from collection to retrieval.

| What you want to change | What to update | What to verify first |
|---|---|---|
| Topic, audience, or output format | Question, search conditions, and existing task pack | Evidence from the selected version and a result in the desired format |
| Terms and synonyms | Manually maintained vocabulary and dictionary regeneration | Search and classification recognize the new terms |
| New property or relationship | Semantic definition, schema, extraction, loading, queries, and CQs | Values, relationship directions, and provenance from a small source input, including after a rerun |
| Your own analysis or skill | An execution and verification procedure that uses existing KG, search, and source-text lookups | A repeatable task with clear inputs, outputs, and completion criteria |
| A different local embedding model | Model profile, new collection, loader, and retriever | Evidence retrieval on the same questions, new input loading, and rollback |
| A new WG, TSG, or source type | Partition registration, collection, parser, storage, retrieval, and validation | End-to-end operation from a small real source input to retrieval |

To add a model, begin with [the current embedding contract](internal_embedding_guide.md#2-currently-supported-model-processing-contract). If the new model processes document text and queries differently, implement and test both adapters before wiring them up.

For example, if CA means **Carrier Aggregation** in your task, your first result might be a table of applicability conditions and supporting clauses for one specification and version. Start with your current build and add meetings when needed. For email, check the archive and message IDs before setting up a selected build. Work with your agent to distinguish existing coverage for the WG from capabilities that need implementation.

```text
I want to use this project's KG, semantic search, and retrieval records to build [the analysis I need].
My input is [materials and scope], the result is for [audience and format], and the first check is [a case to verify].
Start with a small result using the existing capabilities.
If we need new sources, properties, relationships, or skills, plan how to build, search, validate, and update them.
Record the results you verified and where to extend the work next.
```

Keep retrieval records and independent review so you can check adapted results against new sources or versions. Review content and provenance before sharing generally useful code, hand-maintained rules, or skills with the team. Keep personal sources, questions, results, and review records in your protected storage.

## 6. How do I maintain my build as things change?

![Maintenance diagram separating code updates, source data refreshes, and embedding model changes, with checks of search and work results](../../../common/process/assets/distribution-guide/update-paths.en.svg)

*Figure 3. Use different update paths for source code, selected or full datasets, and embedding models. After each change, check actual search and work results, and keep a rollback point. [Editable figure](../../../common/process/assets/distribution-guide/update-paths.en.svg).*

| What changed | Update path | What to verify afterwards |
|---|---|---|
| Shared code or guides | Preserve personal changes and backups, then update the distributed source | Changes and dependencies, and whether existing small cases still work |
| New meeting for a bounded TDoc build | [Meeting append runner](internal_update_guide.md#14-add-meetings-to-a-bounded-meeting-tdoc-build) with an exact folder or closed meeting-number range | Original build contract and source preservation, cumulative TDoc KG, VDB, and search checks |
| New meeting for a full work build | **Phase 10.** Check scope and prerequisites, then begin with one meeting | New source materials, contribution and decision KG, VDB, meeting CQs, and search |
| New specification or Release for a selected TS/TR build | Build the selected materials with fresh source, fresh data paths, and independent databases | The selection contract for each source type, the original materials, KG, VDB, and scope-specific checks |
| TS, CR, or TR in a full work build | **Phase 11.** Check target versions and prerequisites for each job | Versions, relationships, searchable text, and the corresponding checks |
| Full email coverage | Update source collection with E0, or rebuild E0–E5 in a separate environment | Source collection record, or message, thread, document links, and email search after a rebuild |
| New property or relationship | Update semantics, generation, loading, queries, and validation together | Evidence and replay on a small case, and inclusion of new data |
| Embedding model | Register a pinned model, create and compare a separate collection, then switch reads and writes | Distinct text and query processing contracts, source links, new loading, and rollback |

Production loading in Phases 10 and 11 targets full work builds. Selected TS/TR builds for RAN1–RAN5 preserve the initial source and text SHA contracts and validate identity and content in the KG and VDB. Query the current version or build new specifications and Releases with separate source, data, and database environments. This is distinct from the incremental update paths in the table. To add selected final reports, CRs, or emails, also prepare a fresh source and data environment with empty, independent databases as described in [section 5.2 of the installation guide](internal_install_guide.md#52-select-the-data-for-your-work).

For the first Phase 10 or 11 update, prepare actual task processing history. An initial-build completion marker and incremental processing history are different things. First, run a small update with explicit targets, then keep using the same configuration and state. After downloading a new meeting, update necessary specification versions, CRs, and TRs as the prerequisites allow.

Distinguish an E0 update of downloaded email originals from a complete update of normalization, email KG, and VDB. Compare embedding models in separate collections and confirm that both the loader and retriever follow the pinned model and revision, and the proper text and query input contracts. Check that new documents are also indexed using the new settings after the switch.

Before changing anything, back up **code, configuration, sources, databases, and processing history from the same point in time**. When source materials change, review existing answers and plans against the new evidence and save a new revision. In handover notes, record the selected scope, working root and Python path, model and collection, completed stages and actual checks, and where to resume. Run long collection jobs in an ordinary Bash terminal. For a work build, check the `run_bootstrap.py --status` summary. For a smoke test, follow the terminal and check the run's `result.json` after it exits. For execution and error inspection procedures, see [section 3 of the agent workflow](internal_agent_workflow.md#3-check-what-configuration-and-planning-mean).

## 7. How do I distribute this within the company?

The distribution coordinator prepares the shared source and guides. Recipients verify the build and a work result on their own PCs. Track **source preparation, internal Git publication, and first use on a recipient PC** as distinct steps.

| Step | What the coordinator prepares | What to verify |
|---|---|---|
| 1. Finalize the distribution | Review the locations and inclusion of selected source, docs, and figures | Results of source-selection checks and the chosen distribution commit |
| 2. Publish to internal Git | Include the opening table's details in the announcement and document access and terms for use, changes, and sharing | Confirm that internal Git has the same content as the distribution |
| 3. Verify the first recipient PC | Open the distributed checkout and prepare Docker, downloads, and company certificates for that environment | A small representative build run by the agent in the current conversation |
| 4. Check the first work result | Choose the objective, materials, version, personal review inputs, and one workflow | Actual evidence and result, workflow-specific checks, and independent review |
| 5. Operate and improve | Explain where to ask questions and how to bring in code, update materials, back up, and recover | Records that support resuming the work, plus verification after the chosen change |

Publish only selected code, configuration, and documentation to internal Git. Specify a branch or tag in both the opening table and the announcement when applicable. If you distribute an archive, include the `.sha256` file generated by the [distribution readiness procedure](internal_deployment_readiness.md). Share the announcement, this guide, and the detailed guides with recipients. Apply company policy to accounts, models, and context transfer, and follow the usage terms of the components. Store source materials, databases, credentials, and work products locally. When sharing improvements, name and review the precise source paths that should travel.

Users **start with a small check on representative materials, then build the scope for their work**. For a first work build, check the selections, prerequisites, and CQ coverage for each source type. Verify new data and features on one small real case before broadening scope. Remove temporary downloads, test scripts, and logs after confirming who owns them. Retain the original sources, state, and review evidence needed to restore, resume, or verify a result.

## 8. Detailed guide map

The guide files are under `docs/en/common/process/` for English and `docs/common/process/` for Korean.

| What you want to do | Guide to read next |
|---|---|
| Understand the architecture and actual use cases | [Project overview](internal_project_overview.md)<br>`internal_project_overview.md` |
| Choose your first goal and scope with an agent | [Agent workflow](internal_agent_workflow.md)<br>`internal_agent_workflow.md` |
| Prepare the environment, run a smoke test, or build data for work | [Installation guide](internal_install_guide.md)<br>`internal_install_guide.md` |
| Connect Claude or Codex instructions, skills, credentials, and settings | [Agent guide](internal_agent_guide.md)<br>`internal_agent_guide.md` |
| Answer a question, make a plan or report, and check results | [User manual](internal_user_manual.md)<br>`internal_user_manual.md` |
| Add meetings, specifications, email, or updated distribution code | [Update guide](internal_update_guide.md)<br>`internal_update_guide.md` |
| Extend properties, relationships, and review inputs | [Ontology guide](internal_ontology_guide.md)<br>`internal_ontology_guide.md` |
| Compare or switch local embedding models | [Embedding guide](internal_embedding_guide.md)<br>`internal_embedding_guide.md` |
| Back up and restore a consistent point in time | [Backup guide](internal_backup_guide.md)<br>`internal_backup_guide.md` |
| Check components, provenance, licenses, and files to share | [Component guide](internal_components.md)<br>`internal_components.md` |
| Select source files and verify the recipient environment | [Distribution readiness guide](internal_deployment_readiness.md)<br>`internal_deployment_readiness.md` |
