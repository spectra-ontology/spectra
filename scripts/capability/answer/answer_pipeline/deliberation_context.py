#!/usr/bin/env python3
"""deliberation_context.py — E-5 질의 시점 숙의(deliberation) 컨텍스트 주입 (WG-routable · 기본 RAN1)

WG 라우팅: 환경변수 SPECTRA_EMAIL_WG(기본 "1")로 매니페스트/Neo4j 포트/Qdrant 컬렉션을 선택한다.
주입 채널(hard/easy)은 5 WG(RAN1~5) 전부 서비스; 직접 채널(S6)은 RAN1 전용(타 WG 는 s6 매니페스트
부재 → degrade 로 비활성). 아래 docstring 의 RAN1 경로는 canonical spec(SoT) 기준 표기.

Spec: docs/tsg/RAN/email/RAN1/phase-5/design-spec/anchor_injection_spec.md (binding)
  §1  단일 주입점(build_v3_retrieval_log), 질의 시점 전용, LLM 신규 호출 0, 비침습.
  §2  D→E 역방향 조인(incoming ANCHORS, 1-hop). §2.3 chunkId 조인 = hard 전용.
  §3  선별/θ: §3.1 easy=state:active·relevance 상수 1.0; §3.2 hard=state:candidate ∧
       relevance≥θ_approve[ch](agenda/meeting 결정형 채널 제외); §3.3 θ=E-4 재사용(하드코딩 X);
       §3.4 top-k=fan-out 분포+예산 도출(임의 숫자 X).
  §4  4키 사전식 정렬(state > source_tier > relevance desc > recency desc; tie=chunkId asc).
  §5  §5.1 record 필드, §5.4 real-hit(hard 청크는 실제 Qdrant payload 조인만; 위조 텍스트 X).
  §6  citation=`deliberation=<chunkId>`(D normative `chunkId=`와 물리 분리), semi-official,
       §6.4 audience separation(channel/state/source_tier 내부 필드 = 답변 본문 비노출).
  §9.3 "분리 주입" 결정: hard(_deliberation_context, chunk-tier) ∥ easy(_deliberation_threads,
       thread-tier, Neo4j-only pointer, chunk citation 없음) → crowd-out 0.

S6 직접-질문→E 채널(additive, 비파괴): docs/tsg/RAN/email/RAN1/phase-5/design-spec/direct_query_channel_spec.md
  §1  hard/easy 조립에 앞서 `_deliberation_direct` 티어 산출(신규 키, 별도 배선 불요).
  §2  E⊥D — 질문 임베딩 → Qdrant(ran1_email_chunks) 벡터검색만; D(Neo4j) 미경유(새 구조 조인 0,
       ANCHORS 유일 교차 유지). D 엔티티 유무·Neo4j 가용성과 무관하게 산출(D-회수 병목 우회).
  §3  임베딩 = board_semantic_probe(컬렉션 선언에서 선택한 로컬 인코더), 1회/질문·chat 0.
  §4  θ_E = answer-agnostic null p99(전체 FPR은 독립 검증; 정답 미도출·하드코딩 X) = /points/query score_threshold.
  §5  limit_cap = D-side global_topk_p99 재사용(safety-cap). §6 record=direct_chunkId/score/
       channel/source_tier/text, citation=`direct=<chunkId>`(hard `deliberation=`와 분리).
  파라미터 = logs/tsg/RAN/email/RAN1/phase-5/s6_direct_channel_manifest.json 로드(코드 리터럴 0).

파라미터 = logs/tsg/RAN/email/RAN1/phase-5/s3_injection_manifest.json 단일 로드(코드 리터럴 0,
  CQ-5.2 code-neutrality). 매니페스트 생성 = scripts/tsg/RAN/email/RAN1/phase-5/neo4j/01_injection_manifest.py.

Ontology: E층 ontology/schema/email-ontology.ttl 읽기 전용. D `ontology/schema/tdoc-ontology.ttl` FROZEN.
비가용 시 degrade(§1.4/S6 §10): E anchor 0 → []; 인프라 비가용 → {"status":"unavailable", ...}.
불변식: Neo4j/Qdrant write 0, LLM 신규 호출 0(직접 채널 임베딩 1회/질문 = §1.2 유일 예외).
"""
from __future__ import annotations

