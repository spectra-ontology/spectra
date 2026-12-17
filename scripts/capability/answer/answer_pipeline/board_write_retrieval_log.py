#!/usr/bin/env python3
"""검색·조회 산출물의 본문과 실행 조건을 retrieval_log.json에 기록한다.

board_fetch_chunks.py의 JSON을 받아 원문 본문을 별도 JSONL 파일에 보존하고,
retrieval_log.json에는 레코드·개수·SHA256을 기록한다. 원문을 로그에 직접 넣지 않아
로그 크기를 제한하면서, 검사기가 별도 파일의 해시와 본문을 대조할 수 있도록 한다.
본문 파일의 확장자는 audit 리더의 로그 검색 대상과 구분되는 .jsonl을 사용한다.

답변 파일의 SHA256은 원본 바이트로 계산한다. 제공된 웹 조회 기록에서는 문서 식별자,
위치·URL·핸들을 정리한다. 검색 파라미터는 현재 드라이버 시그니처와 probe 입력에서
해석하며, 확인할 수 없는 값에는 null과 사유를 기록한다. 이 기록만으로 입력의 진위나
원문의 의미가 답변을 뒷받침하는지 판정하지는 않는다.

관련 규칙: system_prompt.md §0.6, Rule 1(원문 인용), Rule 17(인용과 본문 대조).
LLM 호출 없이 파일 기록만 수행한다.

사용 예:
    python3 board_semantic_probe.py --probes probes.json --out probe_results.json
    python3 board_fetch_chunks.py --spec fetch_spec.json --out case_chunks.json
    python3 board_write_retrieval_log.py --chunks case_chunks.json --log "path/to/case/retrieval_log.json" \
        --probes probes.json --probe-results probe_results.json --web-receipts web_receipts.json
    python3 board_write_retrieval_log.py --log "path/to/case/retrieval_log.json" \
        --toc-sweep sweep.json --hit-dispositions hits.json --corpus-membership-receipts membership.json
    python3 board_write_retrieval_log.py --log "path/to/case/retrieval_log.json" --seal-answer

--seal-answer만 본문 확정 후 provenance에 답변 해시를 기록한다. 재생성한 경우
--regenerations로 사유·재실행한 probe 이름·새 본문의 answer_sha256_after를 추가한 뒤
감사와 독립 검토를 거쳐 봉인한다. 네 가지 감사 입력은 --chunks와 함께 쓰거나
기존 로그에 따로 기록할 수 있다. 재생성 이력은 누적하고 그 외에는 지정한 항목을 교체한다.
--reference-receipt TARGET_POINTER SOURCE_FILE SOURCE_POINTER는 선택한 과거 JSON이
기존 실행 기록의 값·타입·키 순서와 같을 때 상대경로·해시 참조로 바꾼다.
--dry-run으로 변경 계획을 먼저 확인할 수 있다. 원본 실행 기록은 그대로 유지한다."""
from __future__ import annotations

__version__ = "1.3.1"

import argparse
import hashlib
import inspect
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = next(p for p in HERE.parents if (p / ".git").exists())
sys.path.insert(0, str(PROJECT_ROOT / "scripts/common"))
from common.atomic_io import write_json_atomic, write_text_atomic  # noqa: E402
from common.payload_text import first_text_field  # noqa: E402

# The reader's contract (audit_answer._LOG_SCHEMA_BODIES / _BODIES_SIDECAR_SUFFIX).
# Resolved from the reader at run time (_reader_contract); these are the fallbacks used when
# audit_answer is not importable. A writer that only ever declares its own copy keeps
# claiming an old schema after the reader raises the contract — so the copy is a fallback,
# never the authority.
LOG_SCHEMA_BODIES = 2
BODIES_SIDECAR_SUFFIX = "_bodies.jsonl"

# Bodies are stored exactly as Qdrant returned them: `sha256` covers the stored string, so
# any single body can be re-verified on its own, and `char_len` stays checkable against it.
# A normalizing writer would have to declare its normalization here instead.
NORMALIZATION = "none"

# 답변 본문 해시는 리더가 R50 에서 재계산해 대조한다 — 리더는 파일 raw bytes 를 그대로
# sha256 하므로(개행 변환·인코딩 재해석·공백 정규화 없음) writer 도 정규화하지 않는다.
# 정규화 방식이 다르면 같은 답변 파일도 R50의 해시 대조에서 불일치로 판정된다.
ANSWER_HASH_NORMALIZATION = "none (raw file bytes)"

# R50이 해시를 대조하는 답변 파일 이름. *_audit_trail.md는 별도 감사 기록이다.
PRIMARY_ANSWER_NAME = "01_spectra_answer.md"
ANSWER_BINDING_KEYS = ("answer_ref", "answer_sha256", "answer_hash_normalization",
                       "answer_binding_note", "answer_sealed_at")

# 리더는 같은 객체 안의 핸들 토큰과 URL 전체값을 대조한다.
# 설명이 포함된 출처 문자열과 대조용 URL은 다른 필드로 기록한다.
HANDLE_TOKEN_PATTERN = r'[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\Z'
URL_ONLY_PATTERN = r'https?://\S+\Z'
WEB_DISCLOSURE_PATTERN = r'\[\s*web\s*:((?:[^\[\]]|\[[^\[\]]*\])*)\]'
ARTIFACT_HANDLE_PATTERN = r'[(（]\s*([A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+)\s*[)）]'

# 리더가 재생성 레코드로 인정하는 키(audit_answer._REGEN_RECORD_KEYS 의 대체본).
REGEN_RECORD_KEYS = ("regenerations", "regeneration", "regenerated", "regeneration_records")

# 드라이버가 Qdrant 검색 파라미터로 받는 인자 이름 — 드라이버는 `limit` 을 `top` 으로 받는다.
# 값 자체는 여기 두지 않는다(드라이버 시그니처에서 읽는다).
PROBE_LIMIT_ARGS = ("top", "limit")
PROBE_THRESHOLD_ARGS = ("score_threshold",)

_VERSION_RE = re.compile(r'^__version__\s*=\s*["\']([^"\']+)["\']', re.M)
_RULE_NUM_RE = re.compile(r"\bR(\d+)\b")
_URL_IN_TEXT_RE = re.compile(r"https?://\S+")


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _module_version(path: Path) -> str:
    try:
        m = _VERSION_RE.search(path.read_text(encoding="utf-8"))
    except OSError:
        return ""
    return m.group(1) if m else ""


_MODULE_CACHE: dict = {}


def _sibling_module(name: str):
    """같은 디렉토리의 파이프라인 모듈을 한 번만 import 해 재사용한다(실패하면 None).

    리더·드라이버 import 실패 시에도 기록을 진행한다. 해석할 수 없는 값에는
    추정치 대신 null과 사유를 기록한다.
    """
    if name in _MODULE_CACHE:
        return _MODULE_CACHE[name]
    sys.path.insert(0, str(HERE))
    try:
        mod = __import__(name)
    except Exception:               # noqa: BLE001 — 기록은 리더/드라이버 없이도 진행된다
        mod = None
    _MODULE_CACHE[name] = mod
    return mod


