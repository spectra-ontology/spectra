# Phase 6 Step 2 — Load Qdrant

**English** · [한국어](../../../../../../tsg/RAN/formal/RAN1/phase-6/step2_loading.md)

## Overview

Embed the parsed chunks and load them into Qdrant.

## Add metadata

### Purpose

- Add metadata from the Neo4j knowledge graph to chunks.json.
- Populate source, release, agendaItem, title, and type.

### Command

```bash
python3 scripts/tsg/RAN/formal/RAN1/phase-6/metadata/01_enrich_metadata.py
```

### Results

The earlier metadata enrichment run recorded the following in `vectordb/parsed/tdocs/RAN1/metadata_enrich_report.json`. The [overview](README.md#most-recent-recorded-state) gives the later build and comparison totals.

| Item | Value |
|------|-------|
| Input files | 116,102 |
| Files updated with metadata | 36,919 |
| Files with complete metadata already present | 79,157 |
| Files not found in Neo4j | 26 |

A read-only comparison of the 119,377 TDocs in `ran1_tdoc_chunks` at the time found values in source for 99.2% (981 empty), release for 70.9% (34,746 empty), agendaItem for 100% after rounding (three empty), and type for 100%. The [overview](README.md#most-recent-recorded-state) gives the later totals separately.

---

## Embeddings

### Configuration

| Item | Value |
|------|-------|
| Model | BAAI/bge-m3 (GPU on this host) |
| Dimensions | 1024 |
| Input limit | 8,192 tokens. The loader truncates longer chunks before loading and reports the number truncated |
| Load batch | 128 chunks (GPU microbatch of 4) |

> The pause after each batch equals its embedding time multiplied by the rest ratio. The default is 0 on CPU and 0.5 on CUDA. Set `SPECTRA_GPU_REST` to adjust it. Estimate file I/O and uploads separately.

`scripts/common/common/embedding_registry.py` specifies the model, dimensions, and input limit per collection. The loader reads those settings. Embeddings run locally without an external per-token embedding charge.

---

## Load Qdrant

### Command

```bash
python3 scripts/tsg/RAN/formal/RAN1/phase-6/qdrant/02_load_qdrant.py --recreate
```

### Collection configuration

| Item | Value |
|------|-------|
| Collection | ran1_tdoc_chunks |
| Dimensions | 1024 |
| Distance | Cosine |

### Indexed fields

- tdocNumber (keyword)
- meetingId (keyword)
- type (keyword)
- chunkId (keyword)
- sectionTitle (keyword)
- release (keyword)
- agendaItem (keyword)
- source (keyword, array)

### Results

The [overview](README.md#most-recent-recorded-state) records the point count from an earlier collection comparison. After rerunning the load, check the load log and query the collection.

The original load used remote 1536-dimensional embeddings. Later build records cover the collection after re-embedding with the local bge-m3 model.

### Options

| Option | Behavior |
|--------|----------|
| `--recreate` | Replace the generation. With the same vector settings, upsert first and then remove points outside the current set of IDs. With different settings, load a staging collection, check its count, and move it to the original name |
| None | Upsert all input without replacing the collection |
| `--resume` | Skip existing point IDs |
| `--meetings RAN1#124b,...` | Load chunks for the selected meetings only. Phase 10 uses this option |
| `--tdocs R1-2503343,...` | Read JSON from the selected TDoc folders and upsert those chunks only |

Loading without `--recreate` overwrites only points with matching IDs. If reparsing produces fewer chunks for a TDoc, the previous points for removed chunks remain. First compare the rechunked output in a new trial collection as described below. If you need a full replacement, confirm the existing collection backup and all inputs before using `--recreate`.

`--recreate` targets all meetings. Selecting `--chunk-type header/body` limits the replacement to that type and requires the same vector settings. If a load with unchanged settings fails in the middle, successful upserts and remaining old points coexist. Check the input and rerun the same command. If the move from staging to the original name fails after it starts, the staging collection is retained for recovery.

Use `--tdocs` separately from `--recreate`, `--resume`, `--meetings`, and `--chunk-type header/body`. A bulk load must accept at least one chunk with text to succeed. Specifying no matching meetings returns exit code 2. A targeted TDoc load fails before writing if a requested document or its output file is missing, or the selected document has no chunk with text. If ownership rules assign all valid chunks to a different meeting, the loader records the skip count and keeps existing points.

### Compare rechunked output in a new collection

`--tdocs` selects by the TDoc number on each folder before reading any JSON. If multiple meetings contain the same number, the normal meeting ownership rules apply. A corrupt JSON file for a requested TDoc fails before database writes.

Follow the [embedding registration guide](../../../../../common/process/internal_embedding_guide.md#3-%EC%B6%94%EA%B0%80-%EB%AA%A8%EB%8D%B8%EA%B3%BC-%EC%BB%AC%EB%A0%89%EC%85%98-%EB%93%B1%EB%A1%9D) to prepare a profile with a new encoder key and `ran1_tdoc_trial_chunks`. When comparing only chunking with the same model, give the new key the current model name, pinned commit, dimensions, and token limit. Replace the profile path and TDoc number below with your actual values, and make sure the trial collection name is unused in Qdrant. Set `PY` to the absolute path of your installed Python.

```bash
SPECTRA_EMBEDDING_CONFIG="$PWD/logs/common/embeddings/tdoc-trial-profile.json" \
  "$PY" -B scripts/tsg/RAN/formal/RAN1/phase-6/qdrant/02_load_qdrant.py \
  --collection ran1_tdoc_trial_chunks --tdocs R1-2503343
```

Compare the trial collection's chunk IDs, text, retrieval results, and links to the knowledge graph. A one-document collection supports a comparison for that document alone. To move searches to a new collection, load and validate all material you need and retain the old collection and settings before switching. The above command leaves the old collection's points and the search configuration unchanged.

---

## Point ID generation

```python
def generate_point_id(tdoc_number: str, chunk_index: int) -> int:
    id_str = f"{tdoc_number}_{chunk_index}"
    hash_obj = hashlib.md5(id_str.encode())
    return int(hash_obj.hexdigest()[:16], 16)
```

---

## Update metadata

Update metadata on existing points without re-embedding.

```bash
python3 scripts/tsg/RAN/formal/RAN1/phase-6/qdrant/03_update_metadata.py
```

Run this after refreshing metadata enrichment. It rewrites source, release, agendaItem, title, and type with the metadata in `chunks.json`.

---

## Script layout

```
scripts/tsg/RAN/formal/RAN1/phase-6/
├── metadata/
│   └── 01_enrich_metadata.py     # Add metadata
└── qdrant/
    ├── 02_load_qdrant.py         # Load Qdrant
    └── 03_update_metadata.py     # Update metadata
```

---

## Related pages

- [Overview](README.md)
- [Step 1 — Parsing](step1_parsing.md)
- [Step 3 — Validation](step3_validation.md)