import json
import math
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

_ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
sys.path.insert(0, str(_ROOT / "scripts" / "common" / "common"))
import axis  # noqa: E402

# Neo4j 자격증명은 공통 credentials 모듈이 환경변수와 저장소 루트의 .env에서 읽는다.
# 이 모듈에는 별도 비밀번호 기본값을 두지 않는다.
_SCRIPTS_COMMON = _ROOT / "scripts" / "common"
if str(_SCRIPTS_COMMON) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_COMMON))
from common import credentials  # noqa: E402

# WG 라우팅: 환경변수 SPECTRA_EMAIL_WG(기본 "1"=RAN1) 로 매니페스트·포트·컬렉션을 선택.
# 공유 사용 코드 1벌이 5 WG 전부를 서비스(cross-WG 답변 설계 §0.4.4). import 시점 해석 —
# per-WG 게이트는 importlib 로드 전에 os.environ["SPECTRA_EMAIL_WG"] 를 설정한다.
_WG = os.environ.get("SPECTRA_EMAIL_WG", "1")
# 선택 WG의 경로·포트·컬렉션은 axis 레지스트리에서 조회한다.
# 별도 포트 계산이나 경로 복제로 다른 WG에 접속하는 설정 불일치를 방지한다.
_PARTITION = f"RAN{_WG}"
_EMAIL_PHASE_5 = axis.tree_path("logs", wg=_PARTITION, track="email", phase=5)
_MANIFEST = _EMAIL_PHASE_5 / "s3_injection_manifest.json"
_S6_MANIFEST = _EMAIL_PHASE_5 / "s6_direct_channel_manifest.json"  # 직접 채널(S6, RAN1 전용)

# 산출물 provenance에 기록할 설계 문서 경로. 저장소 루트 기준 상대경로다(§5.6).
_SPEC_REF = (axis.tree_path("docs", wg=_PARTITION, track="email", phase=5)
             / "design-spec" / "anchor_injection_spec.md").relative_to(axis.PROJECT_ROOT).as_posix()

NEO4J_URI = axis.bolt_uri(_PARTITION)
QDRANT = "http://localhost:6333"
EMAIL_COLL = axis.qdrant_collection(_PARTITION, "email_chunks")
SEM_CHANNELS = ("tdoc", "resolution", "section")
# Qdrant payload 필드(§5.1). email chunkId = sha1(threadKey)[:16] + "#" + sha1(msg_id)[:12] + "#" + 청크 순번
# (scripts/tsg/RAN/email/common/phase-0/message_identity.py 의 message_key · chunk_key). 여기서는 불투명 문자열로만 다룬다.
_HARD_FIELDS = ["chunkId", "threadKey", "roundNum", "senderKey", "sentDate", "subject", "text"]

# state와 source_tier의 오름차순 정렬 우선순위(§4).
_STATE_RANK = {"active": 0, "candidate": 1}
_TIER_RANK = {"semi-official": 0, "informal": 1}


def _context_tier(record):
    """Spec §11 CQ-5.3: 심의 맥락은 semi-official/informal 티어만 소비한다."""
    tier = record.get("source_tier")
    if not isinstance(tier, str) or tier not in _TIER_RANK:
        raise ValueError("email context requires a semi-official or informal source_tier")
    return tier


def _checked_email_payload(payload, expected_id=None):
    """Spec §5.4: 식별자와 원문이 있는 실제 청크만 인용 근거로 조립한다."""
    if not isinstance(payload, dict):
        raise ValueError("email chunk payload must be an object")
    cid = payload.get("chunkId")
    if not isinstance(cid, str) or not cid.strip():
        raise ValueError("email chunkId must be a nonempty string")
    if expected_id is not None and cid != expected_id:
        raise ValueError("email payload chunkId does not match the requested chunk")
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("email chunk requires nonempty source text")
    return cid


# ---------------------------------------------------------------- 파라미터 로드
def _finite_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _measured_cap(value):
    # The percentile of an empty population is null: that channel has no budget.
    if value is None:
        return 0
    if type(value) is not int or value < 0:
        raise ValueError("injection cap must be a nonnegative integer or null for an empty population")
    return value


