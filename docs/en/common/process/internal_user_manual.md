# SPECTRA user manual

**English** · [한국어](../../../common/process/internal_user_manual.md)

Use your data to **find evidence, answer questions, plan features, and produce reports**.
For a first installation, follow the [getting started guide](internal_agent_workflow.md) and
[installation guide](internal_install_guide.md).

<a id="first-question"></a>

**Once the smoke test passes, send just one question in the current Claude Code or Codex session.**
Ask your own work question or try this example.

> How does TS 38.211 define PUSCH physical resource mapping? Please use the available sources and cite the version and relevant clauses.

The agent checks the available specification versions, meetings, and original text first. If those
sources cover your question, the agent uses them to answer. If you need more, agree on the materials
and resource limits, then **build only that selection in a work database**. Tell the agent
[where you will run the build](internal_install_guide.md#installation-target), on a personal PC
(`--target pc`) or on the allocated server (`--target server`).

| What you want to know | What to check first |
|---|---|
| How a standard defines a behavior | Select [one TS and one Release](internal_install_guide.md#bounded-specs) and check the version of the document you receive. |
| What a meeting decided | Check the meeting's [final report](internal_install_guide.md#bounded-reports). |
| What participants proposed | Review the [TDoc list](internal_install_guide.md#bounded-tdocs), document count, and resource budget first. If you proceed, the build processes the full text of all contributions in the selected meeting folder. |

The steps below are for the agent or for anyone running the commands manually.

| Goal | Section |
|---|---|
| Check available data and database connections | §§1–2 |
| Find and read relevant source text directly | §3 |
| Search across multiple small builds | [Query multiple builds](#workspace-queries) in §3 |
| Compare retrieved tables, figures, and equations with the original | [Check source assets](#source-assets) in §3 |
| Give the first question to an approved agent and check its answer | §§4–6 |
| Start feature implementation planning | §7 |
| Start a meeting or technical analysis report | §8 |
| Troubleshoot and confirm first use on your own PC | §§9–10 |

Run the commands in Bash on WSL2 or Ubuntu Linux from the **working source directory that contains
the current data and `.env`**. If you completed the smoke test, use the
`source_only_work_root` from `result.json` as described in §5.1 of the
installation guide. Keep `PY` set to the absolute path of the Python from the
installed distribution. See §2 for setup instructions.

The examples assume that RAN1 TS data is available. Choose your area of interest by working
group (WG), then select the actual inputs in
[§5.2 of the installation guide](internal_install_guide.md#52-select-the-data-for-your-work).

For TS and TR, select multiple WGs and source types with
`--document WG:KIND:SPEC:Release` and choose one release per specification. For
meeting TDocs, select a meeting-number range or exact folder in a separate run
to build the text, graph, and vectors. Select final reports by meeting, CRs by
official pack, WG, and release, and emails by exact message ID. Start TDocs,
meeting reports, CRs, and emails in separate, empty database environments and
run the source, graph, and vector checks for the selected inputs. To determine
relationships, impacts, and outcomes across the full collection, prepare the
prerequisite inputs and run the full checks. The fixed smoke sample includes
representative meetings, TDocs, CRs, TRs, and email. To analyze meeting decisions
or reports, check what materials and review inputs the actual task requires.
Other specifications or meetings mentioned in a TDoc are outside the automatic
collection scope. If a small selection is unsupported, such as email by date
range, check the applicable processing route instead of collecting the whole WG.
Questions and feature names here are examples. Confirm actual answers, hit
counts, and validation results in your own run.

## 1. What each component does

| Component | Role | What to check |
|---|---|---|
| Source and parsed files | Store downloaded editions and extracted text | Selected WG, meeting, release, and original source |
| Neo4j knowledge graph (KG) | Look up identifiers and relationships among meetings, TDocs, companies, standards, and clauses | Connectivity and whether the required nodes and relationships were loaded |
| Qdrant vector database (VDB) | Search text by meaning | Required collections, points, and retrieved text |
| Registered local embedding model (default bge-m3) | Encode indexed text and questions in the same embedding space | Pinned model files and the collection's declared model and processing rules |
| Company-approved agent | Read the evidence and write answers, plans, and reports | Company authentication, required tools, audit, and independent review |

The KG describes structure and relationships. The VDB retrieves relevant text.
The embedding model converts text and questions to vectors for retrieval. The
approved agent reads the evidence and writes its findings. Check the database
connection, the retrieved text, and the evidence in the final answer in that order.

Use the company-approved agent session already open for questions, planning,
and reports. If you choose automatic delegation through a separate CLI, apply
your company's settings to its account, provider, and network connection.

For your first run, use the default model and existing collection. To compare
or switch to another local model, follow the model profile, separate collection
checks, and retrieval setup in the [embedding guide](internal_embedding_guide.md).
Check both the collection a feature queries and its query encoder before switching.

## 2. Check your installation and build scope

### After completing the smoke test

Follow [§5.1 of the installation guide](internal_install_guide.md#51-verify-a-small-build-with-representative-data)
and use the installed distribution's **absolute Python path `PY`** from
`source_only_work_root`. Run the commands below in a dedicated subshell or as
one-off agent commands. The Neo4j credentials for the test run are in that
run's **`<run-directory>/source/.env`**. The installation guide's command
isolates the old database environment variables so this file is used.

Check the scope in `.smoke-work.json`, `.smoke-feature-scope.json`, and
`scripts/common/bootstrap/config/smoke_manifest.json` under the working source
directory. Compare the exit code, input SHA, and database identity against
`result.json`, then run the KG and VDB queries below and continue to §3.

### After building a work scope

Run these scope and environment checks from the repository where
`prepare_scope.py` prepared the work selection. Keep `PY` set to the absolute
path used during installation. If it is not set in a new shell, set it from
the **root of the installed distribution** according to your selected profile.
CPU uses `.venv-cpu`; GPU uses `.venv`.

```bash
PY="$PWD/scripts/common/bootstrap/.venv-cpu/bin/python" # CPU profile
# If you installed the GPU profile, use the following path instead.
# PY="$PWD/scripts/common/bootstrap/.venv/bin/python"
```

```bash
test -f scripts/common/bootstrap/install.sh
: "${PY:?Set PY to the absolute path of the installed Python first}"
test -x "$PY" || { echo "Check the path to the installed Python: $PY" >&2; exit 1; }
"$PY" --version
"$PY" scripts/common/bootstrap/prepare_scope.py --show
"$PY" scripts/common/bootstrap/doctor.py --no-network
```

**Check the result.** If the first command fails, go to the repository root.
If the Python executable is missing, finish setting up the virtual environment
in the installation guide. Check the WG and meeting selection shown by
`prepare_scope.py --show` against your intended build. For a bounded TS/TR build,
check `bounded` mode and each document's WG, type, specification, and release.
For a bounded TDoc build, check the exact meeting folders and meeting additions
on record. When adding data, set the extra inputs and resource limits and plan
that scope separately.

See [§5.2 of the installation guide](internal_install_guide.md#52-select-the-data-for-your-work)
for the initial RAN and meeting selection and the data types each route covers.
Use the [bounded meeting update procedure](internal_update_guide.md#14-add-meetings-to-a-bounded-meeting-tdoc-build)
for a bounded TDoc database and the [Phase-10 update procedure](internal_update_guide.md#2-update-meeting-materials)
for a full work build.

Bootstrap stores its state in `logs/common/bootstrap/state.json` and per-stage
output in `logs/common/bootstrap/steps/`. Check the executed stages, exit codes,
and gate and CQ results together. A gate checks that a stage can proceed. A
competency question (CQ) checks what your populated knowledge base can answer.

`doctor --no-network` skips external sites and checks packages, tools, the
presence of credentials, and pinned model files. It reads model file hashes,
so it takes more work than a simple port check.

| Doctor result | Next action |
|---|---|
| `FAIL` | Correct the reported problem and check again |
| `WARN` | Read the reported CPU, disk, or port condition. If services from a completed build already occupy the ports, check the services and their data with the queries below |

To confirm completion, check the actual stage state and the original CQ results
as well as doctor output.

### Query the KG

Check the RAN1 connection and the items actually loaded. The following read-only
query lists up to five meetings and five clause identifiers without printing the
password from `.env`.

```bash
"$PY" -B - <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd() / "scripts/common"))
from common import axis, credentials
from neo4j import GraphDatabase, READ_ACCESS

with GraphDatabase.driver(axis.bolt_uri("RAN1"), auth=credentials.neo4j_auth()) as driver:
    driver.verify_connectivity()
    with driver.session(default_access_mode=READ_ACCESS) as session:
        rows = session.run("""
            MATCH (m:Meeting)
            RETURN m.meetingNumber AS meeting
            ORDER BY m.meetingNumberInt DESC LIMIT 5
        """).data()
        sections = session.run("""
            MATCH (s:Section)
            RETURN s.sectionId AS section
            ORDER BY s.sectionId LIMIT 5
        """).data()
    print({"wg": "RAN1", "connection": "ok", "meetings": rows, "sections": sections})
PY
```

**Check the result.** After the default smoke test, look for meeting
`RAN1#115` and sections of TS 38.211. Compare the `meetings` and `sections`
identifiers with the per-stage graph and retrieval results in `result.json`.
For a work build with meeting data, check the completed stages against your
meeting list.

### Query the VDB

```bash
curl --noproxy localhost,127.0.0.1 --fail --silent --show-error http://localhost:6333/collections
curl --noproxy localhost,127.0.0.1 --fail --silent --show-error http://localhost:6333/collections/ran1_ts_sections
```

**Check the result.** Read the collection and `points_count` in the second
response. A collection stores vectors and text processed under the same rules.
`ran1_ts_sections` holds RAN1 TS sections. Complete the vector stage for your WG
before querying it. For other groups, choose from the [ontology and data guide](internal_ontology_guide.md)
and the actual collection list.

## 3. Run your first semantic search and read the full text

Find relevant passages, then fetch and read the text by the returned identifiers.
This section practices the retrieval tools directly. For a formal answer, follow
the task pack and the complete rules in §§4–6.

**Prepare the run.** Create `manual_search` as a new run directory on this PC.
If you repeat the example, choose a new directory name and change every command
path accordingly. A *probe* is a retrieval request, a *hit* is a returned
result, and a *chunk* is a searchable piece of document text.

```bash
mkdir -p logs/capability/answer/manual_search
cat > logs/capability/answer/manual_search/probes.json <<'JSON'
[
  {"name":"pusch_mapping", "collection":"ran1_ts_sections",
   "query":"PUSCH physical resource mapping", "spec_filter":"38.211", "top":5},
  {"name":"pusch_resource_elements", "collection":"ran1_ts_sections",
   "query":"Mapping PUSCH symbols to resource elements", "spec_filter":"38.211", "top":5}
]
JSON
"$PY" -B scripts/capability/answer/answer_pipeline/board_semantic_probe.py \
  --probes logs/capability/answer/manual_search/probes.json \
  --out logs/capability/answer/manual_search/probe_results.json
```

**Check the hits.** Read `name`, `collection`, `hit_count`, and each hit's
`chunkId`, `score`, `spec`, and `section`. `text_head` contains at most the
first 280 characters. Use the command below to fetch the full text. Similarity
scores help choose candidates. Read the source itself to judge normative
accuracy. Record zero hits as the result of those search conditions.

By default, the main TS and TR collections search each build's representative
text. In a bounded build, this is the selected edition. `latest_body` is the
policy name for retrieving this layer. To query a specific release, add a probe
field such as `"release_filter":"Rel-16"`. The result includes text covering
that release. Check `release_policy` and each hit's `specReleases`, `isLatest`,
and `releaseAware` fields for the actual release coverage.

Searches and answers from a bounded build rely on the materials loaded into
that environment. To compare with a full build, hold the `spec_filter`,
`release_filter`, question, model, and retrieval settings constant, then compare
the actual hits and cited clauses. Differences in the candidate sets may
affect search ranking and the evidence available for an answer.

For TRs, set `collection` to the `ranN_tr_sections` you built and `spec_filter`
to the TR number. Default retrieval distinguishes passages that only refer to
another clause, so it can find substantive text. To investigate those references,
add `"include_references":true` to the probe. Look at `evidence_kind` and
`reference_targets` to distinguish content from references and identify the
target clauses.

The next command creates a full-text lookup from the **first returned hit**. It
exits when there are no hits rather than inventing a `chunkId`.

```bash
"$PY" -B - <<'PY' &&
import json
from pathlib import Path
p = Path("logs/capability/answer/manual_search")
results = json.loads((p / "probe_results.json").read_text())
items = [{"collection": probe["collection"], "chunkId": hit["chunkId"]}
         for probe in results for hit in probe.get("hits", []) if hit.get("chunkId")]
if not items:
    raise SystemExit("No results. Check collection contents, the spec filter, and the search terms.")
(p / "fetch_spec.json").write_text(json.dumps(items[:1], ensure_ascii=False, indent=2))
PY
"$PY" -B scripts/capability/answer/answer_pipeline/board_fetch_chunks.py \
  --spec logs/capability/answer/manual_search/fetch_spec.json \
  --out logs/capability/answer/manual_search/chunks.json
```

**Read the text.** Read `text` in `chunks.json` in full and check the
specification, clause, and release against your question. `text: null` or
`MISS` means the text could not be fetched. The tool can exit with code 0 if
lookup itself worked but one or more records were missing, so inspect the file.

For formal answers, also record why you used or rejected hits, the sweep of
related clauses in the table of contents (ToC sweep), KG queries, and external
source verification in `retrieval_log.json`.

`provenance.infra` preserves the embedding model and revision recorded in new
probe results. If an older result lacks model information, the writer records
the current collection registry's declaration. The `source` in
`embedding_profiles` then indicates that the model used in the historical run
is unconfirmed. The writer also records the Neo4j connection setting. It looks
first at `NEO4J_URI` or `NEO4J_BOLT` and then at an explicit value in the
working source directory's `.env`. The smoke test uses its own `source/.env`.
For a work database, specify the actual endpoint for the selected WG. The
recorded endpoint describes configuration. Verify actual KG use separately in
the query and result record. If a search uses more than one embedding model,
inspect the per-collection model information. Here is a partial example of
`provenance.infra`. Verify the address against the actual run and the model
against that probe's record.

```json
{
  "qdrant": "http://localhost:6333",
  "neo4j": "bolt://localhost:7687",
  "embedding_model": "BAAI/bge-m3",
  "embedding_profiles": {
    "ran1_ts_sections": [
      {"model": "BAAI/bge-m3", "source": "probe_result"}
    ]
  }
}
```

<a id="workspace-queries"></a>

### Query multiple small builds together

If you built TS/TR, meeting TDocs, and email in separate environments, list those
environments in one configuration file for `board_workspace.py`. Record each
workspace's source and data root, Qdrant address, and actual collection names.
Replace the paths and addresses below with your own. The two addresses must
point to reachable HTTP ports of independent services. The example maps the
second service's HTTP port to `16333`. The query tool does not start services
or change settings.

Save the file somewhere excluded from Git, under `logs/`, because it is a
personal run configuration.

```json
{
  "schema": 1,
  "workspaces": [
    {
      "id": "specs",
      "root": "/absolute/path/to/spec-work-root",
      "qdrant": "http://localhost:6333",
      "collections": {"ran1_ts_sections": "ran1_ts_sections"}
    },
    {
      "id": "meetings",
      "root": "/absolute/path/to/meeting-work-root",
      "qdrant": "http://localhost:16333",
      "collections": {"ran1_tdoc_chunks": "ran1_tdoc_chunks"}
    }
  ]
}
```

Save it as `logs/common/workspaces.json` and run the queries. A `collections`
key is the logical name for a source type and its value is the physical name in
that Qdrant instance. Use the same mapping to connect a collection built with a
new model. Its actual name must be **registered in that build's embedding
registry**. Preserve the `_ts_sections` and `_tr_sections` suffixes on actual
TS and TR collection names.

```bash
"$PY" -B scripts/capability/answer/answer_pipeline/board_workspace.py inventory \
  --config logs/common/workspaces.json
"$PY" -B scripts/capability/answer/answer_pipeline/board_workspace.py search \
  --config logs/common/workspaces.json --profile cpu \
  --query 'PUSCH physical resource mapping' --top 5
```

`inventory` lists the saved scope, manifest path and SHA, the declared
registered model, and current Qdrant point counts and vector settings.
`declared` identifies a local declaration, `observed` a measured value, and
`unconfirmed` a value without confirming evidence. `complete` applies to the
requested lookup. Check the build's own execution record for its overall
completion, CQ results, or which model produced the stored vectors.

`search` uses each workspace's installed Python and registered model to
search one collection at a time. `--profile cpu` is an example for workspaces
already provisioned with the CPU profile. Prepare the necessary model files in
each workspace beforehand. Search does not download models. It groups results
by workspace and collection and does not merge similarity scores from different
models into one ranking. In a TS/TR-only configuration, you can add filters
such as `--spec 38.211 --release Rel-19`.

Fetch the full text with the actual hit's `workspace_id` and `chunkId` and its
result group's `logical_collection`. Replace `REPLACE_WITH_CHUNK_ID` with your returned
identifier. `--assets` also looks up source asset locations, as described in the
next section. If some asset checks fail, the fetched text is still available in
`chunk`.

```bash
"$PY" -B scripts/capability/answer/answer_pipeline/board_workspace.py fetch \
  --config logs/common/workspaces.json --workspace meetings \
  --collection ran1_tdoc_chunks --chunk-id 'REPLACE_WITH_CHUNK_ID' --assets
```

A text lookup needs the workspace, actual collection, and chunk ID. Connection,
model, or scope errors are distinct from zero hits. A partially failed lookup
returns `complete: false` and exit code 1. Write formal `retrieval_log.json`
records separately for each build. Verify source passages, KG queries, and
editions in their respective builds instead of passing this tool's combined
output directly to the existing retrieval log. This configuration applies only
to the read tools above. To switch the destination for newly ingested material,
follow the [embedding guide's feature integration procedure](internal_embedding_guide.md#5-%EC%83%88-%EB%AA%A8%EB%8D%B8%EB%A1%9C-%EC%8B%A4%EC%A0%9C-%EA%B2%80%EC%83%89%ED%95%98%EA%B3%A0-%ED%95%84%EC%9A%94%ED%95%9C-%EA%B8%B0%EB%8A%A5%EC%97%90-%EC%97%B0%EA%B2%B0).

<a id="source-assets"></a>

### Check tables, figures, and equations

When a hit contains a table or figure caption or an equation, identify its
document, clause, and edition. Retrieving a caption is not the same as reading
the figure. The [components guide](internal_components.md#document-assets) lists
the stored files and the differences in processing by WG.

Pass `--assets` to the earlier `board_fetch_chunks.py` command to get source
asset locations for the document in `document_assets`. For TDocs, the tool
reads the existing table, figure, and equation indexes. For TS/TR, CRs, and
email, it checks the local source path recorded in the payload. Inspect the
path, SHA-256, byte count, location of the JSON index, whether the equation has
LaTeX, and its storage format.

The result has `scope: "document"`. To establish that a particular figure
corresponds to a chunk, compare them in the original. The SHA identifies the
current local file; it does not establish the truth of the source. Check
`resolved`, `partial`, or `unresolved` and the associated reason codes. If
there is no index or source path or the file cannot be read safely, record that
state. The lookup only reads existing files. Download or re-extract only the
documents you need, as described below.

Converting a meeting `.docm` to `.docx` preserves text, images, styles, and
embedded objects and removes VBA macros. The converter reuses an existing
`.docx` when all component filenames and contents match the conversion output.
It preserves a different document with the same name and uses the
`.docm.docx` name. Check the actual output path when comparing the original and
the converted document.

1. Use search and full-text fetch to find the actual document ID and the
   relevant clauses. Query the required graph relationships and verify the
   edition against the question.
2. For a TDoc, find the caption or object and its local file in
   `figures/index.json`, `tables/index.json`, and `equations.json` under
   `vectordb/parsed/tdocs/<WG>/<meetingId>/<tdocNumber>/`. For TS, TR, and
   meeting reports, use the extracted output and the source from the same
   edition. For email attachments, check the archived original linked to the
   message or thread.
3. Read a table's column headings, units, merged cells, and notes together.
   Compare a figure against its caption and surrounding text. For equations,
   check the original symbols, subscripts, parentheses, and conditions. Open
   the original when text extraction alone does not preserve the required
   structure.
4. Record the document, clause, and edition, the numbers or positions of the
   assets you actually checked, the local file, and how you verified it.
   State any remaining uncertainty rather than guessing an interpretation.

A practical first approach is to search body text and captions and look up
individual assets when needed. For frequently consulted materials, pre-parse
the assets in the scope you need. The [components guide](internal_components.md#document-assets)
explains when to pre-parse, extract on demand, combine both approaches, or
expand a cache.

<a id="single-tdoc-reextract"></a>
#### Re-extract tables, figures, and equations from one TDoc

Phase 6 parsing and enrichment tools for RAN1–RAN5 select a single document
with `--tdoc`. `--limit 1` limits the count by picking the first collected
document. To reprocess a specific document, set both the meeting and TDoc
number. You need the original Word file and the populated KG for that meeting.

The example runs from the repository root for RAN1. For another WG, change the
WG in `TDOC_PARSER` as well as the meeting and TDoc number. Keep `PY` set to the
absolute path of the installed Python. For script 03, pass the actual source
folder name to `--meetings`. For 04–07, pass the WG's normalized meeting ID
reported by script 03 to `--meeting`. Check [meeting ID normalization](../../tsg/build/standards/meeting_id_normalization.md)
for electronic meetings and `bis` identifiers.

```bash
MEETING_FOLDER='REPLACE_WITH_ORIGINAL_MEETING_FOLDER'
MEETING_ID='REPLACE_WITH_NORMALIZED_MEETING_ID'
TDOC_NUMBER='REPLACE_WITH_TDOC_NUMBER'
TDOC_PARSER='scripts/tsg/RAN/formal/RAN1/phase-6/tdoc-parser'

(
set -e
"$PY" -B "$TDOC_PARSER/03_parse_full_scope.py" \
  --meetings "$MEETING_FOLDER" --tdoc "$TDOC_NUMBER" --workers 1
for step in 04_enhance_figures 05_enhance_equations 06_update_chunks; do
  "$PY" -B "$TDOC_PARSER/$step.py" \
    --meeting "$MEETING_ID" --tdoc "$TDOC_NUMBER" --workers 1
done
"$PY" -B "$TDOC_PARSER/07_rechunk_all.py" \
  --meeting "$MEETING_ID" --tdoc "$TDOC_NUMBER" --workers 1 --force
)
```

With `--tdoc`, specify exactly one meeting. A number or meeting from another
WG, a missing number, or input to scripts 04–07 without output from 03 is an
error. Script 03 checks identity against the other documents in the meeting
but updates output and ownership records only for the selected document.
`--resume` skips previously processed documents. If the source or parser
changed, start at script 03 without `--resume` and use `--force` with 07 to
replace the earlier rechunking output.

The command group stops at the first failed stage. An absent selected document
is an input error. A document with no figures records zero figure operations.
The command updates local parsed files. When updating search, follow the
[embedding guide](internal_embedding_guide.md) and confirm that the document's
chunks and references are both refreshed. The Phase 6 loader's `--tdocs`
option upserts the selected document's chunks. It does not remove IDs that
disappeared during rechunking. Build and verify a new test collection before
switching the retrieval target. Selection with no chunks, or with only empty
chunk text, ends with an input error before creating a model or database
client. If the duplicate-document ownership rules exclude every valid input,
the stage records a normal skip.

For other WGs, use the WG's own entry point and `--help`. Support for
`--wg` depends on the entry point.

## 4. Create the first question file and task pack

A task pack is a directory containing the input, instructions, and reference
documents. If you [ask in chat](#first-question), the agent prepares the question
file and task pack. To do this manually, follow the example below.
Use only the question as input, without a previous answer or an expected result.

```bash
mkdir -p logs/capability/answer/manual_inputs
cat > logs/capability/answer/manual_inputs/first_question.md <<'QUESTION'
How does TS 38.211 define PUSCH physical resource mapping?
Cite the relevant clauses and source text, and identify the locally loaded Release and specification version.
Explain version differences only where you verified them, and say what you could not check.
QUESTION

"$PY" -B scripts/common/bootstrap/prepare_agent_task.py \
  --kind answer \
  --input logs/capability/answer/manual_inputs/first_question.md \
  --case-id first_question \
  --output logs/capability/answer/agent_tasks/first_question
```

Set the pack's `--output` and the report agent's run record location,
`SPECTRA_REPORT_AGENT_LOG_DIR`, under the repository's `logs/` directory.
This keeps run inputs and responses separate from operational source code.
Successful preparation creates three files.

| File | What to check |
|---|---|
| `logs/capability/answer/agent_tasks/first_question/input.md` | Copy of the question used in the example |
| `task.md` in the same directory | Applicable rules, Python path, retrieval, review, and final hash instructions |
| `task.json` in the same directory | Input and rule SHA values, `case_dir`, and `status: prepared` |

**Check the result.** The three files indicate that the pack is prepared. Do
the actual retrieval and writing in §5 and check the final answer in §6.
Choose a new `case-id` and `output` that do not collide with an existing case.
When repeating the example, change `first_question` in both `--case-id` and
`--output`.

## 5. Run the task with an approved agent

The first answer follows this sequence. The retrieval and review steps are the
same whether you use the current session or delegate to a separate CLI.

```mermaid
flowchart TD
  A["§4 Prepare the question and task pack"] --> B["§5 Run the approved agent"]
  B --> C["Query the KG and run semantic search<br/>Fetch the full text"]
  C --> D["Check the sources and write the answer<br/>Keep a retrieval log"]
  D --> E["Run audits and independent reviews<br/>Address findings"]
  E --> F["Record the final text hash"]
  F --> G["§6 Re-run audits and confirm completion"]
```

*Start with the task pack. Produce the answer, review it, and verify the final
files in that order.*

### Hand off the prepared task pack

Ask the current Claude Code session to do the following.

```text
Read logs/capability/answer/agent_tasks/first_question/task.md and follow it.
Use the linked feature rules and the specified Python environment. Verify the
actual retrieval, writing, audit, independent review, and final hash results.
```

The current session runs the retrieval and writing and follows the review
procedure for the feature. To use a separate approved CLI, pass the existing
pack to the command below. It actually invokes an agent and can write files to
the workspace.

**Prepare the CLI.** Sign in with the company account before running the
command. If your organization approves a different CLI, choose a connection
using the [agent guide](internal_agent_guide.md). The executing agent must use
the Python environment recorded in the pack.

```bash
"$PY" -B scripts/common/bootstrap/approved_cli_runner.py --agent claude --mode task \
  < logs/capability/answer/agent_tasks/first_question/task.md
```

### Prepare and run a new task at once

Use `prepare_agent_task.py --run` to launch a new task immediately after
preparation. It requires an `output` directory that does not exist yet, so
the example uses a different case ID. To run an already prepared pack, use
the handoff command above.

```bash
"$PY" -B scripts/common/bootstrap/prepare_agent_task.py \
  --kind answer \
  --input logs/capability/answer/manual_inputs/first_question.md \
  --case-id first_question_next \
  --output logs/capability/answer/agent_tasks/first_question_next \
  --runner-config scripts/common/bootstrap/config/approved_agent_claude_task.json \
  --run
```

`--run` requires `--runner-config`. The tool creates the pack before it starts
the CLI. If automated delegation fails and `task.md` exists, hand it to the
current session and continue there.

**Check the result.** CLI exit code 0 indicates that the call succeeded.
Verify the actual answer and review results in the next section.

### Skills for Claude Code and Codex

| Environment | How to start |
|---|---|
| Claude Code | Use `.claude/skills/spectra-answer/` from the source distribution. Run `/spectra-answer <case-path>` against a case containing a question file |
| Codex | Use `.agents/skills/spectra-answer/` from the source distribution. Follow the pack's `task.md` and the skill |
| Other approved agents or manual skill loading | Read `task.md` and `.claude/skills/spectra-answer/SKILL.md` directly and follow the same procedure |
| All environments | Use the same retrieval tools, rules, gates, independent review, and final hash procedure |

See [agent connection setup](internal_agent_guide.md#preparation) for the skill source
and how the copies are generated, and for tool-specific connection details.

To start the Claude skill directly, create a new case and add the question
file. This is separate from the earlier `first_question` example.

```bash
mkdir -p docs/capability/answer/cases/first_claude_question
cp logs/capability/answer/manual_inputs/first_question.md \
  docs/capability/answer/cases/first_claude_question/00_original_question.md
```

Send `/spectra-answer docs/capability/answer/cases/first_claude_question` to
Claude Code. Map the skill's `ToolSearch`, `WebSearch`, and `WebFetch` to the
actual tools available to each approved agent.

To improve a result, use the [flywheel skill](../../reference/skills/flywheel-cycle/SKILL.md)
to investigate the cause, regenerate the answer, and audit it again. If the body
must change, fix the responsible input or rule, then regenerate the answer so
that the final text and its execution history stay aligned.

## 6. Verify answer artifacts and completion

The final artifacts for the `first_question` example are created under
`docs/capability/answer/cases/first_question`. When the agent reports
completion, open the files and check their contents.

| Artifact | What it contains |
|---|---|
| `01_spectra_answer.md` | Standards explanation and citations for the reader |
| `01_spectra_answer_audit_trail.md` | Evidence by claim, interpretations, review findings, and open points |
| Retrieval log `retrieval_log.json` | Actual probes, hits, fetched text, external verification, and answer hash |
| `*_bodies.jsonl` referenced by `full_chunk_reads.bodies_ref` in `retrieval_log.json` | Full retrieved text stored separately. Preserve it with `retrieval_log.json` |

Use the [retrieval log options](../../reference/scripts/capability/answer/README.md#retrieval-records)
for contents checks, hit dispositions, corpus membership, and regenerations. Record the final
hash with `--seal-answer` after review.

**Check evidence and conditions together.** The answer audit compares
citations against the text actually retrieved and the retrieval log. Check
which normative text from the recorded passages was used and why anything
requires separate review. If the answer quotes only the action after an
applicability condition, read the whole source passage and verify that the
answer preserves the prerequisites and exceptions. The quotation truncation
check for introductory condition words and ellipses is advisory. Assess
meaning by comparing sources and through independent review.

You can render `K<sub>1</sub>` as `K₁`. Mark omitted passages with `[…]`. During independent review,
check that the remaining text preserves the original conditions and exceptions. To check the layout
of a formula or table, open the original PDF or render that page with the optional `pdftoppm`
utility (Ubuntu package `poppler-utils`).

If you extend the implementation, read
`check_answer_quote_provenance`, `check_fetched_body_consumption`, and
`check_verbatim_completeness` in the [answer audit code](../../../../scripts/capability/answer/answer_pipeline/audit_answer.py)
and consult the [audit code guide](../../reference/scripts/capability/answer/README.md).

Run the following audit commands after the artifacts exist.

```bash
A=scripts/capability/answer/answer_pipeline/audit_answer.py
C=docs/capability/answer/cases/first_question
"$PY" -B "$A" --answer "$C/01_spectra_answer.md" --strict --verbose
"$PY" -B "$A" --answer "$C/01_spectra_answer_audit_trail.md" --strict
"$PY" -B "$A" --doctrine-scan
"$PY" -B "$A" --code-neutrality
```

**Check the audits.** Read the actual output and exit code for all four
commands. If an audit fails, go back to the retrieval log and evidence fetch
step to fix the cause and regenerate. Keep the checks and their criteria in
place.

Inspect `n/a` (not applicable), advisory, and indeterminate audit results as
well. With `--strict`, blocking checks determine the exit code. A draft may have no final hash,
so `HAND-PATCH` (R50) can be `unknown` even when the command exits 0.
Check whether claims are valid in meaning through source comparison and
independent review.

**With only one TS loaded**, vocabulary expansion or catalog matches may be empty if the WG's
`domain_synonyms.json` is missing or no feature matches the question. For questions that need
TS 38.331 or ASN.1, document missing evidence alongside any advisories for Rules 16, 19, and 20.
`probe_entity_partitions.py` checks exact matches on `tdocNumber`, `crNumber`, `specNumber`, and
`sectionId` in the selected WG. For a spec or CR number, supply the WG explicitly, as in
`--wg 1 --id 38.214`. If no record matches, check the loaded scope and identifier,
then name the spec and release to consult next.

Record final completion only when all four conditions hold.

1. The question, case, and rules are tied to actual source material. Search,
   full-text fetch, KG, and external verification records exist.
2. The current blocking audit passes. Separate reviewers have independently
   derived the result and challenged its reasoning.
3. Findings from review have been addressed with new evidence, and remaining
   uncertainty is represented in the answer.
4. The policy's `board_write_retrieval_log.py --seal-answer` recorded the final
   text hash, and the post-hash audit has been verified.

If `HAND-PATCH` is `unknown` in the final audit, inspect the answer file and
`provenance.answer_sha256`, then rerun the audit.
`generate_answer.py` helps verify retrieval context and evidence. The approved
agent writes the final prose. Follow the
[spectra-answer procedure](../../reference/skills/spectra-answer/SKILL.md)
for the detailed steps.

<a id="evidence-workflows"></a>
### 6.1 Maintain an existing answer or diagnose missing conditions

Use **maintenance mode (`maintain`)** when the source edition changes for the
same question. Use **condition diagnosis (`recover`)** to check whether an
existing answer adequately communicates applicability conditions and exceptions.
In either mode, the current agent reads the retrieved source packet and makes
stage-by-stage decisions to produce a candidate. Use a new case and run
directory for each revision. Preserve the earlier hashed answer, retrieval
log, and execution record as evidence for that edition. Inspect
`candidate.md` (revision candidate), `result.json` (decision result),
`receipt.json` (execution record), and `calls/` (stage inputs and responses).
The JSON fields and commands below are the detailed procedure for the agent
preparing and executing these inputs.

The current agent makes distinct decisions according to each stage contract.
For the baseline written without seeing the old answer and the independent new
answer, use **a new agent context or conversation that receives only the
payload of that stage's `task.json`**. A conversation that saw the prior answer
cannot fill that role. If you cannot prepare a fresh context, leave that
stage waiting for a response. Conduct independent review of the final
candidate separately using the original procedure.

First, ask the current agent something like this.

> Check the retrieved sources for this question, along with their editions and
> locations. Create a JSON file under `logs` with the required fields below.
> For maintenance, align the existing answer and OLD/NEW source units at the
> same granularity. For condition diagnosis, distinguish the original source
> from the context actually made available to the author, and set the
> additional source units and the Unicode character budget. Validate the input
> and continue the stage decisions, responses, and checks in a new case.

Populate the input file with actual source text. The required fields are
defined in [`answer_maintenance.validate_request`](../../../../scripts/common/common/answer_maintenance.py)
and [`condition_recovery.validate_request`](../../../../scripts/common/common/condition_recovery.py).

| Mode | Required JSON fields | What to prepare |
|---|---|---|
| `maintain` | `schema: 1`, `question`, `context`, `old_answer`, `old_units`, `new_units` | Same question and applicability scope, full existing answer, and OLD/NEW source units |
| OLD/NEW unit | `unit_id`, `text`, `provenance` | Match the sets of `unit_id` values and preserve the full text of each unit |
| `provenance` | `source_id`, `edition`, `locator`, `sha256` | Document, edition, location, and SHA-256 of the UTF-8 bytes of `text` |
| `recover` | `question`, `initial_answer`, `source_units`, `initial_unit_ids`, `added_unicode_character_budget` | Current answer, source pool, IDs of the units supplied initially, and additional context limit in Unicode characters |
| `source_units` item | `unit_id`, `document_id`, `version`, `locator`, `native_text`, `text` | `native_text` is the authoritative original. `text` is the representation the author will read |

For added or removed maintenance units, use an empty counterpart with its hash
and explicit location. The engine computes character-level changes over the
complete units. In condition diagnosis, select `initial_unit_ids` from
`source_units` and set a nonnegative integer budget for extra Unicode characters.

From the repository root, first validate only the input using the installed
virtual environment's Python (`$PY`). This is a maintenance example. For
condition diagnosis, set `MODE=recover`, its input, and a new output path.

```bash
MODE=maintain
INPUT=logs/capability/answer/manual_inputs/maintain.json
WORKFLOW=logs/capability/answer/review_runs/revision_01
"$PY" -B scripts/common/bootstrap/run_evidence_workflow.py \
  --mode "$MODE" --input "$INPUT" --validate-only
"$PY" -B scripts/common/bootstrap/run_evidence_workflow.py \
  --mode "$MODE" --input "$INPUT" --output "$WORKFLOW"
```

`--validate-only` checks the input. The second command prepares the input for
the next judgment and waits at `awaiting_session_result` with exit code `4`.
**The current agent reads the generated `task.json` and writes a response
that keeps the identity fields from `response_template`.** Set `RESPONSE` to
the file containing the actual `agent`, `execution_id`, and decision
`result`, then resume.

```bash
"$PY" -B scripts/common/bootstrap/run_evidence_workflow.py \
  --mode "$MODE" --input "$INPUT" --output "$WORKFLOW" \
  --resume --response "$RESPONSE"
```

Repeat for each stage. The workflow checks the first accepted response along
with the request, source, and code hashes before moving on. Resume a waiting
stage of the same revision in the same directory. For a revision with changed
input, source text, or code, use a new directory. This current-session route
records `0` separate CLI calls. Only when choosing automatic delegation, add
`--runner-config <approved-JSON-config-path>` to the first run. In that route,
`--max-calls` limits actual CLI calls and `--timeout` is a per-call limit in
seconds.

Maintenance establishes the source requirements first, then reviews the old
answer's claims, changes, and still-valid content. Condition diagnosis compares
the original source, provided context, and answer, then chooses one action.

| Action | Next step |
|---|---|
| `Stop` | Keep the current review result |
| `Uncertain` | Record the unresolved reason and re-examine the source, the text representation, and applicability |
| `Ask` | Re-read previously supplied source units and rewrite once |
| `Acquire` | Supply additional units from the prepared source pool within the Unicode character budget, then rewrite once |

`Acquire` works on units already in the input packet. If you need a new
database query or download, update the retrieval log with the evidence first,
then prepare a new packet and run directory. This mode allows one rewrite.
Save further review needs for the next revision's input.

**Check the result.** Read `candidate.md`, `result.json`, `receipt.json`, and
`calls/`. Exit code 0 indicates a candidate ready for independent review, 3
a candidate requiring further work, 4 a stage awaiting a response from the
current session, and 2 an input or execution error. Link the candidate to the
new case's sources and retrieval log, then perform the audits and independent
reviews in §6. The reviewer rederiving the answer starts from the question and
source. Once the candidate is final, record the final text hash for that case.

```bash
C=docs/capability/answer/cases/revision_01
"$PY" -B scripts/capability/answer/answer_pipeline/board_write_retrieval_log.py \
  --log "$C/retrieval_log.json" --seal-answer --evidence-workflow "$WORKFLOW"
```

The recorded-hash check verifies that the current answer and the reviewed
candidate have identical bytes and that the hashes of the request, responses,
and source packet remain unchanged. After recording the hash, rerun the original
audit. If the candidate changes, independently review the final text again in a
new packet and run. Preserve the prior final hash record. The hash connects the
submitted source packet to the run result. Confirm the actual database
identity and the source's completeness, edition, and authority through the
retrieval log and independent source verification.

## 7. Start feature planning

Create an input file that identifies the feature, audience, scope, and
implementation perspective. If you need CR retrieval, collect, parse, and
load the relevant CRs, then follow the
[initial CR search cache build](../../reference/scripts/tsg/RAN/formal/common/README.md#cr-cache-first-build).
That section also describes small trial caches, full-scale build requirements,
and updates after adding meetings. Use this LTM example in a work scope that
includes the applicable specifications and WG material.

**After the smoke test.** If you are starting with TS 38.211 alone, use
`PUSCH physical resource mapping` as the example topic and derive the plan from
that edition. For LTM, prepare the necessary specifications and WG data first.

```bash
mkdir -p logs/capability/feature-planning/manual_inputs
cat > logs/capability/feature-planning/manual_inputs/first_feature.md <<'FEATURE'
Feature: LTM
Audience: device protocol implementation engineers
Use local standards and meeting evidence to identify LTM applicability, changes by layer, implementation prerequisites, and checks.
Check how LTM differs from other mobility features and which Releases are covered.
Leave judgments open if the evidence does not support them.
FEATURE
"$PY" -B scripts/common/bootstrap/prepare_agent_task.py \
  --kind feature-planning \
  --input logs/capability/feature-planning/manual_inputs/first_feature.md \
  --case-id first_feature \
  --output logs/capability/feature-planning/agent_tasks/first_feature
```

Have the agent in the current conversation read and execute the generated
`task.md`. For a separate CLI, use the existing-pack handoff in
[§5](#5-run-the-task-with-an-approved-agent).

The agent performs Steps 0–6 of `run_case.py` and checks sources on the web for
the evidence gaps it identified in Step 4. Save final judgments in
`synthesis.json` and regenerate the feature plan. Fill generated `PENDING`
markers, then compare each conclusion against the evidence.

| Step | What it does |
|---|---|
| Step 0 | Identify what the feature means and the applicable Work Items (WIs) |
| Step 1 | Retrieve relevant material by layer |
| Step 2 | Connect evidence across layers |
| Step 3 | Summarize contributions and CR activity by WI |
| Step 4 | Identify study material and evidence requiring additional checks; the agent checks any required web sources separately |
| Steps 5a and 5b | Retrieve parameter ranges, constraints, and where control fields are defined |
| Step 6 | Turn retrieved results and judgments into the plan |

Follow the [feature planning procedure](../../capability/feature-planning/steps/process.md)
for the inputs, outputs, and checks at every step.

**Preserve conditions and constraints.** Step 5a retrieves parameter ranges
and Step 5b retrieves definitions. Synthesis compares the retrieval results
against the plan's claims. It blocks publication if the plan claims that text
could not be fetched from a range that was retrieved or treats a retrieval
error as evidence of absence. The evidence record retains the parent
conditions in the normative condition tree. The audit checks that the span
matches consecutive lines in the source and includes the tree's top condition.
If a chunk boundary truncates applicability conditions, identify the gap and
retrieve the preceding passages. Check the release and claim-level evidence as
well.

For example, review behavior that is allowed under several conditions
together with its parent conditions. The automated check verifies source
structure and evidence positions. The agent confirms the interpretation and
implementation judgment through comparison with the source and independent
review. For implementation details, see the
[condition and source alignment code](../../../../scripts/capability/feature-planning/check_feature_span_provenance.py)
and the [synthesis procedure](../../capability/feature-planning/steps/step_5_synthesis.md).

**Check the example artifacts.** The run creates the case at
`docs/capability/feature-planning/cases/first_feature` and writes stage logs
under `logs/capability/feature-planning/first_feature` for this example.
Read `00_feature_scope.md`, `01_feature_plan.md`, `02_evidence_ledger.md`,
and `retrieval_log.json`. Verify completion of the stage logs separately from
completion of the plan text.

After synthesis, source comparison, required checks, and independent review,
record the final text hash, build the web view, and run the final audit in that
order. The console prints the generated UI path.

```bash
F=docs/capability/feature-planning/cases/first_feature
"$PY" -B scripts/capability/feature-planning/run_case.py \
  --case-id first_feature --case-dir "$F" --close
"$PY" -B scripts/capability/feature-planning/build_feature_ui.py --case-dir "$F"
"$PY" -B scripts/capability/feature-planning/audit_feature_plan.py --case-dir "$F"
```

The default first case also creates `cases/index.html`. Use `--no-index` only
to preserve an existing global index.

`--close` records the text hash. The UI is generated only when this hash
matches the body. A diagnostic audit before closing may report a missing hash
or failed UI checks. Use the final audit in the sequence above to verify
completion. Keep the original gates in place throughout. Do not use
`--no-gates`.

If the body changes, verify the actual evidence and required review again,
then rerun `--close`, the UI build, and the final audit.

For resuming stages, producing a new edition, and auditing the full plan, see
the [planning code guide](../../reference/scripts/capability/feature-planning/README.md)
and the [planning procedure](../../capability/feature-planning/steps/process.md).

Use the [shared runner from §6.1](#evidence-workflows) for edition maintenance
and condition diagnosis on an existing plan as well. Put the plan to review in
`initial_answer` or `old_answer` and link requirements and conditions to their
evidence locations in the source packet. `run_case.py --evidence-mode
maintain|recover` is the planning entry point to the same runner.

For a revision, **edit `synthesis.json` in a new case, retrieve any additional
evidence in Steps 5a or 5b, render again in Step 6, diagnose conditions and
independently review the rendered text, then close**. Use the candidate to
update the structured inputs, and regenerate the body through synthesis.
When the final reviewed candidate matches the rendered body, use the
following procedure to link the review to the final file by hash. If they
differ, update the inputs and resynthesize.

```bash
C=docs/capability/feature-planning/cases/feature_revision_01
WORKFLOW=logs/capability/feature-planning/review_runs/feature_revision_01
"$PY" -B scripts/capability/feature-planning/run_case.py \
  --case-id feature_revision_01 --case-dir "$C" --close \
  --evidence-workflow "$WORKFLOW"
"$PY" -B scripts/capability/feature-planning/build_feature_ui.py --case-dir "$C"
"$PY" -B scripts/capability/feature-planning/audit_feature_plan.py --case-dir "$C"
```

Use a new case, retrieval log, and workflow directory for each revision.
After finalizing it, rebuild the UI and verify both the planning audit and the
independent review. Retain earlier final hash records that link the workflow
and body alongside the outputs for that revision.

## 8. Start a report

Choose a report type from the [report catalog](../../capability/answer/reports/report_catalog.md),
such as a meeting analysis, trend, change impact, or block report.

**Prepare the data.** Run from a work source directory with a populated
meeting KG and the appropriate VDB. After the smoke test, only one TDoc's text
is available. Check the [report prerequisites](../../capability/answer/reports/report_catalog.md#prerequisites-for-meeting-reports)
and switch to the work source where you built the required meeting material.
Use its `.env` and the absolute `$PY` from the installation guide.

The first example requests a meeting analysis on a PC **where RAN1#115 was
actually built**. If you built another meeting, change the meeting number in
the input to match your data.

```bash
mkdir -p logs/capability/answer/manual_inputs
cat > logs/capability/answer/manual_inputs/first_report.md <<'REPORT'
Report type: RAN1 technical meeting analysis
Meeting: RAN1#115
Audience: PHY development team
Query the actual KG for decisions, open items, and referenced contributions.
First confirm that the meeting was loaded, then generate the data, tables, and appendix.
Write from the retrieved original materials and record the review scope and remaining gaps.
REPORT
"$PY" -B scripts/common/bootstrap/prepare_agent_task.py \
  --kind report --input logs/capability/answer/manual_inputs/first_report.md \
  --case-id first_report --output logs/capability/answer/agent_tasks/first_report
```

Have the current agent read and execute the resulting `task.md`. To use a
separate CLI, follow the handoff in [§5](#5-run-the-task-with-an-approved-agent). This example's
output directory is `logs/capability/answer/reports/first_report`. Set
`SPECTRA_REPORT_AGENT_MODE=session` and
`SPECTRA_REPORT_AGENT_LOG_DIR=logs/capability/answer/reports/first_report/agent-calls`,
then run the chosen generator without `--no-llm`. `session` is also the
default mode. Once it prepares a decision request, the generator waits with
exit code `4`. Read `request.json` and `prompt.txt` from the specified
directory, fill `response_template` with the actual `agent` and decision
`text`, and save it as `response.json` in the same directory. Rerun the same
generator command. It validates the response and applies the resulting
intermediate decision and narrative to the existing computation and rendering.
Repeat for each prepared decision. Reuse accepted responses when the input hash
matches. To revise a recorded response, keep the earlier execution record and
review in a new `SPECTRA_REPORT_AGENT_LOG_DIR`.

Automatic delegation to a separate CLI requires
`SPECTRA_REPORT_AGENT_MODE=cli` and an explicit
`SPECTRA_AGENT_RUNNER_CONFIG`. See [the agent guide](internal_agent_guide.md#connect-an-approved-cli)
for the settings. Select one of the nine types in the catalog according to your
built data. Confirm the result through that report's prerequisites and
verification procedure, source comparison, and independent review.

**Separate path for a data-only draft.** Unlike the complete report procedure
above, this command uses `--no-llm` to inspect the data before writing the
narrative. Check the selected generator's current `--help` before running it.
For the meeting report generator, use the following example.

```bash
"$PY" -B scripts/capability/answer/reports/generate_meeting_report.py \
  'RAN1#115' --no-llm \
  --output-dir logs/capability/answer/reports/first_report_data
```

**Check the draft.** The command writes `meeting_report_RAN1_115.md`.
With `--no-llm`, this generator also skips the final narrative check. Read the
file as a data draft. BW/SCS and modulation reports skip intermediate position
JSON decisions in this mode as well. Record dependent empty results,
convergence assessments, and recommendations as incomplete.

**Check the completed report.** Once all pending judgments have been supplied,
check the generator's final validation. Compare source and evidence, check
incomplete markers, and arrange independent review. Run
`validate_block_report.py` against the actual database for a block report. For
report types without a dedicated validator, record the scope of the independent
review and the final file SHA.

## 9. Troubleshoot

| Symptom | Check and next action |
|---|---|
| Python or package import error | Check that `PY` points to the installed virtual environment and run the package check in the installation guide |
| `MissingCredential` | Check `NEO4J_PASSWORD` in the working source directory's `.env` or environment. A smoke run uses its own `source/.env`. Never copy the password into packs, logs, or questions |
| Neo4j `authentication failure` | Verify that the credentials match the target DB. **Use the run's `source/.env` for smoke** and the work source root settings for a work DB. Previous environment variables can take precedence, so recheck using the feature run procedure in §5.1 of the installation guide |
| KG connection fails or meetings are empty | Check the selected WG, ports, service, and completed stages. Identify the target before resetting or rebuilding anything |
| Collection missing or has zero points | Check the build scope and vector stage, and confirm that the collection is connected to the intended local embedding model |
| Model file or hash mismatch | Restore the pinned model using the download and verification instructions in the installation guide. Keep embeddings from different models separate |
| Zero hits or text `MISS` | Verify the actual collection, edition, specification filter, and search query. Preserve the failure record. A miss alone is not evidence that a standard is absent |
| The task pack already exists | Use a new ID and output. If only execution failed, hand off the existing `task.md` |
| Waiting for a judgment or exit code 4 | For a report, write `response.json` for the generated request and rerun the same generator. For maintenance or condition diagnosis, write the stage response and submit it to the same workflow with `--resume --response` |
| Automatic delegation to a separate CLI failed | To continue in the current conversation, give it the prepared `task.md`. If that file does not exist, prepare the pack in [§4](#4-create-the-first-question-file-and-task-pack). To keep using automated delegation, follow [separate CLI checks](internal_install_guide.md#agent-connection-recovery) |
| Company certificate error | Apply the standard CA environment variables in the installation guide. Leave certificate validation enabled |
| Answer or plan audit fails, or `PENDING` remains in the body | Read the evidence record, judgments, and sources for the failed check and regenerate from that stage. Keep the gates, question, and thresholds unchanged |
| `deferredIds` in role loading output | See undecided agenda candidates in the [ontology guide](internal_ontology_guide.md). Source evidence stays in `role_agenda_evidence.jsonld`. When the actual target is available, regenerate and reload the role data to evaluate again |
| Body and hash disagree | Check for manual modifications after hashing. Follow the regeneration, review, and final hashing procedure from the rules |

When reporting a problem, include the task ID, selected WG and meeting scope,
command, exit code, redacted error, and actual artifact paths. Distinguish work
that downloads materials or modifies databases from routine search and answers.

<a id="10-자신의-pc에서-사용-인수하기"></a>
## 10. Verify use on your own PC

Check and record the following results on your own PC and selected data scope.

1. Build gates, CQs, and actual KG queries match the selection.
2. You searched the VDB with the pinned local model and retrieved full text.
3. You audited and independently reviewed the first answer and ran the audit
   again after recording its hash.
4. If using feature planning or reports, you checked the required data layers
   and feature-specific validation.

Static checks and synthetic fixture tests confirm how the distribution handles
inputs. Complete a build and verify the feature on the real PC with the runs
above. See [deployment readiness](internal_deployment_readiness.md) for previous
verification and the checks for full WG builds, the company network, and
Windows/WSL2 installation. Interpret each result against its actual input
selection and model revision. Search results and point counts may change as
those conditions change.

Follow the appropriate guide for subsequent changes. See
[meeting and specification updates](internal_update_guide.md),
[ontology extensions](internal_ontology_guide.md), and
[local embedding model comparison and switching](internal_embedding_guide.md).
The [operations rulebook](spectra_operations_rulebook.md) defines shared
operating rules.
