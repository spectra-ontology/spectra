#!/usr/bin/env python3
"""board_semantic_probe.py — 게시판 질의의 vector similarity 조회 드라이버.

Spec: scripts/capability/answer/answer_pipeline/system_prompt.md Rule 29/30

각 probe의 컬렉션 선언을 local_encoder_for로 조회하고 embed_local에 질의 인코딩을
위임한 뒤 로컬 Qdrant HTTP query를 요청한다. 인코더 정책·모델 로딩의 구현은
scripts/common/common/embedding_registry.py에 있다. 이 모듈은 chat 합성을 하지 않는다.

한 번에 실행하는 probe마다 고유한 이름을 지정한다. 출력에는 probe 이름·질의·
컬렉션·specNumber/Release 범위와 반환 hit를 기록한다.
주 TS/TR 컬렉션은 기본으로 최신 본문을, release_filter 지정 시 해당 판본을 조회한다.
절 참조만 담긴 문장은 기본 결과에서 분리하며 include_references=true로 함께 조회할 수 있다.
점수는 소수점 네 자리로 반올림하고, text_head는 공백을 정규화한 앞 280자다.
최소 probe 수·비어 있지 않은 hit·게이트 통과·의미적 근거 지지는 검사하지 않는다.
CLI는 .env 값을 기존 환경 변수를 덮어쓰지 않고 읽으며 JSON 파일을 저장한다.

사용:
    python3 board_semantic_probe.py --probes probes.json --out retrieval_probes.json
    # probes.json = [{"name","collection","query","spec_filter"(opt),"release_filter"(opt),"top"(opt),"include_references"(opt)}, ...]
"""
from __future__ import annotations

__version__ = "1.1.4"

import argparse
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "common"))

from common.embedding_registry import embed_local, local_encoder_for  # noqa: E402
from common.http_json import post_json  # noqa: E402
from common.payload_text import first_text_field  # noqa: E402
from common.atomic_io import write_json_atomic  # noqa: E402
from common.search_evidence import candidate_limit, select_body_evidence  # noqa: E402
from common.service_endpoints import QDRANT_URL  # noqa: E402

QDRANT = QDRANT_URL


def load_env() -> None:
    env = PROJECT_ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def qpost(path: str, body: dict, timeout: float = 30.0) -> dict:
    return post_json(QDRANT + path, body, timeout=timeout)


_EMBED_CACHE: dict[tuple[str, str], list[float]] = {}


def embed(query: str, collection: str) -> list[float]:
    """컬렉션에서 선택한 인코더로 질의를 인코딩하고 (enc.key, query)로 캐시한다.

    인코더 선택과 인코딩은 registry에 위임한다. 컬렉션 이름·차원·정합성을 이
    캐시에서 별도로 확인하지 않으므로 enc.key의 공간 구분 정책에 의존한다.
    """
    enc = local_encoder_for(collection)
    key = (enc.key, query)
    if key in _EMBED_CACHE:
        return _EMBED_CACHE[key]

    vec = embed_local(enc, [query], batch_size=1, input_kind="query")[0]
    _EMBED_CACHE[key] = vec
    return vec


