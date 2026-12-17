#!/usr/bin/env python3
"""probe_entity_partitions.py — 선택 WG의 ran{N}_* 컬렉션에서 entity 식별 필드 조회.

Spec: scripts/capability/answer/answer_pipeline/system_prompt.md §0.0 rule3 (질문유형별 파티션 스코프)
Ontology: n/a (corpus 적재 현황 점검 도구)
기존 배경 기록: CP_SW_003의 단일 CR 파티션 조회로 TDoc 부재를 단정하던 패턴을 줄이려 도입했다.
현재 구현은 컬렉션 목록 중 ran{wg}_ 접두사만 선택하고 _MATCH_KEYS의 네 payload 필드를
정확 매칭한다. 첫 적중 키의 첫 페이지(기본 최대 50건)에서 멈추며 건수는 총계가 아니다.
적중 없이 조회가 실패하거나 컬렉션이 없으면 INCONCLUSIVE다. 모두 0건이어도 다른 WG,
접두사·필드·식별 표현이나 전체 문서의 부재를 확인한 것은 아니다. JSON의 기존 verdict
이름 ABSENT-ALL-PARTITIONS는 호환을 위해 유지하며 이 조회 범위 안에서 해석한다.
사용:
    python3 probe_entity_partitions.py --wg 5 --id R5-253194
    python3 probe_entity_partitions.py --wg 5 --id R5-253194 --json    # 기계 판독(retrieval_log 첨부용)
    python3 probe_entity_partitions.py --id R5-253194                  # --wg 생략 시 id 접두사(R5-)로 WG 추론
LLM 호출: 0건 (Qdrant scroll HTTP API only, 임베딩도 안 함 — payload 필터 조회).
"""
from __future__ import annotations

__version__ = "1.0.1"

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "common"))
from common.http_json import post_json  # noqa: E402
from common.payload_text import first_text_field  # noqa: E402

QDRANT = "http://localhost:6333"
# entity 종류별 후보 payload 키 (tdocNumber 우선, CR/spec 보조)
_MATCH_KEYS = ["tdocNumber", "crNumber", "specNumber", "sectionId"]
# RAN TDoc 번호 접두사 → WG 번호. 다른 TSG의 같은 숫자를 RAN으로 변환하지 않는다.
_PREFIX_WG = {"R1": 1, "R2": 2, "R3": 3, "R4": 4, "R5": 5}


def _post(path: str, body: dict, timeout: float = 15.0) -> dict:
    return post_json(QDRANT + path, body, timeout=timeout)


def _get(path: str, timeout: float = 15.0) -> dict:
    with urllib.request.urlopen(QDRANT + path, timeout=timeout) as r:
        return json.loads(r.read().decode())


def list_wg_collections(wg: int) -> list[str]:
    """ran{wg}_ 로 시작하는 모든 컬렉션 (동적 — 새 파티션 자동 포함)."""
    if type(wg) is not int or wg not in range(1, 6):
        raise ValueError("wg must select RAN1 through RAN5")
    data = _get("/collections")
    names = [c["name"] for c in data.get("result", {}).get("collections", [])]
    return sorted(n for n in names if n.startswith(f"ran{wg}_"))


def probe_collection(collection: str, entity_id: str, sample: int = 50) -> dict:
    """한 컬렉션에서 entity_id 를 후보 키 전부로 조회. {key: count, snippet, errors} 반환.

    없는 payload 키로 거른 scroll 은 Qdrant 가 빈 결과로 답한다. 연결·컬렉션 오류와
    깨진 응답은 조회 실패다. 그 실패를 0건으로 접으면 부재 판정의 근거가 되므로
    키별로 errors 에 남기고, 어느 키에서도 찾지 못했는데 실패가 있으면 그 컬렉션은 판정 불가다.
    """
    if type(sample) is not int or sample <= 0:
        raise ValueError("sample must be a positive integer")
    if not isinstance(entity_id, str) or not entity_id.strip():
        raise ValueError("entity_id must be a nonempty string")
    hit_key = None
    count = 0
    snippet = ""
    errors = []
    for key in _MATCH_KEYS:
        try:
            res = _post(
                f"/collections/{collection}/points/scroll",
                {"limit": sample, "with_payload": True, "with_vector": False,
                 "filter": {"must": [{"key": key, "match": {"value": entity_id}}]}},
            )
            pts = res["result"]["points"]
            if not isinstance(pts, list) or any(
                not isinstance(p, dict) or not isinstance(p.get("payload"), dict)
                for p in pts
            ):
                raise ValueError("Invalid points response or payload")
        except Exception as e:
            errors.append({"key": key, "error": f"{type(e).__name__}: {e}"[:200]})
            continue
        if pts:
            hit_key = key
            count = len(pts)
            pl = pts[0]["payload"]
            txt = first_text_field(pl, ("content", "text", "bodySnippet"))
            snippet = txt[:160].replace("\n", " ")
            break
    return {"collection": collection, "matched_key": hit_key, "count": count,
            "capped": count >= sample, "snippet": snippet, "errors": errors}