def _load_manifest():
    """s3_injection_manifest.json → 주입 파라미터(θ·per-channel cap·global top-k·easy cap).

    코드 리터럴 0(§3.3·CQ-5.2): 모든 임계·cap 은 매니페스트에서만 로드.
    """
    m = json.loads(_MANIFEST.read_text(encoding="utf-8"))
    params = {
        "theta_approve": m["hard"]["theta_approve"],
        "per_channel_cap": m["hard"]["per_channel_topk_p99"],
        "global_topk": m["hard"]["global_topk_p99"],
        "easy_cap": m["easy"]["per_spec_cap"],
    }
    for channel in SEM_CHANNELS:
        theta = params["theta_approve"][channel]
        if theta is not None and not _finite_number(theta):
            raise ValueError("injection threshold must be finite or null for an empty channel")
        params["per_channel_cap"][channel] = _measured_cap(params["per_channel_cap"][channel])
    params["global_topk"] = _measured_cap(params["global_topk"])
    params["easy_cap"] = _measured_cap(params["easy_cap"])
    return params


def _load_s6_params():
    """s6_direct_channel_manifest.json → 직접 채널 파라미터(θ_E·limit_cap).

    코드 리터럴 0(S6 §4·§5, CQ-5.9 AST 가드): θ_E·limit_cap 은 매니페스트에서만 로드.
    θ_E = answer-agnostic null p99(전체 FPR은 독립 검증), limit_cap = D-side global_topk_p99 재사용.
    """
    m = json.loads(_S6_MANIFEST.read_text(encoding="utf-8"))
    theta, cap = m["theta_E"]["value"], m["limit_cap"]["value"]
    if not _finite_number(theta) or type(cap) is not int or cap <= 0:
        raise ValueError("direct injection requires a finite threshold and a positive integer cap")
    return {"theta_E": theta, "limit_cap": cap}


# ---------------------------------------------------------------- D 엔티티 추출
def _walk_values(node, key):
    """중첩 dict/list 를 순회하며 특정 key 의 모든 값을 수집(D-retrieve 표면 엔티티)."""
    out = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key and isinstance(v, (str, int)):
                out.append(str(v))
            else:
                out.extend(_walk_values(v, key))
    elif isinstance(node, list):
        for v in node:
            out.extend(_walk_values(v, key))
    return out


def _extract_d_entities(v3_log):
    """D-retrieve 가 명시한 D 엔티티(§2.1 1-hop 대상)를 v3_log 에서 추출.

    - sections: v3_catalog_enum.section_enums 의 (spec, sectionNumber) 쌍(hard section 조인 키).
    - specs:    section_enums.spec ∪ capability_enums.spec(easy thread 조인 키).
    - tdocs/resolutions: v3_log 전역에서 tdocNumber/resolutionId 표면형 수집(hard 조인 키).
    """
    catalog = v3_log.get("v3_catalog_enum", {}) or {}
    sections, specs = [], set()
    for se in catalog.get("section_enums", []) or []:
        spec = se.get("spec")
        if spec:
            specs.add(str(spec))
        for s in se.get("sections", []) or []:
            num = s.get("sectionNumber")
            if spec and num:
                sections.append((str(spec), str(num)))
    for ce in catalog.get("capability_enums", []) or []:
        if ce.get("spec"):
            specs.add(str(ce["spec"]))
    tdocs = sorted(set(_walk_values(v3_log, "tdocNumber")))
    resolutions = sorted(set(_walk_values(v3_log, "resolutionId")))
    return {
        "sections": sorted(set(sections)),
        "specs": sorted(specs),
        "tdocs": tdocs,
        "resolutions": resolutions,
    }