def search(collection: str, vec: list[float], top: int = 8, spec_filter: str | None = None,
           release_filter: str | None = None, include_references: bool = False) -> list[dict]:
    """벡터 query와 규격·판본 필터를 보내 반환 hit를 요약한다.

    점수를 네 자리로 반올림하고 공백 정규화 본문을 280자로 자른다. 반환 본문·
    식별자·점수의 근거 적합성은 판정하지 않는다.
    """
    body: dict = {"query": vec, "limit": candidate_limit(top), "with_payload": True}
    is_ts = collection.endswith('_ts_sections')
    is_tr = collection.endswith('_tr_sections')
    if not isinstance(include_references, bool):
        raise ValueError('include_references must be a boolean')
    if release_filter is not None:
        if not (is_ts or is_tr):
            raise ValueError('release_filter requires a production TS or TR section collection')
        if not isinstance(release_filter, str) or not release_filter.startswith('Rel-') or not release_filter[4:].isdigit():
            raise ValueError('release_filter must be Rel-N')
    must = []
    if spec_filter:
        must.append({"key": "trNumber" if is_tr else "specNumber", "match": {"value": spec_filter}})
    if release_filter:
        must.append({"key": "specReleases", "match": {"value": release_filter}})
    scope = {"must": must} if must else {}
    if (is_ts or is_tr) and release_filter is None:
        scope['must_not'] = [{"key": "releaseAware", "match": {"value": True}}]
    if scope:
        body['filter'] = scope
    r = qpost(f"/collections/{collection}/points/query", body)
    candidates = []
    for pt in r["result"]["points"]:
        payload = pt.get("payload", {})
        first_text_field(payload)  # Validate before adding search metadata.
        candidates.append({**payload, "_search_point_id": pt.get("id"),
                           "_search_score": pt["score"]})
    selected = select_body_evidence(candidates, include_references=include_references)[:top]
    out = []
    for pl in selected:
        text = first_text_field(pl)
        out.append({
            "pointId": pl["_search_point_id"],
            "chunkId": pl.get("chunkId"),
            "score": round(float(pl["_search_score"]), 4),
            "spec": pl.get("trNumber") if is_tr else pl.get("specNumber"),
            "evidence_kind": pl["evidence_kind"],
            "reference_targets": pl["reference_targets"],
            "section": pl.get("sectionNumber"),
            "sectionTitle": pl.get("sectionTitle"),
            "specReleases": pl.get("specReleases"),
            "isLatest": pl.get("isLatest"),
            "releaseAware": pl.get("releaseAware"),
            "sourceUnitKind": pl.get("sourceUnitKind"),
            "ieKind": (pl.get("asn1") or {}).get("ieKind") if isinstance(pl.get("asn1"), dict) else None,
            "referenceTargetSpec": pl.get("referenceTargetSpec"),
            "text_head": " ".join(text.split())[:280],
            **({'sourceFragment': pl['sourceFragment'],
                'sourceDefinition': pl.get('sourceDefinition')} if pl.get('sourceFragment') else {}),
        })
    return out


def run_probes(probes: list[dict]) -> list[dict]:
    """입력 probe별 인코딩·검색 결과를 기록한다. 조회 오류는 전파한다.

    probe 수와 hit 수의 최소 조건을 검사하거나 publication/answer 게이트를 실행하지 않는다.
    """
    # 조회 기록은 이름으로 요청과 결과를 연결하므로 검색 전에 전체 입력을 검사한다.
    names = set()
    for probe in probes:
        name = probe.get("name") if isinstance(probe, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise ValueError("각 probe에 이름(name)을 지정하세요")
        if name in names:
            raise ValueError(f"중복 probe 이름 {name!r} — 요청마다 다른 이름을 지정하세요")
        names.add(name)
    results = []
    for p in probes:
        window = candidate_limit(p.get('top', 8))
        enc = local_encoder_for(p["collection"])
        vec = embed(p["query"], p["collection"])
        release = p.get('release_filter')
        hits = search(p["collection"], vec, top=p.get("top", 8), spec_filter=p.get("spec_filter"),
                      release_filter=release, include_references=p.get("include_references", False))
        results.append({
            "name": p["name"],
            "method": f"semantic embedding ({enc.model}, vector similarity)",
            "embedding": {"encoder_key": enc.key, "model": enc.model,
                          "revision": enc.revision},
            "collection": p["collection"],
            "query": p["query"],
            "filter": {("trNumber" if p['collection'].endswith('_tr_sections') else "specNumber"):
                       p["spec_filter"]} if p.get("spec_filter") else None,
            "release_filter": release,
            "release_policy": (f'pinned:{release}' if release else
                               'latest_body' if p['collection'].endswith(('_ts_sections', '_tr_sections')) else
                               'collection_default'),
            "retrieval_policy": {"candidate_limit": window,
                                 "include_references": p.get("include_references", False)},
            "hit_count": len(hits),
            "hits": hits,
        })
        top_score = hits[0]["score"] if hits else None
        print(f"  [{p['name']}] {p['collection']} -> {len(hits)} hits, top_score={top_score}", file=sys.stderr)
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probes", required=True, help="probes JSON file")
    ap.add_argument("--out", required=True, help="output JSON file")
    args = ap.parse_args()
    load_env()
    probes = json.loads(Path(args.probes).read_text())
    # 인코더 선택·정책 검사는 registry에 위임한다.
    # 최소 probe/hit 수 조건은 이 CLI가 검사하지 않는다.
    try:
        results = run_probes(probes)
    except ValueError as exc:
        ap.error(str(exc))
    write_json_atomic(Path(args.out), results)
    print(f"wrote {len(results)} probe results -> {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
