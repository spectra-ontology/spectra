# SPECTRA — Connecting Standards Material to Working Knowledge

**English** · [한국어](../../../common/process/internal_project_overview.md)

*An engineering knowledge base connecting source standards, decisions, and technical discussions*

SPECTRA is **a project for interpreting 3GPP standards with source evidence and applying them to feature implementation and technical analysis**.
It connects meeting contributions and decisions, technical specifications, change requests, technical reports, and email.
It uses these materials to produce answers, feature plans, and analysis reports, while recording the sources behind each judgment.

<a id="project-acknowledgments"></a>

The [spectra-ontology](https://github.com/spectra-ontology) organization owns this GitHub repository.
[@shychoi10](https://github.com/shychoi10), a Staff Engineer in Samsung Electronics’ System LSI Business, is the SPECTRA project owner and maintainer.
SPECTRA was developed with support from Samsung Electronics.

Understanding a feature requires examining its operating conditions, the history of proposals and decisions, requirements across layers, and changes between versions.
SPECTRA lets you explore the connections between **specified behavior, the context of decisions, and the items that implementation requires you to verify**.

Each user develops their own material scope, ontology, retrieval, and analysis capabilities on this foundation.
The supplied question answering, feature planning, and reporting workflows are **three implementation examples built on the shared knowledge base**.
Full working builds incorporate new meetings through Phase 10 and TS, CR, and TR versions through Phase 11.
Environments built from a small selection of materials use the [source-specific addition procedures](internal_update_guide.md#1-confirm-the-target-and-prerequisites).
You can connect properties and relationships needed for your work, and new analyses and skills, to the same provenance and verification structure.

![SPECTRA architecture connecting official documents and email through relationship and semantic search for standards question answering, feature implementation planning, and meeting and technical analysis](../../../common/process/assets/project-overview/standards-knowledge.en.svg)

*Figure 1. Relationship and semantic search are combined while retaining the provenance of official documents and email. The three activities on the right are implementation examples using the same foundation.*

## Three Implementation Examples Using the Same Knowledge Base

| Activity | What it examines | Deliverables |
|---|---|---|
| **Standards question answering** | Operating conditions, exceptions, parameters, related specifications, and versions | Answers citing specifications and clauses, with retrieval and verification records |
| **Feature implementation planning** | Requirements across layers, UE and network roles, message flows, and the impact of specification changes | Role-specific requirements maps, planning documents, and evidence for each claim |
| **Meeting and technical analysis** | Meeting decisions, organizational contributions and proposals, technical trends, and specification changes | Reports such as meeting analyses, briefings, and change impact assessments |

Feature planning starts by **finding the specifications and clauses to examine for a feature keyword**.
It organizes requirements by UE and network role, connecting messages exchanged between layers with required inputs and prerequisites.
Combining these results with internal module, ownership, and code information supplied by the user supports product-specific impact assessment.

Reports organize the same evidence around the reader's work. Standards representatives examine meeting decisions and the course of discussion, implementers examine relevant clauses and change impact, and technology planners examine activities and trends across meetings.

<a id="구축한-범위-ran1ran5를-잇는-표준-지식"></a>

## Supported Scope: Standards Knowledge Across RAN1–RAN5

The current focus is the **five working groups (WGs) of 3GPP TSG RAN**.
The materials span the physical layer, protocols, radio network interfaces, RF and radio resource management, and UE conformance testing.

| Scope | Technical area |
|---|---|
| **RAN1** | Physical layer, physical channels, and signal processing |
| **RAN2** | Radio protocols and procedures, including RRC, MAC, RLC, and PDCP |
| **RAN3** | Radio network architecture and interfaces and signaling between nodes |
| **RAN4** | RF performance and radio resource management (RRM) requirements |
| **RAN5** | UE conformance testing and test procedures |

The materials comprise **contributions (TDocs), decisions in final meeting reports, technical specifications (TS), change requests (CR), technical reports (TR), and email**.
Relationships extend from meetings, agenda items, and submitting organizations to documents and decisions, and from specification versions, clauses, and references to change requests.
The scope of an actual search or analysis is stated in terms of the WGs, meetings, and specification versions used for that task.

**The development environment's build records also include email.** For RAN1–RAN5, these cover messages and threads normalized from mailing list material, the Neo4j email graph and document links, and body chunks in 1024-dimensional Qdrant collections using local `BAAI/bge-m3` embeddings.
TSG_RAN email is managed as collection-stage material; the TSG_RAN KG and Vector DB build path supplied in the distribution targets TRs.

See the [TDoc build guide](../../tsg/RAN/formal/RAN1/phase-6/README.md),
[email collection and normalization guide](../../tsg/RAN/email/RAN1/phase-0/README.md), and
[local email embedding guide](../../tsg/RAN/email/RAN1/phase-2/README.md) for the inputs, processing, and verification conditions at each stage.
Documents containing existing measurements record their particular inputs and measurement time.
On each PC, define the build scope through the collection lists and source-specific selection conditions in the
[installation guide](internal_install_guide.md#52-select-the-data-for-your-work), and verify it against the materials actually downloaded and loaded.

## Define a Scope for Your Work with an Agent

After the smoke test, ask Claude Code or Codex your [first question](internal_user_manual.md#first-question).
Check which parts the current data covers and what else you need. For example, select one specification
release to check a clause or one meeting's contributions to study the proposals. Either selection gives you a working graph and vector index.

On a [personal PC](internal_install_guide.md#installation-target), leave resources for other work.
On a server, use the isolated environment and limits assigned by the operator. Measure the time and resources
your selection uses before deciding how much to add.

Begin with the [agent workflow guide](internal_agent_workflow.md) to establish the objective and scope, then continue with preparation and building in the
[installation guide](internal_install_guide.md) and representative capability checks in the [user manual](internal_user_manual.md).
When adjusting the scope during use, check the current build state and required inputs, and retain the retrieval and verification procedures for each capability.

Personalization starts with your working question and the evidence it requires. Choose the following path according to what you want to change.

| What you want to change | Next step |
|---|---|
| New meetings or specification versions | Update the materials and search results through the [update procedure](internal_update_guide.md) |
| Terms and synonyms of interest | Declare them in the [manual configuration](../../reference/ontology/config/README.md) and regenerate the dictionaries |
| New properties or connections | Connect meaning, extraction, loading, and verification through [ontology extension](internal_ontology_guide.md) |
| A different local embedding model | Compare and migrate using a separate collection, following the [embedding guide](internal_embedding_guide.md) |
| Your own analysis or skill | Define inputs, results, and completion conditions in [agent workflow guide §7](internal_agent_workflow.md#7-develop-your-own-features-from-the-provided-examples) |

For a topic of interest such as CA, first establish with the AI **what that term means in your work and what result you want**.
Connect the necessary meetings, specifications, change requests, and email with the relevant WGs, periods, and versions, then select the minimum scope needed for a first result.
Scope changes among registered RAN WGs use the existing configuration and collection lists.
Adding a new WG, TSG, or source type extends the common pipeline by connecting partition registration, a collector, a parser, schema, loading, retrieval, and verification.
Follow the [agent workflow guide](internal_agent_workflow.md#7-develop-your-own-features-from-the-provided-examples) for concrete conversation examples and the development sequence.

## A Design That Turns Connected Materials into Working Knowledge

**Retrieve relationships and source text together.** The ontology defines the types and relationships of meetings, documents, clauses, and technical elements.
The Neo4j knowledge graph (KG) stores entities extracted from the sources and the connections between them.
The local embedding model `bge-m3` converts source passages and questions into numerical vectors.
Qdrant stores these vectors and retrieves source passages with similar meaning.
The approved agent joins both kinds of search results through document and clause identifiers, checking locations, versions, and relationships.

**Connect the technical elements that make up a feature.** Specification clauses are linked to RRC parameters, UE capabilities, procedures, performance requirements, and conformance test items.
Composition relationships that have passed source review are grouped as evidence for a Feature.
Domain terms, synonyms, and the feature catalog align expressions and define the exploration scope.
For questions spanning layers, retrieval expands to the relevant WGs and specifications to gather requirements.

**Preserve the roles of official evidence and discussion context.** Official documents retain their knowledge structure, while email retains its message and thread structure; the two are linked through related document information.
Normative requirements are checked in the applicable specification, meeting decisions in meeting reports, and proposal background and discussion in contributions and email.
Email link status and provenance are reviewed alongside them.

**Trace the evidence behind changes and results.** Update paths incorporate new meeting materials and TS, CR, and TR versions into the existing graph and retrieval data.
Results state the applicable versions and source evidence, while retrieval, citation, and inspection records are retained.
This allows review from source material through search results and interpretation to the final deliverable.

## Capabilities Supporting Answer and Planning Quality

Using the same knowledge base, the workflows **find and read evidence, check conditions and versions, write results, and verify them through audits and independent review**.
The body retrieval stage fetches the corresponding source text through search result identifiers.
Beyond citing a retrieved sentence, review examines the conditions under which it applies and how it supports the final judgment.

| Capability | Actual behavior | What the user can inspect |
|---|---|---|
| Citation and source tracing for answers | Compare citations against the body text actually retrieved and the evidence record for each claim | Which source passages support each explanation |
| Review records for retrieved text | Check whether normative sentences in text registered in the evidence record are used in the result or have a recorded reason for separate review | Evidence that related prerequisites and exceptions were considered |
| Preservation of applicability conditions in plans | Retrieve parent conditions from the normative condition tree and compare the evidence record with contiguous source text | Applicability conditions governing subordinate behavior |
| Additional retrieval of constraints and definitions | Retrieve parameter ranges and definition locations during planning and inspect the results before synthesis | Ranges and definitions needed for implementation and remaining gaps |
| Version-specific maintenance of existing results | Compare the requirements in OLD and NEW source versions with the claims in the existing answer, reviewing content that remains valid and candidate revisions | Explanations to retain or revise and their version-specific evidence |
| Condition diagnosis and follow-up writing | Compare how conditions are conveyed in the source, the context actually supplied, and the answer; when needed, identify source text to reread or supply text within the additional-body character limit for one rewrite | Where a condition was lost, the selected action, and the follow-up result |
| Binding reviewed versions to the final result | Check versions, chunks, and source locations, then record the result body's hash after review | Whether the reviewed evidence is bound to the final deliverable |

These capabilities expose evidence locations and review gaps, helping users identify where to make corrections.
Structural and string checks in scripts are combined with the agent's source interpretation and independent review.
Follow the [user manual](internal_user_manual.md#6-verify-answer-artifacts-and-completion) for the actual procedure, and the
[update guide](internal_update_guide.md#63-review-answers-and-plans-after-updating-sources) when reviewing working results after the materials change.

Maintenance and condition diagnosis turn source packets prepared by the [common runner](../../../../scripts/common/bootstrap/run_evidence_workflow.py) into staged task packs.
The agent in the current conversation writes its judgments; the runner validates inputs and results and advances to the next stage.
After recording candidates and stages for a new revision, the workflow performs the existing audit, independent review, and final hash recording.
Automatic execution through a separate CLI is also available as an option.
Request and response hashes connect the supplied source text to execution results; verification of versions and provenance in the actual DB uses retrieval records and direct source comparison.

You can extend this path for your own capabilities. For example, adding applicability conditions for internal requirements involves connecting the stage that produces values from the source, the stage that retrieves them, and the stage that uses them in results, together with their checks.
Define input units, conditions, and versions first, verify the result with one small question or feature plan, and then expand.
Maintaining the same evidence, review, and revision records for a new capability allows you to carry it forward to the next meeting or specification version.

## A Working Example: From PUSCH Resource Mapping to Implementation Review

The following example **summarizes question answering and feature planning performed against TS 38.211 v19.5.0 in the development environment**.
The question concerned PUSCH, the UE's uplink data transmission channel:

> What does physical resource mapping determine? I want to distinguish its boundaries from modulation, layer mapping, and antenna port mapping, and identify the supporting clauses and inputs needed for implementation.

Semantic search and graph queries examined **§6.3.1.6–§6.3.1.7**, which define resource mapping, together with the preceding processing stages.
The answer distinguished the production of symbol values, their assignment to layers and ports, and their placement on time and frequency resources.
Using the same version, feature planning organized **inputs and outputs, mandatory parameters, prerequisites, and observables to verify**.

![Summary of the processing boundaries and implementation review items derived by comparing source text and clauses for an actual PUSCH question](../../../common/process/assets/project-overview/evidence-workflow.en.svg)

*Figure 2. A PUSCH example using TS 38.211 v19.5.0. The upper part shows the path from question to evidence comparison and writing; the lower part presents the resulting processing boundaries and implementation review items.*

For example, resource mapping places port-specific symbols on eligible resource elements (REs) and maps virtual resource blocks (VRBs) to physical resource blocks (PRBs).
Implementation review connected allocated resources, RE conditions associated with reference signals and muting, the VRB–PRB mapping, and bandwidth part (BWP) information.
Detailed procedures delegated to other specifications were identified for additional source review, and the result body was retained together with evidence inspection and independent review records.

## Carry Results and Review Lessons Forward to the Next Task

SPECTRA uses **a procedure that reviews results from real working questions and uses the lessons to improve retrieval, rules, and code**.
It classifies the causes of discovered problems and checks other items where the same type could occur.
After an improvement, results are regenerated and related cases are checked for regressions.

![A cycle from questions and writing through evidence inspection, independent review, cause-specific improvements, regeneration, and regression checks, carrying lessons into the next task](../../../common/process/assets/project-overview/improvement-cycle.en.svg)

*Figure 3. A cycle connecting deliverable review to improvements in the knowledge base and in retrieval, writing, and verification procedures.*

This process accumulates **connected standards materials, real working questions, traceable deliverables, and repeatable retrieval and verification procedures**.
SPECTRA brings them together as a shared knowledge base for engineers interpreting standards and preparing feature implementation and technical decisions.