# ---------------------------------------------------------------- 역방향 조인(§2)
def _reverse_join_hard(driver, d, theta):
    """hard 의미 3채널 D→E 역방향 조인(§2, §3.2). state:candidate ∧ relevance≥θ_approve[ch].

    recency 키 = EmailMessage.sentDate(§5.2). context_chunk_id = Qdrant 조인 키(§2.3).
    """
    recs = []
    with driver.session() as s:
        if d["sections"] and theta["section"] is not None:
            rows = s.run(
                "UNWIND $pairs AS p "
                "MATCH (m:EmailMessage)-[a:ANCHORS]->(sec:Section)-[:BELONGS_TO_SPEC]->(sp:Spec) "
                "WHERE a.channel='section' AND a.state='candidate' "
                "  AND a.relevance_score>=$th AND sec.sectionNumber=p[1] "
                "  AND sp.specNumber=p[0] "
                "RETURN a.context_chunk_id AS chunkId, sec.sectionId AS d_entity, "
                "       a.source_tier AS source_tier, a.state AS state, "
                "       a.relevance_score AS relevance, m.sentDate AS sentDate",
                pairs=[list(p) for p in d["sections"]], th=theta["section"],
            ).data()
            for r in rows:
                r["channel"] = "section"
            recs += rows
        if d["tdocs"] and theta["tdoc"] is not None:
            rows = s.run(
                "UNWIND $tdocs AS td "
                "MATCH (m:EmailMessage)-[a:ANCHORS]->(t:Tdoc {tdocNumber: td}) "
                "WHERE a.channel='tdoc' AND a.state='candidate' AND a.relevance_score>=$th "
                "RETURN a.context_chunk_id AS chunkId, t.tdocNumber AS d_entity, "
                "       a.source_tier AS source_tier, a.state AS state, "
                "       a.relevance_score AS relevance, m.sentDate AS sentDate",
                tdocs=d["tdocs"], th=theta["tdoc"],
            ).data()
            for r in rows:
                r["channel"] = "tdoc"
            recs += rows
        if d["resolutions"] and theta["resolution"] is not None:
            rows = s.run(
                "UNWIND $rids AS rid "
                "MATCH (m:EmailMessage)-[a:ANCHORS]->(r:Resolution {resolutionId: rid}) "
                "WHERE a.channel='resolution' AND a.state='candidate' AND a.relevance_score>=$th "
                "RETURN a.context_chunk_id AS chunkId, r.resolutionId AS d_entity, "
                "       a.source_tier AS source_tier, a.state AS state, "
                "       a.relevance_score AS relevance, m.sentDate AS sentDate",
                rids=d["resolutions"], th=theta["resolution"],
            ).data()
            for r in rows:
                r["channel"] = "resolution"
            recs += rows
    return [record for record in recs
            if _finite_number(record.get("relevance"))
            and record["relevance"] >= theta[record["channel"]]]


def _reverse_join_easy(driver, specs):
    """easy 채널 D→E 역방향 조인(§2, §3.1). state:active ∧ channel IS NULL, relevance 상수 1.0.

    thread-tier: context_chunk_id = 스레드 subject(텍스트, chunkId 아님) → Qdrant fetch 없음.
    recency 키 = EmailThread.latestDate(스레드에 sentDate 없음, §5.2).
    """
    if not specs:
        return []
    with driver.session() as s:
        rows = s.run(
            "UNWIND $specs AS spec "
            "MATCH (t:EmailThread)-[a:ANCHORS]->(sp:Spec {specNumber: spec}) "
            "WHERE a.state='active' AND a.channel IS NULL "
            "RETURN sp.specNumber AS d_entity, t.threadKey AS threadKey, "
            "       coalesce(t.subject, a.context_chunk_id) AS subject, "
            "       t.latestDate AS latestDate, a.source_tier AS source_tier, a.state AS state",
            specs=specs,
        ).data()
    return rows


# ---------------------------------------------------------------- 정렬/top-k(§4·§3.4)
def _epoch(s):
    """ISO8601(offset 포함) → epoch 초. 파싱 실패/None → -inf(recency-desc 정렬 시 최후미)."""
    if not s:
        return float("-inf")
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (ValueError, TypeError):
        return float("-inf")


def _sort_hard(recs):
    """4키 사전식 정렬(§4): state > source_tier > relevance desc > recency desc; tie=chunkId asc."""
    recs.sort(key=lambda r: (
        _STATE_RANK.get(r.get("state"), 9),
        _TIER_RANK.get(r.get("source_tier"), 9),
        -float(r.get("relevance") or 0.0),
        -_epoch(r.get("sentDate")),
        r.get("chunkId") or "",
    ))
    return recs


