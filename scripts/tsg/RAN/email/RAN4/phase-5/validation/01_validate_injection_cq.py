#!/usr/bin/env python3
"""01_validate_injection_cq.py — E-5 S4 주입 CQ blocking 게이트 (CQ-5.1~5.7).

Spec: docs/tsg/RAN/email/RAN4/phase-5/design-spec/anchor_injection_spec.md §11 (binding).
CQ 조건: 위 설계 §11. 검증 구조는 E-3 01_validate_hard_anchor_cq.py를 참고합니다.

원칙:
  - LLM 호출 0. 모든 verdict = 라이브 DB(Neo4j 7690 / Qdrant 6333) 실측 + 독립 재계산
    (파이프라인 in-query 필터와 분리된 Python 재적용 → 순환논증 회피).
  - 파이프라인 헬퍼(deliberation_context.py)를 importlib 로 재사용(생성기 drift 차단).
  - 100% PASS 아니면 exit 1(§11 게이트: E-6 진입 차단). 결과 = 기계판독 JSON.

각 cq_5_N() → {"actual", "expected", "pass", "detail"}.
θ·cap 은 선행 단계 실측 계약(임계값 아님) — s3_injection_manifest.json 단일 로드.
"""
from __future__ import annotations

import ast
import fcntl
import importlib.util
import json
import math
import os
import sys
import tempfile
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
sys.path.insert(0, str(PROJECT_ROOT / "scripts/common"))
from common import credentials
from common.atomic_io import publish_json_set
PIPELINE = PROJECT_ROOT / "scripts/capability/answer/answer_pipeline"
RESULTS_DIR = PROJECT_ROOT / "logs/tsg/RAN/email/RAN4/phase-5"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


os.environ["SPECTRA_EMAIL_WG"] = "4"  # per-WG 라우팅: dc 로드 전 강제(포트/컬렉션 자동 정합)
sys.path.insert(0, str(PIPELINE))
dc = _load_module("deliberation_context", PIPELINE / "deliberation_context.py")
ga = _load_module("generate_answer_gate", PIPELINE / "generate_answer.py")
from neo4j import GraphDatabase, READ_ACCESS  # noqa: E402 — path/모듈 준비 후 import

# 선행 단계 실측 계약(임계값 아님): 주입 매니페스트 + E-4 θ 매니페스트.
INJ_MANIFEST = RESULTS_DIR / "s3_injection_manifest.json"
E4_MANIFEST = PROJECT_ROOT / "logs/tsg/RAN/email/RAN4/phase-4/s3_theta_manifest.json"
_MAN = json.loads(INJ_MANIFEST.read_text(encoding="utf-8"))
_E4 = json.loads(E4_MANIFEST.read_text(encoding="utf-8"))
THETA = _MAN["hard"]["theta_approve"]           # {tdoc, resolution, section}
CHANNELS = ("tdoc", "resolution", "section")


# ---------------------------------------------------------------- 라이브 픽스처
def sample_fixtures(driver, n: int = 8) -> dict:
    """라이브 Neo4j 에서 각 hard 채널/easy 조인 대상 표본 추출(결정적 ORDER BY)."""
    with driver.session(default_access_mode=READ_ACCESS) as s:
        tdocs = [r["td"] for r in s.run(
            "MATCH (m:EmailMessage)-[a:ANCHORS]->(t:Tdoc) "
            "WHERE a.channel='tdoc' AND a.state='candidate' AND a.relevance_score>=$th "
            "RETURN DISTINCT t.tdocNumber AS td ORDER BY td LIMIT $n", th=THETA["tdoc"], n=n).data()]
        resolutions = [r["rid"] for r in s.run(
            "MATCH (m:EmailMessage)-[a:ANCHORS]->(res:Resolution) "
            "WHERE a.channel='resolution' AND a.state='candidate' AND a.relevance_score>=$th "
            "RETURN DISTINCT res.resolutionId AS rid ORDER BY rid LIMIT $n", th=THETA["resolution"], n=n).data()]
        sec_rows = s.run(
            "MATCH (m:EmailMessage)-[a:ANCHORS]->(sec:Section)-[:BELONGS_TO_SPEC]->(sp:Spec) "
            "WHERE a.channel='section' AND a.state='candidate' AND a.relevance_score>=$th "
            "RETURN DISTINCT sec.sectionId AS sid, sec.sectionNumber AS sn, sp.specNumber AS spec "
            "ORDER BY sid LIMIT $n",
            th=THETA["section"], n=n).data()
        specs = [r["spec"] for r in s.run(
            "MATCH (t:EmailThread)-[a:ANCHORS]->(sp:Spec) "
            "WHERE a.state='active' AND a.channel IS NULL "
            "RETURN DISTINCT sp.specNumber AS spec ORDER BY spec LIMIT $n", n=n).data()]
    sections, seen = [], set()
    for r in sec_rows:
        # 규격 번호는 BELONGS_TO_SPEC 의 Spec 노드에서 읽는다. sectionId 를 첫 하이픈에서 자르면 여러 부 규격(38.521-1)이 `38.521` 로 접힌다.
        spec = str(r["spec"])
        pair = (spec, str(r["sn"]))
        if pair not in seen:
            seen.add(pair)
            sections.append(pair)
    return {"tdocs": tdocs, "resolutions": resolutions, "sections": sections, "specs": specs}


