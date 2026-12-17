# Phase 6 Step 2 — Load Qdrant

**English** · [한국어](../../../../../../tsg/RAN/formal/RAN2/phase-6/step2_loading.md)

## Overview

Enrich parsed chunks with Neo4j metadata, generate embeddings with a local encoder, and load Qdrant.

## Add metadata

The enrichment tool reads TDoc metadata from RAN2's Neo4j on Bolt port 7688 and adds it to `chunks.json`. If set, `NEO4J_URI` supplies the address.

```bash
python3 scripts/tsg/RAN/formal/RAN2/phase-6/metadata/01_enrich_metadata.py
```

The latest available enrichment record, `vectordb/parsed/tdocs/RAN2/metadata_enrich_report.json`, describes the initial load. It excludes three meetings added through Phase 10.

| Item | Count |
|------|-----|
| Target files | 116,114 |
| Newly enriched | 23,889 |
| Already complete | 88,859 |
| Not found in Neo4j | 3,366, mainly RAN2#101bis and #131bis |

---

## Embed and load Qdrant

```bash
python3 scripts/tsg/RAN/formal/RAN2/phase-6/qdrant/02_load_qdrant.py --collection ran2_tdoc_chunks --recreate
```

The [Step 3 metadata filter check](step3_validation.md#level-3--metadata-filters) records the collection's point count at the time of execution under `coverage.total_documents` in `logs/tsg/RAN/formal/RAN2/phase-6/level3_filter_validation.json`. Check the run timestamp with the result.

### Settings

| Item | Value |
|------|-----|
| Embedding model | BAAI/bge-m3 (GPU on the recorded host) |
| Vector dimensions | 1024 |
| Load batch | 128 chunks, with a GPU microbatch of 4 |
| Input limit | 8,192 tokens. The loader truncates longer chunks just before loading and reports the number truncated. |
| Collection | ran2_tdoc_chunks (Cosine distance) |

> The pause after each batch equals its embedding time multiplied by the rest ratio. The default is 0 on CPU and 0.5 on CUDA. Set `SPECTRA_GPU_REST` to adjust it. Estimate file I/O and uploads separately.

### Indexes

KEYWORD indexes support metadata filtering:
- tdocNumber, meetingId, type, sectionTitle, release, agendaItem, chunkId, source

---

## Load selected TDocs and compare new chunking

`--tdocs` selects by the directory's TDoc number before opening any JSON, so unrelated JSON files remain unopened. For a number found at several meetings, the loader follows the existing ownership rule. Corrupt selected JSON, missing documents, or missing outputs cause failure before database writes. If the selected inputs have no chunks or all text is blank, the loader fails before creating model or database objects. Valid input excluded entirely by the declared owner-meeting rules is reported as a normal skip.

Selective loading upserts existing IDs. Earlier points for chunks removed by rechunking remain in the collection. Compare the output in a fresh trial collection first. Use `--tdocs` separately from `--recreate`, `--resume`, `--meetings`, and `--chunk-type`.

Follow [embedding registration](../../../../../common/process/internal_embedding_guide.md#3-%EC%B6%94%EA%B0%80-%EB%AA%A8%EB%8D%B8%EA%B3%BC-%EC%BB%AC%EB%A0%89%EC%85%98-%EB%93%B1%EB%A1%9D) to prepare a profile with a new encoder key and `ran2_tdoc_trial_chunks`. To compare chunking while keeping the model fixed, declare the same model name, pinned commit, dimensions, and token limit for the new key. Replace the example profile path and TDoc number with the ones you prepared. Check that the trial collection name is unused in Qdrant. Set `PY` to the absolute path of your installed Python.

```bash
SPECTRA_EMBEDDING_CONFIG="$PWD/logs/common/embeddings/tdoc-trial-profile.json" \
  "$PY" -B scripts/tsg/RAN/formal/RAN2/phase-6/qdrant/02_load_qdrant.py \
  --collection ran2_tdoc_trial_chunks --tdocs R2-2500001
```

Compare chunk IDs, text, retrieval results, and KG links in the trial collection. A single-document collection is for comparing that document. To move a search path, load and validate the complete scope you need, then preserve the existing collection and settings while making the change. The command leaves earlier points in the original collection and does not switch search routing.

## Infrastructure

| Service | Port | Container | Storage |
|--------|------|---------|---------|
| Qdrant | 6333 | qdrant | Docker named volume declared in `scripts/common/infra/qdrant/docker-compose.yml` |
| Neo4j RAN2 | 7688 (Bolt), 7475 (HTTP) | neo4j-tdoc-ran2 | Existing persistent storage path |