def _apply_topk_hard(sorted_recs, per_ch, glob):
    """per-channel p99 cap → 전역 top-k(§3.4). 정렬 순서 보존, truncation 명시(§3.4·CQ-5.5)."""
    counts, trunc, kept = {}, {}, []
    for r in sorted_recs:
        ch = r.get("channel")
        counts[ch] = counts.get(ch, 0) + 1
        cap = per_ch.get(ch, glob)
        if counts[ch] <= cap:
            kept.append(r)
        else:
            trunc[ch] = trunc.get(ch, 0) + 1
    global_trunc = 0
    if len(kept) > glob:
        global_trunc = len(kept) - glob
        kept = kept[:glob]
    return kept, {
        "per_channel_truncated": trunc,
        "global_truncated": global_trunc,
        "per_channel_cap": per_ch,
        "global_cap": glob,
    }


def _sort_cap_easy(recs, cap):
    """easy: recency(latestDate) desc 정렬(tie=threadKey asc) 후 per-Spec cap(§3.4)."""
    recs.sort(key=lambda r: (-_epoch(r.get("latestDate")), r.get("threadKey") or ""))
    seen, trunc, kept = {}, {}, []
    for r in recs:
        sp = r.get("d_entity")
        seen[sp] = seen.get(sp, 0) + 1
        if seen[sp] <= cap:
            kept.append(r)
        else:
            trunc[sp] = trunc.get(sp, 0) + 1
    return kept, {"per_spec_truncated": trunc, "per_spec_cap": cap}


# ---------------------------------------------------------------- Qdrant fetch(§5.4)
def _fetch_hard_text(chunk_ids):
    """hard chunkId → Qdrant payload 조인(§2.3·§5.4 real-hit). payload chunkId 필터(point-id 아님).

    반환 = {chunkId: payload}. 매칭 없는 chunkId 는 결과에서 제외(호출부가 drop+log; 위조 X).
    """
    if not chunk_ids:
        return {}
    if any(not isinstance(cid, str) or not cid.strip() for cid in chunk_ids):
        raise ValueError("requested email chunkIds must be nonempty strings")
    wanted = list(dict.fromkeys(chunk_ids))
    wanted_ids = set(wanted)
    body = {
        "filter": {"should": [{"key": "chunkId", "match": {"value": c}} for c in wanted]},
        "limit": len(wanted),
        "with_payload": _HARD_FIELDS,
        "with_vector": False,
    }
    out, offsets = {}, set()
    while True:
        req = urllib.request.Request(
            f"{QDRANT}/collections/{EMAIL_COLL}/points/scroll",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read())
        result = data.get("result") if isinstance(data, dict) else None
        if not isinstance(result, dict) or not isinstance(result.get("points"), list):
            raise ValueError("email scroll response requires a result.points array")
        for pt in result["points"]:
            pl = pt.get("payload") if isinstance(pt, dict) else None
            cid = _checked_email_payload(pl)
            if cid not in wanted_ids:
                raise ValueError("email scroll returned an unrequested chunkId")
            if cid in out and out[cid] != pl:
                raise ValueError(f"conflicting email payloads for chunkId {cid}")
            out[cid] = pl
        offset = result.get("next_page_offset")
        if offset is None:
            break
        if type(offset) not in (str, int) or (isinstance(offset, str) and not offset.strip()):
            raise ValueError("email scroll returned an invalid page offset")
        if offset in offsets:
            raise ValueError("email scroll repeated a page offset")
        offsets.add(offset)
        body["offset"] = offset
    return out


# ---------------------------------------------------------------- 조립(§6·§9.3)
def _assemble_hard(kept, payloads):
    """hard record 조립(§5.1·§6.3). Qdrant payload 없는 chunk = drop(§5.4 real-hit), missing 반환."""
    ctx, missing = [], []
    for r in kept:
        cid = r.get("chunkId")
        if not isinstance(cid, str) or not cid.strip():
            raise ValueError("anchor context_chunk_id must be a nonempty string")
        pl = payloads.get(cid)
        if pl is None:                       # §5.4: 실제 Qdrant hit 아니면 주입 금지(위조 X)
            missing.append(cid)
            continue
        _checked_email_payload(pl, cid)
        ctx.append({
            "deliberation_chunkId": cid,
            "citation": f"deliberation={cid}",         # §6.3 D `chunkId=`와 물리 분리
            "d_entity": r.get("d_entity"),
            "channel": r.get("channel"),               # 내부 필드(§6.4 답변 본문 비노출)
            "state": r.get("state"),
            "source_tier": _context_tier(r),            # Spec CQ-5.3 허용 티어 검사
            "relevance_score": round(float(r.get("relevance") or 0.0), 6),
            "sentDate": pl.get("sentDate") or r.get("sentDate"),
            "threadKey": pl.get("threadKey"),
            "roundNum": pl.get("roundNum"),
            "senderKey": pl.get("senderKey"),
            "subject": pl.get("subject"),
            "text": pl.get("text"),
            "provenance": f"qdrant:{EMAIL_COLL}(payload chunkId filter) + neo4j reverse-join",
        })
    return ctx, missing