def _reader_contract() -> tuple:
    """(schema_version, sidecar 접미사) — 리더가 선언한 값을 우선 쓴다."""
    aa = _sibling_module("audit_answer")
    schema = getattr(aa, "_LOG_SCHEMA_BODIES", None)
    suffix = getattr(aa, "_BODIES_SIDECAR_SUFFIX", None)
    return (schema if isinstance(schema, int) else LOG_SCHEMA_BODIES,
            suffix if isinstance(suffix, str) and suffix else BODIES_SIDECAR_SUFFIX)


def _reader_regex(attr: str, fallback: str, flags: int = 0):
    """리더의 정규식을 사용하고, 읽을 수 없을 때만 지정한 대체 정규식을 사용한다."""
    aa = _sibling_module("audit_answer")
    rx = getattr(aa, attr, None)
    return rx if isinstance(rx, re.Pattern) else re.compile(fallback, flags)


def _regen_record_keys() -> tuple:
    aa = _sibling_module("audit_answer")
    keys = getattr(aa, "_REGEN_RECORD_KEYS", None)
    return tuple(keys) if isinstance(keys, (list, tuple)) and keys else REGEN_RECORD_KEYS


def _git_state() -> dict:
    def run(*args) -> str | None:
        try:
            result = subprocess.run(args, cwd=str(PROJECT_ROOT), capture_output=True,
                                    text=True, timeout=20)
            return result.stdout.strip() if result.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            return None
    commit = run("git", "rev-parse", "HEAD")
    status = run("git", "status", "--porcelain")
    return {"commit": commit or None, "dirty": None if status is None else bool(status)}


def _ruleset_fingerprint() -> dict:
    """What the auditor WAS when this artifact was written.

    A rule that did not exist yet cannot be a defect of an artifact produced before it; the
    reader compares its own rule number against `taxonomy_max_rule` recorded here and reports
    판정 불가 instead of a violation. That only works if the fingerprint is machine-taken.
    """
    aa = HERE / "audit_answer.py"
    sp = HERE / "system_prompt.md"
    tax = PROJECT_ROOT / "docs/capability/answer/flywheel/lessons/taxonomy.yaml"
    fp = {
        "audit_answer_version": _module_version(aa),
        "audit_answer_sha256": _sha256_file(aa),
        "system_prompt_sha256": _sha256_file(sp),
        "taxonomy_sha256": _sha256_file(tax),
        "taxonomy_max_rule": None,
        "blocking_rule_tokens_sha256": None,
        "blocking_rule_tokens_n": None,
        "rule_checks_sha256": None,
        "rule_checks_n": None,
    }
    try:
        nums = [int(n) for n in _RULE_NUM_RE.findall(tax.read_text(encoding="utf-8"))]
        fp["taxonomy_max_rule"] = max(nums) if nums else None
    except OSError:
        pass
    _aa = _sibling_module("audit_answer")
    if _aa is None:                 # 리더 부재는 기록을 막지 않는다 — 지문만 degrade 한다
        return fp
    tokens = sorted(str(t) for t in getattr(_aa, "_BLOCKING_RULE_TOKENS", []))
    checks = sorted(n for n in dir(_aa) if n.startswith("check_") and callable(getattr(_aa, n)))
    fp["blocking_rule_tokens_sha256"] = hashlib.sha256("\n".join(tokens).encode()).hexdigest()
    fp["blocking_rule_tokens_n"] = len(tokens)
    fp["rule_checks_sha256"] = hashlib.sha256("\n".join(checks).encode()).hexdigest()
    fp["rule_checks_n"] = len(checks)
    return fp


def _neo4j_endpoint() -> tuple[str | None, str]:
    """환경변수 다음으로 현재 작업 소스의 명시적 URI를 읽고 인증정보는 제외한다.

    접속 확인이나 WG 추론은 수행하지 않는다. 실제 KG 조회는 해당 실행의
    질의·결과 기록과 대조하며, 여기에는 선택한 접속 설정과 그 출처만 남긴다.
    """
    from common.credentials import env_file_values
    for source in ("environment", "work_source/.env"):
        values = os.environ if source == "environment" else env_file_values(PROJECT_ROOT / ".env")
        for key in ("NEO4J_URI", "NEO4J_BOLT"):
            value = values.get(key)
            if not value:
                continue
            try:
                parts = urlsplit(value)
                if parts.scheme not in {"bolt", "bolt+s", "bolt+ssc", "neo4j", "neo4j+s", "neo4j+ssc"} or not parts.hostname:
                    return None, f"{source}:{key} (invalid endpoint)"
                endpoint = urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path, "", ""))
                return endpoint, f"{source}:{key}"
            except ValueError:
                return None, f"{source}:{key} (invalid endpoint)"
    return None, "explicit URI absent; WG endpoint not inferred"


def _infra(probes: list | None = None) -> dict:
    _p = _sibling_module("board_semantic_probe")
    qdrant = getattr(_p, "QDRANT", None) if _p else None
    profiles = {}
    for probe in probes or []:
        if not isinstance(probe, dict) or not isinstance(probe.get("collection"), str):
            continue
        collection = probe["collection"]
        recorded = probe.get("embedding")
        if isinstance(recorded, dict) and isinstance(recorded.get("model"), str) and recorded["model"]:
            profile = {key: recorded.get(key) for key in ("encoder_key", "model", "revision")}
            profile["source"] = "probe_result"
        else:
            try:
                from common.embedding_registry import require_local
                enc = require_local(collection)
            except (ValueError, ImportError):
                enc = None
            if enc is None:
                continue
            profile = {"encoder_key": enc.key, "model": enc.model, "revision": enc.revision,
                       "source": "current_collection_registry; historical execution not verified"}
        profiles.setdefault(collection, [])
        if profile not in profiles[collection]:
            profiles[collection].append(profile)
    models = sorted({profile["model"] for rows in profiles.values() for profile in rows})
    neo4j, neo4j_source = _neo4j_endpoint()
    return {"qdrant": qdrant,
            "neo4j": neo4j, "neo4j_source": neo4j_source,
            "embedding_model": models[0] if len(models) == 1 else None,
            "embedding_models": models, "embedding_profiles": profiles,
            "embedding_note": ("profile sources identified in embedding_profiles; a single model is summarized in embedding_model"
                               if models else "no resolvable semantic probe profile supplied")}


def resolve_answer_path(log_path: Path, explicit, prior=None) -> tuple:
    """해시를 기록할 답변 경로와 선택 사유를 반환한다.

    --answer, 기존 봉인 파일, PRIMARY_ANSWER_NAME, 유일한 Markdown 후보 순으로 찾는다.
    기존 봉인에 파일명이 있으면 같은 디렉토리의 해당 파일만 자동으로 선택한다.
    경로가 없거나 후보가 여러 개면 (None, 사유)를 반환한다."""
    if explicit:
        p = Path(explicit)
        return (p, "explicit --answer") if p.exists() else (None, f"--answer {p} 부재")
    if isinstance(prior, dict) and prior.get("answer_sha256") and prior.get("answer_ref"):
        ref = prior["answer_ref"]
        if isinstance(ref, str) and Path(ref).name == ref and ref != "..":
            path = log_path.parent / ref
            if not path.is_symlink() and path.is_file():
                return path, f"log sibling `{ref}` (기존 봉인)"
        return None, "기존 봉인 파일을 확인할 수 없음 — --answer로 지정하세요"
    primary = log_path.parent / PRIMARY_ANSWER_NAME
    if primary.exists():
        return primary, f"log sibling `{PRIMARY_ANSWER_NAME}`"
    cands = [p for p in sorted(log_path.parent.glob("*.md"))
             if "_audit_trail" not in p.name and "answer" in p.name.lower()]
    if len(cands) == 1:
        return cands[0], f"log sibling `{cands[0].name}` (유일 후보)"
    if not cands:
        return None, "답변 본문 미발견 (아직 닫히지 않았거나 다른 디렉토리)"
    return None, (f"답변 후보 {len(cands)}개로 모호 — --answer 로 지정할 것 "
                  f"({', '.join(p.name for p in cands[:4])})")