def probe(entity_id: str, wg: int | None) -> dict:
    if not isinstance(entity_id, str) or not entity_id.strip():
        raise ValueError("entity_id must be a nonempty string")
    if wg is None:
        m = re.match(r"(R[1-5])-", entity_id)
        wg = _PREFIX_WG.get(m.group(1)) if m else None
        if wg is None:
            raise SystemExit(f"--wg 추론 실패 (id={entity_id}); --wg 명시 필요")
    if type(wg) is not int or wg not in range(1, 6):
        raise ValueError("wg must select RAN1 through RAN5")
    collections = list_wg_collections(wg)
    results = [probe_collection(c, entity_id) for c in collections]
    present = [r for r in results if r["count"] > 0]
    # 찾지 못했는데 조회가 실패한 컬렉션은 부재가 아니라 판정 불가다.
    errored = [r for r in results if r["count"] == 0 and r["errors"]]
    if present:
        verdict = "RETRIEVABLE"
    elif errored or not collections:
        verdict = "INCONCLUSIVE"
    else:
        verdict = "ABSENT-ALL-PARTITIONS"
    return {
        "entity_id": entity_id,
        "wg": wg,
        "collections_probed": len(collections),
        "present_in": [r["collection"] for r in present],
        "absent_from": [r["collection"] for r in results if r["count"] == 0 and not r["errors"]],
        "errored": [r["collection"] for r in errored],
        "verdict": verdict,
        "details": results,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="선택 WG 컬렉션의 entity 식별 필드 조회")
    ap.add_argument("--id", required=True, help="TDoc·CR·규격 번호 또는 sectionId (예: R5-253194, 38.214)")
    ap.add_argument("--wg", type=int, choices=range(1, 6), help="WG 번호 1~5 (생략 시 id 접두사로 추론)")
    ap.add_argument("--json", action="store_true", help="JSON 출력 (retrieval_log 첨부용)")
    args = ap.parse_args()

    out = probe(args.id, args.wg)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    print("=" * 70)
    print(f"WG 파티션 probe — {out['entity_id']}  (WG RAN{out['wg']}, {out['collections_probed']} 컬렉션)")
    print(f"조회 범위: ran{out['wg']}_*; payload keys=" + ", ".join(_MATCH_KEYS))
    print("=" * 70)
    for r in out["details"]:
        mark = "✅" if r["count"] > 0 else "·"
        cap = "+" if r["capped"] else ""
        key = f" [{r['matched_key']}]" if r["matched_key"] else ""
        print(f"  {mark} {r['collection']:<28} {r['count']}{cap} chunk{key}")
        if r["snippet"]:
            print(f"       ↳ {r['snippet']}")
        for e in r["errors"]:
            print(f"       ✗ 조회 실패 [{e['key']}] {e['error']}")
    print("-" * 70)
    print(f"verdict: {out['verdict']}  |  present_in={out['present_in']}")
    if out["verdict"] == "ABSENT-ALL-PARTITIONS":
        print("  ⚠️ 위 WG 컬렉션·식별 필드에서 0건 — 전체 코퍼스의 부재를 증명하지 않는다.")
    elif out["verdict"] == "INCONCLUSIVE":
        why = f"조회 실패 {out['errored']}" if out["errored"] else "조회할 컬렉션 0개"
        print(f"  ⚠️ 판정 불가({why}) — 'corpus 부재' 단정 금지. 실패를 고친 뒤 다시 조회할 것.")
    else:
        print("  ⚠️ 'retrieve 불가' 단정 금지 — 위 present_in 파티션에서 조회 가능.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