def _assemble_easy(kept):
    """easy record 조립(§9.3 thread-tier). chunk citation 없음, Neo4j-only pointer, relevance 상수 1.0."""
    return [{
        "d_entity": r.get("d_entity"),                 # specNumber
        "channel": "thread",                           # 내부 필드(§6.4)
        "state": r.get("state"),                       # active
        "source_tier": _context_tier(r),
        "relevance_score": 1.0,                        # §3.1 상수(구조적 활성 anchor)
        "threadKey": r.get("threadKey"),
        "subject": r.get("subject"),
        "latestDate": r.get("latestDate"),
        "provenance": "neo4j-thread-tier(EmailThread-[ANCHORS{state:active}]->Spec); no chunk citation",
    } for r in kept]


# ------------------------------------------- 직접-질문→E 채널(S6/§1~§6, E⊥D)
def _direct_email_probe(question_text, theta_e, limit_cap):
    """직접-질문→E 의미 주입 채널(S6 §1~§6). 반환 = (records, meta).

    E⊥D(§2): 질문 임베딩 → Qdrant(ran1_email_chunks) 벡터검색만. Neo4j/D 미경유(새 구조 조인 0,
      ANCHORS 유일 교차 유지). D 엔티티 유무·Neo4j 가용성과 무관 → D-회수 병목 우회.
    §3: 임베딩 = board_semantic_probe(컬렉션 선언에서 선택한 로컬 인코더), 1회/질문·chat 0.
    §4: score_threshold=θ_E(answer-agnostic null p99, 전체 FPR은 독립 검증). §5: limit=limit_cap(safety-cap).
    §6: record=direct_chunkId/score/channel/source_tier/text, citation=`direct=<chunkId>`.
    degrade(§10): 빈 질문·임베딩 불가·Qdrant 미가용 → ([], {"status": ...}); 정답 위조 0.
    """
    q = (question_text or "").strip()
    if not q:                                          # §1.3·§10.2 빈 질문 → 채널 비활성
        return [], {"status": "inactive", "reason": "empty question_text(§1.3/§10.2)"}

    here = str(Path(__file__).resolve().parent)        # 형제 모듈 import 보장
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import board_semantic_probe as bsp
    except Exception as e:                             # noqa: BLE001 — import 실패 = 채널 비가용
        return [], {"status": "unavailable", "reason": f"probe import failed: {e}"}

    try:
        bsp.load_env()
        encoder_model = bsp.local_encoder_for(EMAIL_COLL).model
        vec = bsp.embed(q, EMAIL_COLL)                 # §3 임베딩 1회, 인코더는 컬렉션 선언에서 선택
    except Exception as e:                             # noqa: BLE001 — §10.1 임베딩 불가 degrade
        return [], {"status": "unavailable", "reason": f"embed failed(§3/§10.1): {e}"}

    body = {                                            # §4 score_threshold 게이트 벡터검색
        "query": vec,
        "limit": limit_cap,                            # §5 safety-cap(1차 선별자는 θ_E)
        "score_threshold": theta_e,
        "with_payload": ["chunkId", "text"],           # §6.1 record 필드
        "with_vector": False,
    }
    req = urllib.request.Request(
        f"{QDRANT}/collections/{EMAIL_COLL}/points/query",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        return [], {"status": "unavailable", "reason": f"qdrant query failed(§10.1): {e}"}

    result = data.get("result") if isinstance(data, dict) else None
    if not isinstance(result, dict) or not isinstance(result.get("points"), list):
        return [], {"status": "unavailable", "reason": "invalid email query response: result.points required"}
    pts = result["points"]
    recs = []
    payloads = {}
    for pt in pts:
        if not isinstance(pt, dict):
            return [], {"status": "unavailable", "reason": "invalid email query point"}
        score = pt.get("score")
        if not _finite_number(score) or score < theta_e:
            continue
        pl = pt.get("payload")
        try:
            cid = _checked_email_payload(pl)
            if cid in payloads and payloads[cid] != pl:
                raise ValueError(f"conflicting email payloads for chunkId {cid}")
        except ValueError as e:
            return [], {"status": "unavailable", "reason": f"invalid email query payload: {e}"}
        if cid in payloads:
            for record in recs:
                if record["direct_chunkId"] == cid:
                    record["score"] = max(record["score"], round(score, 6))
            continue
        payloads[cid] = pl
        recs.append({
            "direct_chunkId": cid,
            "score": round(score, 6),                   # score-bearing hit(§0.6)
            "channel": "direct_question",              # §6.1 고정
            "source_tier": "semi-official",             # §6.1 계승 — NEVER normative
            "citation": f"direct={cid}",               # §6.2 hard `deliberation=`와 별도 스킴
            "text": pl.get("text"),
            "provenance": f"qdrant:{EMAIL_COLL}(/points/query score_threshold=θ_E) — "
                          "question embedding vector search; D 미경유(E⊥D)",
        })
    recs.sort(key=lambda r: (-r["score"], r["direct_chunkId"]))   # §6.4 결정성

    cap_binds = len(pts) >= limit_cap                  # limit_cap 만큼 회수 = 절단 가능(§6.3)
    meta = {
        "spec": "docs/tsg/RAN/email/RAN1/phase-5/design-spec/direct_query_channel_spec.md",
        "method": f"question embedding({encoder_model}, 로컬 인코더) → "
                  "Qdrant /points/query score_threshold=θ_E, limit=limit_cap; D 미경유(E⊥D).",
        "theta_E": theta_e,
        "limit_cap": limit_cap,
        "injected": len(recs),                         # θ_E 통과 ∧ limit_cap 내
        "cap_binds": cap_binds,                        # §6.3 무성 절단 금지 — 절단 발생 명시
        "effective_floor": recs[-1]["score"] if (cap_binds and recs) else theta_e,
        "llm_calls": "1 embedding(§1.2 유일 예외); chat 0",
    }
    return recs, meta


def build_deliberation_context(v3_log, question_text=""):
    """E-5 질의 시점 주입 진입점. v3_log(D-retrieve 결과) → hard/easy/direct 블록 + meta 반환.

    반환 dict(build_v3_retrieval_log 가 v3_log 에 병합):
      _deliberation_context : hard chunk-tier(Qdrant real-hit + deliberation= citation) | [] | unavailable
      _deliberation_threads : easy thread-tier(Neo4j-only pointer, citation 없음)         | [] | unavailable
      _deliberation_direct  : 직접-질문→E 채널(S6, question→Qdrant, direct= citation) | [] (빈 질문·degrade)
      _deliberation_meta    : 주입 파라미터·truncation·D 엔티티 수·method(§0.6 probe 증거) + direct meta

    direct 채널(S6/§2 E⊥D): D 엔티티·Neo4j 유무와 독립 — D-회수 병목 우회 목적이므로 D-side 모든
      degrade/early-return 경로에서도 산출·반환(질문 임베딩 → Qdrant ran1_email_chunks 벡터검색만).
    degrade(§1.4): D 엔티티 0 → hard/easy [] ; 인프라 비가용 → 해당 블록 {"status":"unavailable"}.
    hard/easy 는 독립 degrade(Qdrant 장애여도 easy 는 Neo4j-only 로 생존). direct 도 독립 degrade.
    D→E 조인이 필요할 때 Neo4j 패키지와 자격증명을 확인하며, 둘 중 하나가 없어도 direct 블록을 보존한다.
    """
    # ---- direct (질문→E 직접 채널, S6/§1~§6) — D 독립(E⊥D): D-side 결과와 무관하게 먼저 산출 ----
    try:
        s6 = _load_s6_params()
        direct_block, direct_meta = _direct_email_probe(
            question_text, s6["theta_E"], s6["limit_cap"])
    except (OSError, ValueError, TypeError, KeyError) as e:
        direct_block = []                                 # §10.1 매니페스트 부재/파손 → 비활성(허구 θ 금지)
        direct_meta = {"status": "unavailable", "reason": f"s6 manifest load failed: {e}"}

    try:
        params = _load_manifest()
    except (OSError, ValueError, TypeError, KeyError) as e:
        unavail = {"status": "unavailable", "reason": f"manifest load failed: {e}"}
        return {"_deliberation_context": unavail, "_deliberation_threads": unavail,
                "_deliberation_direct": direct_block,
                "_deliberation_meta": {"error": "manifest_unavailable", "direct": direct_meta}}

    d = _extract_d_entities(v3_log)
    meta = {
        "spec": _SPEC_REF,
        "method": "D→E reverse ANCHORS join (Neo4j) + hard Qdrant payload chunkId fetch — "
                  "score-bearing candidate anchors(relevance≥θ_approve); LLM new-call 0.",
        "d_entities": {k: len(v) for k, v in d.items()},
        "params": params,
        "direct": direct_meta,
    }
    if not any(d.values()):
        # D 엔티티 0 → hard/easy 무대상. 단 direct 채널은 D 미경유이므로 그대로 반환(병목 우회 지점).
        meta["note"] = "D-retrieve surfaced no D entities → no reverse-join target(§1.4); direct 채널은 D 독립."
        return {"_deliberation_context": [], "_deliberation_threads": [],
                "_deliberation_direct": direct_block, "_deliberation_meta": meta}

    try:
        from neo4j import GraphDatabase  # D→E 조인 의존성; 미설치도 D-side 비가용으로 처리
        driver = GraphDatabase.driver(NEO4J_URI, auth=credentials.neo4j_auth())
    except Exception as e:  # noqa: BLE001 — 드라이버 생성 실패 = D-side 비가용(direct 는 생존)
        unavail = {"status": "unavailable", "reason": f"neo4j driver failed: {e}"}
        return {"_deliberation_context": unavail, "_deliberation_threads": unavail,
                "_deliberation_direct": direct_block,
                "_deliberation_meta": {**meta, "error": "neo4j_unavailable"}}

    try:
        # ---- hard (chunk-tier) ----
        try:
            hard_recs = _reverse_join_hard(driver, d, params["theta_approve"])
            _sort_hard(hard_recs)
            kept_hard, hard_trunc = _apply_topk_hard(
                hard_recs, params["per_channel_cap"], params["global_topk"])
            try:
                payloads = _fetch_hard_text([r["chunkId"] for r in kept_hard])
                hard_block, missing = _assemble_hard(kept_hard, payloads)
                meta["hard"] = {
                    "candidates_after_theta": len(hard_recs),
                    "kept_after_topk": len(kept_hard),
                    "injected_after_qdrant": len(hard_block),
                    "qdrant_missing_chunkIds": missing,   # §5.4: real-hit 아닌 chunk drop 기록
                    "truncation": hard_trunc,
                }
            except ValueError as e:
                hard_block = {"status": "unavailable", "reason": f"invalid hard context: {e}"}
                meta["hard"] = {"error": "invalid_context",
                                "candidates_after_theta": len(hard_recs)}
            except (urllib.error.URLError, OSError) as e:
                hard_block = {"status": "unavailable", "reason": f"qdrant fetch failed: {e}"}
                meta["hard"] = {"error": "qdrant_unavailable",
                                "candidates_after_theta": len(hard_recs)}
        except Exception as e:  # noqa: BLE001 — hard 조인 실패 시 easy 는 계속(독립 degrade)
            hard_block = {"status": "unavailable", "reason": f"hard reverse-join failed: {e}"}
            meta["hard"] = {"error": "reverse_join_failed"}

        # ---- easy (thread-tier) ----
        try:
            easy_recs = _reverse_join_easy(driver, d["specs"])
            kept_easy, easy_trunc = _sort_cap_easy(easy_recs, params["easy_cap"])
            easy_block = _assemble_easy(kept_easy)
            meta["easy"] = {
                "candidates": len(easy_recs),
                "injected_after_cap": len(kept_easy),
                "truncation": easy_trunc,
            }
        except Exception as e:  # noqa: BLE001
            easy_block = {"status": "unavailable", "reason": f"easy reverse-join failed: {e}"}
            meta["easy"] = {"error": "reverse_join_failed"}
    finally:
        driver.close()

    return {"_deliberation_context": hard_block, "_deliberation_threads": easy_block,
            "_deliberation_direct": direct_block, "_deliberation_meta": meta}