def build_answer_binding(log_path: Path, explicit=None, prior=None) -> dict:
    """R50에서 대조할 답변 경로·원본 바이트 SHA256·기록 시각을 반환한다.

    경로 선택 또는 읽기에 실패하면 해시는 None으로 남기고 사유를 기록한다.
    본문 확정 후 --seal-answer로 다시 실행하면 현재 본문의 해시를 기록할 수 있다."""
    path, why = resolve_answer_path(log_path, explicit, prior)
    block = {"answer_ref": path.name if path else None,
             "answer_sha256": None,
             "answer_hash_normalization": ANSWER_HASH_NORMALIZATION,
             "answer_binding_note": why,
             "answer_sealed_at": None}
    if path is None:
        return block
    try:
        block["answer_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        block["answer_sealed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    except OSError as e:
        block["answer_binding_note"] = f"{why} — 읽기 실패({e})"
    return block


def build_provenance(chunk_files: list, prior: dict | None = None, probes: list | None = None) -> dict:
    prov = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generated_by": f"board_write_retrieval_log.py {__version__}",
        "drivers": {
            "board_semantic_probe.py": _module_version(HERE / "board_semantic_probe.py"),
            "board_fetch_chunks.py": _module_version(HERE / "board_fetch_chunks.py"),
            "board_write_retrieval_log.py": __version__,
            "retrieve.py": _module_version(HERE / "retrieve.py"),
        },
        "inputs": [str(Path(p).name) for p in chunk_files],
        "infra": _infra(probes),
        "ruleset_fingerprint": _ruleset_fingerprint(),
        "git": _git_state(),
    }
    # 조회 기록을 갱신해도 R50 대조 기준과 재생성 이력은 그대로 둔다.
    if isinstance(prior, dict):
        for key in (*ANSWER_BINDING_KEYS, *_regen_record_keys()):
            if key in prior:
                prov[key] = prior[key]
    return prov