def make_v3_log(sections=(), specs=(), tdocs=(), resolutions=()) -> dict:
    """D-retrieve 산물을 모사(_extract_d_entities 가 소비하는 최소 구조)."""
    by_spec = defaultdict(list)
    for sp, sn in sections:
        by_spec[sp].append({"sectionNumber": sn})
    section_enums = [{"spec": sp, "sections": arr} for sp, arr in by_spec.items()]
    section_enums += [{"spec": sp, "sections": []} for sp in specs]
    return {
        "v3_catalog_enum": {"section_enums": section_enums, "capability_enums": []},
        "_fixtures": {"tdocs": [{"tdocNumber": t} for t in tdocs],
                      "resolutions": [{"resolutionId": r} for r in resolutions]},
    }


def _qdrant_payload(cid: str):
    """독립 Qdrant scroll(파이프라인 _fetch_hard_text 와 별도 경로) → payload | None."""
    body = {"filter": {"must": [{"key": "chunkId", "match": {"value": cid}}]},
            "limit": 2, "with_payload": ["chunkId", "text"], "with_vector": False}
    req = urllib.request.Request(
        f"{dc.QDRANT}/collections/{dc.EMAIL_COLL}/points/scroll",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        result = json.loads(resp.read())["result"]
    pts = result["points"]
    if len(pts) != 1 or result.get("next_page_offset") is not None:
        return None
    payload = pts[0].get("payload")
    return payload if isinstance(payload, dict) and payload.get("chunkId") == cid else None


# ---------------------------------------------------------------- CQ-5.1
def cq_5_1(driver, v3_log, build) -> dict:
    """역추적 조인 무결성(§2·§3): reverse-join == 독립 ground-truth(초과·누락 0) ∧ 감산 전액 회계."""
    d = dc._extract_d_entities(v3_log)
    pj_hard = dc._reverse_join_hard(driver, d, THETA)
    pj_easy = dc._reverse_join_easy(driver, d["specs"])
    pipe_hard = Counter((r["chunkId"], r["d_entity"], r["channel"]) for r in pj_hard)
    pipe_easy = Counter((r["threadKey"], r["d_entity"]) for r in pj_easy)

    gt_hard, gt_easy = Counter(), Counter()
    with driver.session(default_access_mode=READ_ACCESS) as s:
        if d["tdocs"]:
            for r in s.run("MATCH (m:EmailMessage)-[a:ANCHORS]->(t:Tdoc) WHERE t.tdocNumber IN $x "
                           "RETURN a.context_chunk_id AS cid, t.tdocNumber AS de, a.channel AS ch, "
                           "a.state AS st, a.relevance_score AS rel", x=d["tdocs"]).data():
                if r["ch"] == "tdoc" and r["st"] == "candidate" and r["rel"] is not None and r["rel"] >= THETA["tdoc"]:
                    gt_hard[(r["cid"], r["de"], "tdoc")] += 1
        if d["resolutions"]:
            for r in s.run("MATCH (m:EmailMessage)-[a:ANCHORS]->(res:Resolution) WHERE res.resolutionId IN $x "
                           "RETURN a.context_chunk_id AS cid, res.resolutionId AS de, a.channel AS ch, "
                           "a.state AS st, a.relevance_score AS rel", x=d["resolutions"]).data():
                if r["ch"] == "resolution" and r["st"] == "candidate" and r["rel"] is not None and r["rel"] >= THETA["resolution"]:
                    gt_hard[(r["cid"], r["de"], "resolution")] += 1
        if d["sections"]:
            pairs = [list(p) for p in d["sections"]]
            for r in s.run("MATCH (m:EmailMessage)-[a:ANCHORS]->(sec:Section)-[:BELONGS_TO_SPEC]->(sp:Spec) "
                           "WHERE any(p IN $pairs WHERE sec.sectionNumber=p[1] AND sp.specNumber=p[0]) "
                           "RETURN a.context_chunk_id AS cid, sec.sectionId AS de, a.channel AS ch, "
                           "a.state AS st, a.relevance_score AS rel", pairs=pairs).data():
                if r["ch"] == "section" and r["st"] == "candidate" and r["rel"] is not None and r["rel"] >= THETA["section"]:
                    gt_hard[(r["cid"], r["de"], "section")] += 1
        if d["specs"]:
            for r in s.run("MATCH (t:EmailThread)-[a:ANCHORS]->(sp:Spec) WHERE sp.specNumber IN $x "
                           "RETURN t.threadKey AS tk, sp.specNumber AS de, a.state AS st, a.channel AS ch",
                           x=d["specs"]).data():
                if r["st"] == "active" and r["ch"] is None:
                    gt_easy[(r["tk"], r["de"])] += 1

    hard_match = pipe_hard == gt_hard
    easy_match = pipe_easy == gt_easy
    mh = build["_deliberation_meta"].get("hard", {})
    me = build["_deliberation_meta"].get("easy", {})
    hard_truncation = mh.get("truncation", {})
    easy_truncation = me.get("truncation", {})
    per_channel = hard_truncation.get("per_channel_truncated", {}) or {}
    per_spec = easy_truncation.get("per_spec_truncated", {}) or {}
    global_truncated = hard_truncation.get("global_truncated", 0)
    counts = [mh.get(key) for key in ("candidates_after_theta", "kept_after_topk", "injected_after_qdrant")]
    counts += [me.get(key) for key in ("candidates", "injected_after_cap")]
    counts += [global_truncated, *per_channel.values(), *per_spec.values()]
    counts_native = all(type(value) is int and value >= 0 for value in counts)
    if not counts_native:
        return {"actual": {"counts_native": False}, "expected": "회계 건수는 음이 아닌 정수",
                "pass": False, "detail": {"hard": mh, "easy": me}}
    th_trunc = sum(per_channel.values()) + global_truncated
    ez_trunc = sum(per_spec.values())
    cons = {
        "hard_reverse==candidates_after_theta": mh.get("candidates_after_theta") == len(pj_hard),
        "hard_kept==candidates-trunc": mh.get("kept_after_topk") == mh.get("candidates_after_theta", 0) - th_trunc,
        "hard_injected==kept-qdrant_missing":
            mh.get("injected_after_qdrant") == mh.get("kept_after_topk", 0) - len(mh.get("qdrant_missing_chunkIds", [])),
        "easy_reverse==candidates": me.get("candidates") == len(pj_easy),
        "easy_injected==candidates-cap_trunc": me.get("injected_after_cap") == me.get("candidates", 0) - ez_trunc,
    }
    ok = hard_match and easy_match and all(cons.values())
    return {
        "actual": {"hard_multiset_match": hard_match, "easy_multiset_match": easy_match, "conservation": cons},
        "expected": "reverse-join 다중집합 == 독립 ground-truth(초과·누락 0) ∧ 모든 감산(top-k·qdrant-miss·cap) 회계",
        "pass": ok,
        "detail": {"pipe_hard": len(pj_hard), "gt_hard": sum(gt_hard.values()),
                   "pipe_easy": len(pj_easy), "gt_easy": sum(gt_easy.values()),
                   "d_entities": {k: len(v) for k, v in d.items()},
                   "note": "필터(state·channel·relevance≥θ)를 Cypher(파이프라인) vs Python(gt) 독립 재적용"},
    }


# ---------------------------------------------------------------- CQ-5.2
def cq_5_2() -> dict:
    """θ 비하드코딩(§3.3): 주입 θ == E-4 manifest θ_approve ∧ 코드에 (0,1) float 리터럴 부재."""
    e4_ap = _E4["theta"]["approve"]
    pipe_theta = dc._load_manifest()["theta_approve"]
    def valid_theta(value):
        return value is None or (type(value) in (int, float) and math.isfinite(value))
    theta_vs_e4 = {ch: (valid_theta(THETA[ch]) and valid_theta(e4_ap[ch]["theta"])
                        and THETA[ch] == e4_ap[ch]["theta"]) for ch in CHANNELS}
    pipe_match = all(valid_theta(pipe_theta[ch]) and pipe_theta[ch] == THETA[ch] for ch in CHANNELS)

    src = (PIPELINE / "deliberation_context.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    open_interval = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float) and not isinstance(node.value, bool):
            if 0.0 < node.value < 1.0:
                open_interval.append({"value": node.value, "lineno": getattr(node, "lineno", None)})
    ast_clean = len(open_interval) == 0
    ok = all(theta_vs_e4.values()) and pipe_match and ast_clean
    return {
        "actual": {"theta_vs_e4": theta_vs_e4, "pipeline_loads_same": pipe_match,
                   "code_float_literals_in_(0,1)": open_interval},
        "expected": "θ_approve == E-4 theta.approve.<ch>.theta (전 채널) ∧ 파이프라인 동일 로드 ∧ (0,1) float 리터럴 0건",
        "pass": ok,
        "detail": {"theta_approve": THETA,
                   "note": "AST: θ 유사 리터럴(0.68/0.72/0.86 등)은 개구간 (0,1) → 검출됨; 0.0/1.0 경계는 정당(fallback·easy 상수)"},
    }


# ---------------------------------------------------------------- CQ-5.3
def cq_5_3(driver, build) -> dict:
    """규범-비규범 분리(§6.1): 주입 전건 source_tier∈{semi-official,informal}, official 0;
    hard citation = `deliberation=`(D `chunkId=` 물리 분리), easy = chunk citation 無."""
    hard = build["_deliberation_context"]
    easy = build["_deliberation_threads"]
    if not isinstance(hard, list) or not isinstance(easy, list):
        return {"actual": {"blocks": "not-list(degraded)"}, "expected": "hard/easy = list",
                "pass": False, "detail": {"hard": type(hard).__name__, "easy": type(easy).__name__}}
    bad_hard_tier = [h["deliberation_chunkId"] for h in hard if h.get("source_tier") not in ("semi-official", "informal")]
    official_hard = [h["deliberation_chunkId"] for h in hard if h.get("source_tier") == "official"]
    cite_ok = all(str(h.get("citation", "")).startswith("deliberation=") for h in hard)
    no_chunkid_scheme = all("chunkId=" not in str(h.get("citation", "")) for h in hard)
    bad_easy_tier = [e.get("threadKey") for e in easy if e.get("source_tier") not in ("semi-official", "informal")]
    easy_no_citation = all("citation" not in e for e in easy)
    with driver.session(default_access_mode=READ_ACCESS) as s:
        off_pop = s.run("MATCH ()-[a:ANCHORS]->() WHERE a.source_tier='official' RETURN count(a) AS c").single()["c"]
    ok = (not bad_hard_tier and not official_hard and cite_ok and no_chunkid_scheme
          and not bad_easy_tier and easy_no_citation and type(off_pop) is int and off_pop == 0)
    return {
        "actual": {"bad_hard_tier": bad_hard_tier, "official_hard": official_hard,
                   "hard_citation_scheme_ok": cite_ok, "no_chunkid_scheme_in_hard": no_chunkid_scheme,
                   "bad_easy_tier": bad_easy_tier, "easy_no_citation": easy_no_citation,
                   "official_anchors_population": off_pop},
        "expected": "주입 전건 semi-official/informal, official 0; hard=deliberation= 스킴; easy=citation 필드 無; 모집단 official=0",
        "pass": ok,
        "detail": {"hard_n": len(hard), "easy_n": len(easy)},
    }


# ---------------------------------------------------------------- CQ-5.4
def cq_5_4(build) -> dict:
    """grounding round-trip(§7.2·§6.3): 주입 청크를 deliberation= 로 인용 → 오탐 0;
    미주입 email chunkId 인용 → 정탐 플래그. validate_grounding(라이브 파이프라인) 사용."""
    hard = build["_deliberation_context"]
    if not isinstance(hard, list) or not hard:
        return {"actual": {"hard": "empty/degraded"}, "expected": "round-trip 대상 주입 청크 ≥1",
                "pass": False, "detail": {"reason": "주입 청크 부재 → round-trip 검증 불가"}}
    real_cid = hard[0]["deliberation_chunkId"]
    fake_cid = "deadbeefdeadbeef#deadbeefdead#9"          # 형식은 유효(email cid 패턴), 미주입
    log = {"_deliberation_context": hard, "_deliberation_threads": build["_deliberation_threads"]}
    fd, tmp_path = tempfile.mkstemp(suffix=".json", prefix="e5s4_rt_")
    os.close(fd)
    tmp = Path(tmp_path)
    try:
        tmp.write_text(json.dumps(log, ensure_ascii=False), encoding="utf-8")
        # cid 뒤 공백 → 정규식 [.._#-]+ 이 trailing 문자 흡수하지 않도록 경계 확보
        pos_ans = f"결정 근거는 숙의 청크 [deliberation={real_cid} ] 에서 확인됩니다(잠정)."
        neg_ans = f"결정 근거는 숙의 청크 [deliberation={fake_cid} ] 에서 확인됩니다(잠정)."
        pos = ga.validate_grounding(pos_ans, tmp)
        neg = ga.validate_grounding(neg_ans, tmp)
    finally:
        tmp.unlink(missing_ok=True)
    pos_missing = pos.get("missing_deliberation_ids", None)
    neg_missing = neg.get("missing_deliberation_ids", None)
    pos_ok = pos_missing == []                 # 주입 청크 인용 → 오탐 없음
    neg_ok = neg_missing == [fake_cid]          # 미주입 청크 인용 → 정탐 플래그
    ok = pos_ok and neg_ok
    return {
        "actual": {"pos_missing_deliberation_ids": pos_missing, "neg_missing_deliberation_ids": neg_missing},
        "expected": "주입 청크 인용 → missing_deliberation_ids==[]; 미주입 청크 인용 → ==[미주입 cid]",
        "pass": ok,
        "detail": {"real_cid": real_cid, "fake_cid": fake_cid,
                   "note": "validate_grounding(generate_answer.py) 라이브 호출 — deliberation= 스킴 왕복"},
    }


# ---------------------------------------------------------------- CQ-5.5
def cq_5_5(v3_log) -> dict:
    """결정성·무성절단 없음(§4·§3.4): 동일 질의 2회 → 두 블록 순서·내용 동일 ∧ 절단 건수 log 명시."""
    b1 = dc.build_deliberation_context(v3_log)
    b2 = dc.build_deliberation_context(v3_log)
    h1, h2 = b1["_deliberation_context"], b2["_deliberation_context"]
    e1, e2 = b1["_deliberation_threads"], b2["_deliberation_threads"]
    hard_list = isinstance(h1, list) and isinstance(h2, list)
    easy_list = isinstance(e1, list) and isinstance(e2, list)
    order_hard = hard_list and [h["deliberation_chunkId"] for h in h1] == [h["deliberation_chunkId"] for h in h2]
    order_easy = easy_list and [(e["threadKey"], e["d_entity"]) for e in e1] == [(e["threadKey"], e["d_entity"]) for e in e2]
    full_hard = h1 == h2
    full_easy = e1 == e2
    mh = b1["_deliberation_meta"].get("hard", {})
    me = b1["_deliberation_meta"].get("easy", {})
    trunc_logged = (
        "truncation" in mh and "per_channel_truncated" in mh.get("truncation", {})
        and "global_truncated" in mh.get("truncation", {}) and "qdrant_missing_chunkIds" in mh
        and "truncation" in me and "per_spec_truncated" in me.get("truncation", {}))
    ok = order_hard and order_easy and full_hard and full_easy and trunc_logged
    return {
        "actual": {"order_hard_identical": order_hard, "order_easy_identical": order_easy,
                   "content_hard_identical": full_hard, "content_easy_identical": full_easy,
                   "truncation_fields_present": trunc_logged},
        "expected": "2회 실행 순서·내용 완전 동일(결정성) ∧ 절단 회계 필드(per_channel/global/qdrant_missing/per_spec) 상존",
        "pass": ok,
        "detail": {"hard_n": len(h1) if hard_list else None, "easy_n": len(e1) if easy_list else None,
                   "hard_truncation": mh.get("truncation"), "easy_truncation": me.get("truncation"),
                   "qdrant_missing": mh.get("qdrant_missing_chunkIds")},
    }


# ---------------------------------------------------------------- CQ-5.6
def cq_5_6(driver, build) -> dict:
    """§0.6 real-hit(§5.4·§7.4): hard=실 Qdrant score-bearing hit(독립 재조회 text+relevance==Neo4j edge),
    easy=실 Neo4j reverse-join(threadKey 존재); docx/grep/zipfile 흔적 0."""
    hard = build["_deliberation_context"]
    easy = build["_deliberation_threads"]
    if not isinstance(hard, list) or not hard:
        return {"actual": {"hard": "empty/degraded"}, "expected": "hard real-hit ≥1",
                "pass": False, "detail": {"reason": "hard 주입 부재"}}
    real_hit, text_ok, score_ok, channel_ok = True, True, True, True
    checked = 0
    for h in hard:
        cid = h["deliberation_chunkId"]
        pl = _qdrant_payload(cid)
        checked += 1
        if pl is None:
            real_hit = False
            continue
        if not pl.get("text") or pl.get("text") != h.get("text") or pl.get("chunkId") != cid:
            text_ok = False
        if h.get("channel") not in dc.SEM_CHANNELS:
            channel_ok = False
        with driver.session(default_access_mode=READ_ACCESS) as s:
            rows = s.run("MATCH (m:EmailMessage)-[a:ANCHORS]->(x) "
                         "WHERE a.context_chunk_id=$cid AND a.channel=$ch AND a.state='candidate' "
                         "AND CASE a.channel WHEN 'section' THEN x.sectionId "
                         "WHEN 'tdoc' THEN x.tdocNumber WHEN 'resolution' THEN x.resolutionId END = $entity "
                         "RETURN a.relevance_score AS rel", cid=cid, ch=h.get("channel"), entity=h.get("d_entity")).data()
        # Nonfinite or coerced scores cannot establish a measured real hit.
        edge_scores = {round(r["rel"], 6) for r in rows
                       if type(r["rel"]) in (int, float) and math.isfinite(r["rel"])}
        score = h.get("relevance_score")
        if type(score) not in (int, float) or not math.isfinite(score) or round(score, 6) not in edge_scores:
            score_ok = False
    forbidden = ("docx", "zipfile", ".zip", "grep")
    # spec §5.4·§7.4: "손합성 흔적" = retrieval_log/provenance 기전 스코프. payload
    # text/subject(실 corpus 이메일 본문 — .zip/.docx 첨부 논의 등)는 제외(정당 내용 오탐 방지).
    machinery = []
    for h in hard:
        machinery += [str(h.get("provenance", "")), str(h.get("citation", "")), str(h.get("channel", ""))]
    for e in (easy if isinstance(easy, list) else []):
        machinery += [str(e.get("provenance", "")), str(e.get("channel", ""))]
    machinery.append(json.dumps(build["_deliberation_meta"], ensure_ascii=False))
    mach_blob = " ".join(machinery).lower()
    no_forbidden = not any(t in mach_blob for t in forbidden)
    # 투명성: payload 본문에 등장하는 금지어(실 corpus, 검사 제외 대상) 카운트
    content_blob = " ".join(f"{h.get('text', '')} {h.get('subject', '')}" for h in hard).lower()
    payload_content_hits = {t: content_blob.count(t) for t in forbidden if t in content_blob}
    method = str(build["_deliberation_meta"].get("method", ""))
    method_scorebearing = "score-bearing" in method
    easy_ok = isinstance(easy, list)
    for e in (easy if isinstance(easy, list) else []):
        with driver.session(default_access_mode=READ_ACCESS) as s:
            row = s.run("MATCH (t:EmailThread {threadKey:$tk})-[a:ANCHORS]->(sp:Spec {specNumber:$spec}) "
                        "WHERE a.state='active' AND a.channel IS NULL RETURN t.latestDate AS ld",
                        tk=e.get("threadKey"), spec=e.get("d_entity")).single()
        if row is None or str(row["ld"] or "") != str(e.get("latestDate") or "") or "neo4j-thread-tier" not in str(e.get("provenance", "")) or "citation" in e:
            easy_ok = False
    ok = (real_hit and text_ok and score_ok and channel_ok and no_forbidden
          and method_scorebearing and easy_ok)
    return {
        "actual": {"qdrant_real_hit_all": real_hit, "qdrant_text_matches_injection": text_ok,
                   "relevance_matches_neo4j_edge": score_ok, "hard_channel_in_SEM": channel_ok,
                   "no_docx_grep_zipfile_trace_in_provenance": no_forbidden,
                   "method_declares_score_bearing": method_scorebearing, "easy_neo4j_threads_valid": easy_ok},
        "expected": "hard 청크 전건 독립 Qdrant 재조회 hit(text+relevance==edge) ∧ method score-bearing 선언 ∧ "
                    "easy threadKey·Spec 앵커·latestDate 일치 ∧ provenance/method/meta 기전에 docx/grep/zipfile 흔적 0(spec §5.4·§7.4)",
        "pass": ok,
        "detail": {"hard_checked": checked, "method": method[:120],
                   "payload_content_forbidden_excluded": payload_content_hits,
                   "scope_note": "spec §5.4·§7.4: '손합성 흔적'=retrieval_log/provenance 기전 스코프; "
                                 "payload 본문(실 corpus)의 .zip/.docx 언급은 정당 → 검사 제외(오탐 방지)"},
    }


# ---------------------------------------------------------------- CQ-5.7
def cq_5_7(driver, fix) -> dict:
    """empty/degrade 안전(§1.4): 앵커 0 엔티티 → 두 블록 []; 인프라 미가용 → unavailable degrade."""
    # (A) D 엔티티 부재 → 두 블록 []
    b_empty = dc.build_deliberation_context({"v3_catalog_enum": {"section_enums": [], "capability_enums": []}})
    empty_ok = b_empty["_deliberation_context"] == [] and b_empty["_deliberation_threads"] == []
    # (B) 앵커가 없는 합성 tdocNumber → 두 블록 []
    b_noanc = dc.build_deliberation_context(make_v3_log(tdocs=["R1-0000000-NONEXIST-E5S4"]))
    noanchor_ok = b_noanc["_deliberation_context"] == [] and b_noanc["_deliberation_threads"] == []
    # (C) Neo4j 미가용(죽은 포트) → 두 블록 unavailable degrade
    fx_t = fix["tdocs"][:1]
    fx_s = fix["specs"][:1]
    orig_uri = dc.NEO4J_URI
    dc.NEO4J_URI = "bolt://localhost:9"
    try:
        b_down = dc.build_deliberation_context(make_v3_log(tdocs=fx_t, specs=fx_s))
    finally:
        dc.NEO4J_URI = orig_uri
    hb, eb = b_down["_deliberation_context"], b_down["_deliberation_threads"]
    neo4j_degrade_ok = (isinstance(hb, dict) and hb.get("status") == "unavailable"
                        and isinstance(eb, dict) and eb.get("status") == "unavailable")
    # (D) manifest 미가용 → 두 블록 unavailable degrade
    orig_man = dc._MANIFEST
    dc._MANIFEST = RESULTS_DIR / "__nonexistent_manifest_e5s4__.json"
    try:
        b_man = dc.build_deliberation_context(make_v3_log(tdocs=fx_t))
    finally:
        dc._MANIFEST = orig_man
    man_ok = (isinstance(b_man["_deliberation_context"], dict)
              and b_man["_deliberation_context"].get("status") == "unavailable"
              and isinstance(b_man["_deliberation_threads"], dict)
              and b_man["_deliberation_threads"].get("status") == "unavailable")
    ok = empty_ok and noanchor_ok and neo4j_degrade_ok and man_ok
    return {
        "actual": {"empty_D_both_[]": empty_ok, "no_anchor_both_[]": noanchor_ok,
                   "neo4j_down_both_unavailable": neo4j_degrade_ok, "manifest_missing_both_unavailable": man_ok},
        "expected": "D부재/앵커0 → 두 블록 []; Neo4j·manifest 미가용 → 두 블록 status=unavailable",
        "pass": ok,
        "detail": {"neo4j_down_meta_error": b_down["_deliberation_meta"].get("error"),
                   "manifest_down_meta_error": b_man["_deliberation_meta"].get("error")},
    }


QUESTIONS = [
    ("CQ-5.1", "역추적 조인 무결성",
     "앵커 보유 D 엔티티 표본에 대해 주입 집합이 필터(state·relevance≥θ) 만족 앵커와 정확 일치(초과·누락 0)하는가?"),
    ("CQ-5.2", "θ 비하드코딩",
     "주입 θ 값이 E-4 manifest θ_approve[channel]와 동일하고, 코드에 relevance 임계 리터럴이 부재(AST)인가?"),
    ("CQ-5.3", "규범-비규범 분리",
     "주입 청크 전건 source_tier∈{semi-official,informal}이고 official 0이며, E가 규범 인용 채널로 혼입 0인가?"),
    ("CQ-5.4", "grounding round-trip",
     "주입 청크를 deliberation= 로 인용한 답변 = hallucination 오탐 0, 미주입 email chunkId 인용 = 정탐 플래그인가?"),
    ("CQ-5.5", "결정성·무성절단 없음",
     "동일 질의 2회 → 두 블록 순서 동일하고 top-k drop 건수가 log에 명시되는가?"),
    ("CQ-5.6", "§0.6 real-hit",
     "hard=실 Qdrant score-bearing hit, easy=실 Neo4j reverse-join이며 docx/grep/zipfile 흔적 0인가?"),
    ("CQ-5.7", "empty/degrade 안전",
     "앵커 0 엔티티 → 두 블록 []; 인프라 미가용 → unavailable degrade인가?"),
]


def _publish_results(outputs):
    """두 JSON 결과를 함께 준비하고 게시 실패 시 이전 결과를 복원합니다."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    directory_fd = os.open(RESULTS_DIR, os.O_RDONLY)
    try:
        # 동일 디렉토리의 검증 결과를 쓰는 프로세스를 직렬화한다.
        fcntl.flock(directory_fd, fcntl.LOCK_EX)
        publish_json_set([(RESULTS_DIR / name, value) for name, value in outputs.items()])
    finally:
        os.close(directory_fd)


def main() -> int:
    driver = GraphDatabase.driver(dc.NEO4J_URI, auth=credentials.neo4j_auth())
    try:
        fix = sample_fixtures(driver)
        primary_v3 = make_v3_log(
            sections=fix["sections"][:6], specs=fix["specs"][:6],
            tdocs=fix["tdocs"][:6], resolutions=fix["resolutions"][:6])
        build = dc.build_deliberation_context(primary_v3)

        verdicts = {
            "CQ-5.1": cq_5_1(driver, primary_v3, build),
            "CQ-5.2": cq_5_2(),
            "CQ-5.3": cq_5_3(driver, build),
            "CQ-5.4": cq_5_4(build),
            "CQ-5.5": cq_5_5(primary_v3),
            "CQ-5.6": cq_5_6(driver, build),
            "CQ-5.7": cq_5_7(driver, fix),
        }
    finally:
        driver.close()

    q_by_id = {qid: (cat, q) for qid, cat, q in QUESTIONS}
    all_pass = all(v["pass"] for v in verdicts.values())
    print("=" * 78)
    print("E-5 S4 — 주입 CQ blocking 게이트 (CQ-5.1~5.7)")
    print("=" * 78)
    for qid in [q[0] for q in QUESTIONS]:
        v = verdicts[qid]
        mark = "✅ PASS" if v["pass"] else "❌ FAIL"
        print(f"\n{mark}  {qid} — {q_by_id[qid][0]}")
        print(f"    기대: {v['expected']}")
        print(f"    실측: {json.dumps(v['actual'], ensure_ascii=False)}")
    print("\n" + "=" * 78)
    print(f"게이트: {'✅ 100% PASS' if all_pass else '❌ FAIL — E-6 진입 차단'} "
          f"({sum(v['pass'] for v in verdicts.values())}/{len(verdicts)})")
    print("=" * 78)

    out = {
        "metadata": {
            "phase": "E-5 S4",
            "spec": "docs/tsg/RAN/email/RAN4/phase-5/design-spec/anchor_injection_spec.md §11",
            "gate_100pct": all_pass,
            "passed": sum(v["pass"] for v in verdicts.values()),
            "total": len(verdicts),
            "theta_approve_contract": THETA,
            "caps_contract": {"per_channel_topk_p99": _MAN["hard"]["per_channel_topk_p99"],
                              "global_topk_p99": _MAN["hard"]["global_topk_p99"],
                              "easy_per_spec_cap": _MAN["easy"]["per_spec_cap"]},
            "verification": "라이브 Neo4j(7690)+Qdrant(6333)+deliberation_context.py 실행 산물; LLM verdict 0",
        },
        "results": verdicts,
        "questions": [{"id": q[0], "category": q[1], "question": q[2]} for q in QUESTIONS],
    }
    dataset = {
        "fixtures": fix,
        "primary_v3_d_entities": dc._extract_d_entities(primary_v3),
        "round_trip": {"real_cid": (build["_deliberation_context"][0]["deliberation_chunkId"]
                                    if isinstance(build["_deliberation_context"], list)
                                    and build["_deliberation_context"] else None),
                       "fake_cid": "deadbeefdeadbeef#deadbeefdead#9"},
        "injected_counts": {"hard": len(build["_deliberation_context"])
                            if isinstance(build["_deliberation_context"], list) else None,
                            "easy": len(build["_deliberation_threads"])
                            if isinstance(build["_deliberation_threads"], list) else None},
    }
    _publish_results({"cq_injection_results.json": out, "cq_test_dataset.json": dataset})

    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
