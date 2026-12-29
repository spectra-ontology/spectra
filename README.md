# SPECTRA

**English** · [한국어](README.ko.md)

### From 3GPP documents to an engineering knowledge base

SPECTRA connects 3GPP specifications with the discussions and decisions behind
them. Build a knowledge graph and a vector index for the documents you need,
then use Claude Code or Codex to check the evidence behind an answer, plan a
feature, or trace what changed in a meeting or release.

SPECTRA is an internal project of **Samsung Electronics’ System LSI Business**.
The [spectra-ontology](https://github.com/spectra-ontology) organization owns this GitHub repository.
[@shychoi10](https://github.com/shychoi10), a Staff Engineer in Samsung Electronics’ System LSI Business, is the SPECTRA project owner and maintainer.
SPECTRA was developed with support from Samsung Electronics.

[Getting started](docs/en/common/process/internal_agent_workflow.md) ·
[Adoption guide](docs/en/common/process/internal_distribution_guide.md) ·
[Project overview](docs/en/common/process/internal_project_overview.md) ·
[Installation](docs/en/common/process/internal_install_guide.md) ·
[User manual](docs/en/common/process/internal_user_manual.md)

![Start with a question and a resource budget, verify the installation with a fixed sample, and build only the sources you need.](docs/common/process/assets/distribution-guide/first-use.en.svg)

## What you can do

| Use case | Example question | What to expect |
|---|---|---|
| **Standards Q&A** | When does a procedure apply, and what are its exceptions? | An answer that cites the specification, release, and clauses. |
| **Feature planning** | What does the UE or network need to implement? | Requirements and processing steps tied to the relevant source material. |
| **Meeting and technical analysis** | Which proposals led to a decision, and which specifications could it affect? | A meeting brief, decision trace, or change-impact report. |

## How it works

![Specifications, meeting records, and email feed relationship search in Neo4j and semantic search in Qdrant. The agent checks the sources behind an answer, plan, or analysis.](docs/common/process/assets/project-overview/standards-knowledge.en.svg)

Neo4j stores relationships among documents, meetings, specifications, and
releases. Qdrant finds relevant passages using local embeddings from
`BAAI/bge-m3` by default. The agent uses both to find and check sources
before writing. Git carries the code, schemas, configuration templates, and
agent skills. Each installation retrieves its own documents and model and builds
its own databases.

## Start here

Get the code from the [public SPECTRA repository](https://github.com/spectra-ontology/spectra).
For a company-managed Git copy, use the URL your deployment owner provides.

**Already passed the smoke test?** Open the [first question guide](docs/en/common/process/internal_agent_workflow.md#after-smoke)
or paste this into Claude Code or Codex.

> The smoke test passed. Check whether the current data can answer [my first question] and, if I need more sources, help me choose what to include in my database and set resource limits before building it.

| Where you run the installer | How to start |
|---|---|
| Personal PC | Use `--target pc`. A fresh installation defaults to CPU. Choose one specification release or one meeting for your first work database. |
| Allocated server | Run `--target server` in an isolated environment **on the server**. [Set the device, disk growth limit and available RAM floor](docs/en/common/process/internal_install_guide.md#installation-target) with the operator. |

1. **Pick a question and a machine.** The examples below use a personal PC.
   The [installation guide](docs/en/common/process/internal_install_guide.md#2-prepare-windows-and-ubuntu)
   covers Windows with WSL2 and Docker, as well as Ubuntu directly.
2. **Preview and verify a fixed sample.** From the repository root in Bash, run
   this preview to check the distribution and see the planned scope without
   writing files or making network requests.

   ```bash
   PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target pc --smoke --profile cpu --preview
   ```

   Follow the [smoke test procedure](docs/en/common/process/internal_install_guide.md#51-verify-a-small-build-with-representative-data)
   to run it against a fresh database environment. The fixed sample includes a
   TS, meeting material, a TDoc, a CR, a TR, and email. In `result.json`, look
   for a top-level `PASS`, which includes the final integration check.

   For your first question, use `source_only_work_root` from `result.json` and
   the matching DB configuration. Follow the
   [smoke handoff commands](docs/en/common/process/internal_install_guide.md#51-verify-a-small-build-with-representative-data)
   to set the working directory and use the original installation's Python path.

3. **Build only what your question needs.** A bounded build gives you a working
   graph and vector index. In a [CPU test](docs/en/common/process/internal_deployment_readiness.md#bounded-cpu-example),
   a single TS 38.201 Release 18 produced 28 graph sections and 21 vector chunks.
   Measure disk use, RAM and time on your own selection before expanding it.

For a bounded build, `--preview` checks your scope and resource settings. `--plan`
prepares the virtual environment, packages, and initial inputs. It writes files
and uses the network. Follow the [build procedure](docs/en/common/process/internal_install_guide.md#52-select-the-data-for-your-work) for the execution command.

Open the repository root in Claude Code or Codex and use the
[agent workflow](docs/en/common/process/internal_agent_workflow.md#your-first-instruction).

Your current IDE agent can lead installation, builds, and first use. A separate
approved agent CLI is an option for automated delegation. The user or operator
runs commands that require `sudo`.

<details>
<summary>Copy a first request for your agent</summary>

Replace the bracketed text with what you know. Leave other choices as unknown.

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

</details>

## Choose your sources

The operational scope centers on RAN1–RAN5, their meeting and email material,
and TSG_RAN technical reports. Your local evidence covers the sources you
actually selected, downloaded, and indexed.

| If you need… | Start with… |
|---|---|
| A specification or technical report | One release per TS or TR. Use `--document` to combine specific documents and releases. |
| Contributions presented at a meeting | One exact TDoc meeting folder. A single folder can contain thousands of documents. |
| Meeting decisions | The final meeting report and its official listing, rather than all contribution files. |
| Change requests | A CR pack filtered by working group and release. |
| Mailing-list discussion | One or more explicit messages and their local graph and index. |

This preview selects just **RAN1 TS 38.214 Release 18**.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --preview --target pc --profile cpu --build-mode bounded --scope RAN1 \
  --data-kind TS --spec RAN1:38.214 --release 18 \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

To analyze meeting contributions, this preview selects one exact meeting folder,
**RAN1 `TSGR1_121`**.

```bash
PYTHON=python3.10 bash scripts/common/bootstrap/install.sh \
  --preview --target pc --profile cpu --build-mode bounded --scope RAN1 \
  --data-kind tdoc --meeting RAN1:TSGR1_121 --min-company-tdocs 1 \
  --min-free-gb 5 --max-new-gb 20 --min-memory-gb 2.5
```

One meeting can contain thousands of contributions. For a first TDoc build,
[stop at the file list](docs/en/common/process/internal_install_guide.md#bounded-tdocs)
with `--until bounded.meetings.urls` and review the count before downloading the documents.
For decisions alone, [select the final report](docs/en/common/process/internal_install_guide.md#bounded-reports).

Set the example resource limits to suit your machine. `--min-memory-gb`
specifies how much RAM to leave available. See the
[examples by source type](docs/en/common/process/internal_install_guide.md#bounded-examples)
for electronic and bis meeting folders and the commands to prepare and run
a build. Bounded TDoc, meeting-report, CR, and email builds each run separately
in a fresh database environment. Pick an entire working group only after
checking the collection size and its budget.

## Extend it as your work grows

| To do this | Read next |
|---|---|
| Add a meeting to a completed bounded TDoc build | [Add a selected meeting](docs/en/common/process/internal_update_guide.md#14-add-meetings-to-a-bounded-meeting-tdoc-build) |
| Refresh a full build with new meetings or releases | [Updates for meetings and specifications](docs/en/common/process/internal_update_guide.md) |
| Add an ontology property or relationship | [Ontology guide](docs/en/common/process/internal_ontology_guide.md) |
| Compare or switch local embedding models | [Embedding guide](docs/en/common/process/internal_embedding_guide.md) |
| Inspect tables, figures, and equations or design a new analysis | [User manual](docs/en/common/process/internal_user_manual.md) |

## Find a guide

| If you want to… | Start with… |
|---|---|
| Understand the architecture, use cases, and supported scope | [Project overview](docs/en/common/process/internal_project_overview.md) |
| Introduce SPECTRA to a team or choose between a personal PC and a server | [Adoption guide](docs/en/common/process/internal_distribution_guide.md) |
| Prepare WSL2 and Docker, run the small check, or choose a build | [Installation guide](docs/en/common/process/internal_install_guide.md) |
| Know what to ask your IDE agent and what to run yourself | [Getting started with your agent](docs/en/common/process/internal_agent_workflow.md) |
| Search sources, check citations, plan a feature, or generate a report | [User manual](docs/en/common/process/internal_user_manual.md) |
| Back up or restore local data and databases | [Backup guide](docs/en/common/process/internal_backup_guide.md) |

Browse the [English documentation index](docs/en/README.md) or switch to the
[Korean README](README.ko.md) for more examples. See [LICENSE](LICENSE) for
licensing and attribution.