def load_chunks(paths: list) -> dict:
    """fetch 산출물들 → {chunkId: record}. 동일 출처에서는 가장 긴 단일 관측을 쓴다.

    audit 리더와 같이 잘린 관측을 이어 붙이지 않는다. MISS 레코드(`text: null`)도
    보존하여 본문이 없는 레코드 수에 포함한다.
    리더의 키가 chunkId이므로 서로 다른 collection의 같은 ID는 분리 실행하도록 거절한다.
    """
    best: dict = {}
    for p in paths:
        data = json.loads(Path(p).read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise SystemExit(f"{p}: expected a JSON list from board_fetch_chunks.py --out")
        for rec in data:
            if not isinstance(rec, dict):
                continue
            cid = rec.get("chunkId")
            if not isinstance(cid, str) or not cid:
                continue
            prev = best.get(cid)
            if prev is not None and prev.get("collection") != rec.get("collection"):
                raise SystemExit(f"{p}: chunkId {cid!r} belongs to different collections; "
                                 "write a separate retrieval log for each collection")
            if prev is None or len(first_text_field(rec, ("text",))) > len(first_text_field(prev, ("text",))):
                best[cid] = rec
    return best


def build_blocks(best: dict, sidecar_name: str) -> tuple:
    """full_chunk_reads 레코드, sidecar 레코드, 통계, 보존 방식 설명을 반환한다."""
    records, sidecar = [], []
    for cid in sorted(best):
        rec = best[cid]
        text = rec.get("text")
        text = text if isinstance(text, str) else ""
        row = {"chunkId": cid,
               "collection": rec.get("collection"),
               "char_len": len(text),
               "preserved": bool(text)}
        records.append(row)
        if text:
            sidecar.append({
                "chunkId": cid,
                "collection": rec.get("collection"),
                "char_len": len(text),
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "normalization": NORMALIZATION,
                "verbatim": text,
            })
    stats = {"n_records": len(records), "n_bodies": len(sidecar),
             "n_missing": len(records) - len(sidecar)}
    note = _body_note(sidecar_name)
    return records, sidecar, stats, note


def _body_note(sidecar_name: str) -> str:
    return (f"fetch 입력에서 기계 기록. 각 레코드는 chunkId와 입력 본문 길이 실측값을 담고, "
            f"본문 전문은 sidecar `{sidecar_name}` 에 chunkId 별 1행(JSONL)으로 보존하고 "
            f"`bodies_sha256` 으로 원장과 묶는다. 입력 본문 문자열을 그대로 유지한다.")


# =============================================================================
# 외부 표준의 웹 조회 기록 (`web_verification`)
# -----------------------------------------------------------------------------
# 본문의 [web: …] 인용과 대조할 문서 식별자·위치·URL·핸들을 기록한다.
# 핸들과 URL은 같은 객체 안에 두고, source_url에는 설명이 섞이지 않은 URL을 넣는다.
# 표기용 설명은 source에, 조회 시각은 retrieved_at에 기록한다.
# 인용 원문 또는 조회 결과는 리더의 verbatim|status 계약에 맞춰 보존한다.
# =============================================================================

_WEB_CONTRACT_KEYS = ("spec_id", "locator", "retrieved_at", "source_url", "artifact")
_WEB_KEY_ORDER = ("spec_id", "locator", "verbatim", "status", "source_url", "artifact",
                  "retrieved_at", "source", "edition", "note")


def _bare_url(*values):
    """주어진 출처 필드에서 URL을 찾아 문자열로 반환하고, 없으면 None을 반환한다.

    값 전체가 URL인 필드를 먼저 찾고, 없으면 필드 안의 첫 URL을 추출한다.
    명시적으로 전달된 필드만 확인하며 원문 본문 전체를 검색하지 않는다."""
    url_only = _reader_regex("_URL_ONLY_RE", URL_ONLY_PATTERN)
    for v in values:
        if isinstance(v, str) and url_only.match(v.strip()):
            return v.strip()
    for v in values:
        if not isinstance(v, str):
            continue
        m = _URL_IN_TEXT_RE.search(v)
        if not m:
            continue
        u = m.group(0).rstrip(".,;")
        if u.endswith(")") and "(" not in u:
            u = u[:-1]
        if url_only.match(u):
            return u
    return None


def _artifact_handle(rec: dict):
    token = _reader_regex("_HANDLE_TOKEN_RE", HANDLE_TOKEN_PATTERN)
    for key in ("artifact", "handle", "artifact_handle", "source"):
        v = rec.get(key)
        if isinstance(v, str) and token.match(v.strip()):
            return v.strip()
    return None


def normalize_web_receipt(rec: dict) -> dict:
    """웹 조회 기록의 span·URL·핸들을 리더의 필드 형식으로 정리한다.

    누락된 계약 필드는 None으로 추가하고 기존의 다른 필드는 유지한다."""
    out = dict(rec)
    # 입력의 span을 리더가 사용하는 verbatim 필드로 옮긴다.
    if rec.get("span") and not out.get("verbatim"):
        out["verbatim"] = out.pop("span")
    url = _bare_url(rec.get("source_url"), rec.get("url"), rec.get("source"),
                    rec.get("retrieved_from"))
    if url:
        out["source_url"] = url
    handle = _artifact_handle(rec)
    if handle:
        out["artifact"] = handle
    for k in _WEB_CONTRACT_KEYS:
        out.setdefault(k, None)     # 빠진 계약 키는 null 로 드러낸다(조용히 없는 것보다 낫다)
    ordered = {k: out[k] for k in _WEB_KEY_ORDER if k in out}
    ordered.update({k: v for k, v in out.items() if k not in ordered})
    return ordered


def web_receipt_warnings(receipts: list) -> list:
    """웹 조회 기록에서 필수 필드가 비어 있는 항목의 경고 목록을 반환한다."""
    warn = []
    for i, r in enumerate(receipts):
        who = r.get("artifact") or r.get("spec_id") or f"#{i}"
        if not r.get("spec_id"):
            warn.append(f"web_verification[{who}]: spec_id 없음 — 외부규범 면제의 spec-id 대조 불가")
        if not r.get("locator"):
            warn.append(f"web_verification[{who}]: locator 없음 — 회수 지점 미특정")
        if not (r.get("verbatim") or r.get("status")):
            warn.append(f"web_verification[{who}]: verbatim/status 없음 — 회수 결과(인용 또는 실패 사유) 미기록")
        if not r.get("source_url"):
            warn.append(f"web_verification[{who}]: source_url 없음 — 인용 핸들에 대응하는 출처 URL을 확인할 수 없음")
        if not r.get("artifact"):
            warn.append(f"web_verification[{who}]: artifact 없음 — 본문의 `[web: …(핸들)…]` 인용과 조회 기록을 대조할 수 없음")
        if not r.get("retrieved_at"):
            warn.append(f"web_verification[{who}]: retrieved_at 없음 — 회수 시각 미기록")
    return warn


def web_disclosure_coverage(answer_text: str, receipts: list) -> tuple:
    """본문이 지정한 핸들, 기록에 있는 핸들, 기록에 없는 핸들을 반환한다.

    각 목록은 중복을 제거하고 정렬한다. 조회 기록의 artifact 필드와 대조한다."""
    disc = _reader_regex("_WEB_DISCLOSURE_RE", WEB_DISCLOSURE_PATTERN, re.I)
    handle_re = _reader_regex("_ARTIFACT_HANDLE_RE", ARTIFACT_HANDLE_PATTERN)
    disclosed = []
    for m in disc.finditer(answer_text or ""):
        disclosed.extend(handle_re.findall(m.group(1)))
    have = {r.get("artifact") for r in receipts if r.get("artifact")}
    return sorted(set(disclosed)), sorted(have), sorted({h for h in disclosed if h not in have})


# =============================================================================
# probe 레코드의 검색 파라미터
# -----------------------------------------------------------------------------
# probe 산출물은 hit 만 남기고 "어떤 조건으로 뽑은 hit 인가"(limit, score_threshold)를 버렸다.
# 그 둘이 없으면 같은 질의를 다시 돌렸을 때 같은 집합이 나오는지 확인할 수 없고, 임계값 없이
# 자른 상위 N 개를 임계값 통과로 읽는 오독도 막을 수 없다. 지원하는 인자에 한해 probe spec 의
# 명시값을 쓰고, 생략하면 드라이버 시그니처의 기본값을 해석한다. 미해결 시그니처·지원하지
# 않는 인자는 입력에 값이 있어도 null 과 사유를 적는다. 현재 선언에서 해석한 값이지 과거
# 실행을 관측한 값은 아니므로, 실제 probe spec 과 산출물의 대응은 별도로 확인해야 한다.
# =============================================================================


def _driver_search_params():
    p = _sibling_module("board_semantic_probe")
    fn = getattr(p, "search", None) if p else None
    if fn is None:
        return None
    try:
        return inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return None


def resolve_search_param(spec_rec, arg_names: tuple, params) -> tuple:
    """지원 인자의 선언값·출처를 해석한다. 미확인 값은 (None, 사유).

    입력 키의 존재로 명시적 null과 생략을 구분한다. 시그니처를 확인하지 못했거나
    지원하지 않는 인자는 입력에 있어도 사용된 검색 조건으로 기록하지 않는다.
    """
    if params is None:
        return None, "board_semantic_probe.search 시그니처 미해결(import 실패) — 값 미상"
    supported = [(k, params[k]) for k in arg_names if k in params]
    if not supported:
        return None, ("board_semantic_probe.search 가 " + "/".join(arg_names)
                      + " 인자를 갖지 않음 — 이 파라미터는 검색 호출에 실리지 않음")
    for k, _ in supported:
        if spec_rec is not None and k in spec_rec:
            return spec_rec[k], f"probe spec `{k}`"
    for k, prm in supported:
        if prm.default is not inspect.Parameter.empty:
            return prm.default, f"board_semantic_probe.search({k}=) 기본값"
    return None, ("board_semantic_probe.search 지원 인자 " + "/".join(k for k, _ in supported)
                  + " 에 입력값·기본값 없음 — 값 미상")


def _probe_rows(records: list, source: str):
    """이름은 한 요청을 식별한다. 해당 요청의 여러 hit는 한 행에 보존한다."""
    seen = set()
    for row in records:
        if not isinstance(row, dict):
            continue
        name = row.get("name")
        if not _nonblank(name):
            yield None, row
            continue
        if name in seen:
            raise ValueError(f"{source}에 중복 probe 이름 {name!r} — 요청마다 다른 이름을 지정하세요")
        seen.add(name)
        yield name, row


def build_probe_records(results: list, specs: list) -> tuple:
    """요청과 결과를 고유한 이름으로 연결하고 spec에서 찾지 못한 이름도 반환한다."""
    by_name = {name: spec for name, spec in _probe_rows(specs or [], "--probes") if name}
    params = _driver_search_params()
    rows, unmatched = [], []
    for name, res in _probe_rows(results, "--probe-results"):
        spec_rec = by_name.get(name)
        if spec_rec is None:
            unmatched.append(name)
        limit, lsrc = resolve_search_param(spec_rec, PROBE_LIMIT_ARGS, params)
        thr, tsrc = resolve_search_param(spec_rec, PROBE_THRESHOLD_ARGS, params)
        # spec 을 못 받았는데 값이 잡혔다면 그것은 드라이버 기본값일 뿐 호출별 지정값이 아니다.
        caveat = " (probe spec 미제공 — 호출별 지정값 확인 불가)"
        if spec_rec is None and limit is not None:
            lsrc += caveat
        if spec_rec is None and thr is not None:
            tsrc += caveat
        row = dict(res)
        row["limit"] = limit
        row["score_threshold"] = thr
        row["search_params_source"] = {"limit": lsrc, "score_threshold": tsrc}
        rows.append(row)
    return rows, unmatched


def load_json_list(path, container_keys: tuple = ()) -> list:
    """JSON 리스트, 또는 지정 키 아래 리스트를 담은 객체를 받아 리스트로 편다."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in container_keys:
            v = data.get(k)
            if isinstance(v, list):
                return v
            if isinstance(v, dict):
                for kk in ("receipts", "records", "items"):
                    if isinstance(v.get(kk), list):
                        return v[kk]
    raise SystemExit(f"{path}: JSON 리스트(또는 {list(container_keys)} 아래 리스트)를 기대함")


def _sidecar_text(sidecar: list) -> str:
    return "".join(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n" for r in sidecar)


def _load_existing(log_path: Path) -> dict:
    if not log_path.exists():
        return {}
    existing = _strict_receipt_json(log_path.read_bytes())
    if not isinstance(existing, dict):
        raise SystemExit(f"{log_path}: retrieval_log must be a JSON object")
    return existing


def _probe_names(log: dict) -> set:
    return {row["name"] for key in ("probes", "discovery_probes")
            if isinstance(log.get(key), list) for row in log[key]
            if isinstance(row, dict) and _nonblank(row.get("name"))}


def _has_regeneration_history(log: dict, prov: dict) -> bool:
    return any(holder.get(key) for holder in (log, prov) for key in REGEN_RECORD_KEYS)


def _check_regeneration_probes(event: dict, recorded: set) -> None:
    names = event.get("reprobed")
    if not _nonblank(event.get("reason")) or not _names(names) or not set(names) <= recorded:
        raise ValueError("reason과 조회 기록에 있는 probe 이름 목록 reprobed가 필요합니다")


def refuse_unrecorded_rebind(existing: dict, new_hash: str | None) -> None:
    """첫 봉인과 본문 변경은 최신 재생성 기록에 대조하고 기존 봉인은 보존한다."""
    prov = existing.get("provenance")
    prov = prov if isinstance(prov, dict) else {}
    prior = prov.get("answer_sha256")
    prior = prior.strip().lower() if _nonblank(prior) else None
    if not _has_regeneration_history(existing, prov):
        if prior and new_hash and prior != new_hash.lower():
            raise SystemExit("기존 answer_sha256과 본문이 다릅니다. 재생성 후 --regenerations로 기록하세요")
        return
    if not new_hash:
        raise SystemExit("재생성 기록과 대조할 답변 원본을 확인하세요 (--answer)")
    latest = getattr(_sibling_module("audit_answer"), "_latest_regeneration", None)
    if latest is None:
        raise SystemExit("감사 리더(audit_answer)를 읽지 못해 재생성 기록을 대조할 수 없습니다")
    event, after = latest(existing, prov)
    if new_hash.lower() != after:
        if prior == new_hash.lower():
            return
        raise SystemExit("최신 재생성 기록의 answer_sha256_after와 본문을 확인하세요. "
                         "재생성 후 --regenerations로 새 기록을 추가하세요")
    # probe 목록이 없는 구형 봉인 원장은 리더의 해시 판정을 따른다.
    if not prior or "probes" in existing or "discovery_probes" in existing:
        try:
            _check_regeneration_probes(event, _probe_names(existing))
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc


def seal_answer(log_path: Path, explicit, dry_run: bool, workflow_dirs=()) -> int:
    """기존 로그에 현재 답변의 경로·해시·기록 시각을 갱신한다.

    선택한 workflow의 근거 연결을 검증하고 재생성 기록과 해시를 대조한다.
    나머지 조회 기록과 재생성 이력은 보존하며, dry_run이면 변경 계획만 출력한다."""
    existing = _load_existing(log_path)
    if not existing:
        raise SystemExit(f"{log_path}: --seal-answer 는 기존 원장에만 쓴다")
    prior = existing.get("provenance")
    binding = build_answer_binding(log_path, explicit, prior)
    if not binding["answer_sha256"]:
        raise SystemExit(f"답변 본문의 경로·해시를 확인하지 못함: {binding['answer_binding_note']}")
    if workflow_dirs or "evidence_workflows" in existing:
        sys.path.insert(0, str(PROJECT_ROOT / "scripts/common"))
        from common.evidence_workflow import verified_binding, verify_registered
        artifact, _ = resolve_answer_path(log_path, explicit, prior)
        registered = list(existing.get("evidence_workflows", []))
        verify_registered(registered, artifact, root=PROJECT_ROOT)
        for directory in workflow_dirs:
            entry = verified_binding(Path(directory), artifact, root=PROJECT_ROOT)
            if entry not in registered:
                registered.append(entry)
        existing["evidence_workflows"] = registered
    refuse_unrecorded_rebind(existing, binding["answer_sha256"])
    prov = dict(prior) if isinstance(prior, dict) else {}
    prior_hash = prov.get("answer_sha256")
    prov.update(binding)
    existing["provenance"] = prov
    if dry_run:
        print(json.dumps({"log": str(log_path), **binding, "prior_answer_sha256": prior_hash},
                         ensure_ascii=False, indent=2))
        return 0
    write_json_atomic(log_path, existing)
    if prior_hash and prior_hash != binding["answer_sha256"]:
        print(f"기존 answer_sha256 을 재생성 레코드가 선언한 해시로 교체했다 ({prior_hash[:12]}… -> "
              f"{binding['answer_sha256'][:12]}…).", file=sys.stderr)
    print(f"sealed {binding['answer_ref']} -> {log_path.name} "
          f"({binding['answer_sha256'][:12]}…)", file=sys.stderr)
    return 0


def _strict_receipt_json(raw: bytes):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate receipt JSON key")
            result[key] = value
        return result
    def invalid(value):
        raise ValueError(f"non-finite receipt JSON value: {value}")
    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            invalid(value)
        return number
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                      parse_constant=invalid, parse_float=finite)


_AUDIT_INPUTS = {
    "toc_sweep": "규격별 spec, sections_enumerated, candidates_read 레코드",
    "hit_dispositions": "hit별 chunkId, reason, read_chars 레코드 (하위 순위는 사유만 가능)",
    "corpus_membership_receipts": "corpus_membership.py --out의 조회 기록",
    "regenerations": "reason, reprobed(기록된 probe 이름 목록), answer_sha256_after 이력 추가",
}


def _nonblank(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _names(value) -> bool:
    return isinstance(value, list) and bool(value) and all(map(_nonblank, value))


def _records(value, fields: set) -> list:
    rows = value if isinstance(value, list) else [value]
    if not rows or not all(isinstance(row, dict) and row for row in rows):
        raise ValueError("비어 있지 않은 JSON 레코드 또는 레코드 목록이 필요합니다")
    # 감사 리더는 중첩 객체도 순회한다. 각 입력에 다른 규칙의 근거가 섞이지 않게 한다.
    for row in rows:
        extra = row.keys() - fields
        if extra:
            raise ValueError(f"지원하지 않는 필드: {sorted(extra)}")
    return rows


def _check_toc_sweep(value) -> None:
    spec_pattern = _reader_regex("_TOC_SPEC_RE", r"\d{2}\.\d{3}(?:-\d{1,2})?")
    for row in _records(value, {"spec", "sections_enumerated", "candidates_read"}):
        sections = row.get("sections_enumerated")
        if (not _nonblank(row.get("spec")) or not spec_pattern.fullmatch(row["spec"])
                or not ((type(sections) is int and sections > 0) or _names(sections))
                or not _names(row.get("candidates_read"))):
            raise ValueError("spec, sections_enumerated(양의 정수 또는 절 목록), candidates_read(읽은 절 목록)가 필요합니다")


def _check_dispositions(value) -> None:
    # Rule 33은 레코드·{note, records}·ID별 매핑을 읽는다. 하위 순위의 사유만
    # 기재한 기록에는 열람량을 만들어 넣지 않는다. 순위별 충족 여부는 감사에서 본다.
    if isinstance(value, dict) and "records" in value:
        if (not isinstance(value["records"], list) or set(value) - {"note", "records"}
                or not isinstance(value.get("note", ""), str)):
            raise ValueError("처분 묶음에는 records 목록과 선택 사항인 note를 사용하세요")
        value = value["records"]
    id_fields = {"chunkId", "chunk_id", "docId", "chunkIds"}
    if isinstance(value, dict) and not (id_fields | {"reason", "read_chars", "note"}) & value.keys():
        rows = []
        for cid, details in value.items():
            row = details if isinstance(details, dict) else {"reason": details}
            if id_fields & row.keys():
                raise ValueError("ID별 처분 매핑에서는 ID를 키에만 지정하세요")
            rows.append({"chunkId": cid, **row})
        value = rows
    for row in _records(value, id_fields | {"reason", "read_chars"}):
        cid = row.get("chunkId") or row.get("chunk_id") or row.get("docId")
        if (len(id_fields & row.keys()) != 1 or not (_nonblank(cid) or _names(row.get("chunkIds")))
                or not _nonblank(row.get("reason"))):
            raise ValueError("chunkId와 처분 사유 reason이 필요합니다")
        if "read_chars" in row and (type(row["read_chars"]) is not int or row["read_chars"] < 0):
            raise ValueError("read_chars는 0 이상의 정수여야 합니다")


def _membership_receipts(value) -> dict:
    # _membership_verdicts는 객체 아래의 목록을 읽는다. 원본 도구의 조회 범위도 보존한다.
    receipt = {"results": value} if isinstance(value, list) else value
    if (not isinstance(receipt, dict) or not isinstance(receipt.get("results"), list)
            or set(receipt) - {"tool", "collections", "results"}
            or receipt.get("tool", "corpus_membership.py") != "corpus_membership.py"):
        raise ValueError("corpus_membership.py의 results 목록이 필요합니다")
    collections = receipt.get("collections")
    if "collections" in receipt and not (collections == [] or _names(collections)):
        raise ValueError("collections는 컬렉션 이름 목록이어야 합니다")
    fields = {"spec", "verdict", "collections_searched", "method", "qdrant_hits", "disk_dirs"}
    for row in _records(receipt["results"], fields):
        if (not _nonblank(row.get("spec")) or row.get("verdict") not in ("IN", "OUT")
                or not isinstance(row.get("method", ""), str)):
            raise ValueError("각 결과에 spec과 verdict(IN 또는 OUT)가 필요합니다")
        if "collections_searched" in row:
            count = row["collections_searched"]
            if type(count) is not int or count < 0 or (collections is not None and count != len(collections)):
                raise ValueError("collections_searched와 조회 범위를 확인하세요")
        if "qdrant_hits" in row or "disk_dirs" in row:
            hits, dirs = row.get("qdrant_hits"), row.get("disk_dirs")
            if (not isinstance(hits, list) or not (dirs == [] or _names(dirs))
                    or bool(hits or dirs) != (row["verdict"] == "IN")):
                raise ValueError("qdrant_hits·disk_dirs와 verdict가 일치해야 합니다")
            if hits:
                for hit in _records(hits, {"collection", "field", "sample_chunkId"}):
                    if (not _nonblank(hit.get("collection")) or not _nonblank(hit.get("field"))
                            or isinstance(hit.get("sample_chunkId"), (dict, list))):
                        raise ValueError("corpus_membership.py의 qdrant_hits 형식을 확인하세요")
    return receipt


def _append_regenerations(value, log: dict, actual_hash: str | None) -> list:
    """신규 레코드의 해시와 재실행한 probe 이름을 대조하고 과거 이력을 보존한다."""
    if not actual_hash:
        raise ValueError("재생성한 답변 원본을 확인하세요 (--answer)")
    recorded = _probe_names(log)
    prior = log.get("regenerations", [])
    if not isinstance(prior, (dict, list)):
        raise ValueError("기존 regenerations 이력의 형식을 확인하세요")
    history = list(prior) if isinstance(prior, list) else [prior]
    rows = _records(value, {"reason", "reprobed", "answer_sha256_after"})
    for row in rows:
        digest = row.get("answer_sha256_after")
        _check_regeneration_probes(row, recorded)
        if not isinstance(digest, str) or digest.lower() != actual_hash:
            raise ValueError("answer_sha256_after에 현재 답변 원본 바이트의 SHA256만 지정하세요")
    # 같은 입력의 즉시 재시도만 합친다. 중간에 다른 세대가 있다면 새 기록이다.
    if history[-len(rows):] != rows:
        history.extend(rows)
    return history


def _audit_updates(paths: dict, log: dict, log_path: Path, actual_hash: str | None) -> dict:
    """지정한 네 가지 입력만 갱신한다. 전체 검증 후 호출자가 한 번에 게시한다."""
    updates = {}
    for key, path in paths.items():
        try:
            if log_path.exists() and path.samefile(log_path):
                raise ValueError("로그 파일은 감사 입력과 분리하세요")
            value = _strict_receipt_json(path.read_bytes())
            if isinstance(value, dict) and set(value) == {key}:
                value = value[key]
            if key == "toc_sweep":
                _check_toc_sweep(value)
            elif key == "hit_dispositions":
                _check_dispositions(value)
            elif key == "corpus_membership_receipts":
                value = _membership_receipts(value)
            elif key == "regenerations":
                value = _append_regenerations(value, log, actual_hash)
            updates[key] = value
        except (OSError, ValueError, RecursionError) as exc:
            raise ValueError(f"--{key.replace('_', '-')} {path}: {exc}") from exc
    return updates


def _receipt_pointer(document, pointer: str):
    """Resolve RFC6901 tokens without treating JSON paths as filesystem paths."""
    if not isinstance(pointer, str) or pointer and not pointer.startswith("/"):
        raise ValueError("JSON pointer must be empty or start with /")
    tokens = [] if not pointer else pointer[1:].split("/")
    if any(re.search(r"~(?![01])", token) for token in tokens):
        raise ValueError("invalid JSON pointer escape")
    tokens = [token.replace("~1", "/").replace("~0", "~") for token in tokens]
    value = document
    for token in tokens:
        if isinstance(value, dict):
            value = value[token]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", token):
            value = value[int(token)]
        else:
            raise ValueError("JSON pointer does not address a value")
    return value, tokens


def _receipt_local_path(path: Path) -> Path:
    path = path.absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("receipt paths must not traverse symlinks")
    path = path.resolve()
    if not path.is_relative_to(PROJECT_ROOT.resolve()) or not path.is_file():
        raise ValueError("receipt must be an existing repository file")
    return path


def reference_receipts(log_path: Path, selections: list, dry_run: bool) -> int:
    """Replace exact duplicate historical JSON with references to existing bytes.

    Answer bindings and source-body blocks stay inline. Callers select historical
    metadata; this mode neither seals answers nor declares an execution successful.
    """
    log_path = _receipt_local_path(log_path)
    original = log_path.read_bytes()
    document = _strict_receipt_json(original)
    if not isinstance(document, dict) or not document or not selections:
        raise ValueError("references require an existing nonempty log and selections")
    protected = {"schema_version", "provenance", "full_chunk_reads", "grounding_fullbody",
                 "probes", "web_verification", "web_verification_declared", "independent_reviews",
                 "human_full_body_consumption", "regenerations", "regeneration", "regenerated",
                 "regeneration_records", "v3_catalog_enum", "_deliberation_context"}
    historical = {"before", "after", "history", "prior_pipeline_evidence", "historical_receipts"}
    encode = lambda value: json.dumps(value, ensure_ascii=False, allow_nan=False,
                                      separators=(",", ":")).encode("utf-8")
    plans, targets, sources = [], [], {}
    for target, source_name, pointer in selections:
        value, tokens = _receipt_pointer(document, target)
        if not tokens or tokens[0] in protected or tokens[0] not in historical:
            raise ValueError("answer-audit inputs cannot become opaque receipt references")
        if any(tokens[:len(old)] == old or old[:len(tokens)] == tokens for old in targets):
            raise ValueError("duplicate or overlapping receipt targets")
        source = _receipt_local_path(Path(source_name))
        if source == log_path or source.samefile(log_path):
            raise ValueError("log cannot reference itself or a hardlink alias")
        raw = source.read_bytes()
        if source in sources and sources[source] != raw:
            raise ValueError("source receipt changed between selections")
        selected, _ = _receipt_pointer(_strict_receipt_json(raw), pointer)
        if encode(value) != encode(selected):
            raise ValueError("inline value differs from the existing receipt")
        ref = {"path": str(source.relative_to(PROJECT_ROOT.resolve())),
               "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
               "json_pointer": pointer}
        plans.append((tokens, {"execution_receipt_reference": ref}))
        targets.append(tokens)
        sources[source] = raw
    for tokens, reference in plans:
        parent = document
        for token in tokens[:-1]:
            parent = parent[int(token)] if isinstance(parent, list) else parent[token]
        parent[int(tokens[-1]) if isinstance(parent, list) else tokens[-1]] = reference
    payload = (json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    result = {"references": len(plans), "dry_run": dry_run,
              "before_sha256": hashlib.sha256(original).hexdigest(),
              "after_sha256": hashlib.sha256(payload).hexdigest(),
              "before_bytes": len(original), "after_bytes": len(payload),
              "scope": "Exact selected JSON duplicates; source receipts, answer bindings and body blocks unchanged"}
    if not dry_run:
        temporary = None
        try:
            # 참조 원본을 교체 직전에 재확인하므로 여기서 임시 파일을 직접 준비한다.
            with tempfile.NamedTemporaryFile(dir=log_path.parent, prefix=".retrieval-references-",
                                             suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, log_path.stat().st_mode & 0o7777)
            if log_path.read_bytes() != original or any(p.read_bytes() != raw for p, raw in sources.items()):
                raise ValueError("log or source receipt changed before replacement")
            _receipt_local_path(log_path)
            for source in sources:
                _receipt_local_path(source)
            os.replace(temporary, log_path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    print(json.dumps(result, ensure_ascii=False))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--chunks", nargs="+", default=None,
                    help="board_fetch_chunks.py --out 산출물 (복수 가능)")
    ap.add_argument("--log", required=True, help="갱신·생성할 retrieval_log.json")
    ap.add_argument("--case", default=None, help="새 로그 생성 시 기록할 케이스 식별자")
    ap.add_argument("--answer", default=None,
                    help="대조할 답변 파일 (생략 시 로그 옆에서 찾음, 봉인은 --seal-answer 전용)")
    ap.add_argument("--probes", default=None,
                    help="probe spec (검색 파라미터 출처). board_semantic_probe.py 입력과 같은 파일")
    ap.add_argument("--probe-results", default=None,
                    help="board_semantic_probe.py 산출물 (hit 레코드)")
    ap.add_argument("--web-receipts", default=None,
                    help="외부 규범 문서 조회 기록 JSON (리스트 또는 web_verification/receipts 키)")
    for key, description in _AUDIT_INPUTS.items():
        ap.add_argument("--" + key.replace("_", "-"), type=Path, metavar="JSON", help=description,
                        action="append", default=[])
    ap.add_argument("--seal-answer", action="store_true",
                    help="본문 확정 후 기존 로그의 provenance.answer_* 경로·해시·시각을 갱신")
    ap.add_argument("--evidence-workflow", action="append", default=[], type=Path,
                    help="현재 답변 파일과 근거 연결을 검증할 운영 workflow 실행 폴더 (반복 가능)")
    ap.add_argument("--regenerate", action="store_true",
                    help="본문 미보존(legacy) 로그를 덮어쓸 때 필수 — 기존 board 산출물 보호")
    ap.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 검증한 변경 계획 출력")
    ap.add_argument("--reference-receipt", nargs=3, action="append", default=[],
                    metavar=("TARGET_POINTER", "SOURCE_FILE", "SOURCE_POINTER"),
                    help="기존 실행 기록과 동일한 과거 JSON을 상대경로·해시 참조로 기록")
    args = ap.parse_args()
    if args.evidence_workflow and not args.seal_answer:
        ap.error("--evidence-workflow requires --seal-answer")

    log_path = Path(args.log)
    paths = {}
    for key in _AUDIT_INPUTS:
        files = getattr(args, key)
        if len(files) > 1:
            ap.error(f"--{key.replace('_', '-')}에 전체 기록을 담은 파일 하나를 지정하세요")
        if files:
            paths[key] = files[0]
    chunk_options = any((args.case, args.probes, args.probe_results, args.web_receipts, args.regenerate))
    if args.reference_receipt:
        if any((args.seal_answer, args.chunks, args.answer, chunk_options, paths)):
            ap.error("--reference-receipt is a separate existing-log storage operation")
        try:
            return reference_receipts(log_path, args.reference_receipt, args.dry_run)
        except (OSError, ValueError, KeyError, IndexError, TypeError, RecursionError) as exc:
            ap.error(str(exc))
    if args.seal_answer:
        if args.chunks or chunk_options or paths:
            ap.error("근거와 재생성 이력을 먼저 기록한 뒤 --seal-answer를 따로 실행하세요")
        return seal_answer(log_path, args.answer, args.dry_run, args.evidence_workflow)
    if not args.chunks and (chunk_options or not paths):
        ap.error("--chunks 또는 기존 로그에 기록할 감사 입력을 지정하세요")

    existing = _load_existing(log_path)
    if not args.chunks and not existing:
        ap.error("새 로그에는 --chunks가 필요합니다")
    probe_rows, unmatched = [], []
    if args.probe_results:
        specs = load_json_list(args.probes, ("probes", "queries")) if args.probes else []
        try:
            probe_rows, unmatched = build_probe_records(
                load_json_list(args.probe_results, ("probes", "results")), specs)
        except ValueError as exc:
            ap.error(str(exc))

    prior = existing.get("provenance") or {}
    if not isinstance(prior, dict):
        ap.error("provenance는 JSON 객체여야 합니다")
    check_hash = bool(prior.get("answer_sha256") or args.regenerations
                      or _has_regeneration_history(existing, prior))
    answer_path = None
    if args.web_receipts or check_hash:
        answer_path, _ = resolve_answer_path(log_path, args.answer, prior)
    receipts, web_warn, coverage = [], [], None
    if args.web_receipts:
        receipts = [normalize_web_receipt(r)
                    for r in load_json_list(args.web_receipts, ("web_verification", "receipts"))
                    if isinstance(r, dict)]
        web_warn = web_receipt_warnings(receipts)
        if answer_path is not None:
            coverage = web_disclosure_coverage(
                answer_path.read_text(encoding="utf-8", errors="replace"), receipts)

    # 초안만 있는 새 로그는 본문 해시를 계산하지 않는다. 이미 봉인한 답변과 재생성
    # 이력의 대조는 읽기 전용이며, 새 봉인과 시각은 --seal-answer에서만 생성한다.
    actual_hash = _sha256_file(answer_path) if answer_path is not None and check_hash else None
    out = dict(existing)
    # 이번 실행에서 생성한 probe를 먼저 반영해 재생성 이력의 이름과 대조한다.
    for key, rows in (("probes", probe_rows), ("web_verification", receipts)):
        if not rows:
            continue
        prev = out.get(key)
        if isinstance(prev, list) and prev and len(prev) != len(rows):
            print(f"경고: `{key}` 를 {len(prev)}건 -> {len(rows)}건으로 교체한다.", file=sys.stderr)
        out[key] = rows
    try:
        updates = _audit_updates(paths, out, log_path, actual_hash)
    except ValueError as exc:
        ap.error(str(exc))
    out.update(updates)
    refuse_unrecorded_rebind(out, actual_hash)
    seal_notice = ("이전 답변의 봉인을 보존했습니다. 갱신한 근거로 감사와 독립 검토를 거쳐 "
                   "--seal-answer로 다시 봉인하세요." if prior.get("answer_sha256") else
                   "답변 확정 후 --seal-answer로 답변 경로·해시를 기록하세요.")
    if not args.chunks:
        if args.dry_run:
            print(json.dumps({"log": str(log_path), "audit_inputs": list(updates)}, ensure_ascii=False))
        else:
            write_json_atomic(log_path, out)
            print(f"updated {', '.join(updates)} -> {log_path.name}", file=sys.stderr)
            print(seal_notice, file=sys.stderr)
        return 0

    schema, suffix = _reader_contract()
    legacy = int(existing.get("schema_version") or 0) < schema
    if legacy and existing.get("full_chunk_reads") is not None and not args.regenerate:
        raise SystemExit(
            f"{log_path} is an existing body-less log. Rewriting it would replace a "
            f"delivered artifact's provenance with a fresh one; pass --regenerate only "
            f"if that is what you mean.")
    sidecar_path = log_path.with_name(log_path.stem + suffix)
    best = load_chunks(args.chunks)
    records, sidecar, stats, note = build_blocks(best, sidecar_path.name)

    sidecar_payload = _sidecar_text(sidecar)
    digest = hashlib.sha256(sidecar_payload.encode("utf-8")).hexdigest()
    # nonce가 같은 본문의 동시 실행도 서로의 미발행 파일을 정리하지 않게 한다.
    sidecar_path = log_path.with_name(log_path.stem + "." + digest + "." + uuid.uuid4().hex + suffix)
    note = _body_note(sidecar_path.name)

    if args.dry_run:
        print(json.dumps({"log": str(log_path), "sidecar": str(sidecar_path), **stats,
                          "schema_version": schema,
                          "n_probes": len(probe_rows), "n_web_receipts": len(receipts),
                          "audit_inputs": list(updates),
                          "answer_ref": prior.get("answer_ref"),
                          "answer_sha256": prior.get("answer_sha256"),
                          "answer_binding_note": prior.get("answer_binding_note"),
                          "web_warnings": web_warn,
                          "web_disclosures_unreceipted": coverage[2] if coverage else None},
                         ensure_ascii=False, indent=2))
        return 0

    # 본문 세대별 파일을 준비한 뒤 원장만 교체한다. 후단 실패가 이전 원장의
    # sidecar를 덮어쓰면 이전 bodies_sha256과 맞지 않으므로 기존 파일은 보존한다.
    if args.case and not out.get("case"):
        out["case"] = args.case
    out["schema_version"] = schema
    # 웹 조회 기록을 지원하는 writer임을 선언한다. 실제 조회 건수와 구분한다.
    # 이 선언이 있어야 리더가 [web: …] 인용의 기록 누락을 위반으로 판정한다.
    # 기록이 있는 경우에만 True로 쓰면 누락된 경우에 검사가 생략된다.
    out["web_verification_declared"] = True
    fcr = dict(out.get("full_chunk_reads") or {}) if isinstance(out.get("full_chunk_reads"), dict) else {}
    fcr.update({"note": note,
                "bodies_ref": sidecar_path.name,
                "bodies_sha256": digest,
                "n_records": stats["n_records"],
                "n_bodies": stats["n_bodies"],
                "n_missing": stats["n_missing"],
                "records": records})
    out["full_chunk_reads"] = fcr
    out["provenance"] = build_provenance(args.chunks, prior=prior, probes=out.get("probes"))
    # 전체 JSON 직렬화도 본문 파일을 쓰기 전에 끝낸다.
    log_payload = json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if log_path.is_symlink() or sidecar_path.is_symlink():
        raise ValueError("회수 원장과 본문 sidecar는 심볼릭 링크를 사용할 수 없습니다")
    new_sidecar = not sidecar_path.exists()
    try:
        if new_sidecar:
            write_text_atomic(sidecar_path, sidecar_payload)
        elif sidecar_path.read_bytes() != sidecar_payload.encode("utf-8"):
            raise ValueError("기존 sidecar 경로의 본문 내용이 다릅니다")
        write_text_atomic(log_path, log_payload)
    except BaseException:
        # 교체 직후에도 예외가 발생할 수 있다. 현재 원장이 참조하는 본문과,
        # 원장 상태를 읽을 수 없어 게시 여부가 불확실한 본문은 보존한다.
        if new_sidecar:
            try:
                current = _load_existing(log_path)
            except (OSError, ValueError):
                pass
            else:
                current_reads = current.get("full_chunk_reads")
                if not isinstance(current_reads, dict) or current_reads.get("bodies_ref") != sidecar_path.name:
                    sidecar_path.unlink(missing_ok=True)
        raise

    for w in web_warn:
        print(f"경고: {w}", file=sys.stderr)
    if coverage and coverage[2]:
        print(f"경고: 본문 `[web: …]` 인용에 대응하는 조회 기록이 없는 핸들 — {', '.join(coverage[2])}",
              file=sys.stderr)
    if unmatched:
        print(f"경고: probe spec 에서 못 찾은 probe {len(unmatched)}건 "
              f"({', '.join(str(n) for n in unmatched[:4])}) — 검색 파라미터는 드라이버 기본값 기준",
              file=sys.stderr)
    print(seal_notice, file=sys.stderr)

    print(f"wrote {stats['n_records']} record(s), {stats['n_bodies']} body/bodies "
          f"({stats['n_missing']} missing), {len(probe_rows)} probe(s), "
          f"{len(receipts)} web receipt(s) -> {log_path.name} + {sidecar_path.name}",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
