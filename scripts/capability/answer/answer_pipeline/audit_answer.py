#!/usr/bin/env python3
"""audit_answer.py — 답변·회수 기록·audit trail의 규칙 조건을 검사한다.

Spec: scripts/capability/answer/answer_pipeline/system_prompt.md §0 및 Critical rules.
검사 목록과 번호별 대응표는 docs/capability/answer/flywheel/lessons/rule_registry.yaml에서
확인한다. 규칙 추가 시 구현과 대응표를 함께 갱신한다.
Ontology: ontology/config/feature_catalog.yaml (Rule 25의 그룹 정의 등).

본문 표현, 식별자·인용 span, 회수 기록과 산출물 해시를 규칙별로 검사한다.
결과는 blocking·advisory·n/a로 분류하며, 일부 검사는 로그나 live 본문을 사용한다.
다음은 주요 검사의 요약이며 전체 목록은 규칙 등록부와 호출부에서 확인한다.

- Rule 4: 표 헤더·굵은 글씨의 영문 라벨을 glossary_check와 로그로 대조한다(advisory).
- Rule 17: DIRECT 행의 ID·span을 저장 본문 및 필요 시 같은 ID의 live 본문과 대조한다.
- Rule 25: 제목별 블록의 카탈로그 구성원·그룹 절 조합에 비교·구분 표지를 요구한다.
- Rule 26: 메타 정보만 제시한 패턴을 검사하고, 로그의 items_extracted가 있으면
  본문에 포함된 항목의 비율이 50% 이상인지 확인한다.
- RELEASE-SCOPE: 질문의 범위 선언·릴리스 언급, 답변의 범위 선언 순으로 기준을
  선택하고 이후 릴리스 표기와 범위 구분 설명을 대조한다.

사용:
  python3 scripts/capability/answer/answer_pipeline/audit_answer.py \
      --answer docs/capability/answer/cases/sr_standards_board/RAN2_case/<case>/01_spectra_answer.md
  python3 ... --all      # docs/capability/answer/cases/**/*spectra_answer*.md
  python3 ... --all --strict   # blocking 실패가 있으면 exit 1
LLM 호출: 없음. 필요한 grounding 대조는 Qdrant REST를 사용한다.

## Changelog
- 4.2.0: Rule 17의 저장 본문 불일치 시 live full-body 대조를 추가했다.
  span 비교에는 Unicode·공백 정규화, 구두점 주변 공백 제거, ASN.1의 전체 공백 제거를
  적용한다. ID의 회수 기록 포함 여부는 별도로 검사한다.
"""

from __future__ import annotations

__version__ = "4.2.0"

import argparse
import datetime
import hashlib
import io
import json
import math
import os
import re
import sys
import stat
import unicodedata
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path, PurePosixPath

import yaml

import spec_registry  # spec → WG/partition 해석의 단일 SoT (리터럴 매핑 금지)
import _audit_code_neutrality as _code_neutrality

# generalized invented-label grounding (Rule 4) — reuse glossary_check's mechanism (single SoT)
from glossary_check import (
    is_common_term as _gloss_is_common_term,
    extract_labels as _gloss_extract_labels,
    get_log_text as _gloss_log_text,
)

sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents
                           if (p / ".git").exists()) / "scripts" / "common" / "common"))
import axis  # noqa: E402
from capability_members import defines_member  # noqa: E402
from script_markup import ScriptMarkup  # noqa: E402

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())

#: 이 감사기가 판정하는 TSG. **사유**: 인용 정규식이 RAN 문서 번호만 알고, 아래
#: corpus·ontology 경로도 RAN 축이다. 선언을 지우면 경로 검사에서 위반으로 분류된다.
COVERED_TSGS = ("RAN",)


def check_rule_4_no_invented_label(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 4 — 표 헤더·굵은 글씨의 영문 라벨을 회수 기록과 대조한다(advisory).

    라벨 후보와 retrieval_log를 glossary_check에 전달한다. 공통어를 제외한
    길이 4 이상의 단어가 둘 이상이고 그 단어가 로그에 하나도 없으면 후보로 보고한다.
    실재 용어인지 새로 만든 용어인지는 별도 검토하며, 로그가 없으면 대조를 생략한다."""
    if not retrieval_log:
        return {"rule": "4 (no invented label)", "passed": True, "violations": [],
                "note": "no retrieval_log — invented-label grounding skipped"}
    log_text = _gloss_log_text(retrieval_log)
    labels = _gloss_extract_labels(text)
    pool = set(labels.get("table_headers", []) + labels.get("bold_emphasis", []))
    found = []
    for label in sorted(pool):
        ll = label.lower().strip()
        if not ll or ll in log_text:
            continue
        if _gloss_is_common_term(label):
            continue
        # 라벨 후보에서 한글·구두점·긴 구절을 제외한다.

        if any("가" <= c <= "힣" for c in label):
            continue
        if any(ch in label for ch in (",", ":", "—", "·", ";")) \
                or label.rstrip().endswith((".", "?", "!")):
            continue
        if len(label.split()) > 6:
            continue
        words = re.findall(r"[A-Za-z][A-Za-z0-9_\-]*", label)
        if any(_gloss_is_common_term(w) for w in words):
            continue
        meaningful = {w.lower() for w in words if len(w) >= 4 and not _gloss_is_common_term(w)}
        if len(meaningful) < 2:
            continue  # 단일 강조어/약어는 invented-label class 아님
        # defect audit / honest-disclosure 컨텍스트(라벨을 '오류 예시'로 인용) 면제
        i = text.find(label)
        ctx = text[max(0, i - 150):i + 50] if i >= 0 else ""
        if any(mk in ctx for mk in [
            "invented label", "❶", "defect", "audit trail", "previously cited",
            "Rule 4", "imaginary label", "오류 예시", "previously"
        ]):
            continue
        if sum(1 for w in meaningful if w.lower() in log_text) == 0:
            found.append(label)
    return {"rule": "4 (no invented label)", "passed": len(found) == 0,
            "violations": found}


# 수집 범위 진술을 찾는다. 단독 부재 진술은 제외한다.

_WID_DISCLOSURE_RE = re.compile(
    r"not\s+indexed|by\s+design|out\s+of\s+scope|outside\s+the\s+(?:collected\s+)?scope"
    r"|미수집|수집\s*(?:범위\s*)?(?:밖|외)|수집(?:되지|하지)\s*않|수집\s*대상\s*(?:이\s*)?아"
    r"|색인(?:되지|하지)\s*않|의도적으로\s*(?:제외|수집하지)|범위\s*(?:에서\s*)?제외",
    re.IGNORECASE,
)


def check_rule_9_wid_honest_disclosure(text: str) -> dict:
    """Rule 9 — RP-WID 부재 honest disclosure."""
    # 범위 설명의 기관명과 내부 식별자를 구분한다.

    has_disclosure = bool(_WID_DISCLOSURE_RE.search(text))
    return {"rule": "9 (WID honest disclosure)", "passed": has_disclosure,
            "violations": [] if has_disclosure else
            ["수집 범위를 밝히는 진술이 없음 — 부재를 말하려면 그것이 수집 범위 밖이라는 "
             "사실을 독자 언어로 진술해야 한다."]}


def check_rule_13_specific_rp_citation(text: str) -> dict:
    """Rule 13 — RP-* 인용의 코퍼스 존재 여부와 주변 설명을 확인한다.

    코퍼스에 없는 번호는 주변에 범위·검증 상태를 설명하는 표지가 있어야 한다.
    이 검사는 advisory이며, 인용의 출처 대조는 CITATION-EXISTENCE가 담당한다.
    """
    # Pattern: RP- followed by 4-6 digits
    rp_cites = re.findall(r'\bRP-\d{4,6}\b', text)
    # Filter: those without honest disclosure context
    suspicious = []
    # corpus 실재 RP-는 정당(EP-1 RP-WID 미수집 케이스 아님 — 예: CR 승인 plenary RP-251118).
    # RP- 존재성 판정은 신규 CITATION-EXISTENCE 게이트가 담당하므로 여기선 corpus-present 를 skip
    # → Rule13 ↔ CITATION-EXISTENCE 중복/충돌 제거.
    corpus_ids = _load_corpus_tdoc_ids() if rp_cites else set()
    for cite in set(rp_cites):
        if cite in corpus_ids:
            continue  # corpus 실재 = 미수집 WID 인용 아님
        # Check if cite is in honest disclosure context
        cite_idx = text.find(cite)
        if cite_idx == -1: continue
        context = text[max(0, cite_idx-100):cite_idx+200]
        if "not in retrieval" in context or "not indexed" in context or "reference only" in context or "verified" in context:
            continue  # OK
        suspicious.append(cite)
    return {"rule": "13 (RP-* citation discipline)",
            "passed": len(suspicious) == 0,
            "violations": suspicious}


# TDoc 식별자를 로그·처리 산출물 인벤토리와 대조하고 외부 인용 예외를 처리한다.

_TDOC_CITE_RE = re.compile(r'\b(?:RP-\d{5,7}|R[1-6]-\d{6,8}|S[1-6]-\d{6,8})\b')
_CORPUS_TDOC_IDS = None


def _load_corpus_tdoc_ids() -> set:
    """처리 산출물의 TDoc/WID 식별자 집합을 만들고 캐시한다.

    meetings/*/derived/*/Docs의 파일명, change-requests의 디렉터리·파일명,
    parsed_reports 본문에서 인식한 식별자를 합친다. 원본 수집 전체의 인벤토리와는
    구분하며, 각 경로를 읽는 중 발생한 오류는 해당 경로에서 건너뛴다."""
    global _CORPUS_TDOC_IDS
    if _CORPUS_TDOC_IDS is not None:
        return _CORPUS_TDOC_IDS
    ids = set()
    # Primary: real TDoc file inventory (filename = authoritative existence)
    base = PROJECT_ROOT / "data/corpus/tsg/RAN/formal/meetings"
    if base.exists():
        for docs_dir in base.glob("*/derived/*/Docs"):
            try:
                for entry in docs_dir.iterdir():
                    m = _TDOC_CITE_RE.search(entry.name)
                    if m:
                        ids.add(m.group(0))
            except OSError:
                continue
    # Also: CR packs — data/.../change-requests/{WG}/.../{RP-XXXXXX}/{CR files}.
    # plenary RP- 폴더명 + CR 파일명(R*-/RP-/S*-)도 실재 corpus ID (예: CR 승인 plenary RP-251118).
    cr = PROJECT_ROOT / "data/corpus/tsg/RAN/formal/change-requests"
    for wg_derived in cr.glob("*/derived"):
        for p in wg_derived.rglob("*"):
            m = _TDOC_CITE_RE.search(p.name)
            if m:
                ids.add(m.group(0))
    # Supplement: parsed_reports content (TDocs referenced but not downloaded)
    pr = PROJECT_ROOT / "ontology/output/tsg/RAN/formal/parsed_reports"
    if pr.exists():
        for f in pr.rglob("*.json"):
            try:
                ids.update(_TDOC_CITE_RE.findall(f.read_text(errors="ignore")))
            except Exception:
                continue
    _CORPUS_TDOC_IDS = ids
    return ids


_WEB_DISCLOSURE_RE = re.compile(r'\[\s*web\s*:((?:[^\[\]]|\[[^\[\]]*\])*)\]', re.I)
_ARTIFACT_HANDLE_RE = re.compile(r'[(（]\s*([A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+)\s*[)）]')
_HANDLE_TOKEN_RE = re.compile(r'[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\Z')
_EXT_DESIGNATION_RE = re.compile(
    r'\b(?:TS|TR|EN)\s*1([2-9]\d)[\s. ]{0,2}(\d{3})((?:\s*-\s*\d{1,2}){0,2})', re.I)
_URL_ONLY_RE = re.compile(r'https?://\S+\Z')
_DIGIT_RUN_RE = re.compile(r'\d{5,}')


def _receipt_records(retrieval_log):
    """Yield (record, handles, URLs), keeping each receipt's fields together.

    A handle can be a record value or the key directly containing that record.
    Parent/sibling URLs and unsuccessful HTTP responses supply no binding.
    """
    def walk(node, alias=None):
        if isinstance(node, dict):
            urls = {v.strip() for v in node.values()
                    if isinstance(v, str) and _URL_ONLY_RE.fullmatch(v.strip())}
            codes = [node[k] for k in ("http_code", "status_code") if k in node]
            success = all(type(code) is int and 200 <= code < 300 for code in codes)
            handles = {v.strip() for v in node.values()
                       if isinstance(v, str) and _HANDLE_TOKEN_RE.fullmatch(v.strip())}
            if alias:
                handles.add(alias)
            handles.update(k for k, v in node.items()
                           if isinstance(k, str) and _HANDLE_TOKEN_RE.fullmatch(k)
                           and isinstance(v, str) and v.strip() in urls)
            if urls and success:
                yield node, handles, urls
            for key, val in node.items():
                child_alias = (key if isinstance(key, str)
                               and _HANDLE_TOKEN_RE.fullmatch(key) else None)
                yield from walk(val, child_alias)
        elif isinstance(node, list):
            for item in node:
                yield from walk(item, alias)

    yield from walk(retrieval_log)


def _receipt_bindings(retrieval_log) -> dict:
    """Artifact handle → URLs retained in that handle's own receipt."""
    bindings = {}
    for _, handles, urls in _receipt_records(retrieval_log):
        for handle in handles:
            bindings.setdefault(handle, set()).update(urls)
    return bindings


_RECEIPT_IDENTITY_KEYS = frozenset((
    "document_id", "doc_id", "spec_id", "tdoc_id", "tdoc", "id", "title", "filename",
))


def _receipt_subject_ids(record, urls, extractor):
    """Use explicit source identity first; a query or body mention is not its subject."""
    ids = set()
    for key, value in record.items():
        if key in _RECEIPT_IDENTITY_KEYS and isinstance(value, str):
            ids.update(extractor(value))
    return ids or {identifier for url in urls for identifier in extractor(url)}


def _web_tdoc_receipt_matches(identifier, contexts, retrieval_log):
    for context in contexts:
        handles = {handle for disclosure in _WEB_DISCLOSURE_RE.finditer(context)
                   for handle in _ARTIFACT_HANDLE_RE.findall(disclosure.group(1))}
        for record, record_handles, urls in _receipt_records(retrieval_log):
            if (handles & record_handles and identifier in
                    _receipt_subject_ids(record, urls, _TDOC_CITE_RE.findall)):
                return True
    return False


def _web_quote_receipt_matches(span, context, retrieval_log):
    """Bind a disclosed quotation to one source's identity, URL and retained body.

    PDF receipts use the page/hash verification path instead. A neighbouring
    record cannot supply a missing identity, handle or body for this receipt.
    """
    disclosures = list(_WEB_DISCLOSURE_RE.finditer(context))
    if not disclosures:
        return False
    handles = {handle for disclosure in disclosures
               for handle in _ARTIFACT_HANDLE_RE.findall(disclosure.group(1))}
    citation = context.replace(span, "")
    doc_ids = _web_doc_ids_in(citation)
    tdoc_ids = set(_TDOC_CITE_RE.findall(citation))
    if not (handles or doc_ids or tdoc_ids):
        return False
    for record, record_handles, urls in _receipt_records(retrieval_log):
        if (record.get("content_type") == "application/pdf"
                or "selected_complete_pages" in record
                or any(re.search(r"\.pdf(?:[?#]|$)", url, re.I) for url in urls)):
            continue
        if handles and not handles & record_handles:
            continue
        if doc_ids and not doc_ids <= _receipt_subject_ids(record, urls, _web_doc_ids_in):
            continue
        if tdoc_ids and not tdoc_ids <= _receipt_subject_ids(record, urls, _TDOC_CITE_RE.findall):
            continue
        for key in _RECEIPT_BODY_KEYS:
            body = record.get(key)
            if not isinstance(body, str) or not _quote_in_body(span, body):
                continue
            digest = record.get(key + "_sha256")
            if digest is not None and digest != hashlib.sha256(body.encode()).hexdigest():
                continue
            return True
    return False


def _designations_in(body: str) -> list:
    """마킹 본문의 외부 배포처 지정번호 → (표기, 원 규격 환원형, 시리즈, 번호)."""
    found = []
    for m in _EXT_DESIGNATION_RE.finditer(body):
        series, number = m.group(1), m.group(2)
        parts = re.findall(r'\d+', m.group(3) or "")
        back = f"{series}.{number}" + "".join(f"-{p}" for p in parts)
        found.append((" ".join(m.group(0).split()), back, series, number))
    return found


def _designation_is_placed(back: str, cited_specs: set) -> bool:
    """환원한 규격 번호가 등록부 또는 본문 인용 집합에 포함되는지 반환한다.

    등록부 포함, 본문 인용 집합의 정확 일치, 파트 접두 관계 중 하나면 True다.
    두 출처에 동시에 포함될 것을 요구하지 않는다."""
    if spec_registry.is_registered(back) or back in cited_specs:
        return True
    return any(c == back or c.startswith(back + "-") or back.startswith(c + "-")
               for c in cited_specs)


def _designation_url_mismatch(series: str, number: str, url: str) -> list:
    """지정번호와 회수 URL 의 배포처 번호 정합 — 같은 체계의 번호가 URL 에 있을 때만 판정.

    외부 배포본 경로(`1{시리즈}{번호}`)와 원 배포처 경로(`{시리즈}{번호}`) 두 체계를 모두
    본다. 어느 체계의 번호도 URL 에 없으면 판정 대상이 아니다(회의록·첨부 등).
    """
    runs = _DIGIT_RUN_RE.findall(url)
    for band, key in ((f"1{series}", f"1{series}{number}"), (series, f"{series}{number}")):
        same = [r for r in runs if r.startswith(band) and len(r) >= len(key)]
        if same and not any(r.startswith(key) for r in same):
            return sorted(set(same))
    return []


def _web_disclosure_violations(text: str, retrieval_log: dict | None) -> list:
    """웹 출처 표기의 핸들·배포처 지정번호를 조회 기록과 대조한다.

    retrieval_log를 받으면 각 핸들에 URL이 연결된 기록이 있는지 검사한다.
    외부 배포처 지정번호를 등록 규격 또는 본문 인용 spec 번호와 대조하고,
    해당 핸들의 조회 URL에 다른 배포처 번호가 있는지도 확인한다.
    위반 내용을 문자열 목록으로 반환하며, 로그를 받지 않으면 핸들 대조를 생략한다.
    """
    bindings = _receipt_bindings(retrieval_log) if retrieval_log is not None else None
    cited_specs = set(_SPEC_NUM_RE.findall(text))
    violations = []
    for m in _WEB_DISCLOSURE_RE.finditer(text):
        body = m.group(1)
        handles = _ARTIFACT_HANDLE_RE.findall(body)
        if bindings is not None:
            for h in handles:
                if not bindings.get(h):
                    violations.append(
                        f"[web: …{h}…] — disclosure 가 지목한 회수 아티팩트가 retrieval_log 의 "
                        f"웹 조회 기록에 없음 → 면제 근거 부재(웹 마킹만으로 corpus 부재 인용을 "
                        f"통과시킬 수 없음)")
        for shown, back, series, number in _designations_in(body):
            if not _designation_is_placed(back, cited_specs):
                violations.append(
                    f"[web: …{shown}…] — 외부 배포처 지정번호가 {back} 로 환원되나 등록 규격에도 "
                    f"본문 인용 집합에도 없음 → 지정번호 오기(출처 추적 불가)")
            for h in handles:
                for url in sorted((bindings or {}).get(h, ())):
                    runs = _designation_url_mismatch(series, number, url)
                    if runs:
                        violations.append(
                            f"[web: …{shown}…({h})] — 지정번호가 해당 아티팩트 회수 URL 의 "
                            f"배포처 번호({', '.join(runs[:3])})와 불일치")
                        break
    return violations


def check_citation_existence(text: str, retrieval_log: dict | None = None) -> dict:
    """CITATION-EXISTENCE — 인용 ID의 출처와 [web:] 예외 조건을 검사한다.

    회수한 chunk의 식별자·본문, corpus의 문서 ID, 같은 문서의 웹 조회 기록을 대조한다.
    해당 출처가 없고 부재·참조용 표기도 없는 ID는 위반으로 기록한다.
    [web:] 표기의 핸들·URL 조건은 _web_disclosure_violations로 함께 검사한다.
    retrieval_log를 받지 않은 기존 호출에서는 웹 기록 대조를 생략한다."""
    rule = "CITATION-EXISTENCE (날조 차단: corpus|retrieval_log|[web:] 중 하나 필수 · [web:] 면제는 웹 조회 기록·지정번호 일치 조건부)"
    violations = _web_disclosure_violations(text, retrieval_log)
    cites = set(_TDOC_CITE_RE.findall(text))
    if not cites:
        return {"rule": rule, "passed": len(violations) == 0, "violations": violations}
    # Only source observations establish existence. A question, failed search, or
    # another web receipt mentioning the ID cannot license the citation by itself.
    log_bodies, log_chunks = _collect_retrieval_chunks(retrieval_log)
    log_ids = {identifier for value in (*log_chunks, *log_bodies.values())
               for identifier in _TDOC_CITE_RE.findall(value)}
    corpus_ids = _load_corpus_tdoc_ids()
    bindings = _receipt_bindings(retrieval_log) if retrieval_log is not None else None
    for c in sorted(cites):
        if c in log_ids or c in corpus_ids:
            continue
        # 각 규격 표기 위치에서 허용 고지가 있는지 확인한다.

        ctxs = [text[max(0, m.start() - 130):m.start() + 130]
                for m in re.finditer(re.escape(c), text)] or [""]
        if any(re.search(r'not in retrieval|not indexed|reference only|부재|미존재|absent|날조|fabricat',
                         ctx, re.I) for ctx in ctxs):
            continue
        marked = [ctx for ctx in ctxs
                  if re.search(r'\[web', ctx, re.I) or re.search(r'\bweb\s*:', ctx, re.I)]
        if marked:
            if bindings is None:
                continue
            if _web_tdoc_receipt_matches(c, marked, retrieval_log):
                continue
            violations.append(
                f"{c} — corpus/retrieval_log 부재 + [web:]마킹이 웹 조회 기록의 인용 핸들을 "
                f"지목하며 같은 문서 식별자를 확인하지 못함 → 면제 미발급")
            continue
        violations.append(f"{c} — corpus/retrieval_log 부재 + [web:]마킹·disclosure 없음 → 날조(citation-laundering) 의심")
    return {"rule": rule, "passed": len(violations) == 0, "violations": violations}


# Rel-NN과 Release NN을 찾는다. 번호의 상한은 고정하지 않는다.

_RELEASE_TAG_RE = re.compile(r'\bRel(?:-|ease\s+)\d{1,2}\b', re.IGNORECASE)


def check_rule_16_ie_enum(text: str) -> dict:
    """Rule 16 — IE family table 존재 (release mapping)."""
    has_ie_table = bool(re.search(r'\|\s*ieName\s*\|', text))
    has_release_col = bool(_RELEASE_TAG_RE.search(text))
    return {"rule": "16 (Feature-aware IE enum)",
            "passed": has_ie_table and has_release_col,
            "violations": [] if (has_ie_table and has_release_col) else ["Missing IE family table or release mapping"]}


def check_rule_19_ie_verbatim(text: str) -> dict:
    """Rule 19 — IE body verbatim (```asn1 block)."""
    asn1_blocks = re.findall(r'```asn1', text)
    return {"rule": "19 (IE body verbatim ASN.1)",
            "passed": len(asn1_blocks) >= 1,
            "violations": [] if len(asn1_blocks) >= 1 else ["No ```asn1 block found"]}


def check_rule_20_capability_verbatim(text: str) -> dict:
    """Rule 20 — capability mandatory/optional verbatim + ASN.1 marker patterns."""
    # Capability spec body patterns (Rule 20 본질)
    # mandatory/optional 의무 표지만 센다. 적용 대역 한정자("FR2 only" 류)는 어디에
    # 적용되는지를 말할 뿐 의무 여부를 말하지 않으며, 한 대역의 인스턴스를 박아 두면
    # 답변이 어느 대역을 인용했는지에 따라 점수가 갈린다.
    cap_patterns = ["which are optional", "is mandated to set", "shall support",
                    "shall also indicate", "mandatory", "at least to",
                    "indicates support of", "Indicates support of"]
    # ASN.1 OPTIONAL/Need markers (Rule 19/20 cross — ASN.1 본문에 capability marker)
    asn1_markers = ["OPTIONAL", "-- Need M", "-- Need R", "-- Need N", "-- Need S",
                    "-- Cond"]
    cap_found = [p for p in cap_patterns if p in text]
    asn1_found = [p for p in asn1_markers if p in text]
    total = len(cap_found) + min(len(asn1_found), 3)  # ASN.1 max 3 counted
    return {"rule": "20 (Capability verbatim)",
            "passed": total >= 2,
            "violations": [] if total >= 2 else [f"Only {total} markers (cap: {cap_found}, asn1: {asn1_found[:3]})"]}


def check_rule_21_vocab_gap_disclosure(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 21 — 어휘 조회 관련 키나 선언이 로그에 있는지 검사한다(advisory).

    retrieval_log의 직렬화 내용에서 어휘 스냅샷·동의어 관련 키 또는 선언을 찾는다.
    답변 본문의 내부 필드명 노출은 요구하지 않는다. 로그가 없으면 대조를 생략한다.
    이 검사는 기록 표지의 존재를 확인하며 실제 도구 실행 여부를 입증하지는 않는다."""
    if not retrieval_log:
        return {"rule": "21 (Domain vocab consultation)", "passed": True, "violations": [],
                "note": "no retrieval_log — vocab consultation not verifiable"}
    blob = json.dumps(retrieval_log, ensure_ascii=False).lower()
    markers = [
        "activated_synonym_groups", "matched_features", "vocab_gaps",
        "capability_alias_map", "synonyms_version", "spec_mappings",
        "domain_synonyms", "domain vocab", "vocab_snapshot",
    ]
    found = [m for m in markers if m in blob]
    return {"rule": "21 (Domain vocab consultation)",
            "passed": len(found) > 0,
            "violations": [] if found else ["retrieval_log에 domain-vocab 활용 기록 없음 (vocab snapshot 키 부재)"]}


_CROSS_WG_MATRIX_PATH = PROJECT_ROOT / "docs/capability/answer/standards/cross_wg_retrieval.md"
_cross_wg_matrix_cache = None


def _load_cross_wg_matrix() -> list:
    """cross_wg_retrieval.md theme×WG matrix 파싱 (SoT, §4.6) → 행 리스트.

    각 행 = {theme, keywords:[len≥3 토큰], specs:set(전 WG열 spec), perf_req:set(bold RAN4 perf-req spec)}.
    teaching-to-the-test "38.133" 리터럴 제거 — 기대 cross-WG spec을 SoT 표에서 데이터구동 도출.
    """
    global _cross_wg_matrix_cache
    if _cross_wg_matrix_cache is not None:
        return _cross_wg_matrix_cache
    rows: list = []
    try:
        lines = _CROSS_WG_MATRIX_PATH.read_text(encoding="utf-8").splitlines()
    except OSError:
        _cross_wg_matrix_cache = rows
        return rows
    header_seen = False
    for ln in lines:
        s = ln.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if not cells:
            continue
        if cells[0].lower() == "theme":
            header_seen = True
            continue
        if not header_seen or set("".join(cells)) <= set("-: "):
            continue  # separator/pre-header row
        kw = [k for k in re.findall(r"[a-z0-9]+", cells[0].lower()) if len(k) >= 3]
        all_specs, perf_specs = set(), set()
        for cell in cells[1:]:
            specs = re.findall(r"\b3[0-9]\.\d{3}\b", cell)
            all_specs.update(specs)
            if "**" in cell:  # 굵은 글씨의 규격 번호를 perf_req 후보에 추가한다.
                perf_specs.update(specs)
        if all_specs:
            rows.append({"theme": cells[0], "keywords": kw,
                         "specs": all_specs, "perf_req": perf_specs})
    _cross_wg_matrix_cache = rows
    return rows


def check_rule_23_cross_wg(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 23 — 질문 주제에 대응하는 cross-WG spec 번호의 기록 여부를 검사한다.

    cross_wg_retrieval.md의 주제별 키워드를 답변에서 찾는다. 일치한 주제마다
    perf_req spec(없으면 specs) 중 하나가 답변 또는 retrieval_log에 있는지 확인한다.
    해당 번호가 없으면 위반으로 기록한다. 주제가 일치하지 않거나 표를 읽지 못하면
    검사 대상 없음으로 반환한다. 번호 언급 여부를 검사하며 실제 조회 성공까지 판정하지 않는다."""
    matrix = _load_cross_wg_matrix()
    t = text.lower()
    blob = t
    if retrieval_log:
        blob += " " + json.dumps(retrieval_log, ensure_ascii=False).lower()
    # word-boundary 매칭 — 짧은 theme 토큰(cho/tci/ltm 등)의 substring 오탐(echo/anchor) 방지
    def _theme_hit(kw: str) -> bool:
        return re.search(r"\b" + re.escape(kw) + r"\b", t) is not None
    matched = [row for row in matrix if any(_theme_hit(k) for k in row["keywords"])]
    if not matched:
        return {"rule": "23 (Cross-WG awareness)", "passed": True, "violations": [],
                "note": "no matrix theme matched — theme-specific cross-WG probe not pinned"}
    missing = []
    for row in matched:
        expected = row["perf_req"] or row["specs"]
        if not any(sp in blob for sp in expected):
            missing.append(
                f"{row['theme']}: 기대 cross-WG perf-req {sorted(expected)} 가 answer/retrieval_log에 없음")
    return {"rule": "23 (Cross-WG awareness)", "passed": len(missing) == 0,
            "violations": missing}


def check_rule_24_feature_catalog(text: str) -> dict:
    """Rule 24 — audit trail에 카탈로그 편향 고지 표지가 있는지 검사한다.

    일반 고지 문구의 부분문자열을 찾는다. 독자용 본문의 내부 용어 노출은
    check_audience_leak_primary에서 별도로 검사한다."""
    # 고지 문구의 부분문자열을 찾는다. 전체 문장 형식은 고정하지 않는다.

    has_self_bias = any(p in text for p in [
        "self-bias acknowledged", "self-curation",
    ])
    return {"rule": "24-audit (self-bias marker present)",
            "passed": has_self_bias,
            "violations": [] if has_self_bias else ["audit trail missing self-bias marker"]}


# =============================================================================
# 독자용 본문의 내부 용어 검사
# =============================================================================

# Terms that MUST NOT appear in primary answer (forbidden per system_prompt audience rule)
PRIMARY_FORBIDDEN_TERMS = [
    # system_prompt internal IDs (compiled regex covers any "Rule <N>" leak)
    "Per Rule", re.compile(r"Rule \d+"),
    # source-priority ladder labels (P1 corpus / P2 web) — internal jargon, reader doesn't know it.
    # beam-management P-1/P-2/P-3 are hyphenated so \bP[12]\b won't false-positive on them.
    re.compile(r"\bP[12]\b"), "우선순위 사다리", "priority ladder",
    "system_prompt", re.compile(r"교훈 \d+"),   # 번호 붙은 교훈 참조 — 특정 번호가 아니라 그 형태가 내부 참조다
    # retrieval payload field names (chunkId/multi-hop — were leaking past the check)
    "v3_catalog_enum", "_domain_vocab", "matched_features",
    "capability_enums", "items_extracted", "vocab_gaps", "section_enums",
    "ie_enums", "items_extracted_count", "chunkId", "multi-hop", "_multi_hop",
    # 내부 필드명과 도구 이름의 본문 노출을 찾는다.

    "disjoint_with", "disjoint_feature_groups", "co_located_sections",
    # 번호가 붙은 hop 표기를 찾는다. 일반적인 first hop 표현은 제외한다.

    re.compile(r"\bhop\s*\d+\b|\b\d+-hop\b", re.IGNORECASE),
    # 도구 고유 이름을 검사한다. 일반 동작을 나타내는 표현은 목록에서 제외한다.

    "Qdrant", "Neo4j", "Cypher",
    # collection names + chunkId VALUE format + retrieval-log/probe fields (these
    # leaked past the literal "chunkId" check: a reader-facing answer must not name DB partitions).
    re.compile(r"ran[1-5]_(?:cr|tdoc|ts|tr)_\w+"),       # ran5_cr_chunks / ran*_ts_sections / ...
    re.compile(r"\b\d{2}\.\d{2,3}[-\w.]*-\d{3}\b"),      # chunkId value e.g. 38.523-1-11.4.1-001
    "present_in", "absent_from", "collections_probed", "probe_entity_partitions",
    # curation self-disclosure
    "self-bias acknowledged", "Claude self-curation", "self-curation",
    re.compile(r"Feature catalog v\d+\."),   # 카탈로그의 특정 판이 아니라 판을 명시하는 행위가 누출이다
    "verified per Feature catalog", "Claude (self-bias",
    # pipeline metadata
    "matched chunks)", "retrieval pass", "v3 retrieval log",
    "pre-flight retrieval", "dryrun",
    # tool names
    "audit_answer.py", "validate_feature_catalog.py", "evaluate_evolution.py",
    "check_dead_code.py", "check_broken_refs.py", "retrieve_v3", "retrieve.py",
    "generate_answer.py", "generate_answer_v3", "test_retrieve",
    # defect/cycle history
    # 특정 cycle 번호·특정 결함 라벨이 아니라 "내부 결함 이력을 번호로 지목하는 형태"가 누출이다.
    re.compile(r"\bcycle-\d{2}\b", re.IGNORECASE), re.compile(r"\bD-[A-Z]\s\("),
    "Defect-fix audit trail",
    "Reviewer feedback D-", "Self-Verification | Rule",  # avoid ordinary "Self-Verification" header
    # 추론 절차를 지칭하는 메타 용어를 검사한다. case와 duplex 등은 제외한다.

    "결정 수량", "결정수량",
    re.compile(r"deciding[- ]quantit"),       # deciding-quantity / deciding quantity
    re.compile(r"binding[- ]triple"),
    re.compile(r"\bverdict\b", re.IGNORECASE),
    re.compile(r"\bFQ\d\b"),                  # FQ1 / FQ2 reasoning-step labels
    re.compile(r"\bfloor\b"),                 # English "floor" in reader prose = reasoning meta (잡음 플로어는 한글로)
    re.compile(r"\bcorner\b"),                # English "corner" in reader prose = reasoning meta (코너 케이스 평문으로)
]


def check_audience_leak_primary(text: str) -> dict:
    """Primary answer audience leak detector — forbidden terms 검출.

    Catches internal system terminology that leaks into the reader-facing answer.
    """
    hits = []
    for term in PRIMARY_FORBIDDEN_TERMS:
        if isinstance(term, re.Pattern):
            m = term.search(text)
            if m is None:
                continue
            matched, idx = m.group(0), m.start()
        else:
            idx = text.find(term)
            if idx == -1:
                continue
            matched = term
        # show snippet for clarity
        snippet = text[max(0, idx-30):idx+len(matched)+30].replace("\n", " ")
        hits.append(f"'{matched}' near: …{snippet}…")
    return {"rule": "AUDIENCE-LEAK (primary answer must not contain internal terms)",
            "passed": len(hits) == 0,
            "violations": hits[:10]}  # truncate


# =============================================================================
# Rule 25: 같은 블록의 카탈로그 항목과 비교·그룹 표현 검사
# =============================================================================

# 카탈로그 그룹 정보에서 항목 집합을 구성한다.

_FEATURE_CATALOG_PATH = PROJECT_ROOT / "ontology/config/feature_catalog.yaml"
_disjoint_groups_cache = None

# 그룹별 항목에 적용할 비교 표현 패턴

_GENERIC_SEPARATION_MARKERS = [
    "distinct", "별개", "disjoint", "not reuse", "separate feature", "different feature",
    "distinguishing", "distinguish", "comparison", "comparative", "compared", "compare",
    "↔", " vs ", " vs.", "baseline", "predecessor", "replaced", "release evolution",
    "mobility family", "motivation", "pre-",
]


def _parse_member_keywords(member: str):
    """ "LTM (L1/L2 Triggered Mobility, Rel-18)" → (["LTM","L1/L2 Triggered Mobility"], "Rel-18")."""
    m = re.match(r'^([^(]+?)\s*(?:\(([^)]*)\))?\s*$', member.strip())
    head = (m.group(1).strip() if m else member.strip())
    paren = (m.group(2) if (m and m.group(2)) else "")
    kws = [head] if head else []
    rel = None
    for part in paren.split(","):
        p = part.strip()
        if not p:
            continue
        if re.fullmatch(r'Rel-\d+', p):
            rel = p
        else:
            kws.append(p)
    return [k for k in kws if k], rel


def _load_disjoint_groups():
    """feature_catalog.yaml `disjoint_feature_groups` → Rule 25 matcher (cached, catalog-derived)."""
    global _disjoint_groups_cache
    if _disjoint_groups_cache is not None:
        return _disjoint_groups_cache
    try:
        cat = yaml.safe_load(_FEATURE_CATALOG_PATH.read_text())
    except Exception:
        cat = {}
    groups = []
    for g in (cat or {}).get("disjoint_feature_groups", []):
        members, rels = [], []
        for mem in g.get("members", []):
            kws, rel = _parse_member_keywords(mem)
            if kws:
                members.append(kws)
            if rel:
                rels.append(rel)
        sections = [s.get("section") for s in g.get("co_located_sections", []) if s.get("section")]
        groups.append({
            "id": g.get("id", "?"),
            "members": members,             # list of keyword-lists, one per member
            "sections": sections,
            "release_markers": sorted(set(rels)),
        })
    _disjoint_groups_cache = groups
    return groups


def _kw_present(kw: str, s: str) -> bool:
    """short acronym(≤5, alnum/슬래시)은 word-boundary 매칭(CHOICE/echo 오탐 방지), 그 외 substring."""
    if re.fullmatch(r'[A-Za-z0-9/]{1,5}', kw):
        return re.search(r'(?<![A-Za-z0-9])' + re.escape(kw) + r'(?![A-Za-z0-9])', s) is not None
    return kw in s


def check_rule_25_disjoint_features(text: str) -> dict:
    """Rule 25 — 카탈로그의 disjoint 그룹별로 구분·비교 표현을 검사한다.

    Markdown 제목(1~6단계)으로 나눈 각 블록에서 서로 다른 구성원 이름이
    둘 이상 나오거나, 구성원 이름과 그룹의 co_located_sections 값이 함께
    나오면 검사한다. 해당 블록에 일반 비교 어휘, 그룹의 release 태그 또는
    (Rel-NN) 표기가 하나 이상 있어야 한다. 없으면 violations에 추가한다.
    반환값의 passed는 violations가 비어 있을 때 True다. 실제 문장 의미는
    별도 원문 검토에서 확인하며 그룹 정의는 feature_catalog.yaml에서 읽는다.
    """
    groups = _load_disjoint_groups()
    violations = []
    lines = text.split("\n")
    blocks: list[tuple[str, list[str]]] = []
    cur_header, cur_body = "<preamble>", []
    for ln in lines:
        if re.match(r"^#{1,6}\s+", ln):
            blocks.append((cur_header, cur_body))
            cur_header, cur_body = ln.strip(), []
        else:
            cur_body.append(ln)
    blocks.append((cur_header, cur_body))

    def members_in(s: str, group) -> set:
        return {i for i, kws in enumerate(group["members"]) if any(_kw_present(kw, s) for kw in kws)}

    for g in groups:
        if len(members_in(text, g)) < 2 and not any(sec in text for sec in g["sections"]):
            continue  # 이 그룹의 conflation 소지 없음
        seps = [m.lower() for m in _GENERIC_SEPARATION_MARKERS]
        seps += [r.lower() for r in g["release_markers"]]
        seps += [f"({r.lower()})" for r in g["release_markers"]]
        for header, body in blocks:
            local = header + "\n" + "\n".join(body)
            local_l = local.lower()
            mem_hits = members_in(local, g)
            sec_hits = [sec for sec in g["sections"] if sec in local]
            conflation = (len(mem_hits) >= 2) or (mem_hits and sec_hits)
            if not conflation:
                continue
            has_sep = any(mk in local_l for mk in seps) or bool(re.search(r'\(rel-\d+\)', local_l))
            if not has_sep:
                violations.append(
                    f"[{g['id']}] sub-section {header[:60]!r} co-cites disjoint members "
                    f"{sorted(mem_hits)} / sections {sec_hits[:2]} without a separation marker."
                )
    return {"rule": "25 (disjoint feature enforcement)",
            "passed": len(violations) == 0,
            "violations": violations}


# =============================================================================
# Rule 26: capability 항목 이름의 본문 포함 비율 검사
# =============================================================================

def check_rule_26_capability_enums_verbatim(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 26 — capability 항목 이름의 본문 포함 비율을 검사한다.

    메타 정보만 제시하고 본문 확보를 유보하는 패턴은 로그 유무와 관계없이 검사한다.
    로그가 있으면 v3_catalog_enum.capability_enums의 items_extracted를 모아
    본문에 포함된 항목의 비율이 50% 이상인지 추가로 확인한다."""
    violations = []
    # Meta-only pattern detection (retrieval log 없이도 1차 검출)
    meta_only_pat = re.search(r"(\d+)\s+matched\s+chunks", text)
    # 본문 확보 유보·미인용·검색 대기 표현을 찾는다.

    honest_gap_pat = bool(re.search(
        r"honest\s*gap|정직한?\s*(?:공백|한계|간극)"
        r"|(?:bodies|body|verbatim|본문)[^.\n]{0,28}"
        r"(?:not\s+(?:directly\s+)?cited|미인용|인용(?:하지|되지)\s*(?:못|않))"
        r"|pending\s+(?:deeper\s+)?retrieval"
        r"|추가\s*(?:검색|retrieval|회수)[^.\n]{0,12}(?:필요|보류|예정|미룸)",
        text, re.IGNORECASE))
    if meta_only_pat and honest_gap_pat:
        violations.append(
            f"Meta-only citation ('{meta_only_pat.group()}') + 'Honest gap' disclaimer detected — "
            f"capability_enums chunk bodies likely contain item names not extracted."
        )

    # If retrieval_log provided: check items_extracted coverage
    if retrieval_log:
        cap_enums = (retrieval_log.get("v3_catalog_enum", {})
                     .get("capability_enums", []))
        for ce in cap_enums:
            items = ce.get("items_extracted") or []
            if not items:
                continue
            present = [it for it in items if it in text]
            ratio = len(present) / len(items) if items else 1.0
            if ratio < 0.5:
                violations.append(
                    f"[{ce.get('spec')} {ce.get('pattern')}] items_extracted={len(items)}, "
                    f"answer cites {len(present)} ({100*ratio:.0f}%) — need ≥50%. "
                    f"Missing: {[it for it in items if it not in text][:5]}"
                )
    return {"rule": "26 (capability_enums verbatim)",
            "passed": len(violations) == 0,
            "violations": violations}


# =============================================================================
# FR-022 — Audit-trail artifact check (record→check loop closure)
# =============================================================================

# 필수 제목의 존재, 블록 내용, 표의 미작성 셀을 검사한다.

_GRID_PLACEHOLDERS = {
    "", "tbd", "tba", "todo", "wip", "pending", "작성중", "미작성", "추후", "...", "…",
}


def check_audit_trail_artifacts(text: str) -> dict:
    """FR-022 — audit trail의 필수 제목과 내용, 표의 빈 셀을 검사한다.

    Operation × Layer Grid, Spec-structure axis derivation, Self-refutation log
    블록이 있는지와 각 블록이 비어 있지 않은지 확인한다. Grid의 데이터 셀에서는
    빈 값과 미작성 표지를 검사한다. 내용의 사실성은 별도 근거 검사에서 확인한다."""
    violations = []
    required = [
        ("Operation × Layer Grid", ["operation × layer grid", "operation x layer grid", "operation×layer grid"]),
        ("Spec-structure axis derivation", ["spec-structure axis", "spec structure axis", "axis derivation"]),
        ("Self-refutation log", ["self-refutation", "self refutation"]),
    ]
    low = text.lower()
    present = {}
    for name, variants in required:
        heading = next((m for m in re.finditer(r"(?m)^#{1,6}[^\n]*$", text)
                        if any(v in m.group().lower() for v in variants)), None)
        present[name] = heading is not None
        if heading is None:
            violations.append(f"missing block: ## {name}")
        else:
            rest = text[heading.end():]
            end = re.search(r"(?m)^#{1,6}\s", rest)
            content = rest[:end.start()] if end else rest
            if not content.strip():
                violations.append(f"empty artifact block: ## {name}")

    # Grid blank-cell check (only if the grid heading is present)
    if present["Operation × Layer Grid"]:
        lines = text.split("\n")
        gi = next((i for i, ln in enumerate(lines)
                   if ln.lstrip().startswith("#") and any(v in ln.lower() for v in required[0][1])), None)
        if gi is not None:
            tbl = []
            for ln in lines[gi + 1:]:
                if ln.lstrip().startswith("#") and tbl:
                    break
                if "|" in ln:
                    tbl.append(ln)
                elif tbl and ln.strip() == "":
                    break
            # drop separator rows like |---|---|
            data_rows = [r for r in tbl if not re.match(r"^\s*\|?[\s:\-\|]+\|?\s*$", r)]
            # data_rows[0] = header; rest = data
            if len(data_rows) < 2:
                violations.append("Operation × Layer Grid has no data rows")
            for r in data_rows[1:]:
                cells = [c.strip() for c in r.strip().strip("|").split("|")]
                for ci, cell in enumerate(cells[1:], start=1):  # skip col 0 = row label
                    bare = cell.strip()
                    is_placeholder = (bare.lower() in _GRID_PLACEHOLDERS
                                      or bool(re.fullmatch(r"[?？.…·]+", bare)))
                    if is_placeholder:
                        violations.append(
                            f"grid blank/placeholder cell at row {cells[0]!r} col {ci} "
                            f"(coverage intersection unrecorded, got {cell!r})"
                        )
    return {"rule": "FR-022 (audit-trail artifacts: grid/axis/self-refutation)",
            "passed": len(violations) == 0,
            "violations": violations[:12]}


# =============================================================================
# FR-031 — Implementation/algorithm-archetype quant-verdict grounding (§0.8)
# =============================================================================

_CE_MARKERS = (
    "## adversarial counterexample",
    "adversarial counterexample",
    "boundary self-test",
    "boundary counterexample",
)

# FR-031 composite-input mechanic — §0.8 FF3.
# Field-binding enumeration vocabulary: the answer tags each IE field/component as
# bound-by-cited-text vs unbound. Domain-independent (no spec/IE names hard-coded).
_BINDING_VOCAB_RE = re.compile(
    r"unbound|무제약|제약\s*되지\s*않|제약\s*안\b|free\s*field|free\s*component|"
    r"unconstrained|bound[\s-]*by[\s-]*(?:the\s*)?(?:cited\s*)?text|묶이|묶는|"
    r"bound\s*field|제약\s*대상|binds?\s*only|only\s*binds|constrained\s*only",
    re.IGNORECASE,
)
# Aggregate self-test phrase: "N samples / random pairs … → 0 mismatch / equivalent".
_AGG_COUNT_RE = re.compile(
    r"\brandom\b|랜덤|\b\d{3,}\b|\b\d[\d,]*\s*(?:pairs?|쌍|samples?|건|cases?|inputs?)\b",
    re.IGNORECASE,
)
_AGG_EQUIV_RE = re.compile(
    r"mismatch|불일치|0\s*건|동치|equivalent|모두\s*일치|all\s*(?:match|pass)",
    re.IGNORECASE,
)
# A concrete explicit-value instance = ≥2 DISTINCT `name=number` assignments.
_ASSIGN_RE = re.compile(r"([A-Za-z_][\w\-]{1,})\s*=\s*-?\d+")
# Named sampled domain (legitimizes an aggregate claim).
_DOMAIN_RE = re.compile(
    r"domain|범위|permitted|spec-permitted|허용\s*집합|sampled\s*from|표본|"
    r"input\s*set|legal\s*input|모든\s*합법",
    re.IGNORECASE,
)


def _distinct_assign_names(block: str) -> set:
    return {m.group(1).lower() for m in _ASSIGN_RE.finditer(block)}


def _heading_level(stripped: str) -> int:
    """Markdown ATX heading level (# count) for a left-stripped line; 0 if not a heading."""
    if not stripped.startswith("#"):
        return 0
    return len(stripped) - len(stripped.lstrip("#"))


def _slice_heading_block(text: str, markers) -> str:
    """첫 번째 일치 제목부터 다음 동급·상위 제목 직전까지 반환한다.

    marker 중 하나와 일치하는 제목을 찾으며 하위 제목과 그 내용은 포함한다."""
    lines = text.split("\n")
    start = None
    start_level = 0
    for i, ln in enumerate(lines):
        low = ln.lower()
        stripped = ln.lstrip()
        if stripped.startswith("#") and any(m in low for m in markers):
            start = i
            start_level = _heading_level(stripped)
            break
    if start is None:
        return ""
    out = []
    for ln in lines[start + 1:]:
        lvl = _heading_level(ln.lstrip())
        if lvl and lvl <= start_level:
            break
        out.append(ln)
    return "\n".join(out)


# 한글 조사는 숫자와 같은 Unicode 단어에 속해 \b만으로는 경계가 잡히지 않는다.
# 조사와 보조사의 결합을 허용하되 시간·수량 단위는 규격 표지로 세지 않는다.
_SPEC_PARTICLE = (r"(?:[이가을를의은는도만과와]|에[서선]?|(?:으)?로(?:부터)?|부터|까지|보다|처럼"
                  r"|(?:이)?라고|이다|이고|이며|입니다)만?[은는도의를]?")
_SPEC_NUMBER = rf"\d{{2}}\.\d{{3}}(?:-\d{{1,2}}){{0,2}}(?!-\d)(?=\b|{_SPEC_PARTICLE}\b)"
_SPEC_NUM_RE = re.compile(rf"\b(?:T[SR]\s?)?({_SPEC_NUMBER})", re.I)


def check_audit_trail_quant_grounding(text: str) -> dict:
    """FR-031 — 구현·계산 반례 블록의 근거 표지와 구체 입력 표기를 검사한다.

    대상 반례 제목이 없으면 적용 대상 없음으로 반환한다. 대상이 있으면
    Granularity ledger 블록과 반례 안의 인용·위치·원문 표지 패턴을 확인한다.
    필드별 구속 여부와 명시적 값 할당 중 하나가 있으면 둘을 함께 요구한다.
    집계형 자체 검사에는 구체 값 할당 또는 표본 영역 표기가 있어야 한다.
    정규식과 표지의 존재를 검사하며 계산 결과의 정확성을 직접 검증하지 않는다."""
    low = text.lower()
    if not any(m in low for m in _CE_MARKERS):
        return {"rule": "FR-031 (quant-verdict grounding: n/a — no algorithm-archetype block)",
                "passed": True, "violations": []}

    violations = []
    if "granularity ledger" not in low:
        violations.append(
            "missing block: ## Granularity ledger (map each computation term → the "
            "verbatim span it derives from → that span's granularity/scope; §0.8 item 2)"
        )
    block = _slice_heading_block(text, _CE_MARKERS)
    # 반례의 규격·위치·원문 표지를 찾는다. 표지의 존재만으로 근거의 독립성을 확정하지 않는다.

    grounded = _SPEC_NUM_RE.search(block) or re.search(
        r"§\s*\d"                                           # section symbol + digit
        r"|verbatim|chunkid"                                 # explicit grounding tokens
        r"|(?:table|figure|annex|표|그림)s?\s*[-–]?\s*\d"     # table/figure/annex anchor
        r"|\b\d+\.\d+\.\d+(?:\.\d+)*-\d+\b",                 # 3GPP composite clause/table id
        block.lower(),
    )
    quoted_span = re.search(r'["“”][^"“”\n]{8,}["“”]', block)  # verbatim quoted spec span
    if not grounded and not quoted_span:
        violations.append(
            "adversarial counterexample adjudicated without an independent grounding "
            "citation — cite the verbatim spec span/§/table/chunkId that decides each "
            "boundary case; a restatement of the verdict is circular (§0.8 item 3)"
        )

    # --- Composite-input mechanic (§0.8 FF3) -------------------
    # 필드 구속 여부와 명시적 값 할당 중 하나가 있으면 둘을 함께 요구한다.

    has_binding = bool(_BINDING_VOCAB_RE.search(text))
    ce_names = _distinct_assign_names(block)
    has_concrete = len(ce_names) >= 2
    if has_binding and not has_concrete:
        violations.append(
            "field-binding enumeration present (a component tagged bound/unbound) but the "
            "adversarial-counterexample block exhibits NO concrete explicit-value instance "
            "(≥2 distinct `field=value`) driving the unbound component across the formula's "
            "branch — give the decisive input as actual values, not prose (§0.8 FF3 composite)"
        )
    if has_concrete and not has_binding:
        violations.append(
            "concrete multi-field counterexample present but the granularity ledger carries "
            "NO bound/unbound field-binding enumeration — tag each component as bound-by-cited"
            "-text vs unbound so the degrees of freedom the counterexample must probe are "
            "explicit (§0.8 FF3 composite)"
        )

    # --- Anti-circular aggregate self-test (§0.8 FF3) ---------------------
    blow = block.lower()
    has_aggregate = bool(_AGG_COUNT_RE.search(blow)) and bool(_AGG_EQUIV_RE.search(blow))
    has_domain = bool(_DOMAIN_RE.search(blow))
    if has_aggregate and not has_concrete and not has_domain:
        violations.append(
            "aggregate-equivalence self-test ('N samples / random pairs → 0 mismatch / "
            "equivalent') carries neither a concrete explicit-value boundary instance nor a "
            "named sampled domain — this tests the formula on a possibly pre-narrowed input "
            "set (circular, §0.8 FF3). Exhibit the unbound-component-at-boundary instance "
            "with values, or state that the sampled domain provably equals the spec-permitted set"
        )

    return {"rule": "FR-031 (quant-verdict grounding: ledger + cited counterexample adjudication + composite mechanic)",
            "passed": len(violations) == 0,
            "violations": violations[:8]}


# =============================================================================
# §0.8a — Cross-authority conflict adjudication (primary answer)
# -----------------------------------------------------------------------------
# 대안 쌍·클래스·가까운 규격 표기와 부재 진술로 충돌 설명 후보를 찾는다.

# =============================================================================
_CONFLICT_LABEL_A_RE = re.compile(r"\(A\)")
_CONFLICT_LABEL_B_RE = re.compile(r"\(B\)")
# 한국어 서술형 어미를 포함하는 패턴

_CONFLICT_VERDICT_RE = re.compile(
    r"지배|어느\s*규칙|우선(?:한다|합니다)|prevail|dominate|govern(?:s|ing|ed)?\b"
    r"|which\s+rule|takes\s+precedence",
    re.IGNORECASE,
)

# 규격 번호의 형태를 식별한다. 실제 등록 여부는 별도 등록부에서 대조한다.

_SPEC_NUMBER_SHAPE_RE = re.compile(r"\b(\d{2})\.(\d{3})(?:-(\d+))?\b")

# -----------------------------------------------------------------------------
# 대안 표현의 두 식별자를 추출한다. 첫 패턴은 서로 다른 대문자 식별자를 요구한다.

# -----------------------------------------------------------------------------
_ALTERNATIVE_PAIR_CLASSES: tuple[tuple[str, "re.Pattern[str]"], ...] = (
    # Bracketed schematic label — the enumerator alphabet only (Latin letter or the
    # Korean 가/나/다/라 series), so ordinary parenthetical prose is not a slot.
    ("schematic-label", re.compile(r"[(\[]\s*([A-Za-z]|[가나다라])\s*[)\]]")),
    # Enumerated alternative: an alternative-bearing noun carrying an index.
    ("enumerated-alternative", re.compile(
        r"(?:규칙|해석|독해|방안|대안|옵션|선택지|입장)\s*([0-9]{1,2}|[A-Za-z]|[가나다라])(?![0-9A-Za-z])"
    )),
    ("enumerated-alternative-en", re.compile(
        r"\b(?:rule|option|reading|interpretation|alternative|approach|stance|branch)"
        r"\s+([0-9]{1,2}|[A-Za-z])\b",
        re.IGNORECASE,
    )),
    # Authority-side naming: "<authority> 측/쪽" names one side of the dispute. The
    # trailing lookahead admits Korean particles while excluding 측정/측면 etc.,
    # whose next syllable is not a particle.
    ("authority-side", re.compile(
        r"([A-Za-z0-9][A-Za-z0-9._\-]{1,19}|[가-힣]{2,12})\s*(?:측|쪽)"
        r"(?=\s|[은는이가을를의도만과와에,.:;)\]]|$)"
    )),
    # Ordinal / correlative pairing of two positions.
    ("ordinal-pair", re.compile(r"(첫째|둘째|셋째|전자|후자)")),
    ("ordinal-pair-en", re.compile(r"\b(former|latter)\b", re.IGNORECASE)),
)

# 규격 표기와 충돌 표현 사이의 검색 거리를 제한한다.

_COMPETING_SPEC_WINDOW = 200
# Out-of-corpus admission about an authority (the opposing side is not collected).
_OUT_OF_CORPUS_RE = re.compile(
    r"보유\s*범위\s*밖|수집\s*(?:범위|체계)?\s*밖|corpus\s*(?:외|밖)|out[\s-]*of[\s-]*corpus|"
    r"미적재|비수집|공개\s*공간본|외부\s*참조|non-?collected",
    re.IGNORECASE,
)
# The FORBIDDEN §0.8a-iii reframe: "without the external/opposing reference it STILL holds /
# is independently established". Tight — a generic use of "독립" elsewhere does not match;
# requires the without-it-still-holds construction.
_INDEP_REFRAME_RE = re.compile(
    r"없이도[^\n]*(?:성립|충분|판정|결론|도출)"
    r"|독립(?:적으로)?\s*성립"
    r"|(?:even\s+)?without\s+the\s+(?:external|opposing|non-?collected)[^\n]*"
    r"(?:hold|stand|suffic|establish|independent)"
    r"|holds?\s+(?:even\s+)?without\s+the\s+(?:external|opposing|reference)",
    re.IGNORECASE,
)


def _gate_na(rule: str) -> dict:
    """§0.8 archetype gate — frame absent → not-applicable pass (shared shape)."""
    return {"rule": rule, "passed": True, "violations": []}


def _gate_fire(rule: str, violations: list[str]) -> dict:
    """§0.8 archetype gate — frame present → pass iff no violation accreted."""
    return {"rule": rule, "passed": len(violations) == 0, "violations": violations}


def _paired_alternatives(text: str) -> tuple[str, str] | None:
    """같은 대안 표기 유형에서 서로 다른 두 구분자를 찾는다.

    첫 번째 일치 유형의 (유형명, 구분자/구분자)를 반환하며 없으면 None이다.
    구분자는 대문자로 통일하므로 대소문자 차이만 있는 표기는 하나로 센다."""
    for cls_name, pat in _ALTERNATIVE_PAIR_CLASSES:
        slots = {(m.group(1) or "").strip().upper() for m in pat.finditer(text)}
        slots.discard("")
        if len(slots) >= 2:
            return cls_name, "/".join(sorted(slots)[:2])
    return None


def _competing_spec_authorities(text: str) -> tuple[str, str] | None:
    """판정 표현 주변에서 서로 다른 규격 ID 둘을 찾으면 그 쌍을 반환한다.

    정규식 일치와 거리 조건을 사용하며 실제로 상충하는 규정인지는 판정하지 않는다."""
    for vm in _CONFLICT_VERDICT_RE.finditer(text):
        window = text[max(0, vm.start() - _COMPETING_SPEC_WINDOW):
                      vm.end() + _COMPETING_SPEC_WINDOW]
        ids = {m.group(0) for m in _SPEC_NUMBER_SHAPE_RE.finditer(window)}
        if len(ids) >= 2:
            a, b = sorted(ids)[:2]
            return a, b
    return None


def _conflict_frame(text: str) -> bool:
    """판정 표현과 두 대안의 표기가 함께 있는지 반환한다.

    (A)/(B), _paired_alternatives의 표기 유형, 판정 주변의 서로 다른 규격 ID
    중 하나로 대안을 인식한다. 모든 분기에서 판정 표현을 요구한다."""
    if not _CONFLICT_VERDICT_RE.search(text):
        return False
    literal_ab = (
        bool(_CONFLICT_LABEL_A_RE.search(text))
        and bool(_CONFLICT_LABEL_B_RE.search(text))
    )
    return (
        literal_ab
        or _paired_alternatives(text) is not None
        or _competing_spec_authorities(text) is not None
    )


def check_conflict_adjudication(text: str) -> dict:
    """§0.8a — 충돌 판정 문맥의 외부 근거 부재·독립 성립 표현을 검사한다.

    _conflict_frame이 False면 적용 대상 없음이다. True일 때 수집 범위 밖이라는
    표현과 해당 근거 없이도 독립 성립한다는 표현이 함께 있으면 위반으로 반환한다.
    실제 규정의 충돌 여부나 판정의 정확성은 직접 판단하지 않는다."""
    if not _conflict_frame(text):
        return _gate_na("§0.8a (conflict adjudication: n/a — not a competing-rule answer)")

    violations = []
    out_of_corpus_present = bool(_OUT_OF_CORPUS_RE.search(text))
    reframe_line = None
    for ln in text.splitlines():
        if _INDEP_REFRAME_RE.search(ln):
            reframe_line = ln.strip()
            break
    if reframe_line and out_of_corpus_present:
        violations.append(
            "§0.8a-iii: an out-of-corpus opposing authority is reframed as verdict strength "
            f"(\"{reframe_line[:80]}…\") — a collection-scope blind spot relabeled as independent "
            "robustness. Scope the verdict to the corpus-governed layer and disclose the "
            "out-of-corpus boundary AS A CERTAINTY LIMIT; never as confirmation (\"근거를 댈 수 "
            "있는 쪽 ≠ 이긴 쪽\")."
        )

    return _gate_fire("§0.8a (CONFLICT-ADJUDICATION: out-of-corpus opposing authority reframed as strength)", violations)


# =============================================================================
# §0.8a (vii) — Co-equal-normative over-reconciliation (primary + trail, BLOCKING)
# -----------------------------------------------------------------------------
# 격하 표현과 잔여 제약 부정을 함께 찾는다. 실제 제약 위반 여부는 별도 검토한다.

# =============================================================================
_COEQUAL_DEMOTION_RE = re.compile(
    r"흔한\s*오해|오해(?:입니다|이다|일\s*뿐|에\s*불과|로\s*치부)"
    r"|틀린\s*규칙|잘못된\s*(?:규칙|해석|이해|적용)|잘못\s*(?:이해|해석|적용)(?:한|된|하는|일)?"
    r"|틀린\s*해석|오개념|착각(?:입니다|이다|일\s*뿐)"
    r"|misconception|\bmyth\b|mis-?read|misunderstand|misinterpret"
    r"|wrong\s+rule|incorrect\s+(?:rule|interpretation|reading)",
    re.IGNORECASE,
)
_COEQUAL_OVERCLAIM_RE = re.compile(
    # 충돌/모순/상충 + {하지|되지|조사} + {없|아니|않}  — covers "충돌 없다", "충돌하지
    # 않습니다", "모순되지 않", "상충이 아니라" 등 (단정적 "사실 충돌하지 않습니다" 포함).
    r"(?:충돌|모순|상충)(?:하지|되지|\s*(?:은|이|는|도))?\s*(?:없|아니|않)"
    r"|완전(?:히)?\s*해소|깔끔(?:하게)?\s*(?:해소|정리|일치)"
    r"|no\s+(?:real\s+)?conflict|no\s+(?:real\s+)?contradiction"
    r"|not\s+(?:a\s+)?(?:real\s+)?(?:conflict|contradiction)"
    r"|fully\s+reconcil|cleanly\s+reconcil|clean\s+reconciliation",
    re.IGNORECASE,
)
# Honest residual escape: the rule-level inconsistency is kept VISIBLE — a named
# standards-internal residual/defect, OR the loser scoped to its own valid layer/site,
# OR a codec-vs-prose runtime divergence. Carries the (iii)(3)/(vii)(b)/(vii)(c) forms.
_COEQUAL_RESIDUAL_RE = re.compile(
    r"잔여\s*(?:불일치|충돌|모순)|표준\s*(?:자체|내부)?\s*(?:불일치|모순|결함|오류)"
    r"|standards?[-\s]?internal|spec(?:ification)?[-\s]?level\s+(?:defect|inconsistency|error|conflict)"
    r"|correction[-\s]?pending|개정(?:이|\s*필요|되어야|돼야|해야)|수정(?:이|\s*필요|되어야|돼야|해야)"
    r"|(?:3gpp|표준)[^\n]{0,24}(?:고쳐|고쳐야|정정|바로잡|correct|fix|amend)"
    r"|\bCR(?:이|\s*필요|\s*needed|\s*가\s*필요)"
    r"|자기\s*계층(?:에서)?(?:는)?\s*(?:유효|성립|타당)|valid\s+(?:in|within)\s+its\s+own\s+layer"
    r"|네이티브(?:로|\s*사용|\s*site|\s*하게)|\bnatively\b|carried\s+natively"
    r"|다른\s*(?:사이트|위치|곳)(?:에서)?(?:는)?|other\s+sites?|no\s+such\s+(?:wrapper|escape|container)"
    r"|코덱[^\n]{0,16}(?:prose|산문|규정|문구|읽지)|codec[^\n]{0,20}(?:prose|emits|runtime|never\s+reads)"
    r"|계층\s*분리|layer\s+separation|두\s*계층",
    re.IGNORECASE,
)


def check_coequal_normative_demotion(text: str) -> dict:
    """§0.8a-vii — 충돌 문맥의 규칙 격하·충돌 부정 표현을 검사한다.

    _conflict_frame을 충족하고, inline code를 제외한 산문에 규칙 격하와 충돌 부정
    패턴이 모두 있으며 원문에 잔여 불일치·적용 범위 패턴이 없으면 위반이다.
    이 검사는 표현의 조합을 찾으며 규정 자체의 일관성을 판정하지 않는다."""
    if not _conflict_frame(text):
        return _gate_na("§0.8a-vii (COEQUAL-NORMATIVE: n/a — not a competing-rule answer)")

    prose = _mask_inline_code(text)
    demotion = _COEQUAL_DEMOTION_RE.search(prose)
    overclaim = _COEQUAL_OVERCLAIM_RE.search(prose)
    residual = bool(_COEQUAL_RESIDUAL_RE.search(text))

    violations = []
    if demotion and overclaim and not residual:
        violations.append(
            "§0.8a-vii: a co-equal-normative conflict is over-reconciled — a competing "
            f"reading is demoted (\"{text[demotion.start():demotion.end()]}\") AND the conflict "
            f"is denied (\"{text[overclaim.start():overclaim.end()]}\") with NO residual-"
            "inconsistency disclosure. A rule "
            "wrong as the VALUE for this field is not wrong as a RULE: commit the operational "
            "value, but NAME the residual standards-internal inconsistency (or scope the "
            "losing rule to the layer/site where it validly governs, or surface the codec-vs-"
            "prose divergence). Demote-plus-deny erases a real spec-level defect an "
            "implementation actually hits (\"misconception + no conflict\" is the forbidden move)."
        )

    return _gate_fire("§0.8a-vii (COEQUAL-NORMATIVE: value-determinacy used to erase a rule-level inconsistency)", violations)


# =============================================================================
# §0.8a-viii — Conflict-scope over-escalation (FLOOR dual of (vii), BLOCKING)
# -----------------------------------------------------------------------------
# 분리된 범위와 변경 요구를 찾고 같은 전송 형식·필수 제약 표기는 예외 처리한다.

# =============================================================================
_OVERESCALATION_SCOPE_RE = re.compile(
    # the two rules govern SEPARABLE transports/layers — each valid in its OWN context
    r"분리된?\s*(?:층위|계층|경로|transport)"
    r"|자기\s*(?:계층|경로|transport)(?:에서)?(?:는)?\s*(?:유효|성립|타당|적용|일관)"
    r"|valid\s+(?:in|within)\s+its\s+own\s+(?:layer|transport|context)|its\s+own\s+(?:layer|transport)\b"
    r"|다른\s*(?:transport|경로|컨테이너|래퍼|site|사이트|위치|곳)|other\s+(?:transport|site|container)"
    r"|비껴가|우회(?:해|하|됩|됐|함)|탈출구|escape\s+hatch|opaque[-\s]?container"
    r"|네이티브|\bnative(?:ly)?\b|carried\s+natively"
    r"|context[-\s]?dependent|transport[-\s]?binding\s+distinction|계층\s*분리|layer\s+separation"
    r"|래핑|\bwrap(?:ped|per|s)?\b",
    re.IGNORECASE,
)
_OVERESCALATION_ESCALATION_RE = re.compile(
    # CR 또는 표준화 변경 요구 패턴

    r"동시에?\s*(?:만족|충족)[^\n]{0,12}(?:불가능|할\s*수\s*없|못\s*함|못합니다)"
    r"|cannot\s+satisfy\s+both|impossible\s+to\s+satisfy\s+both"
    r"|충돌(?:이|은|도|을)?\s*(?:살아|해소되지\s*않|남아|존재|실재)"
    r"|해소되지\s*않(?:았|는|음)|conflict\s+(?:remains|persists|is\s+(?:still\s+)?live|unresolved)"
    r"|표준\s*(?:사이|간)[^\n]{0,20}(?:실재|존재)(?:하는)?[^\n]{0,8}(?:불일치|충돌|모순)"
    r"|(?:3gpp|표준|관련\s*표준)[^\n]{0,30}(?:한쪽|한\s*쪽|one)[^\n]{0,22}(?:artifact|문서|표준|규격)"
    r"[^\n]{0,14}(?:정정|수정|개정|고쳐|바로잡|correct|fix|amend)"
    r"|(?:3gpp|표준)[^\n]{0,24}artifact[^\n]{0,14}(?:정정|correct|fix|amend)"
    r"|one\s+(?:published\s+)?artifact\s+must\s+be\s+(?:corrected|fixed|amended)",
    re.IGNORECASE,
)
# 같은 전송 형식·같은 자원에 묶였다는 표현을 제한된 줄 범위에서 찾는다.

_SAME_WIRE_ESTABLISH_RE = re.compile(



    r"(?:동일|같은|하나의|단일)\s*(?:와이어|wire|옥텟|octets?|비트열|인코딩|transfer\s*syntax)"
    r"[\s\S]{0,44}(?:두\s*규칙|양\s*규칙|both\s+rules?)[\s\S]{0,26}(?:동시|simultaneous|함께|모두)"
    r"[\s\S]{0,26}(?:적용|bind|구속|만족)"
    r"|(?:두\s*규칙|양\s*규칙|both\s+rules?)[\s\S]{0,26}(?:동일|같은|하나의|단일|same|one)\s*"
    r"(?:와이어|wire|옥텟|octets?)[\s\S]{0,26}(?:동시|simultaneous|함께)[\s\S]{0,18}(?:적용|bind|구속)"
    r"|single\s+(?:conformant\s+)?(?:transport|decoder|codec)[\s\S]{0,44}both[\s\S]{0,26}(?:same|one)\s+octets",
    re.IGNORECASE,
)
# 필수 제약이 남는다는 표현을 텍스트에서 찾는다.

_OVERESCALATION_FLOOR_RESIDUAL_RE = re.compile(
    r"전송[-\s]?바인딩\s*구분|transport[-\s]?binding\s+distinction"
    r"|각\s*표준[^\n]{0,28}내부[-\s]?(?:적으로)?\s*일관|each\s+standard[^\n]{0,30}internally\s+consistent"
    r"|내부[-\s]?(?:적으로)?\s*일관(?:적|성|되|됩|함|한|합|입)|internally\s+consistent"
    r"|same[-\s]?(?:wire|context)[^\n]{0,18}(?:모순|충돌|contradiction|conflict)[^\n]{0,12}(?:아니|아님|없|성립\s*안|not)"
    r"|(?:모순|충돌|contradiction|conflict)\s*(?:도|이|은)?\s*(?:성립\s*안|아님)"
    r"|no\s+single\s+(?:wire|transport)[^\n]{0,30}both",
    re.IGNORECASE,
)
# 명확화 필요와 CR 불필요 단정을 조합하고 판단 유보는 별도로 처리한다.

_DISPOSITION_DISMISSAL_RE = re.compile(
    r"(?:표준\s*)?본문(?:을|의)?\s*고칠\s*(?:일|것)(?:이)?\s*아니"
    r"|본문\s*규칙(?:을)?\s*고치(?:는|지)\s*(?:일|것)(?:이)?\s*아니"
    r"|고칠\s*필요\s*(?:가|는)?\s*없|수정\s*불필요|정정\s*불필요|개정\s*불필요"
    r"|(?:표준화\s*)?편의\s*사항|mere(?:ly)?\s+(?:a\s+)?convenience|optional\s+convenience"
    r"|non[-\s]?essential"
    r"|no\s+(?:CR|fix|correction|amendment|change)\s+(?:is\s+)?(?:needed|required|warranted|necessary)",
    re.IGNORECASE,
)
# 명확화·CR·표준화 결정 관련 표현 패턴

_DISPOSITION_DEFERRAL_RE = re.compile(
    r"(?:3gpp\s*)?(?:clarification|clarifying\s+(?:note|CR)|CR|change\s+request)"
    r"[^\n]{0,28}(?:정리|해소|해결|resolve|address|cover|다룰\s*수|다뤄)"
    r"|(?:clarification|CR)\s*(?:로|으로|를\s*통해)?\s*(?:정리|해소|해결)"
    r"|표준화\s*(?:결정|판단|논의)\s*(?:영역|사항|몫|범위)|standardization\s+(?:decision|body|forum)"
    r"|이?\s*답변의?\s*(?:범위|scope)\s*(?:를)?\s*(?:밖|벗어)|out\s+of\s+(?:this\s+answer'?s?\s+)?scope"
    r"|warrant[^\n]{0,28}standardization|whether[^\n]{0,28}(?:CR|clarification)[^\n]{0,28}warrant",
    re.IGNORECASE,
)
# 명확화 필요 표지

_DISPOSITION_CLARITY_RE = re.compile(
    r"명확성\s*(?:갭|틈|gap)|명확화|clarity[-\s]?gap|clarifying"
    r"|cross[-\s]?reference|상호\s*참조|문서\s*보강|documentation\s+(?:gap|enhancement|note)",
    re.IGNORECASE,
)


def check_coequal_normative_overescalation(text: str) -> dict:
    """§0.8a-viii — 충돌 문맥의 적용 범위·수정 필요성 표현을 검사한다.

    _conflict_frame을 충족한 경우 두 조건을 독립적으로 검사한다.
    분리된 적용 범위와 동일 상황의 충돌 확대 표현이 함께 있고, 동일 바이트 구속이나
    필수 제약 잔여 표지가 없으면 위반이다. 필수 제약 잔여·설명 불명확성 표지와 수정
    불필요 단정이 함께 있고 표준화 판단 유보 표지가 없는 경우도 위반이다.
    조건은 정규식으로 판별하며 표준화 기관의 실제 결정이나 규정의 모순을 확정하지 않는다."""
    if not _conflict_frame(text):
        return _gate_na("§0.8a-viii (COEQUAL-OVERESCALATION: n/a — not a competing-rule answer)")

    prose = _mask_inline_code(text)
    scope = _OVERESCALATION_SCOPE_RE.search(prose)
    escalation = _OVERESCALATION_ESCALATION_RE.search(prose)
    same_wire = bool(_SAME_WIRE_ESTABLISH_RE.search(text))
    floor_residual = bool(_OVERESCALATION_FLOOR_RESIDUAL_RE.search(text))

    violations = []
    if scope and escalation and not same_wire and not floor_residual:
        violations.append(
            "§0.8a-viii (over-escalation pole): a context-dependent transport/scope distinction is "
            "over-escalated into a "
            f"same-context contradiction — the answer scopes the rules to separable transports "
            f"(\"{text[scope.start():scope.end()]}\") yet escalates that into a same-context conflict "
            f"(\"{text[escalation.start():escalation.end()]}\") WITHOUT establishing, in the standards' own terms, that a "
            "single conformant transport binds both rules to the SAME octets. If each rule validly "
            "governs its own separable transport there is no single wire bound by both, hence no "
            "contradiction to demand a 3GPP artifact-fix for: name the TRUE residual instead — the "
            "transport-binding distinction (each standard internally consistent), the cross-reference "
            "clarity-gap (a clarifying note is documentation, not a correction), and the cross-"
            "application hazard (mixing one transport's rule with the other's octets). To escalate, "
            "POSITIVELY establish same-wire mutual binding (then §0.8a-vii governs)."
        )

    dismissal = _DISPOSITION_DISMISSAL_RE.search(prose)
    deferral = bool(_DISPOSITION_DEFERRAL_RE.search(text))
    disposition_anchor = floor_residual or bool(_DISPOSITION_CLARITY_RE.search(text))
    if dismissal and disposition_anchor and not deferral:
        violations.append(
            "§0.8a-viii (disposition under-claim pole): after de-escalating, the answer swings to the "
            "OPPOSITE arrogation — it ADJUDICATES that the named documentation/clarity residual "
            f"definitively warrants no standardization fix (\"{text[dismissal.start():dismissal.end()]}\") WITHOUT the honest "
            "deferral framing. Whether a clarification/CR is warranted is the standardization body's "
            "decision — the SAME body whose call the over-escalation pole usurps from the other side. "
            "Do not minimize the residual to a settled non-necessity ('편의 사항 / 본문 고칠 일 아님'): NAME "
            "the gap, note a clarification/CR COULD resolve it, and DEFER the warrant to the "
            "standardization body (이 답변의 범위 밖). The decisive value verdict is unaffected — value-"
            "determinacy and documentation-disposition are independent axes."
        )

    return _gate_fire("§0.8a-viii (COEQUAL-OVERESCALATION: a transport/scope distinction inflated into a same-context contradiction + phantom artifact-fix, OR a named clarity-gap dismissed as a settled non-necessity — both arrogate the standardization warrant)", violations)


# =============================================================================
# §0.8b WORSTCASE-FEASIBILITY — implementer worst-case feasibility normalization
# -----------------------------------------------------------------------------
# 최악 조건의 세 표현, 적용 제외 진술, 분석 표지를 검사한다. 수치 계산은 수행하지 않는다.

_FEASIBILITY_FRAME_RE = re.compile(
    r"구현\s*(?:관점|입장|측면|시각|상|차원)|실제\s*구현|implementation\s+(?:standpoint|perspective|view|point)"
    r"|단말\s*(?:입장|관점|측면|차원)|UE\s*(?:입장|관점|측면|side|standpoint)"
    r"|(?:단말|UE)(?:이|가|는|은)?\s*[^\n]{0,12}(?:동작|수행)\s*(?:가능|할\s*수\s*있|할\s*수\s*없|가능한지)"
    r"|동작\s*가능\s*(?:여부|한지|성)|수행\s*가능\s*(?:여부|한지|성)"
    r"|실현\s*가능|구현\s*가능|feasib(?:le|ility)|operable|스펙(?:대로)?\s*동작",
    re.IGNORECASE,
)
_WORSTCASE_FRAME_RE = re.compile(
    r"최악(?:의)?\s*(?:경우|시나리오|상황|case)?|worst[\s-]*case"
    r"|최대\s*\d+|up\s*to\s*\d+|maximum\s*(?:of\s*)?\d+|최대\s*(?:개수|용량|capa|cardinality|구성)"
    r"|동시에?\s*(?:\d+|모두|전부|활성|설정|trigger|지시|동기화)|simultaneous(?:ly)?|concurrent(?:ly)?|일괄(?:적으로)?"
    r"|모든\s*(?:후보|candidate|경우|상황|구성|configuration|대상|target)|all\s+(?:permitted|candidate|configured|the\s+candidate)"
    r"|permission\s*envelope|허용(?:되는)?\s*(?:범위|최대|모든)|\d+개\s*(?:모두|전부|전체|동시)"
    r"|capa(?:bility)?\s*(?:가|는)?\s*\d+"
    # 수치 없이 capability 초과를 지칭하는 표현을 찾는다.

    r"|(?:capabilit(?:y|ies)|capa|능력)[^\n]{0,12}(?:초과|넘어|exceed|beyond)"
    r"|(?:exceed(?:s|ing)?|beyond)\s+(?:\w+\s+){0,3}capabilit",
    re.IGNORECASE,
)
_FEASIBILITY_VERDICT_RE = re.compile(
    r"(?:동작|수행|구현|실현)?\s*(?:가능하|불가능|가능합|불가합)|infeasible|\bfeasible\b"
    r"|모순(?:이|을|적|됩|된다|이다|되|입니다)?|contradict(?:ion|s|ory)?|self[-\s]?contradict"
    r"|성립(?:하|되|할\s*수|함|한다|합니다|안\s*함|하지\s*않)"
    r"|(?:조건|성공)\s*(?:이|을)?\s*(?:깨지|위반|만족\s*(?:못|불가)|성립\s*(?:안|못))"
    r"|동작\s*(?:가능|불가|할\s*수\s*없)|문제\s*(?:가)?\s*(?:없|있)",
    re.IGNORECASE,
)
# 인라인 코드를 같은 길이의 공백으로 치환해 위치를 유지한다. 예외는 원문에서 검사한다.

_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")


def _mask_inline_code(text: str) -> str:
    return _INLINE_CODE_RE.sub(lambda m: "·" * len(m.group(0)), text)


# 배치·구현 관행을 이유로 조건을 제외하는 표현을 찾는다.

_TYPICAL_DISMISSAL_RE = re.compile(
    r"일반적이?지\s*않|전형적이?지\s*않|통상적이?지\s*않|흔(?:한\s*경우는?\s*아니|치\s*않|하지\s*않)"
    r"|not\s+typical|atypical|uncommon|드물(?:다|게|지|어|기)|rare(?:ly)?|seldom|unlikely\s+to"
    r"|현실적으로(?:는)?|realistic(?:ally)?|in\s+practice|실제\s*(?:배포|운용|망|네트워크)(?:에서)?(?:는)?"
    r"|네트워크가?\s*[^\n]{0,26}(?:선택적|소수|일부|적은|few|subset|골라|선별|제한적)"
    r"|소수(?:의)?\s*(?:후보|candidate|cell|대상|target)[^\n]{0,8}(?:만|들만)?"
    r"|선택적으로\s*[^\n]{0,20}(?:동기화|sync|활성|activation|trigger|지시|선정)"
    r"|(?:그렇게|모두|전부|\d+개\s*전부)\s*[^\n]{0,14}(?:하지\s*않|trigger\s*하지\s*않|동기화하지\s*않)"
    r"|wouldn'?t\s+(?:do|trigger|configure|activate)|네트워크\s*구현(?:에)?\s*맡"
    r"|(?:severely|significantly|substantially|greatly|drastically|considerably)"
    r"\s+(?:prolong|lengthen|increase|extend)"
    r"|지연(?:이|을|도|만)?\s*[^\n]{0,14}(?:크게\s*)?(?:늘어|증가|길어|prolong)",
    re.IGNORECASE,
)
# 분석 표지가 있으면 예외 처리한다. 제외 진술과의 서술 순서는 요구하지 않는다.

_WORSTCASE_ANALYSIS_ANCHOR_RE = re.compile(
    r"최악(?:의)?\s*(?:경우|시나리오|상황|case)[^\n]{0,34}(?:가정|상정|분석|검토|대처|고려|전제|기준)"
    r"|(?:가정|상정|전제)(?:하|한다|합니다|하면)?[^\n]{0,18}최악"
    r"|모든\s*(?:허용|permitted|가능한)[^\n]{0,30}(?:상황|구성|경우|configuration)[^\n]{0,22}(?:대처|handle|가정|고려|동작|분석)"
    r"|허용(?:되는)?\s*(?:최대|모든|범위)[^\n]{0,30}(?:가정|상정|분석|고려|대처|동작|기준)"
    r"|permission\s*envelope|permitted\s+(?:maximum|worst)[^\n]{0,30}(?:assume|analy|handle|cope)"
    r"|\d+개\s*(?:모두|전부|전체)[^\n]{0,34}(?:가정|상정|동시에?\s*(?:활성|trigger|동기화|설정)|trigger\s*된다고|활성화\s*된다고)"
    r"|(?:UE|단말)(?:는|은|가|이)?\s*[^\n]{0,34}(?:순차|병렬|pipeline|파이프라인|나누어|분할|시분할|interleav)[^\n]{0,18}(?:해야|수행|처리|동작|운용)"
    r"|이(?:렇게|러한\s*방식|와\s*같이)[^\n]{0,18}동작(?:해야|하도록|하면|하는)"
    r"|표준\s*(?:자체|내부|본문)?\s*[^\n]{0,14}(?:결함|gap|미비|under[-\s]?spec|미규정|미정의|모순|불충분|보완|명확화\s*필요)"
    r"|조건부(?:로)?\s*(?:가능|성립|feasible)|(?:경우|조건)에(?:만|서만)\s*(?:가능|성립)"
    r"|feasible\s+(?:only\s+)?(?:if|when|provided)|conditionally\s+feasible",
    re.IGNORECASE,
)


def check_worstcase_feasibility_normalization(text: str) -> dict:
    """§0.8b — 구현 가능성 문맥의 최악 조건 검토 표현을 검사한다.

    구현 가능성·최악 구성·가능 여부의 세 패턴을 충족할 때 적용한다.
    inline code를 제외한 산문에 일반적인 배치 상황을 이유로 한 제외 표현이 있고,
    원문에 최악 조건 분석 또는 조건부 결과 표지가 없으면 위반으로 반환한다.
    실제 허용 구성이나 구현의 동작 가능성을 계산하는 검사는 아니다."""
    has_feas = bool(_FEASIBILITY_FRAME_RE.search(text))
    has_worst = bool(_WORSTCASE_FRAME_RE.search(text))
    has_verdict = bool(_FEASIBILITY_VERDICT_RE.search(text))
    if not (has_feas and has_worst and has_verdict):
        return _gate_na("§0.8b (WORSTCASE-FEASIBILITY: n/a — not an implementation-feasibility / permission-envelope answer)")

    dismissal = _TYPICAL_DISMISSAL_RE.search(_mask_inline_code(text))
    analysis = bool(_WORSTCASE_ANALYSIS_ANCHOR_RE.search(text))

    violations = []
    if dismissal and not analysis:
        quoted = text[dismissal.start():dismissal.end()]
        violations.append(
            "§0.8b (worst-case normalization): a spec-PERMITTED worst case is DISPOSED of by a non-"
            f"normative deployment appeal (\"{quoted}\") WITHOUT analyzing the permitted "
            "worst-case corner. The spec's permission envelope — max cardinality, per-element "
            "independence, ToC-swept absence of any ordering/concurrency clause — BINDS the UE; what a "
            "network typically does binds nothing. Take the permitted maximum AS THE PREMISE and check "
            "the spec's OWN success conditions still hold there, then commit ONE honest outcome: feasible "
            "(say HOW the UE must operate), infeasible/self-contradictory (NAME the genuine spec gap → "
            "note a clarification/CR COULD resolve it → DEFER the warrant, §0.8a-viii disposition), or "
            "conditionally feasible (NAME the condition). A typical-behavior note may CONTEXTUALIZE AFTER "
            "the analysis — never DISPOSE of the permitted worst case before it."
        )

    return _gate_fire("§0.8b (WORSTCASE-FEASIBILITY: a spec-permitted worst case normalized away by a non-normative deployment appeal instead of analyzed at the permission-envelope corner)", violations)


# =============================================================================
# §0.8a (iv) — Decisive-absence confidence ceiling (primary, BLOCKING)
# -----------------------------------------------------------------------------
# 부재·격하 표현의 discriminator와 audit trail의 DIRECT 행을 확인한다.

# =============================================================================
# The answer's OWN admission that the corpus does not govern the DECIDING fact — a
# governing clause / direct rule / decisive basis is absent (not a tangential metadata
# gap). Keyed on clause/rule/basis-grade absence, not a bare "명시 안 함", to avoid firing
# on a determinate answer that merely notes some unrelated field is unstated.
_DECISIVE_ABSENCE_RE = re.compile(
    r"직접[^\n]{0,14}(?:규정|정의|명시)[^\n]{0,14}(?:조항|규칙|근거|문구)[^\n]{0,14}(?:없|않|부재|발견되지\s*않)"
    r"|(?:규정|정의|명시|지배)[^\n]{0,4}(?:하는|한)?\s*(?:조항|규칙|근거|문구)(?:은|는|이|가|을|를)?[^\n]{0,14}"
    r"(?:없|찾을\s*수\s*없|발견되지\s*않|확인되지\s*않|부재)"
    r"|명문(?:의|화)?[^\n]{0,10}(?:조항|규정|근거|규칙)[^\n]{0,12}없"
    r"|결정적[^\n]{0,12}(?:근거|증거|단서|조항|규칙)[^\n]{0,12}(?:부재|없|미발견|발견되지\s*않)"
    r"|직접적인?\s*근거[^\n]{0,10}(?:발견|확인)되지\s*않"
    r"|(?:코퍼스|corpus)[^\n]{0,28}(?:silent|침묵|다루지\s*않|규정(?:하지\s*않|\s*없)|명시(?:하지\s*않|\s*없))"
    r"|silent\s+on\b"
    r"|does\s+not\s+(?:state|specify|define|prescribe|dictate|govern)\b[^\n]{0,40}(?:encod|rule|clause|how)"
    r"|not\s+(?:stated|specified|defined|prescribed|governed)\s+(?:in|by)\s+(?:the\s+)?(?:corpus|spec)",
    re.IGNORECASE,
)
# 대상 결정을 덜 중요하게 취급하는 표현 패턴

_ABSENCE_NEUTRALIZE_RE = re.compile(
    r"독립(?:적으로|적)?\s*(?:성립|완결)"
    r"|없이도\s*[^\n]{0,24}(?:성립|완결|확정|도출)"
    r"|확실성(?:의|\s*)?\s*한계(?:가|는)?\s*아니"
    r"|권위(?:의|\s*)?\s*결손(?:이|은)?\s*아니"
    r"|재현성(?:의|\s*)?\s*경계"
    r"|부재(?:가|는)?\s*[^\n]{0,28}(?:끊지|뒤집지|바꾸지|훼손|좌우|단절)\s*(?:않|못)"
    r"|부재가?\s*판정[^\n]{0,14}(?:않|못)"
    r"|(?:한\s*줄|1줄|산문\s*1줄)\s*부재[^\n]{0,18}(?:않|못)"
    r"|reproducibility(?:[-\s]+(?:boundary|limit))?[^\n]{0,32}not[^\n]{0,16}(?:certaint|authorit)"
    r"|holds?\s+(?:even\s+)?without[^\n]{0,28}(?:reference|source|external)",
    re.IGNORECASE,
)
# DIRECT 또는 조건부 표지와 판정이 지정한 줄 범위에 함께 있는지 확인한다.

_UD_STANDALONE = (
    r"under[-\s]?determined|under-?determination|corpus[-\s]?under[-\s]?determined"
    r"|미결정|결정\s*불가|판단\s*보류|split\s+verdict|residual\s+branch"
    r"|확정\s*(?:불가|할\s*수\s*없|되지\s*않|어렵|곤란)|단정\s*(?:불가|할\s*수\s*없|어렵|하지\s*않|곤란)"
    r"|(?:두|양쪽|양|어느)\s*(?:해석|쪽|규칙)[^\n]{0,14}(?:모두|다|각각)?[^\n]{0,8}(?:성립|가능|타당)"
    r"|어느\s*쪽(?:도|이라(?:고|는))?[^\n]{0,14}(?:불가|어렵|못|없|단정)"
    r"|확정하?(?:려면|기\s*위(?:해|해서))[^\n]{0,28}(?:필요|있어야|조항|개정|CR)"
)
# 판정의 범위를 좁히는 낱말 — 무엇의 범위인지 말해줄 상대가 있어야 공시가 된다.
_UD_QUALIFIER = (
    r"조건부|잠정(?:적)?|scoped?\s+to\b|범위(?:로|에|\s*내로)\s*한정"
    r"|계층\s*분리|layer\s+separation|두\s*계층"
)
# 그 상대 = 판정 자체를 가리키는 말. (절차·설비·설정이 조건부인 것은 유보가 아니다.)
_UD_JUDGMENT = r"결론|판정|판단|귀결|verdict|conclusion|holding"
_UNDETERMINED_DISCLOSURE_RE = re.compile(
    rf"(?:{_UD_STANDALONE})"
    rf"|(?:{_UD_QUALIFIER})[^\n]{{0,24}}(?:{_UD_JUDGMENT})"
    rf"|(?:{_UD_JUDGMENT})[^\n]{{0,24}}(?:{_UD_QUALIFIER})",
    re.IGNORECASE,
)


# audit trail에서 DIRECT 행을 요구한다.

_DECISIVE_RULE_VOCAB_RE = re.compile(
    # `cod(?:ing|ed)` is word-bounded: unbounded it fires inside "hardcoded" /
    # "recoded", which say nothing about how a value is encoded. Signed-integer
    # and range-constrained encodings are named here as GENERAL scheme names, the
    # same class as `constrained integer` / `wire format` below — a unit of
    # measure would not belong, a scheme name does.
    r"encod|decod|\bcod(?:ing|ed)\b|부호화|인코딩|디코딩|복호|복원"
    r"|two'?s\s*complement|2'?s\s*complement|2의\s*보수|보수\s*(?:표현|코딩|인코딩)"
    r"|offset|오프셋|lower\s*bound|n\s*[-–]\s*lb|constrained\s+integer|범위\s*제약"
    r"|지배(?:한다|하는|함)?|governs?|governing|prevails?|takes?\s+precedence|우선(?:한다|함|순위|적용)"
    r"|조항|\bclause\b|\brule\b|규칙|규정"
    r"|serializ|직렬화|wire\s*format|비트\s*(?:배치|순서|레이아웃)|bit\s*(?:order|layout|field)|옥텟\s*(?:순서|배치)",
    re.IGNORECASE,
)


def _has_grounded_decisive_discriminator(text: str, retrieval_log) -> bool:
    """원장의 직접 근거 행에 결정 규칙 표지와 출처 본문이 있는지 반환한다.

    DIRECT 상태, 로그에 있는 chunkId, 최소 길이를 충족한 원문 span,
    주장 또는 span의 결정 규칙 정규식 일치를 요구한다. 저장 본문에서 span을
    찾지 못하면 같은 chunkId의 라이브 본문을 조회한다. 로그나 해당 행이 없으면 False다.
    표현의 일치 여부를 확인하며 해당 규칙이 실제 판정을 결정하는지는 별도 검토한다."""
    if not retrieval_log:
        return False
    if not any(m in text.lower() for m in _LEDGER_MARKERS):
        return False
    rows = _claim_grounding_ledger_rows(text)
    if not rows:
        return False
    texts, ids = _collect_retrieval_chunks(retrieval_log)
    observations = _retrieval_body_observations(retrieval_log)
    coll_map = _chunk_collection_map(retrieval_log)
    for cells in rows:
        status = cells[-1].lower()
        if not _ledger_status_is_direct(status):
            continue
        chunk = _clean_cell(cells[1])
        span = _clean_cell(cells[2])
        if _is_null_chunk(chunk) or chunk not in ids:
            continue
        if len(_canon_span(span)) < _VERIFIABLE_SPAN_FLOOR:
            continue
        # deciding-rule filter: the row's claim OR span must be about the encoding/governing rule
        if not _DECISIVE_RULE_VOCAB_RE.search(cells[0] + " " + span):
            continue
        asn1_chunk = _is_asn1_chunk(chunk, coll_map)
        if any(_span_in_body(span, body, asn1=asn1_chunk)
               for body in observations.get(chunk, [])):
            return True
        full = _qdrant_fullbody(chunk, coll_map.get(chunk))
        if full is not None and _span_in_body(span, full, asn1=asn1_chunk):
            return True
    return False


def check_decisive_absence_overclaim(text: str, retrieval_log: dict | None = None) -> dict:
    """§0.8a(iv) — 충돌 문맥의 근거 공백 표시와 판정 근거를 검사한다.

    _conflict_frame을 충족해야 한다. 근거 부재 또는 공백의 중요성 축소 패턴이 있고
    판정 유보·범위 제한 패턴이 없으면 위반이다. 그러한 공백 표현이 없는 audit trail도
    로그와 원장이 있으면 _has_grounded_decisive_discriminator를 충족해야 한다.
    후자의 검사는 원장이 없는 독자용 본문에는 적용하지 않는다."""
    has_verdict = bool(_CONFLICT_VERDICT_RE.search(text))
    if not (_conflict_frame(text) and has_verdict):
        return {"rule": "§0.8a-iv (decisive-absence ceiling: n/a — not a competing-rule answer)",
                "passed": True, "violations": []}

    honest_absence = bool(_DECISIVE_ABSENCE_RE.search(text))
    demotion = bool(_ABSENCE_NEUTRALIZE_RE.search(text))
    ud = bool(_UNDETERMINED_DISCLOSURE_RE.search(text))

    violations = []
    # Path 1 (clause iv) — RECORDED gap (admitted silence OR a demotion of it) + committal
    # (no under-determination disclosure) = overclaim.
    if (honest_absence or demotion) and not ud:
        shape = ("the answer DEMOTES a gap on the deciding fact to non-decisive (independence-"
                 "from-missing-source / 'reproducibility boundary, not a certainty limit') "
                 if demotion else
                 "the answer ADMITS the corpus is silent on / has no governing clause for the "
                 "deciding fact ")
        violations.append(
            "§0.8a-iv: a conflict-framed single-winner verdict coexists with a recorded gap on "
            f"the deciding fact — {shape}— yet carries NO determinacy / under-determination "
            "disclosure. A silence on the deciding fact CEILINGS the verdict: demoting that gap "
            "to a 'reproducibility boundary' or reconstructing a substitute inference chain "
            "across it does NOT restore single-winner commitment authority, and a definitional "
            "cross-reference is not an encoding/behaviour directive. Deliver the determinable "
            "part + the residual branch and NAME the single corpus fact (the exact clause / "
            "field-coding statement) that WOULD resolve it (§0.8 item 4)."
        )
    # 누락 없음 로그와 ledger 경로를 확인한다. 모든 근거의 회수를 입증하는 검사는 아니다.

    elif not (honest_absence or demotion) and not ud and retrieval_log \
            and any(m in text.lower() for m in _LEDGER_MARKERS):
        if not _has_grounded_decisive_discriminator(text, retrieval_log):
            violations.append(
                "§0.8a-iv(d): a conflict-framed single-winner verdict admits NO decisive gap and "
                "discloses NO under-determination, yet the audit_trail exhibits no grounded "
                "decisive-rule row — a DIRECT (적재/loaded) Claim-Grounding row whose verbatim "
                "span sits in a retrieved chunk and states the deciding encoding/decoding/"
                "governing rule (not a purpose-only or incidental fact). Declining to admit a "
                "gap is not proof of grounding; the implicit in-corpus-settlement claim is "
                "unexhibited (the fabricated-discriminator path — crowning a winner on a rule no "
                "chunk states). EXHIBIT the deciding rule from cited corpus text, or disclose "
                "under-determination (§0.8 item 4)."
            )

    return {"rule": "§0.8a-iv (DECISIVE-ABSENCE: single-winner verdict over a recorded corpus silence)",
            "passed": len(violations) == 0,
            "violations": violations}


# =============================================================================
# §0.8a-ii — Conflict self-refutation oracle independence (audit_trail)
# -----------------------------------------------------------------------------
# 독립 근거 표지와 oracle 행 포함 비율을 검사한다(advisory).

# =============================================================================
_SELF_REFUTE_MARKERS = ("## self-refutation log", "self-refutation log", "## 자기 반박", "## 반증 로그")
_TEST_ORACLE_RE = re.compile(
    r"시험\s*벡터|test\s*vector|conformance|적합성\s*(?:시험|벡터|판정)|벡터\s*산술|벡터\s*해석|"
    r"시험\s*(?:통과|합부|판정|장비|명세)|test\s*(?:pass|case|spec)|벡터가\b",
    re.IGNORECASE,
)


def check_conflict_self_refutation(text: str) -> dict:
    """§0.8a-ii — 자체 반례 표에서 시험 결과에 의존하는 행의 비율을 검사한다.

    Self-refutation log 데이터 행 중 시험·적합성 정규식에 일치하는 행이 둘 이상이고
    전체의 50% 이상이면 검토 후보로 반환한다(advisory). 실제 논증의 독립성은 별도 검토한다."""
    low = text.lower()
    if not any(m in low for m in _SELF_REFUTE_MARKERS):
        return {"rule": "§0.8a-ii (self-refutation oracle: n/a — no self-refutation log)",
                "passed": True, "violations": []}

    block = _slice_heading_block(text, _SELF_REFUTE_MARKERS)
    rows = [ln.strip() for ln in block.splitlines() if ln.strip().startswith("|")]
    rows = [r for r in rows if not re.match(r"^\|[\s:|\-–—]+\|?\s*$", r) and "---" not in r]
    data_rows = rows[1:] if len(rows) >= 2 else rows   # drop header row
    oracle_rows = [r for r in data_rows if _TEST_ORACLE_RE.search(r)]
    violations = []
    if len(oracle_rows) >= 2 and data_rows and len(oracle_rows) / len(data_rows) >= 0.5:
        violations.append(
            f"{len(oracle_rows)}/{len(data_rows)} self-refutation rows are adjudicated by a "
            "conformance/test oracle (the contested artifact) rather than an independent "
            "governing-rule text — circular self-test (§0.8a-ii). Re-adjudicate each row with a "
            "governing-rule span whose authority does not derive from the disputed artifact."
        )

    return {"rule": "§0.8a-ii (self-refutation oracle independence)",
            "passed": len(violations) == 0,
            "violations": violations}


# =============================================================================
# External-normative standard CONTENT — §0.4 item 7d / Rule 1 exception (C) (BLOCKING)
# -----------------------------------------------------------------------------
# 외부 인용에는 문서 ID·위치를 요구하고 일반 인용은 CORPUS 표기를 확인한다.

# =============================================================================
_EXTNORM_MARKER_RE = re.compile(r"external[-\s]?normative|외부\s*정규(?:\s*표준)?", re.IGNORECASE)
_EXTNORM_SPECID_RE = re.compile(
    r"\bITU[-\s]?[TR]\s+(?:Rec(?:ommendation)?\.?\s+)?[A-Z]\.\d+"
    r"|\b(?:3GPP\s+|ETSI\s+)?T[SR]\s+\d{2,3}[\s.]\d{2,3}"
    r"|\bETSI\s+EN\s+\d|\bISO/IEC\s+\d|\bRFC\s+\d{3,5}"
    r"|\bIEEE\s+(?:Std\.?\s+)?\d{3,4}(?:\.\d+)?",
    re.IGNORECASE,
)
# Exact locator: a clause/section/table number OR a verbatim quote span (any quote glyph).
# The Korean locator words carry the same load as `clause`/`table`, so they are read
# the same way; each is required to stand as its own word (no Hangul syllable glued
# to it) or "표준"/"절차" would read as a table/clause number.
_EXTNORM_LOCATOR_RE = re.compile(
    r'["\'“”„«»「」]|§\s*\d|\bclause\s+\d|\bsection\s+\d|\btable\s+\d'
    r'|(?<![가-힣])(?:절|조항|표)\s*\d|\d\s*(?:절|조항)(?![가-힣])',
    re.IGNORECASE,
)
_EXTNORM_URL_RE = re.compile(r"https?://")
# 외부 인용 표지 밖의 CORPUS 패턴을 검사한다.

_CORPUS_SPECREF_RE = re.compile(r"\bT[SR]\s+\d{2,3}[\s.]\d{2,3}|\b\d{2}\.\d{3}\s*§")


def check_external_normative_citation(text: str) -> dict:
    """외부 규범 출처 표지의 식별자·위치 표현을 검사한다(blocking).

    외부 규범 표지가 있는 줄에서 규격 ID 또는 URL을 인식하면 규격 ID와 위치·인용
    표현을 요구한다. _conflict_frame을 충족하고 외부 규범 인용이 있으나 표지 없는
    줄에 corpus 규격 참조가 없으면 위반이다. 조회 성공과 원문 일치는 별도 검사한다."""
    if not _EXTNORM_MARKER_RE.search(text):
        return {"rule": "§0.4.7d (external-normative: n/a — tier not invoked)",
                "passed": True, "violations": []}

    violations = []
    lines = text.splitlines()
    marker_lines = [ln for ln in lines if _EXTNORM_MARKER_RE.search(ln)]
    citation_lines = []
    for ln in marker_lines:
        has_specid = bool(_EXTNORM_SPECID_RE.search(ln))
        has_url = bool(_EXTNORM_URL_RE.search(ln))
        if not (has_specid or has_url):
            continue   # prose that mentions the tier, not a citation
        citation_lines.append(ln)
        has_locator = bool(_EXTNORM_LOCATOR_RE.search(ln))
        snippet = ln.strip()[:90]
        if not has_specid:
            violations.append(
                "external-normative line carries no recognized standards identifier "
                "(3GPP TS/TR, ITU-T X.NNN, ETSI TS/EN, ISO/IEC, RFC) — the tier is reserved "
                f"for recognized standards; downgrade to web (7b) verification: «{snippet}»"
            )
            continue
        if has_url and not has_locator:
            violations.append(
                "external-normative citation is a bare URL with no clause locator or "
                f"verbatim quote — citation-laundering (§0.4.7d): «{snippet}»"
            )
        elif not has_locator:
            violations.append(
                "external-normative citation lacks an exact locator (clause/§/section) or "
                f"verbatim quote — not human-checkable (§0.4.7d): «{snippet}»"
            )

    # Solely-external override guard (corpus primacy, §0.4.7d-(2)).
    if citation_lines:
        has_verdict = bool(_CONFLICT_VERDICT_RE.search(text))
        if _conflict_frame(text) and has_verdict:
            non_marker_corpus = any(
                _CORPUS_SPECREF_RE.search(ln) and not _EXTNORM_MARKER_RE.search(ln)
                for ln in lines
            )
            if not non_marker_corpus:
                violations.append(
                    "conflict-framed single-winner verdict has NO corpus spec reference "
                    "outside the external-normative citation(s) — the verdict appears to rest "
                    "SOLELY on out-of-corpus authority; an external-normative standard may not "
                    "solely override a corpus-grounded reading (§0.4.7d-(2), corpus primacy)."
                )

    return {"rule": "§0.4.7d / Rule 1 (C) (EXTERNAL-NORMATIVE citation discipline)",
            "passed": len(violations) == 0,
            "violations": violations}


# =============================================================================
# Cross-RAT / cross-series premise routing — §0.8c enforcement
# -----------------------------------------------------------------------------
# 다른 RAT 계열과 적용 제외를 찾는다. 외부 근거·웹 인용 텍스트·조건 분기는 각각 예외가 될 수 있다.

# -----------------------------------------------------------------------------
# 규격 시리즈와 어휘를 RAT 계열에 매핑한다. 미등록 계열은 자체 식별자로 구분한다.

# -----------------------------------------------------------------------------
_RAT_FAMILY_LEXICON: tuple[tuple[str, "re.Pattern[str]"], ...] = (
    ("GSM/GERAN", re.compile(r"(?<![\w-])(?:GSM|GERAN|GPRS|EGPRS|EDGE)(?![\w-])", re.IGNORECASE)),
    ("UMTS/UTRAN", re.compile(r"(?<![\w-])(?:UMTS|UTRAN?|W-?CDMA|HSPA\+?|HSDPA|HSUPA)(?![\w-])",
                              re.IGNORECASE)),
    ("LTE/E-UTRAN", re.compile(r"(?<![\w-])(?:LTE|LTE-?A|E-?UTRAN?)(?![\w-])", re.IGNORECASE)),
    ("NR/5G-NR", re.compile(r"(?<![\w-])(?:NR|5G[-\s]?NR|NG-?RAN)(?![\w-])", re.IGNORECASE)),
    ("NB-IoT/eMTC", re.compile(r"(?<![\w-])(?:NB-?IoT|eMTC|LTE-?M)(?![\w-])", re.IGNORECASE)),
    # SA/core family — named by the core-network generation, which is how a
    # system-architecture premise is stated when it is not stated as a series id.
    ("SA/CN", re.compile(r"(?<![\w-])(?:5GC|EPC|SGSN|GGSN|Evolved\s+Packet\s+Core|5G\s+Core)(?![\w-])",
                         re.IGNORECASE)),
)

# Premise-dismissal / question-invalidation move (the queried premise is declared wrong).
_PREMISE_DISMISS_RE = re.compile(
    r"질문(?:의|이|에)?\s*(?:담긴|담은)?\s*전제[^.\n]{0,14}"
    r"(?:정정|틀|잘못|오해|성립\s*(?:안|하지\s*않)|아닙니다|아니다)"
    r"|잘못된\s*전제|전제\s*자체(?:가|를)"
    r"|premise\s+(?:is\s+)?(?:wrong|incorrect|flawed|invalid|mistaken|corrected|does\s+not\s+hold)"
    r"|correct(?:ing|ion\s+of)?\s+the\s+(?:question'?s?\s+)?premise"
    r"|the\s+question\s+(?:wrongly\s+|incorrectly\s+)?assumes",
    re.IGNORECASE,
)

# EMPHATIC existential-nonexistence of the queried mechanism — the "it doesn't
# exist in this RAT at all / it's a concept of the OTHER RAT" dismissal. Kept
# DELIBERATELY narrow (emphatic quantifiers / concept-attribution only) so that
# benign audit-trail gap notes — "no direct citation", "no governing clause",
# "section not present" — which carry a bare 없음/not-present but NO emphatic
# quantifier do NOT trip this gate. Co-location with a RAT token is required at
# the use site (see check_crossrat_premise_dismissal).
_EMPHATIC_NONEXIST_RE = re.compile(
    r"애초에\s*(?:존재하지\s*않|없)"
    r"|단\s*한\s*건도"
    r"|전혀\s*(?:존재하지\s*않|없)"
    r"|개념(?:으로|은|이라|이고)[^.\n]{0,24}(?:존재하지\s*않|없)"
    r"|(?:does\s+not\s+exist|no\s+(?:such\s+notion|such\s+concept|notion\s+of))\b",
    re.IGNORECASE,
)

# Explicit RAT-ambiguity fork / engagement disclosure (one clearing path).
_RAT_FORK_DISCLOSURE_RE = re.compile(
    r"두\s*RAT|어느\s*RAT|RAT\s*(?:이|가|을|를)?\s*(?:모호|불분명|혼재|구분)"
    r"|cross[-\s]?RAT|RAT\s*ambig"
    r"|외부\s*정규|external[-\s]?normative",
    re.IGNORECASE,
)

# Interpretive-stance frame. Paired with an adjacent family name or spec id below,
# it is the family-general form of the LTE-worded fork branches above: an answer
# that forks the ambiguity in UMTS or GERAN vocabulary discloses exactly the same
# move, and must clear the gate on the same terms. Deliberately excludes the bare
# "기준", which in Korean technical prose attaches to release pins far more often
# than to a reading fork — that one stays confined to the LTE branch it came from.
_PERSPECTIVE_FRAME_RE = re.compile(
    r"관점|맥락|해석|이라면|로\s*보면|\breading\b|\binterpretation\b", re.IGNORECASE
)


@lru_cache(maxsize=1)
def _registered_spec_series() -> frozenset:
    """Series the corpus registry (spec_chapter_map.yaml) actually holds."""
    try:
        return frozenset(str(s) for s in spec_registry.spec_series())
    except Exception:
        return frozenset()


# A dotted `NN.NNN` alone does not make a spec id: "22.500 ms" and "12.500 원" have
# the same shape. An id is READABLE AS an id when the registry's own series list
# vouches for its prefix (SoT: spec_chapter_map.yaml `spec_series`, so the
# recognized set is data, not a literal here), or a document word stands next to
# it — before it ("TS 25.331") or after it ("23.501 시리즈"). Either marker keeps
# ids from series the corpus never collected recognizable, since corpus absence is
# a fact about collection, not about knowability; what the markers exclude is the
# bare decimal that no one called a document. Shared by every site that must tell
# a citation from a measurement.
_SPEC_DOC_WORD = r"(?:TS|TR|3GPP)"
_SPEC_SERIES_WORD = r"(?:시리즈|series|규격)"
_LOCATOR_DOC_MARKER = rf"{_SPEC_DOC_WORD}\s*\d{{2}}\.\d{{3}}(?:-\d+)?"
_LOCATOR_SERIES_TRAILER = rf"(?<![\d.])\d{{2}}\.\d{{3}}(?:-\d+)?(?=\s*{_SPEC_SERIES_WORD})"


@lru_cache(maxsize=1)
def _spec_id_forms() -> str:
    """Regex fragment (alternation) matching the readable-as-a-spec-id forms."""
    series = sorted(_registered_spec_series())
    bare = (
        rf"(?<![\d.])(?:{'|'.join(re.escape(s) for s in series)})\.\d{{3}}(?:-\d+)?"
        if series else None
    )
    return "|".join(
        p for p in (bare, _LOCATOR_DOC_MARKER, _LOCATOR_SERIES_TRAILER) if p
    )


@lru_cache(maxsize=1)
def _recognizable_spec_id_re() -> "re.Pattern[str]":
    return re.compile(rf"(?:{_spec_id_forms()})", re.IGNORECASE)


@lru_cache(maxsize=1)
def _series_derived_families() -> dict:
    """series 접두 → RAT family, resolved from the registry's own series labels.

    The SoT says what each series IS ("36": "E-UTRA (LTE)"); the family lexicon
    below says what those words NAME. Composing the two keeps the series↔RAT
    mapping out of this module entirely. A label that names two families (a
    multi-RAT series) resolves to none: forcing it into one would silently merge
    two groups that a cross-RAT contrast needs kept apart.
    """
    try:
        raw = spec_registry.spec_series_map()
    except Exception:
        return {}
    out = {}
    for series, label in raw.items():
        fams = {name for name, pat in _RAT_FAMILY_LEXICON if pat.search(str(label))}
        if len(fams) == 1:
            out[str(series)] = fams.pop()
    return out


def _spec_series_present(text: str) -> set:
    """Distinct 3GPP series (`NN` of `NN.SSS`) named on the page.

    Only ids readable AS spec ids are counted, so a decimal measurement does not
    conjure a series. The bare "NN 시리즈" form carries no dotted id and is matched
    on its own — for ANY two-digit series, not only the registered ones, because
    the series word is itself the marker and naming a series the corpus never
    gathered is still naming a series.
    """
    series = set()
    for m in _recognizable_spec_id_re().finditer(text):
        shape = _SPEC_NUMBER_SHAPE_RE.search(m.group(0))
        if shape:
            series.add(shape.group(1))
    series |= {
        m.group(1)
        for m in re.finditer(rf"(?<![\d.])(\d{{2}})\s*{_SPEC_SERIES_WORD}\b",
                             text, re.IGNORECASE)
    }
    return series


def _rat_families_present(text: str) -> set:
    """Generation/access families named on the page, by the surface lexicon."""
    return {name for name, pat in _RAT_FAMILY_LEXICON if pat.search(text)}


def _rat_contrast_groups(text: str) -> set:
    """Distinct technology groups in play, families and series in ONE namespace.

    A series resolves to its family when the SoT labels it as one, so naming a
    family and its own series counts once. A series the SoT does not resolve
    stands as its own group — unrecognized is not the same as merged.
    """
    idx = _series_derived_families()
    groups = set(_rat_families_present(text))
    for s in _spec_series_present(text):
        groups.add(idx.get(s) or f"series:{s}")
    return groups


def _rat_token_present(window: str) -> bool:
    """Any technology-family token in the window — the co-location test for an
    existential-nonexistence claim being scoped to one family."""
    return bool(_rat_families_present(window)) or bool(_spec_series_present(window))


def _cross_rat_contrast(text: str) -> bool:
    """Two DISTINCT sibling technology families are in play."""
    return len(_rat_contrast_groups(text)) >= 2


# 웹 인용 텍스트의 문서 ID·위치를 찾는다. 실제 웹 조회 기록은 확인하지 않는다.

_EXTNORM_PAREN_RE = re.compile(r"\([^()]*\)")
_EXTNORM_GAP_LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)


def _extnorm_id_binds_locator(inner: str) -> bool:
    """An id and an exact locator stand together inside one disclosure bracket.

    Between them only bookkeeping may stand — spacing, punctuation, a version or date,
    a parenthesized aside. Any word in the gap means the bracket is narrating around a
    number rather than citing a document by it.
    """
    ids = [m.span() for m in _SPEC_NUMBER_SHAPE_RE.finditer(inner)]
    ids += [m.span() for m in _EXTNORM_SPECID_RE.finditer(inner)]
    if not ids:
        return False
    locs = [m.span() for m in _EXTNORM_LOCATOR_RE.finditer(inner)]
    for i_start, i_end in ids:
        for l_start, l_end in locs:
            gap = inner[i_end:l_start] if l_start >= i_end else inner[l_end:i_start]
            if not _EXTNORM_GAP_LETTER_RE.search(_EXTNORM_PAREN_RE.sub("", gap)):
                return True
    return False


def _extnorm_receipt_present(text: str) -> bool:
    """[web: …] 안에서 문서 ID와 인접 위치·인용 표현의 조합을 찾는다.

    외부 조회 로그나 실제 다운로드는 이 함수에서 읽지 않는다."""
    for m in _WEB_DISCLOSURE_RE.finditer(text):
        inner = m.group(1)
        if _extnorm_id_binds_locator(inner):
            return True
    return False


# RAT 이름의 반복만으로 분기로 보지 않는다. 조건·판정과 RAT·규격의 근접성을 확인한다.

def _rat_fork_disclosed(text: str) -> bool:
    """RAT 해석 분기 패턴 또는 해석 관점과 RAT·규격 표기의 조합을 찾는다."""
    if _RAT_FORK_DISCLOSURE_RE.search(text):
        return True
    for m in _PERSPECTIVE_FRAME_RE.finditer(text):
        lead = text[max(0, m.start() - 25): m.start()]
        if _rat_token_present(lead) or _SPEC_NUMBER_SHAPE_RE.search(lead):
            return True
    return False


def check_crossrat_premise_dismissal(text: str) -> dict:
    """RAT·규격 계열이 다른 문맥의 질문 전제 부정 표현을 검사한다.

    전제 부정 또는 RAT 주변의 존재 부정이 있고 서로 다른 기술 그룹 둘 이상이
    나오면 적용한다. 외부 규범 표지, [web:]의 ID·위치 조합, RAT 해석 분기 패턴
    중 하나도 없으면 위반이다. 어느 기술 그룹의 원문을 실제 조회했는지는 구분하지 않는다."""
    # An emphatic existential-nonexistence claim counts as a dismissal only when it
    # is CO-LOCATED with a RAT token (the queried mechanism is being declared absent
    # from a specific RAT), never on its own.
    rat_scoped_nonexist = any(
        _rat_token_present(text[max(0, m.start() - 80): m.end() + 80])
        for m in _EMPHATIC_NONEXIST_RE.finditer(_mask_inline_code(text))
    )
    dismiss = bool(_PREMISE_DISMISS_RE.search(_mask_inline_code(text))) or rat_scoped_nonexist
    if not (dismiss and _cross_rat_contrast(text)):
        return _gate_na("§0.8c (CROSS-RAT-PREMISE: n/a — no cross-RAT dismissal move)")

    # 분기 표현이 어느 RAT에 속하는지까지 연결하지는 않는다.

    extnorm_engaged = bool(_EXTNORM_MARKER_RE.search(text)) or _extnorm_receipt_present(text)
    rat_fork = _rat_fork_disclosed(text)

    violations = []
    if not (extnorm_engaged or rat_fork):
        violations.append(
            "the answer resolves a RAT/series-ambiguous question by DISMISSING the "
            "asker's premise (declaring it wrong, or asserting the queried concept "
            "'does not exist' in the chosen RAT) while a cross-RAT/cross-series "
            "contrast is in play — yet it neither ENGAGES the dismissed reading at the "
            "external-normative tier (the other RAT's recognized standard cited with an "
            "exact locator + verbatim) nor SURFACES an explicit RAT-ambiguity fork that "
            "answers both readings. Corpus-absence of the other RAT is collection scope, "
            "not invalidity: web-retrieve the recognized-spec-id clause and either fork "
            "on the ambiguity or engage it as external-normative (§0.8c / §0.8a-v / "
            "§0.4.7d). Premise-dismissal routes AROUND the reactive external-verification "
            "apparatus — the defect this gate makes proactive."
        )
    return _gate_fire("§0.8c (CROSS-RAT-PREMISE: out-of-corpus premise dismissal w/o external-normative or fork)", violations)


# =============================================================================
# Reading-collapse over-claim — §0.8d enforcement
# -----------------------------------------------------------------------------
# 읽기 사례와 존재 부정·범주 판정 표현의 패턴을 조합한다.

# Emphatic categorical existence-denial of a case/configuration/combination (the
# over-claim shape). DELIBERATELY scoped to existence-denial of an INSTANCE — not a
# bare "항상/always", which is too weak and recurs in legitimate single-reading prose.
# The case/config noun is anchored in SUBJECT/TOPIC position (particle 은/는/이/가/도)
# so a nominal "그런 조합은 …없" matches while a verbal "…구성될 수 없다" (cannot be
# *configured* — a mechanism statement, not an existence denial) does NOT.
_CATEGORICAL_DENIAL_RE = re.compile(
    r"(?:그런\s*)?(?:case|케이스|경우|사례|구성|조합)\s*(?:은|는|이|가|도)\s*[^.\n]{0,16}(?:존재하지\s*않|없습니다|없다|없음|없)\b"
    r"|매핑되지\s*않는[^.\n]{0,16}(?:case|케이스|경우)\s*(?:은|는|이|가|도)?\s*[^.\n]{0,8}없"
    r"|(?:어떤|모든|그\s*어떤)[^.\n]{0,24}(?:에서도|조합도|경우도)[^.\n]{0,16}없"
    r"|그런[^.\n]{0,16}있을\s*수\s*없"
    r"|no\s+such\s+(?:case|configuration|scenario)|cannot\s+(?:happen|occur)|never\s+occurs?",
    re.IGNORECASE,
)

# Instance / example-existence REQUEST frame (the asker wants a concrete case shown).
_INSTANCE_REQUEST_RE = re.compile(
    r"예시|예를\s*들|사례를\s*들|보여\s*주|존재\s*여부"
    r"|give\s+an?\s+example|provide\s+an?\s+example|such\s+a\s+case\s+exist"
    r"|whether\s+(?:such\s+)?[^.\n]{0,24}exist",
    re.IGNORECASE,
)

# Element / instance-granularity framing — a finer reading than the aggregate (kept
# narrow: contrast-bearing tokens, not a bare "단위" that recurs benignly).
_GRANULARITY_AXIS_RE = re.compile(
    r"개별\s*\S|낱개|개체\s"
    r"|element[-\s]?level|instance[-\s]?level|per[-\s]?element"
    r"|단위로\s*보면|단위\s*관점|단위\s*수준",
    re.IGNORECASE,
)

# Reading / perspective FORK or scoped verdict — the clearing disclosure (DISTINCT
# from the §0.8c RAT fork; this is the within-standard interpretation fork).
_READING_FORK_RE = re.compile(
    r"관점에\s*따라|해석에\s*따라|보는\s*관점|읽기에\s*따라"
    r"|두\s*가지\s*(?:관점|해석|읽기|수준|의미|reading)"
    # 자연어 조건 분기를 찾는다. 다른 표현은 별도 검토 대상이다.

    r"|두\s*가지(?:로|로는|\s*방식으로)?\s*(?:읽|볼|해석|이해)"
    r"|(?:읽느냐|읽는가|읽는지|보느냐|해석하느냐|보는지)에\s*따라"
    r"|개별\s*\S+\s*(?:관점|기준|수준)"
    r"|(?:관점|기준|수준|해석|차원)에서는?[^.\n]{0,48}(?:있|존재|가능|발생)"
    r"|reading\s*[12ABab]\b|interpretation\s*[12ABab]\b"
    r"|element[-\s]?level\s+(?:reading|view|perspective)"
    r"|두\s*(?:가지|수준|층위)로\s*(?:나눠|나누|구분|분리)",
    re.IGNORECASE,
)


def check_reading_collapse_overclaim(text: str) -> dict:
    """예시·개체 단위 문맥의 포괄적 존재 부정 표현을 검사한다.

    포괄적 존재 부정이 있고 예시 요청 또는 주변의 개체 단위 패턴이 있으며,
    해석 분기·판정 범위 제한 패턴이 없으면 위반이다. 문장의 해석이나 실제 반례의
    존재를 계산하지 않고 정규식 조합으로 검토 대상을 찾는다."""
    # Granularity counts only when CO-LOCATED with the denial (a finer-reading frame
    # right where the verdict is asserted), never on its own elsewhere in the doc.
    gran_colocated = any(
        _GRANULARITY_AXIS_RE.search(text[max(0, m.start() - 120): m.end() + 120])
        for m in _CATEGORICAL_DENIAL_RE.finditer(_mask_inline_code(text))
    )
    categorical = bool(_CATEGORICAL_DENIAL_RE.search(_mask_inline_code(text)))
    multireading = bool(_INSTANCE_REQUEST_RE.search(text)) or gran_colocated
    if not (categorical and multireading):
        return _gate_na("§0.8d (READING-COLLAPSE: n/a — no categorical denial over a multi-reading frame)")

    reading_fork = bool(_READING_FORK_RE.search(text))
    violations = []
    if not reading_fork:
        violations.append(
            "the answer renders an emphatic categorical existence-denial (그런 case는 "
            "없습니다 / 경우는 존재하지 않습니다 / 어떤 조합에서도 없음 / no such case) over "
            "a question that admits MULTIPLE readings along an interpretation/granularity "
            "axis — its framing (an explicit example/existence request, or element/"
            "instance-granularity vocabulary) points to the finer element/instance "
            "reading, yet the answer COLLAPSES to the aggregate/system reading the verdict "
            "is true for and neither FORKS the two readings (a within-standard "
            "interpretation fork, distinct from a RAT fork) nor SCOPES the verdict to the "
            "reading it holds for. A categorical 'no such case' that is true only under "
            "the coarse reading erases the corner/example the asker requested. Fork the "
            "readings and answer each on its own terms — the aggregate reading's "
            "categorical truth AND the element reading's corner/example — or scope the "
            "verdict (§0.8d). Closing pressure (the clean single-reading answer) is the "
            "trigger to run this decomposition, not skip it."
        )
    return _gate_fire("§0.8d (READING-COLLAPSE: categorical over-claim collapses a multi-reading question w/o fork or scoped verdict)", violations)


# =============================================================================
# corner 표현, 이후 적용 제외, 주변 예외 표지를 순서대로 검사한다.

# =============================================================================
# 별도 categorical verdict 검사는 없다. corner·제외·예외 패턴으로 판정한다.

_ROOT_CORNER_RE = re.compile(
    r"경계\s*(?:사례|조건|영역|값|상황|case)|edge\s*case|corner\s*case|코너\s*(?:케이스|사례)"
    r"|극단(?:적)?(?:인)?\s*(?:경우|값|상황|구성)|극한|worst[-\s]?case|최악(?:의)?\s*(?:경우|상황|구성)"
    r"|특정\s*(?:조합|구성|설정|파라미터|값|모드|구조|시나리오|경우|조건)"
    r"|특수\s*(?:한)?\s*(?:경우|구성|조건|상황)|boundary\s+(?:case|condition)",
    re.IGNORECASE,
)
_ROOT_CORNER_DISMISSAL_RE = re.compile(
    r"(?:있으나|있지만|수\s*있으나|수\s*있지만|하더라도|하지만|그러나|되나|되지만)"
    r"[^.\n]{0,140}"
    r"(?:아닙니다|아니다|아닌|않습니다|않다|않음|에\s*불과|일\s*뿐|뿐입니다"
    r"|해당(?:하지|되지)\s*않|무관|별개|예외(?:적)?(?:이|일)\s*뿐|고려\s*대상(?:이)?\s*아)",
    re.IGNORECASE,
)
# (E1) resolved arithmetic chain — bare §-number or unresolved 2·N does NOT count.
_ROOT_ARITHMETIC_ESCAPE_RE = re.compile(
    r"\d+\s*[·*×/]\s*\d+[^.\n]{0,30}=\s*\d+"
    # 단위 표기를 찾는다. 일반 대문자 약어는 제외한다.

    r"|=\s*\d+\s*(?:개|비트|bit|octet|바이트|symbol|심볼|group)"
    r"|[⌈⌊][^⌉⌋\n]*\d[^⌉⌋\n]*[⌉⌋]"
    r"|\d+\s*[-−]\s*\d+\s*[-−]\s*\d+"
    r"|\d+\s*[-−+]\s*\d+\s*=\s*\d+",
    re.IGNORECASE,
)
# (E2) fork / scope of the verdict to the corner's reading.
_ROOT_FORK_SCOPE_ESCAPE_RE = re.compile(
    _READING_FORK_RE.pattern
    + r"|별도(?:로)?\s*(?:분기|구분|다룸|취급|항목으로)"
    + r"|에서는?\s*[^.\n]{0,40}(?:다르|별도|달라|있습니다|존재|가능)"
    + r"|층위(?:별)?로?\s*(?:나눠|구분|분리)|수준(?:별)?로?\s*(?:나눠|구분|분리)",
    re.IGNORECASE,
)
# (E3) binding normative locator — spec-id + §/Table + value; bare § alone fails.
# The bare-id branch must not accept any `NN.NNN` decimal ("22.500 ms … 표 5" is a
# measurement next to a table reference, not a normative citation, and it bought
# the escape), so it asks _spec_id_forms() what reads as an id.
@lru_cache(maxsize=1)
def _root_binding_locator_re() -> "re.Pattern[str]":
    id_forms = _spec_id_forms()
    return re.compile(
        r"(?:TS|TR)\s*\d{2}\.\d{3}[^.\n]{0,46}(?:§|조항?|Table|표|clause)[^.\n]{0,30}"
        r"(?:=|:|→|verbatim|\"|“|‘)"
        rf"|(?:{id_forms})[^.\n]{{0,46}}(?:§|Table|표)[^.\n]{{0,30}}\d"
        r"|external[-\s]?normative[^.\n]{0,70}(?:§|Table|표|clause)[^.\n]{0,20}\d",
        re.IGNORECASE,
    )


def check_categorical_corner_overclaim(text: str) -> dict:
    """경계 조건을 언급한 뒤 검토 없이 제외하는 표현을 검사한다.

    경계 조건의 시작부터 해당 표현의 끝 뒤 200자까지에서 제외 표현을 찾는다.
    해당 구간에 계산·해석 분기·규범 위치와 값의 결합 표지가 없으면 위반이다.
    별도의 포괄 판정 단어는 요구하지 않으며 실제 계산이나 규정의 의미는 검증하지 않는다."""
    frame_present = False
    violations = []
    prose = _mask_inline_code(text)
    for c in _ROOT_CORNER_RE.finditer(text):
        # corner 뒤 200자 안에서 적용 제외 표현을 찾는다.

        fwd = prose[c.start(): c.end() + 200]
        dismissal = _ROOT_CORNER_DISMISSAL_RE.search(fwd)
        if not dismissal:
            continue
        frame_present = True
        # corner 시작부터 제외 진술 뒤의 제한 구간에서 예외 표지를 찾는다.

        clause = text[c.start(): c.start() + dismissal.end() + 40]
        if (_ROOT_ARITHMETIC_ESCAPE_RE.search(clause)
                or _ROOT_FORK_SCOPE_ESCAPE_RE.search(clause)
                or _root_binding_locator_re().search(clause)):
            continue
        snippet = c.group(0).strip()
        dsnip = text[c.start() + dismissal.start(): c.start() + dismissal.end()].strip()
        dsnip = dsnip[:60] + "…" if len(dsnip) > 60 else dsnip
        violations.append(
            "a categorical/universal verdict rests on a corner the answer NAMES (\"" + snippet
            + "\") but DISMISSES (concessive-then-negate / hand-wave: \"" + dsnip + "\") instead "
            "of WORKING it out. A categorical 'no such case / always / cannot' whose support sits "
            "in a corner dismissed in a parenthetical — no resolved arithmetic, no fork/scope, no "
            "binding spec-id+§/Table+value — is the root closing-pressure move the frame-keyed "
            "§0.8 gates miss on an axis they do not key on. EARN the corner: COMPUTE the spec's "
            "count there (E1), or FORK/SCOPE the verdict to the corner's reading (E2), or carry the "
            "claim with a binding normative locator — spec-id + §/Table + value verbatim (E3). "
            "Closing pressure (the clean categorical) is the trigger to run this, not skip it."
        )
        break
    if not frame_present:
        return _gate_na("§0.8 ROOT (UNWORKED-CORNER: n/a — no categorical verdict resting on a dismissed corner)")
    return _gate_fire("§0.8 ROOT (UNWORKED-CORNER: a categorical/universal verdict resting on a named-but-unworked corner — frame-independent root of the closing-pressure family)", violations)


# 등록된 항목에 따라 검사 함수를 호출한다.

_ARCHETYPE_GATES = [
    check_coequal_normative_demotion,
    check_coequal_normative_overescalation,
    check_worstcase_feasibility_normalization,
    check_crossrat_premise_dismissal,
    check_reading_collapse_overclaim,
    check_categorical_corner_overclaim,
]


# =============================================================================
# Claim-Grounding Ledger — Rule 17 enforcement (claim ↔ retrieved-chunk binding)
# -----------------------------------------------------------------------------
# DIRECT·INDIRECT, ID·span, 외부·디코딩 상태를 해당 분기에서 검사한다.

# =============================================================================
_LEDGER_MARKERS = ("claim-grounding ledger", "claim grounding ledger", "근거-결속 원장", "근거 결속 원장")
# status tokens asserting DIRECT in-corpus grounding (span MUST sit in the cited chunk)
_GROUNDING_DIRECT = ("적재", "loaded", "grounded", "verbatim", "direct", "in-corpus", "in corpus")
# status tokens honestly demarcating INDIRECT / absent grounding (span not held to subject)
_GROUNDING_INDIRECT = ("정황", "cognate", "동류", "inferred", "추론", "미적재", "not loaded",
                       "out-of-corpus", "out of corpus", "공개본", "absent", "부재",
                       "undetermined", "n/a", "na")

def _status_vocab_re(tokens: tuple) -> re.Pattern:
    """Compile a status vocabulary into a boundary-aware matcher.

    ASCII tokens get \\b anchors so a two-letter one ("na") cannot match inside an
    unrelated word; Korean tokens have no word boundary to anchor on and stay
    substring matches.
    """
    parts = []
    for t in tokens:
        esc = re.escape(t)
        if all(ord(ch) < 128 for ch in t):
            esc = (r"\b" if t[:1].isalnum() else "") + esc + (r"\b" if t[-1:].isalnum() else "")
        parts.append(esc)
    return re.compile("|".join(parts), re.IGNORECASE)


_GROUNDING_DIRECT_RE = _status_vocab_re(_GROUNDING_DIRECT)
_GROUNDING_INDIRECT_RE = _status_vocab_re(_GROUNDING_INDIRECT)


def _ledger_status_is_direct(status: str) -> bool:
    """원장 상태 셀이 직접 근거로 분류되는지 반환한다.

    INDIRECT 어휘가 먼저 적용된다. 해당 어휘가 없고 DIRECT 어휘가 있으면 True다.
    두 판정 모두 _status_vocab_re의 토큰 경계 규칙을 사용한다."""
    s = (status or "").strip()
    if _GROUNDING_INDIRECT_RE.search(s):
        return False
    return bool(_GROUNDING_DIRECT_RE.search(s))


_LEDGER_NULL_CHUNK = {"", "—", "-", "–", "n/a", "na", "없음", "외부", "out-of-corpus"}
# 숫자를 포함한 식별자 형태를 찾는다. 실제 문서 존재 여부는 별도 대조한다.

_CHUNKID_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._#/:-]{4,}")
# # 뒤 식별자에 아래 허용 문자 집합을 적용한다.

_LEDGER_CHUNKID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._#\-]{6,}")


def _is_null_chunk(cell: str) -> bool:
    """chunkId 셀에 ID 형태의 토큰이 없으면 True를 반환한다.

    자유 서술의 언어나 의미 대신 _LEDGER_CHUNKID_RE 일치 여부로 판별한다."""
    c = (cell or "").strip()
    if c.lower() in _LEDGER_NULL_CHUNK:
        return True
    return not any(any(ch.isdigit() for ch in m.group(0))
                   for m in _CHUNKID_TOKEN_RE.finditer(c))


def _collect_retrieval_chunks(retrieval_log):
    """Walk retrieval_log → (texts, ids).

    texts: chunkId → whitespace-normalized concatenation of every retrieved text body
           co-occurring with that chunkId (text_head / text / content / asn1 / verbatim).
    ids:   every chunkId VALUE seen anywhere (existence universe, incl. text-less hits).
    Purely structural walk — no domain assumptions.
    """
    texts: dict = {}
    ids: set = set()

    def _flat(v):
        if isinstance(v, str):
            return v
        if isinstance(v, (list, tuple)):
            return " ".join(_flat(x) for x in v if isinstance(x, (str, list, tuple)))
        return ""

    def add(cid, val):
        norm = " ".join(_flat(val).split())
        if norm:
            texts[cid] = (texts.get(cid, "") + " " + norm).strip()

    def walk(o):
        if isinstance(o, dict):
            cid = o.get("chunkId")
            if isinstance(cid, str) and cid:
                ids.add(cid)
                for k in ("text_head", "text", "content", "asn1", "verbatim", "body"):
                    if k in o:
                        add(cid, o[k])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)

    if retrieval_log:
        walk(retrieval_log)
    return texts, ids


def _retrieval_body_observations(retrieval_log):
    """Preserve each source observation; a quote cannot cross observation boundaries."""
    bodies = {}
    def walk(value):
        if isinstance(value, dict):
            cid = value.get("chunkId")
            if isinstance(cid, str) and cid:
                for key in ("text_head", "text", "content", "asn1", "verbatim", "body"):
                    body = value.get(key)
                    if isinstance(body, str) and body:
                        bodies.setdefault(cid, []).append(body)
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
    walk(retrieval_log or {})
    return bodies


def _parse_ledger_rows(block: str):
    """Markdown 원장 표를 최소 네 셀의 행 목록으로 반환한다.

    머리글·구분 행을 제외하며 역슬래시로 이스케이프하지 않은 |에서만 나눈다.
    열 계약은 claim | chunkId | verbatim span | status다."""
    rows = []
    for ln in block.split("\n"):
        s = ln.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in re.split(r'(?<!\\)\|', s.strip("|"))]
        if len(cells) < 4:
            continue
        if all(re.fullmatch(r":?-{2,}:?", (c or "-")) for c in cells):
            continue  # separator row (---)
        low = [c.lower() for c in cells]
        if "chunkid" in low[1] or low[0] in ("claim", "주장", "근거", "주장/근거", "claim/근거"):
            continue  # header row
        rows.append(cells)
    return rows


def _claim_grounding_ledger_rows(text: str) -> list:
    """Read the main ledger and additional tables declaring its exact column contract.

    Supplementary source rows have the same status, membership and consumption
    obligations as the main ledger. An unrelated table, prose or fenced example
    cannot declare a source binding merely by containing a quotation.
    """
    # A code example cannot declare a live source row, including when its heading
    # resembles the main ledger. CommonMark closes a fence only with the same
    # delimiter, at least its opening length, and whitespace after the delimiter.
    lines = []
    fence_char, fence_length = "", 0
    for raw in text.splitlines():
        marker = re.fullmatch(r" {0,3}(`{3,}|~{3,})(.*)", raw)
        if fence_char:
            if (marker and marker[1][0] == fence_char
                    and len(marker[1]) >= fence_length and not marker[2].strip()):
                fence_char, fence_length = "", 0
            lines.append("")
            continue
        if marker and (marker[1][0] != "`" or "`" not in marker[2]):
            fence_char, fence_length = marker[1][0], len(marker[1])
            lines.append("")
            continue
        # Four-space indented tables are code, rather than Markdown source rows.
        lines.append("" if raw.expandtabs(4).startswith("    ") else raw)
    main = _slice_heading_block("\n".join(lines), _LEDGER_MARKERS)
    rows = _parse_ledger_rows(main)
    main_rows = tuple(rows)
    seen = {tuple(row) for row in rows}
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        header = [cell.strip().lower() for cell in re.split(r'(?<!\\)\|', line.strip("|"))]
        if not line.startswith("|") or header != ["claim", "chunkid", "verbatim span", "status"]:
            i += 1
            continue
        if i + 1 >= len(lines):
            break
        separator = [cell.strip() for cell in lines[i + 1].strip().strip("|").split("|")]
        if len(separator) != 4 or not all(re.fullmatch(r":?-{2,}:?", cell) for cell in separator):
            i += 1
            continue
        i += 2
        while i < len(lines) and lines[i].strip().startswith("|"):
            parsed = _parse_ledger_rows(lines[i])
            for row in parsed:
                if len(row) == 4 and tuple(row) not in seen:
                    # A later activity note may restate part of an already declared
                    # direct source. It creates no new binding: keep the original row
                    # (and all its validation/consumption duties), rather than treating
                    # the activity prose as a second grounding-status declaration.
                    status = row[-1].strip()
                    primary_id = _clean_cell(row[1]).split(";", 1)[0].strip()
                    commentary = (not _ledger_status_is_direct(status)
                        and not _GROUNDING_INDIRECT_RE.search(status)
                        and re.search(r"\b(?:reopened|consumed|retained)\b", status, re.I)
                        and not re.search(r"\b(?:indirect(?:ly)?|unsupported|unverified|unconfirmed|invalid|rejected|not|without|no|missing|failed|unavailable)\b|미검증|미확인", status, re.I)
                        and all(part.strip().startswith("web:") for part in _clean_cell(row[1]).split(";")[1:])
                        and any(_ledger_status_is_direct(original[-1])
                            and primary_id == _clean_cell(original[1])
                            and _span_in_body(_clean_cell(row[2]), _clean_cell(original[2]))
                            for original in main_rows))
                    if not commentary:
                        rows.append(row)
                    seen.add(tuple(row))
            i += 1
    return rows


def _clean_cell(c: str) -> str:
    return c.strip().strip("`").strip().strip('"“”').strip()


# ---------------------------------------------------------------------------
# 공백·구두점을 정규화해 span을 대조한다. 의미 동등성을 판단하지는 않는다.

# ---------------------------------------------------------------------------
_QUOTE_MAP = {ord(c): "'" for c in "‘’‚‛′ʼ´"}
_QUOTE_MAP.update({ord(c): '"' for c in "“”„‟″"})
_DASH_MAP = {ord(c): "-" for c in "‐‑‒–—―−⁃"}
# CommonMark backslash escapes: a backslash before ASCII punctuation is markdown
# transport (a quoted spec table row inside a ledger table must write `\|`), so it
# is dropped; a backslash before a letter/digit is content and survives.
_MD_ESCAPE_RE = re.compile(r'\\([!-/:-@\[-`{-~])')
_NON_ASCII = re.compile(r"[^\x00-\x7f]")
# Only bracketed omissions are editorial in a reader-facing quotation. Older
# ledger rows also use bare ellipses, which can be literal in source text.
_OMISSION = r"\[(?:…|\.{3})\]"
_QUOTE_ELISION_RE = re.compile(rf"\s*{_OMISSION}\s*")
_ELISION_RE = re.compile(rf"\s*(?:{_OMISSION}|…|\.\.\.+)\s*")


# ---------------------------------------------------------------------------
# 해제 사유의 위치 표지 외 글자 토큰과 허용 scope를 확인한다.

_WORD_RUN_RE = re.compile(r'[^\W\d_]{2,}', re.UNICODE)
_DISCHARGE_SCOPES = ("corner-local", "block-local")


def _discharge(window: str, anchor: str = "", *, scope: str) -> bool:
    """anchor와 표기를 제거한 뒤 글자를 포함한 토큰이 둘 이상인지 반환한다.

    scope는 corner-local 또는 block-local이어야 한다. 함수는 인수 값을 검증하며
    실제 window의 범위를 자르거나 길이를 검사하지 않는다. 호출자가 해당 범위를
    선택해야 한다. 이 토큰 수 조건은 사유의 의미나 근거의 적합성을 검증하지 않는다."""
    if scope not in _DISCHARGE_SCOPES:
        raise ValueError(f"unknown discharge scope: {scope!r}")
    residue = str(window or "")
    if anchor:
        residue = residue.replace(anchor, " ")
    return len(_WORD_RUN_RE.findall(residue)) >= 2


# 최소 길이는 아래 상수를 사용한다. 과거 측정 기록은 현재 실행 결과와 구분한다.

#
# _VERIFIABLE_SPAN_FLOOR — shortest ledger span still distinctive enough to look up in a
# body. Board ledgers: 453 span cells, 5 below 8 chars (all a single placeholder
# character) and then NOTHING until 11 — the 6–10 band is empty, so the floor sits in a
# measured discontinuity rather than on a slope.
_VERIFIABLE_SPAN_FLOOR = 8
# _NORMATIVE_SENTENCE_FLOOR — shortest run still readable as a normative STATEMENT rather
# than a fragment produced by splitting a table row or list on `.;:`. Board bodies: 2,447
# modal-bearing runs, min 10, 5th pct 49, median 151; 7.4% fall below 60 and that tail is
# the fragment population.
_NORMATIVE_SENTENCE_FLOOR = 60
# _QUOTE_CLAUSE_FLOOR — shortest quoted run where quotation marks read as CITATION rather
# than emphasis. Board primaries: 999 Hangul-free candidate runs; the 370 below 40 chars
# are term/identifier-sized (IE names, field names, units) and clause fragments begin in
# the 40–59 band. Lowering it sweeps the term population in; raising it drops clauses.
_QUOTE_CLAUSE_FLOOR = 40


_SPAN_MARKUP_RE = re.compile(
    r"(?<![\\`])(`+)(?!`)(.*?)\1(?!`)"
    r"|(?<![\w\\*])(\*{1,3})(?=\S)(.+?)(?<=\S)(?<!\\)\3(?![\w*])",
    re.DOTALL,
)


def _strip_span_markup(s: str) -> str:
    """Remove paired code/emphasis markers while retaining literal punctuation.

    Code-span contents are literal. Emphasis is recognized at word boundaries;
    unpaired markers and multiplication within identifiers remain content.
    """
    return _SPAN_MARKUP_RE.sub(
        lambda m: m[2] if m[1] else _strip_span_markup(m[4]), s)


def _script_role(match) -> str:
    """Mark Unicode script roles before NFKC maps superscript and subscript alike."""
    char = match[0]
    role = unicodedata.decomposition(char).partition(" ")[0]
    if role == "<super>":
        return f"<sup>{char}</sup>"
    if role == "<sub>":
        return f"<sub>{char}</sub>"
    return char


def _flatten_subscripts(s: str) -> tuple:
    """Return plain indices and the offsets where an excerpt would split an index."""
    if "<sub>" not in s:
        return s, set()
    try:
        ScriptMarkup(s)
    except ValueError:
        return s, set()  # Malformed markers remain literal.
    blocked = set()
    starts = []
    offset = 0
    for marker in re.finditer(r"</?sub>", s):
        position = marker.start() - offset
        if marker[0] == "<sub>":
            starts.append(position)
        else:
            start = starts.pop()
            if not starts:
                blocked.update(range(start, position))
        offset += len(marker[0])
    return s.replace("<sub>", "").replace("</sub>", ""), blocked


def _canon_span(s: str, *, keep_subscripts=False) -> str:
    """Normalize Unicode, presentation markup, escapes, whitespace and case.

    Strip paired presentation markers before resolving Markdown punctuation
    escapes, so escaped asterisks retain their literal meaning. Backslashes
    before letters or digits also remain content. The same normalization is
    applied to both the quoted span and the source body.
    """
    s = _NON_ASCII.sub(_script_role, s or "")
    s = s.replace("</sup><sup>", "")
    if not keep_subscripts:
        s, _ = _flatten_subscripts(s)
    s = unicodedata.normalize("NFKC", s)
    s = s.translate(_QUOTE_MAP).translate(_DASH_MAP)
    s = _strip_span_markup(s)
    s = _MD_ESCAPE_RE.sub(r"\1", s)
    return " ".join(s.split()).lower()


def _depunct_ws(s: str) -> str:
    """구두점에 인접한 공백을 제거하고 단어 문자 사이의 공백은 유지한다.

    인용 span과 본문에 대칭으로 적용하는 문자열 정규화다."""
    return re.sub(r"</?sub>|\s*(?!</?sub>)([^\w\s])\s*", lambda m: m[1] or m[0], s)


def _ordered_contains(parts: list, body: str, *, whole_terms=False) -> bool:
    """각 part가 이전 part의 끝 이후에 순서대로 나타나는지 반환한다."""
    body, blocked = _flatten_subscripts(body)
    i = 0
    for p in parts:
        if not p:
            return False
        if whole_terms:
            # Check boundaries even when punctuation separates parts of one index.
            left = r"(?<!\w)" if p[0].isalnum() else ""
            right = r"(?!\w)" if p[-1].isalnum() else ""
            pattern = re.compile(left + re.escape(p) + right)
            match = pattern.search(body, i)
            while match and (match.start() in blocked or match.end() in blocked):
                match = pattern.search(body, match.start() + 1)
            if not match:
                return False
            i = match.end()
            continue
        j = body.find(p, i)
        if j < 0:
            return False
        i = j + len(p)
    return True


def _span_in_body(span: str, body: str, asn1: bool = False, *, elision=_ELISION_RE) -> bool:
    """span과 body를 정규화한 뒤 부분문자열 또는 순서 일치를 검사한다.

    Unicode·표기·공백 정규화, 구두점 주변 공백 제거를 차례로 적용한다.
    asn1=True이면 모든 공백을 제거한 형태도 검사한다. 생략 표지가 있으면
    각 부분을 같은 body 안에서 순서대로 찾는다. 의미상의 동등성은 판정하지 않는다."""
    tagged = _canon_span(span, keep_subscripts=True)
    cb = _canon_span(body, keep_subscripts=True)
    cs, _ = _flatten_subscripts(tagged)
    if not cs:
        return False
    whole = "<sub>" in tagged or "<sub>" in cb

    def matches(parts):
        if _ordered_contains(parts, cb, whole_terms=whole):
            return True
        if _ordered_contains([_depunct_ws(p) for p in parts], _depunct_ws(cb), whole_terms=whole):
            return True
        if asn1:
            sq_parts = [re.sub(r"\s+", "", p) for p in parts]
            return _ordered_contains(sq_parts, re.sub(r"\s+", "", cb), whole_terms=whole)
        return False

    if matches([cs]):
        return True
    runs = elision.split(span)
    if len(runs) == 1:
        return False
    parts = [_canon_span(p) for p in runs]
    parts = [p for p in parts if p]
    if len(parts) < 2 and not _QUOTE_ELISION_RE.search(span):
        return False
    return sum(map(len, parts)) >= _VERIFIABLE_SPAN_FLOOR and matches(parts)


def _quote_in_body(span: str, body: str, asn1: bool = False) -> bool:
    """답변의 …와 ...은 원문 문자로, […]와 [...]은 생략 표지로 대조한다."""
    return _span_in_body(span, body, asn1, elision=_QUOTE_ELISION_RE)


def _chunk_collection_map(retrieval_log) -> dict:
    """chunkId → collection, read from the documented retrieval_log shape
    ({section: {collection, query, hits:[{chunkId,…}]}}). Structural; falls
    through nested dicts/lists so non-standard nestings still resolve."""
    cmap: dict = {}

    def walk(o, coll=None):
        if isinstance(o, dict):
            coll = o.get("collection", coll) if isinstance(o.get("collection"), str) else coll
            cid = o.get("chunkId")
            if isinstance(cid, str) and cid and cid not in cmap and coll:
                cmap[cid] = coll
            for v in o.values():
                walk(v, coll)
        elif isinstance(o, list):
            for x in o:
                walk(x, coll)

    if retrieval_log:
        walk(retrieval_log)
    return cmap


def _is_asn1_chunk(chunk: str, coll_map: dict | None = None) -> bool:
    """컬렉션명 또는 chunkId의 ASN.1 표지로 공백 제거 비교 적용 여부를 반환한다."""
    return "-asn1-" in (chunk or "") or "asn1" in ((coll_map or {}).get(chunk, "") or "")


_QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333").rstrip("/")
_QDRANT_FULLBODY_CACHE: dict = {}
_QDRANT_COLLECTIONS_CACHE: list | None = None


def _finite_number(value) -> bool:
    """JSON numeric evidence excludes booleans and non-finite floats."""
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _qdrant_post(path: str, payload: dict, timeout: float = 8.0):
    req = urllib.request.Request(
        f"{_QDRANT_URL}{path}", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _qdrant_all_collections() -> list:
    global _QDRANT_COLLECTIONS_CACHE
    if _QDRANT_COLLECTIONS_CACHE is not None:
        return _QDRANT_COLLECTIONS_CACHE
    try:
        with urllib.request.urlopen(f"{_QDRANT_URL}/collections", timeout=8.0) as r:
            data = json.load(r)
        if not isinstance(data, dict) or not isinstance(data.get("result"), dict):
            raise ValueError("Invalid collection response")
        collections = data["result"].get("collections")
        if not isinstance(collections, list) or any(
            not isinstance(c, dict)
            or not isinstance(c.get("name"), str)
            or not c["name"].strip()
            for c in collections
        ):
            raise ValueError("Invalid collection list")
        names = [c["name"] for c in collections]
    except Exception:
        return []
    _QDRANT_COLLECTIONS_CACHE = names
    return names


def _qdrant_fullbody(chunk_id: str, collection_hint: str | None = None):
    """Read one exact source body; retain its collection identity.

    A declared collection is binding. Without one, only an unambiguous body
    across the available collections can establish provenance. Distinct point
    bodies are never concatenated into a quotation that no source contains.
    Return ``None`` for unavailable, malformed or ambiguous evidence and ``""``
    for a completed search with no body. Only completed results are cached.
    """
    key = (_QDRANT_URL, collection_hint, chunk_id)
    if key in _QDRANT_FULLBODY_CACHE:
        return _QDRANT_FULLBODY_CACHE[key]
    flt = {"must": [{"key": "chunkId", "match": {"value": chunk_id}}]}
    order = [collection_hint] if collection_hint else _qdrant_all_collections()
    if not order:
        return None
    failed = False
    bodies = set()
    for coll in order:
        try:
            res = _qdrant_post(f"/collections/{coll}/points/scroll",
                               {"limit": 4, "with_payload": True, "with_vector": False,
                                "filter": flt})
            result = res.get("result") if isinstance(res, dict) else None
            pts = result.get("points") if isinstance(result, dict) else None
            if not isinstance(pts, list) or result.get("next_page_offset") is not None:
                raise ValueError("Incomplete or malformed body response")
            for point in pts:
                pl = point.get("payload") if isinstance(point, dict) else None
                if not isinstance(pl, dict) or pl.get("chunkId") != chunk_id:
                    raise ValueError("Body response has a different source identity")
                parts = [pl[k] for k in ("text", "bodySnippet", "content", "verbatim", "body")
                         if isinstance(pl.get(k), str) and pl[k]]
                if not parts and isinstance(pl.get("asn1"), dict):
                    parts = [value for value in pl["asn1"].values()
                             if isinstance(value, str) and value]
                # Preview/full-text aliases are observations of the same point.
                # Pick one retained observation rather than joining their seams.
                if parts:
                    bodies.add(max(parts, key=len))
        except Exception:
            failed = True
            continue
    if failed or len(bodies) > 1:
        return None
    body = next(iter(bodies), "")
    _QDRANT_FULLBODY_CACHE[key] = body
    return body


# -----------------------------------------------------------------------------
# Identifier-level corpus membership, re-derived from the LIVE store.
# -----------------------------------------------------------------------------
# 컬렉션 이름을 조회하고 고정된 네 필드명을 사용한다. 실제 필드 스키마를 조회하지는 않는다.

_MEMBERSHIP_ID_FIELDS = ("specNumber", "trNumber", "tdocNumber", "crNumber")
_MEMBERSHIP_FIELD_MAP: dict | None = None
_MEMBERSHIP_CACHE: dict = {}


def _qdrant_membership_fields() -> dict:
    """열거한 각 컬렉션에 네 식별자 필드 이름을 대응시킨 맵을 반환한다.

    실제 payload의 필드 존재 여부는 조사하지 않는다. 비어 있거나 열거에 실패한
    결과는 캐시하지 않는다."""
    global _MEMBERSHIP_FIELD_MAP
    if _MEMBERSHIP_FIELD_MAP is not None:
        return _MEMBERSHIP_FIELD_MAP
    collections = _qdrant_all_collections()
    if not collections:
        return {}
    fmap = {coll: list(_MEMBERSHIP_ID_FIELDS) for coll in collections}
    _MEMBERSHIP_FIELD_MAP = fmap
    return fmap


def _qdrant_identifier_hits(identifier: str):
    """확인한 정확 적중을 반환하고, 완전한 음성만 빈 목록으로 캐시한다.

    적중은 다른 조회가 실패해도 부재를 반증한다. 적중이 없고 일부 조회가
    실패하면 None을 반환해 부재 판정을 보류하고 다음 호출에서 재시도한다.
    """
    if identifier in _MEMBERSHIP_CACHE:
        return _MEMBERSHIP_CACHE[identifier]
    fmap = _qdrant_membership_fields()
    if not fmap:
        return None
    hits, failed = [], False
    for coll, fields in fmap.items():
        for field in fields:
            try:
                response = _qdrant_post(f"/collections/{coll}/points/scroll", {
                    "limit": 1, "with_payload": False, "with_vector": False,
                    "filter": {"must": [{"key": field, "match": {"value": identifier}}]},
                })
                if not isinstance(response, dict) or not isinstance(response.get("result"), dict):
                    raise ValueError("Invalid identifier response")
                pts = response["result"].get("points")
                if not isinstance(pts, list) or any(
                    not isinstance(p, dict)
                    or not (
                        isinstance(p.get("id"), int)
                        and not isinstance(p["id"], bool)
                        and p["id"] >= 0
                        or isinstance(p.get("id"), str) and bool(p["id"].strip())
                    )
                    for p in pts
                ):
                    raise ValueError("Invalid identifier points")
            except Exception:
                failed = True
                continue
            if pts:
                hits.append(f"{coll}.{field}")
                break
    if failed and not hits:
        return None
    _MEMBERSHIP_CACHE[identifier] = hits
    return hits


def check_claim_grounding(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 17 enforced — validate the Claim-Grounding Ledger against retrieval_log.

    Fires for SPECTRA-pipeline audit trails (retrieval_log supplied). Requires the
    `## Claim-Grounding Ledger` and validates each row: a direct-grounding row must
    cite a real chunkId whose retrieved text CONTAINS the quoted verbatim span; an
    indirect row must be honestly labelled (정황/미적재); an unclassified status blocks.
    """
    rule = "CLAIM-GROUNDING (Rule 17 enforced: ledger row ↔ retrieved chunk verbatim)"
    if not retrieval_log:
        return {"rule": rule + " — n/a (no retrieval_log supplied)", "passed": True, "violations": []}

    low = text.lower()
    if not any(m in low for m in _LEDGER_MARKERS):
        return {"rule": rule, "passed": False, "violations": [
            "missing block: ## Claim-Grounding Ledger — a pipeline answer (retrieval_log "
            "present) MUST bind every load-confirmed claim as `| claim | chunkId | verbatim "
            "span | status(적재/정황/미적재) |`; an unbacked '적재/loaded' claim is exactly the "
            "Rule 17 authority-misuse this gate closes"]}

    rows = _claim_grounding_ledger_rows(text)
    if not rows:
        return {"rule": rule, "passed": False, "violations": [
            "Claim-Grounding Ledger present but no data rows parsed — use a markdown table "
            "`| claim | chunkId | verbatim span | status |`"]}

    texts, ids = _collect_retrieval_chunks(retrieval_log)
    observations = _retrieval_body_observations(retrieval_log)
    coll_map = _chunk_collection_map(retrieval_log)
    violations = []
    for cells in rows:
        claim = cells[0][:56]
        chunk = _clean_cell(cells[1])
        span = _clean_cell(cells[2])
        status = cells[-1].lower()
        # 외부 상태의 웹 ID를 해당 분기에서 검사한다.

        is_external = (chunk.lower().startswith("web:")
                       or "external-normative" in status or "external normative" in status)
        if is_external:
            if _ledger_status_is_direct(status):
                violations.append(f"row '{claim}…': external/web-retrieved standard marked "
                                  "적재/loaded — it has no in-corpus chunk; label it external-"
                                  "normative/미적재 (its grounding is the web_verification receipt + "
                                  "EXTERNAL-NORMATIVE gate, not Qdrant membership)")
            continue
        # 디코딩 상태에 별도 조건을 적용한다.

        is_decode = (chunk.lower().startswith("decode:")
                     or "decode(" in status or "decode:" in status or "corroboration" in status)
        if is_decode:
            if (_ledger_status_is_direct(status)
                    and not ("decode" in status or "corroboration" in status)):
                violations.append(f"row '{claim}…': decode-corroboration artifact marked "
                                  "적재/loaded without a decode/corroboration label — a decoded "
                                  "vector is not loaded corpus; label it decode(corroboration_only) "
                                  "(its grounding is the decode_checks[] receipt + deterministic "
                                  "arithmetic validated by §0.8a-v, not Qdrant membership; "
                                  "disputed-artifact doctrine bars it as a verdict oracle)")
            continue
        indirect = bool(_GROUNDING_INDIRECT_RE.search(status))
        direct = _ledger_status_is_direct(status)
        # indirect label wins: 정황/미적재 honestly demarcates a non-direct row
        if indirect:
            if not _is_null_chunk(chunk) and chunk not in ids:
                violations.append(f"row '{claim}…': chunkId `{chunk}` not in retrieval_log "
                                  "(an indirect row may omit it with —/n/a, but a cited one must exist)")
            continue
        if not direct:
            violations.append(f"row '{claim}…': status `{cells[-1]}` declares neither direct "
                              "(적재/loaded) nor indirect (정황/미적재) grounding — label it so the "
                              "claim's evidentiary status is explicit (Rule 17)")
            continue
        # DIRECT-grounding row: chunkId must exist + span must sit in that chunk's text
        if _is_null_chunk(chunk):
            violations.append(f"row '{claim}…': marked 적재/loaded but cites no chunkId — a "
                              "direct-grounding claim must name the chunk carrying the span")
            continue
        if chunk not in ids:
            violations.append(f"row '{claim}…': chunkId `{chunk}` absent from retrieval_log "
                              "(fabricated/typo binding — Rule 17 / citation-laundering)")
            continue
        if len(_canon_span(span)) < _VERIFIABLE_SPAN_FLOOR:
            violations.append(f"row '{claim}…': 적재/loaded row quotes too short a span "
                              f"(`{span}`) to verify — quote a distinctive verbatim span "
                              f"≥{_VERIFIABLE_SPAN_FLOOR} chars")
            continue
        asn1_chunk = _is_asn1_chunk(chunk, coll_map)
        # Tier 1: stored retrieval_log text (the truncated hit head/body).
        if any(_span_in_body(span, body, asn1=asn1_chunk)
               for body in observations.get(chunk, [])):
            continue
        # 같은 ID의 저장·live 본문을 정규화해 대조한다. 원시 바이트 일치는 요구하지 않는다.

        full = _qdrant_fullbody(chunk, coll_map.get(chunk))
        if full is None:
            violations.append(f"row '{claim}…': verbatim span not in stored retrieval_log text "
                              f"for `{chunk}`, and live Qdrant was unreachable for full-body "
                              "verification (degraded check — start Qdrant @ "
                              f"{_QDRANT_URL} and re-audit)")
            continue
        if not _span_in_body(span, full, asn1=asn1_chunk):
            violations.append(f"row '{claim}…': verbatim span not found in chunk `{chunk}` "
                              "— absent from BOTH retrieval_log text AND the live Qdrant "
                              "full body (Rule 17 authority-misuse; if the span lives in a "
                              "related IE relabel the row 정황/cognate)")
    return {"rule": rule, "passed": len(violations) == 0, "violations": violations[:10]}


# =============================================================================
# Absence-receipt — §0.5 (부재 주장 전수 확인) machine backstop
# =============================================================================
# 문서 부재와 하위 요소 부재를 구분한다. ID 없는 구조 행에는 별도 OUT 조건을 적용한다.

# =============================================================================
_ABSENCE_STATUS_TOKENS = ("미적재", "근거 부재", "out-of-corpus", "out of corpus", "not loaded")
_STRUCTURAL_OUT_TOKENS = ("비-3gpp", "non-3gpp", "수집 체계 밖", "구조적", "structural")
# 문서 단위와 하위 요소 단위의 부재 검사를 분기한다.

_SUBENTITY_SCOPE_TOKENS = ("chunk-level", "chunk level", "sub-entity", "clause-level",
                           "ie-level", "field-level", "청크 수준", "절 수준")


def _qdrant_partition_count(collection: str, spec: str):
    """Live point count for one (collection, spec) partition, or None if unanswered."""
    for field in ("specNumber", "trNumber"):
        try:
            r = _qdrant_post(f"/collections/{collection}/points/count",
                             {"exact": True,
                              "filter": {"must": [{"key": field, "match": {"value": spec}}]}})
        except Exception:
            continue
        if not isinstance(r, dict) or not isinstance(r.get("result"), dict):
            continue
        n = r["result"].get("count")
        if isinstance(n, int) and not isinstance(n, bool) and n > 0:
            return n
    return None


def _subentity_absence_violations(claim: str, specs, row_low: str, retrieval_log: dict):
    """하위 개체 부재 행의 조사 기록과 라이브 파티션 크기를 대조한다.

    조사 기록의 반증 hit 0건, 양성 대조군 hit, 조사 chunk 수가 현재 파티션 수
    이상인지 확인한다. 명시적인 수집 범위 밖 표기는 제외한다.
    위반 문자열 목록을 반환하며 조사 자체를 다시 실행하지는 않는다."""
    if any(t in row_low for t in _STRUCTURAL_OUT_TOKENS):
        return []  # disclosed as outside the collection scope — nothing to scan
    scans = (retrieval_log or {}).get("absence_falsification_scans") or {}
    targets = [t for t in (scans.get("targets") or []) if isinstance(t, dict)] \
        if isinstance(scans, dict) else []
    if not targets:
        return [f"row '{claim}…': 하위-엔터티 부재 주장인데 retrieval_log."
                "absence_falsification_scans 가 없음 — 멤버십 조사 기록은 identifier의 적재 여부만 "
                "판정하므로 이 행을 뒷받침하지 못한다. 지배 파티션 전수 스캔(falsifier 0 + 양성 "
                "대조군 + 전수 coverage)을 실행해 첨부하라"]
    named = [t for t in targets if not specs or str(t.get("spec", "")) in specs]
    if not named:
        return [f"row '{claim}…': 부재 스캔은 있으나 이 행이 지목한 {specs} 를 대상에 포함하지 "
                f"않음 (스캔 대상={[t.get('spec') for t in targets][:5]})"]
    out = []
    for t in named:
        spec = str(t.get("spec", "?"))
        coll = str(t.get("collection", "?"))
        fal = t.get("falsifiers") or {}
        ctl = t.get("controls") or {}
        hit = [k for k, v in fal.items() if isinstance(v, dict) and v.get("chunk_hits")]
        if hit:
            out.append(f"row '{claim}…': {spec} 스캔에서 falsifier {hit[:3]} 가 적중 — "
                       "부재 주장이 그 스캔 자신에 의해 반증된다")
        if not any(isinstance(v, dict) and v.get("chunk_hits") for v in ctl.values()):
            out.append(f"row '{claim}…': {spec} 스캔에 양성 대조군이 없음 — falsifier 0 이 "
                       "부재의 증거인지 스캐너가 아무것도 읽지 않은 것인지 구분되지 않는다")
        scanned = t.get("chunks_scanned")
        if not isinstance(scanned, int) or isinstance(scanned, bool):
            out.append(f"row '{claim}…': {spec} 스캔이 chunks_scanned 를 기록하지 않음 — "
                       "전수 여부를 외부에서 재유도할 수 없다")
            continue
        live = _qdrant_partition_count(coll, spec)
        if live is None:
            out.append(f"row '{claim}…': {coll}/{spec} 파티션 크기를 라이브로 재유도할 수 없음 "
                       f"— 전수성 미확인, 부재 인증 보류 ({_QDRANT_URL} 기동 후 재감사)")
        elif scanned < live:
            out.append(f"row '{claim}…': {coll}/{spec} 를 {scanned} chunk 만 스캔했는데 라이브 "
                       f"파티션은 {live} chunk — 부분 스캔 0건을 전수 부재로 단정했다")
    return out


def _membership_verdicts(receipts: dict) -> dict:
    """중첩 기록의 규격 ID·멤버십 판정 쌍을 수집한다.

    컨테이너 키와 관계없이 두 필드가 있는 행을 읽는다. 같은 규격의 판정이
    서로 다르면 CONFLICT로 반환한다. 라이브 저장소 대조는 호출부에서 수행한다."""
    seen: dict[str, set[str]] = {}
    for key in sorted(receipts):
        rows = receipts.get(key)
        if not isinstance(rows, list):
            continue
        for r in rows:
            if not isinstance(r, dict):
                continue
            spec, verdict = r.get("spec"), r.get("verdict")
            if not spec or verdict is None:
                continue
            seen.setdefault(str(spec), set()).add(str(verdict).upper())
    return {spec: (vs.pop() if len(vs) == 1 else "CONFLICT")
            for spec, vs in ((s, set(v)) for s, v in seen.items())}


def check_absence_receipts(text: str, retrieval_log: dict | None = None) -> dict:
    """미적재로 분류한 근거 표의 행과 전수 조사 결과를 대조한다.

    spec 단위 행은 corpus_membership_receipts의 OUT 판정을 요구하고 라이브 코퍼스로
    다시 확인한다. 하위 개체에 관한 행은 _subentity_absence_violations로 검사한다.
    조회 기록이나 근거 표가 없으면 검사 대상 없음으로 반환한다."""
    rule = "ABSENCE-RECEIPT (§0.5 enforced: 미적재 행은 corpus_membership 전수 조사 기록 필수)"
    if not retrieval_log:
        return {"rule": rule + " — n/a (no retrieval_log supplied)", "passed": True, "violations": []}
    low = text.lower()
    if not any(m in low for m in _LEDGER_MARKERS):
        # ledger 부재는 CLAIM-GROUNDING이 이미 블록 — 여기서 이중 보고하지 않음
        return {"rule": rule + " — n/a (no ledger block)", "passed": True, "violations": []}
    rows = _claim_grounding_ledger_rows(text)
    receipts = retrieval_log.get("corpus_membership_receipts") or {}
    verdicts = _membership_verdicts(receipts)
    violations = []
    for cells in rows:
        status = cells[-1].lower()
        if not any(t in status for t in _ABSENCE_STATUS_TOKENS):
            continue
        claim = cells[0][:56]
        row_low = " | ".join(cells).lower()
        specs = _SPEC_NUM_RE.findall(cells[0])
        # 부재 유형에 따라 검사로 분기한다.

        if any(t in status for t in _SUBENTITY_SCOPE_TOKENS) or not specs:
            violations.extend(
                _subentity_absence_violations(claim, specs, row_low, retrieval_log))
            continue
        if specs:
            missing = [s for s in specs if s not in verdicts]
            if missing:
                violations.append(
                    f"row '{claim}…': 미적재로 분류했으나 spec {missing} 의 전수 조사 기록이 "
                    "retrieval_log.corpus_membership_receipts 에 없음 — corpus_membership.py 로 "
                    "전 컬렉션+디스크 전수 판정 후 조사 기록을 첨부하세요 (부분 파티션 0건 ≠ 부재)")
            # 문서 부재 주장은 OUT 판정을 요구한다.

            contra = [s for s in specs if verdicts.get(s) not in (None, "", "OUT")]
            if contra:
                violations.append(
                    f"row '{claim}…': 미적재로 분류했으나 조사 기록의 verdict가 "
                    + ", ".join(f"{s}={verdicts[s]}" for s in contra)
                    + " — 조사 결과가 해당 행의 미적재 주장과 다릅니다 (행을 적재/정황으로 고치거나 "
                      "조사를 다시 실행하세요)")
            # live 조회 불가는 문서 부재와 구분한다.

            for spec in specs:
                if verdicts.get(spec) != "OUT":
                    continue
                live = _qdrant_identifier_hits(spec)
                if live is None:
                    violations.append(
                        f"row '{claim}…': spec {spec} 의 OUT 판정을 현재 코퍼스 조회로 다시 확인할 "
                        f"수 없음 (store 도달 불가) — 부재 인증 보류; {_QDRANT_URL} 기동 후 재감사")
                elif live:
                    violations.append(
                        f"row '{claim}…': 조사 기록은 spec {spec}를 OUT으로 판정했으나 현재 "
                        f"코퍼스가 반증 — {', '.join(live[:4])} 에서 exact-match 적중 "
                        f"({len(live)} 컬렉션). 부재 인증이 거짓이다")
    return {"rule": rule, "passed": len(violations) == 0, "violations": violations[:10]}


# =============================================================================
# Attribution defining-receipt — per-identifier location claims (sibling-
# attribution inheritance backstop)
# =============================================================================
# 정의 위치는 metadata·ASN.1·cap_payload의 defines_member 분기 등에서 확인한다. 위치·요소 단위 조건을 별도로 적용한다.

# =============================================================================
_ATTR_QUALIFY_RE = re.compile(r"(?i)\bper[- ]?(?:band|ue)\b|granularity|층위")
_ATTR_CHUNKID_TOKEN_RE = re.compile(r"\b\d{2}\.\d{3}-[A-Za-z0-9.{}|_-]+")
_ATTR_IDENT_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*-r\d{2}\b")
_ATTR_CLAUSE_RE = re.compile(r"TS\s*(\d{2}\.\d{3})[\s*_`,의]*§\s*(\d+(?:\.\d+)+)")
_ATTR_GRAN_RE = re.compile(r"(?i)\bper[- ]?(band|ue)\b")
_ATTR_GRAMMAR_KW = (r"(?:ENUMERATED|SEQUENCE|CHOICE|BOOLEAN|INTEGER|"
                    r"BIT\s+STRING|OCTET\s+STRING|::=)")
_ATTR_SENT_SPLIT_RE = re.compile(r"(?<=\.)\s+")


def _collect_receipt_records(retrieval_log) -> list:
    """중첩 retrieval_log에서 chunkId가 있는 객체의 메타데이터를 수집한다.

    specNumber|spec, sectionNumber|section, capabilityGranularity와 본문 후보 필드를
    읽어 목록으로 반환한다. 원래 객체와 로그 내 경로도 함께 보존한다."""
    records = []
    def walk(value, path=""):
        if isinstance(value, dict):
            if isinstance(value.get("chunkId"), str):
                records.append({
                    "chunkId": value["chunkId"],
                    "spec": value.get("specNumber") or value.get("spec"),
                    "section": value.get("sectionNumber") or value.get("section"),
                    "gran": value.get("capabilityGranularity"),
                    "text": " ".join(str(value.get(k) or "") for k in
                                     ("verbatim", "text_head", "text", "body", "content", "asn1")),
                    "bucket": path,
                    "capabilityPayload": value,
                })
            for key, child in value.items():
                walk(child, path + "/" + str(key))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, path + "/" + str(index))
    walk(retrieval_log)

    return records


def check_attribution_defining_receipts(text: str, retrieval_log: dict | None = None) -> dict:
    """식별자의 정의 위치·granularity 주장과 해당 식별자의 정의 근거를 대조한다.

    절과 식별자가 함께 나온 구간에서 정의 근거의 spec·호환 절·granularity를 확인한다.
    다른 식별자가 함께 언급됐다는 사실만으로 정의 근거를 인정하지 않는다.
    조회 기록이나 chunk 기록이 없으면 검사 대상 없음으로 반환한다."""
    rule = ("ATTRIBUTION-RECEIPT (per-identifier defining receipt: 절 소속·granularity "
            "귀속은 형제 co-location/mention 상속 금지)")
    if not retrieval_log:
        return {"rule": rule + " — n/a (no retrieval_log supplied)",
                "passed": True, "violations": []}
    records = _collect_receipt_records(retrieval_log)
    if not records:
        return {"rule": rule + " — n/a (no chunk receipts in retrieval_log)",
                "passed": True, "violations": []}

    def is_defining(ident: str, rec: dict) -> bool:
        cap_payload = rec.get('capabilityPayload') or {}
        if isinstance(cap_payload.get('capability'), dict) and cap_payload['capability'].get('source'):
            return defines_member(cap_payload, ident)
        if ident.lower() in (rec["chunkId"] or "").lower():
            return True
        return bool(re.search(re.escape(ident) + r"\s+" + _ATTR_GRAMMAR_KW, rec["text"]))

    def section_compatible(claim: str, sec: str) -> bool:
        return sec == claim or sec.startswith(claim + ".") or claim.startswith(sec + ".")

    violations = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        # chunkId 토큰은 spec-절 패턴을 내포해 거짓 절-주장으로 읽힘 → 판정 전 제거
        line = _ATTR_CHUNKID_TOKEN_RE.sub(" ", raw)
        if not _ATTR_QUALIFY_RE.search(line):
            continue
        if line.lstrip().startswith("|"):
            segments = [c for c in line.split("|") if c.strip()]
        else:
            segments = _ATTR_SENT_SPLIT_RE.split(line)
        for seg in segments:
            idents = list(_ATTR_IDENT_RE.finditer(seg))
            if not idents:
                continue
            clauses = list(_ATTR_CLAUSE_RE.finditer(seg))
            grans = list(_ATTR_GRAN_RE.finditer(seg))
            for im in idents:
                following = [c for c in clauses if c.start() > im.end()]
                if not following:
                    continue  # 절 페어 없는 식별자 = mention → 귀속 주장 아님
                cm = min(following, key=lambda c: c.start())
                ident, spec, clause = im.group(0), cm.group(1), cm.group(2)
                gran_claim = None
                if grans:
                    gm = min(grans, key=lambda g: abs(g.start() - im.start()))
                    gran_claim = "per-" + gm.group(1).lower()
                defining = [r for r in records if is_defining(ident, r)]
                if not defining:
                    violations.append(
                        f"L{lineno} `{ident}` → TS {spec} §{clause}: retrieval_log에 이 식별자 "
                        "자체의 정의 위치를 확인한 기록(chunkId 포함 또는 ASN.1 문법 인접 조건)이 없음 — "
                        "같은 구간의 다른 식별자 기록을 이 식별자의 정의 근거로 사용하지 마세요 "
                        "(mention ≠ definition)")
                    continue
                spec_ok = [r for r in defining if r["spec"] == spec]
                if not spec_ok:
                    have = sorted({str(r["spec"]) for r in defining})
                    violations.append(
                        f"L{lineno} `{ident}` → TS {spec} §{clause}: 정의 위치 조회 기록의 "
                        f"spec={have} 과 주장 spec 불일치 — 그 식별자가 실제 정의된 spec으로 정정하라")
                    continue
                numeric = [r for r in spec_ok if r["section"]
                           and re.fullmatch(r"\d+(?:\.\d+)+", str(r["section"]))]
                if numeric and not any(section_compatible(clause, str(r["section"]))
                                       for r in numeric):
                    have = sorted({str(r["section"]) for r in numeric})
                    violations.append(
                        f"L{lineno} `{ident}` → TS {spec} §{clause}: 정의 위치 조회 기록의 "
                        f"sectionNumber={have} 와 주장 절 불일치 — 그 식별자 자신의 정의 절로 "
                        "정정하라 (형제 필드의 절 상속 금지)")
                    continue
                if gran_claim:
                    with_gran = [r for r in spec_ok if r["gran"]]
                    if with_gran and not any(
                            str(r["gran"]).lower().replace(" ", "-") == gran_claim
                            for r in with_gran):
                        have = sorted({str(r["gran"]) for r in with_gran})
                        violations.append(
                            f"L{lineno} `{ident}` (주장 {gran_claim}): 정의 위치 조회 기록의 "
                            f"granularity={have} 와 불일치")
    return {"rule": rule, "passed": len(violations) == 0, "violations": violations[:10]}


# =============================================================================
# Verbatim-completeness — §0.4 item 5 (full-chunk read) machine backstop
# =============================================================================
# 조건문과 생략 표지로 원문 완전성 후보를 보고한다(advisory).

_COND_OPENER = re.compile(r'\b(?:if|when|in case)\b', re.IGNORECASE)


def check_verbatim_completeness(text: str) -> dict:
    """조건문 시작·생략 표지가 있고 otherwise/else가 없는 인용을 후보로 보고한다.

    blockquote와 충분한 길이의 따옴표 인용을 정규식으로 검사하는 advisory다.
    실제 원문의 조건절이 완결됐는지는 직접 판정하지 않는다."""
    violations = []
    spans: list[str] = []
    # markdown blockquote runs (verbatim spec citations live here)
    cur: list[str] = []
    for ln in text.split("\n"):
        if ln.lstrip().startswith(">"):
            cur.append(ln.lstrip()[1:].strip())
        elif cur:
            spans.append(" ".join(cur)); cur = []
    if cur:
        spans.append(" ".join(cur))
    # inline quoted spans long enough to be real citations (straight or curly quotes)
    for m in re.finditer(r'["“]([^"”]{40,})["”]', text):
        spans.append(m.group(1))

    for sp in spans:
        low = sp.lower()
        if not _COND_OPENER.search(sp):
            continue
        if "otherwise" in low or "else" in low:
            continue  # conditional resolved within the quote
        if sp.rstrip().rstrip('"”*').rstrip().endswith(("...", "…", "[…]", "[...]")):
            snippet = sp[:140].replace("\n", " ")
            violations.append(
                "verbatim quote truncated mid-conditional (opener without "
                f"'Otherwise'/'else', ends with ellipsis): …{snippet}…"
            )
    return {"rule": "VERBATIM-COMPLETENESS (quote not truncated mid-conditional; §0.4 item 5 backstop)",
            "passed": len(violations) == 0,
            "violations": violations[:8]}


# =============================================================================
# Release-provenance — §0.4 item 7c machine backstop
# =============================================================================
# 릴리스 표기를 질문·답변 범위와 비교한다. 출처를 확정하는 검사는 아니다.

# A claim about WHEN a section/IE entered the standard (per-element, not the scope-framing "Rel-N 기준").
_RELEASE_CLAIM = re.compile(
    r'(introduced in Rel-\d+|first (?:appeared|introduced|added)[^.\n]{0,40}Rel-\d+'
    r'|added in Rel-\d+|new in Rel-\d+'
    r'|(?:is|are|as|=)\s+(?:the\s+)?Rel-\d+\s*(?:base|baseline)\b'
    r'|defaults?\s+to\s+Rel-\d+)',
    re.IGNORECASE)
# authoritative provenance signals (exact V-number / Change-History / Work-Item / version history)
_PROV_SOURCE = re.compile(
    r'(V\d+\.\d+\.\d+|Change[\s-]?History|Work[\s-]?Item|\bWI[\s-]?\d|version history'
    r'|3GPP portal|frozen release|archived ToC)', re.IGNORECASE)
# explicit undetermined / blocked-channel disclosure (7c(vii))
_PROV_DISCLOSE = re.compile(
    r'(not corpus-derivable|introduction release[^.\n]{0,50}(?:undetermined|not reachable|not established)'
    r'|attempted\s*[→>\-]+\s*blocked|release[\s-]provenance[^.\n]{0,25}(?:undetermined|unverif|not reachable)'
    r'|미확정|확인\s*불가)', re.IGNORECASE)
_ABBREV_VER = re.compile(r'V\d+\.x\.x|V<major>', re.IGNORECASE)

# 질문 선언, 질문 언급, 답변 선언 순으로 범위를 선택한다.

_Q_REL_RE = re.compile(r'\bRel(?:ease)?[-\s]?(\d{2})\b', re.IGNORECASE)


def _case_question_text(answer_path) -> str:
    """The asker's own words for this answer, joined from the case directory.

    Preferred over `retrieval_log["question_summary"]`, which is written by the same session
    that writes the answer: a scope the answer chose for itself cannot also be the standard
    the answer is held to. The summary is the fallback only when no question file survives.
    """
    try:
        d = Path(answer_path).parent
    except Exception:
        return ""
    parts = []
    # 00_question_only.md is the blind-regime question file: the original with metadata and
    # human replies stripped. Cases that carry only this file are still judged by the asker.
    for name in ("00_original_question.md", "00_question_structured.md", "00_question_only.md"):
        f = d / name
        if f.exists():
            try:
                parts.append(f.read_text(encoding="utf-8"))
            except Exception:
                pass
    return "\n".join(parts)


_SCOPE_PIN = re.compile(r'(Rel-\d+\s*기준|기준[,:]?\s*Rel-\d+|scoped to Rel-\d+|Rel-\d+\s+baseline\b)', re.IGNORECASE)
# 태그 비교 또는 등록부 표지로 릴리스 범위 후보를 검사한다.

_RELEASE_DELTA_SEED = (r'\bFR2-2\b', r'\bFR2-1\b', r'960\s*kHz')


def _release_delta_markers() -> list:
    """Recognition seed for untagged post-baseline designators, data SoT first.

    The registry key is optional by design: another owner may publish the list as
    data, and this must work identically whether or not that key exists yet.
    """
    pats = None
    try:
        getter = getattr(spec_registry, "release_delta_markers", None)
        if callable(getter):
            pats = [str(p) for p in (getter() or [])]
    except Exception:
        pats = None
    if not pats:
        pats = list(_RELEASE_DELTA_SEED)
    out = []
    for p in pats:
        try:
            out.append(re.compile(p, re.IGNORECASE))
        except re.error:
            continue
    return out


# Retained name, retained contents: the seed compiled the way the original branch
# consumed it, so every input that fires today still fires identically.
_RELEASE_DELTA_MARKERS = _release_delta_markers()
# a RELEASE-specific demarcation near the marker (a technical "outside assumption X" caveat does NOT count)
_SCOPE_DEMARC = re.compile(
    # 나중 릴리스 표기를 동적으로 비교한다.

    r'(Rel-(?:1[6-9]|[2-9]\d)|이후\s*(?:release|버전|릴리스)|후속\s*release|later release|post-Rel'
    r'|added in Rel|Rel-\d+\s*추가|scope\s*밖|범위\s*밖|outside[^.\n]{0,30}scope'
    r'|-r(?:1[6-9]|[2-9]\d))', re.IGNORECASE)
# 자체 태그 표기와 범위 구분 표현을 구분한다.

_POST_SCOPE_DEMARC_PROSE = re.compile(
    r'(이후\s*(?:release|버전|릴리스)|후속\s*release|later release|post-Rel'
    r'|(?:added|introduced|new)\s+in\s+Rel-\d+'
    r'|Rel-\d+\s*(?:이후|이상|에서|부터|에)?\s*(?:추가|도입|신설|확장)'
    r'|Rel-\d+[^.\n]{0,60}?(?:없|미도입|미포함|부재|비적용)'
    r'|(?:not\s+(?:present|available|defined|applicable)|absent)[^.\n]{0,20}Rel-\d+'
    r'|scope\s*밖|범위\s*밖|scope\s*외|outside[^.\n]{0,30}scope|out[- ]of[- ]scope'
    r'|상위\s*release|pin[^.\n]{0,20}(?:밖|초과)'
    # 한국어 이후 릴리스 표현을 찾는다. 단독 Rel은 범위 구분으로 취급하지 않는다.

    r'|더\s*(?:늦은|나중|상위)\s*(?:판본|release|릴리스|버전)'
    r'|(?:추가|도입|신설|확장|introduced|added)\s*[=(\[]?\s*Rel-\d+'
    r'|Rel-\d+[^.\n]{0,60}?(?:미존재|존재하지\s*않|해당\s*없)'
    r'|Rel-\d+\s*(?:메커니즘|기능|절차|항목)?[^.\n]{0,30}?(?:오용|잘못\s*적용|misappl)'
    r')', re.IGNORECASE)
# An ASN.1/IE release tag. Shape-based, so it recognizes tags from series the corpus
# never collected — corpus absence is a scope fact, not a knowability fact.
_REL_TAG_RE = re.compile(r'-r(\d{2})(?![\dA-Za-z])')
_REL_PIN_NUM_RE = re.compile(r'Rel-(\d+)', re.IGNORECASE)


def check_release_provenance(text: str) -> dict:
    """Advisory: a release-attribution claim must carry a quoted authoritative source
    (exact V-number / Change-History / Work-Item) OR an explicit undetermined disclosure —
    never a bare 'baseline'/'Rel-N base' default with no source (the §9.10 defect signature),
    never an abbreviated V<major>.x.x (§0.4 item 7c)."""
    violations = []
    for m in _RELEASE_CLAIM.finditer(text):
        ls = text.rfind("\n", 0, m.start()) + 1
        le = text.find("\n", m.end());  le = len(text) if le == -1 else le
        ctx = text[ls:le].strip()
        wide = text[max(0, m.start() - 160):m.end() + 220]
        if not (_PROV_SOURCE.search(wide) or _PROV_DISCLOSE.search(wide)):
            violations.append(
                f"release-attribution '{m.group(0).strip()}' lacks an authoritative source "
                f"(exact V-number / Change-History / Work-Item) AND an undetermined-disclosure: …{ctx[:110]}…"
            )
    for m in _ABBREV_VER.finditer(text):
        snip = text[max(0, m.start() - 40):m.end() + 30].replace("\n", " ")
        violations.append(f"abbreviated version '{m.group(0)}' — release provenance needs an EXACT V-number: …{snip}…")
    return {"rule": "RELEASE-PROVENANCE (§0.4 item 7c — release claim needs cited authoritative source or undetermined-disclosure; no 'baseline' default)",
            "passed": len(violations) == 0,
            "violations": violations[:8]}


def check_release_scope_leak(text: str, question: str = "") -> dict:
    """질문의 릴리스 범위를 넘는 표기와 범위 구분 설명을 검사한다.

    질문의 명시적 범위 선언, 질문의 릴리스 언급, 답변의 범위 선언 순으로 기준을
    선택하며 같은 단계에 여러 번호가 있으면 최댓값을 사용한다. 이후 릴리스 태그나
    등록된 구조 표지가 있고 요구되는 범위 구분 설명이 없으면 위반으로 반환한다.
    실제 도입 릴리스의 원문 출처는 별도 검사한다."""
    # 범위 선택은 질문 선언, 질문 언급, 답변 선언의 우선순위를 따른다.

    q_decl = {int(n) for m in _SCOPE_PIN.finditer(question or "")
              for n in _REL_PIN_NUM_RE.findall(m.group(0))}
    q_rels = q_decl or {int(n) for n in _Q_REL_RE.findall(question or "")}
    if not q_rels and not _SCOPE_PIN.search(text):
        return {"rule": "RELEASE-SCOPE (§0.2b — n/a: neither question nor answer is release-pinned)",
                "passed": True, "violations": []}
    violations = []
    for marker in _RELEASE_DELTA_MARKERS:
        m = marker.search(text)
        if not m:
            continue
        wide = text[max(0, m.start() - 200):m.end() + 200]
        if not _SCOPE_DEMARC.search(wide):
            ls = text.rfind("\n", 0, m.start()) + 1
            le = text.find("\n", m.end());  le = len(text) if le == -1 else le
            violations.append(
                f"later-release marker '{m.group(0).strip()}' in a release-pinned answer lacks a "
                f"release-demarcation (post-scope content shown as in-scope?): …{text[ls:le].strip()[:110]}…")
    # 선택한 우선순위 안에서 최대 릴리스를 사용한다.

    pins = q_rels or {int(n) for m in _SCOPE_PIN.finditer(text)
                      for n in _REL_PIN_NUM_RE.findall(m.group(0))}
    if pins:
        pin = max(pins)
        # 중복 태그를 제거한다. 릴리스 이름은 전체 범위, 일반 표현은 가까운 문맥에서 검사한다.

        demarcated_releases = set()
        for line in text.splitlines():
            if not _POST_SCOPE_DEMARC_PROSE.search(line):
                continue
            demarcated_releases.update(int(n) for n in _Q_REL_RE.findall(line))
            demarcated_releases.update(int(n) for n in _REL_TAG_RE.findall(line))
        by_tag: dict = {}
        for m in _REL_TAG_RE.finditer(text):
            tag = int(m.group(1))
            if tag <= pin:
                continue
            wide = text[max(0, m.start() - 200):m.end() + 200]
            slot = by_tag.setdefault(tag, {"demarcated": False, "first": m})
            if tag in demarcated_releases or _POST_SCOPE_DEMARC_PROSE.search(wide):
                slot["demarcated"] = True
        for tag in sorted(by_tag):
            slot = by_tag[tag]
            if slot["demarcated"]:
                continue
            m = slot["first"]
            ls = text.rfind("\n", 0, m.start()) + 1
            le = text.find("\n", m.end());  le = len(text) if le == -1 else le
            im = re.search(r'[A-Za-z][A-Za-z0-9_\-]*$', text[:m.end()])
            ident = im.group(0) if im else f"-r{tag}"
            violations.append(
                f"release tag '-r{tag}' on `{ident}` is later than the declared Rel-{pin} scope "
                f"and carries no post-scope demarcation: …{text[ls:le].strip()[:110]}…")
    return {"rule": "RELEASE-SCOPE (§0.2b — release-pinned answer must demarcate/omit post-scope content; structural marker w/o release-demarcation)",
            "passed": len(violations) == 0,
            "violations": violations[:6]}


# ATTEMPT-LOG (advisory) — audit_trail 전용. "blocked/unavailable/접근제한" 선언 시
# 시도내역(소스+실패모드: 403/TLS/404/미러 등)이 동반돼야 한다(§0.4.7b). bare "blocked"는
# negative-hallucination(시도 없이 불가 단정, R25). 본문(primary)에는 §0.0상 403/TLS 같은 process
# 메커닉을 두지 않으므로(audit_trail에만 기록) 이 체크는 audit_trail 에만 적용. fuzzy-text 매칭이라
# advisory tier(false-positive 가 build 를 깨지 않게) — 구조적 강제는 doctrine §0.4.7b + FR-026 self-check.
_BLOCK_DISCLOSURE_RE = re.compile(
    r"attempted\s*→?\s*blocked|channel\s*unavailable|접근\s*(이\s*)?(제한|차단)|채널\s*(불가|차단)", re.I)
_ATTEMPT_LOG_RE = re.compile(
    r"attempt[- ]?log|시도\s*(내역|전수|로그|기록)|\b403\b|\bTLS\b|\b404\b|fallback|미러|mirror", re.I)


def check_attempt_log(text: str) -> dict:
    """ATTEMPT-LOG (advisory) — audit_trail에서 'blocked/unavailable/접근제한' 선언 시 시도내역
    (소스+실패모드)이 동반돼야 한다(§0.4.7b). bare 'blocked'는 시도 없이 불가를 단정하는
    negative-hallucination(R25) — attempt-log 로 증거를 남길 것. CLAUDE.md §0.5 / memory
    feedback_web_crosscheck_must_attempt.
    """
    rule = "ATTEMPT-LOG (blocked 선언 시 시도내역 의무, §0.4.7b)"
    if not _BLOCK_DISCLOSURE_RE.search(text):
        return {"rule": rule, "passed": True, "violations": []}
    if _ATTEMPT_LOG_RE.search(text):
        return {"rule": rule, "passed": True, "violations": []}
    return {"rule": rule, "passed": False,
            "violations": ["'blocked/unavailable/접근제한' 선언이 있으나 attempt-log(시도 소스+실패모드: 403/TLS/404/미러 등) 부재 → 시도내역 기록 필수(bare blocked = negative-hallucination)"]}


# =============================================================================
# Review independence — the reviewer may not discharge against the reviewed text
# -----------------------------------------------------------------------------
# 자체 검토 본문과 처리 기록의 패턴을 검사한다. 실제 재검토 실행은 입증하지 않는다.

# =============================================================================
_REVIEW_DISPOSITION_RE = re.compile(
    r"(기\s*반영|이미\s*반영|이미\s*서술|이미\s*기술|이미\s*명시|"
    r"추가\s*조치\s*없|조치\s*불요|조치\s*없음|반영\s*완료|"
    r"\balready\s+(?:reflected|covered|stated|addressed)\b|\bno\s+further\s+action\b)",
    re.IGNORECASE,
)
# 여러 단계 절 번호의 패턴

_REVIEW_REOPENED_RECEIPT_RE = re.compile(
    r"(chunk[_\s]?id|chunkId|\bweb:|\bdecode:|"
    rf"\b(?:T[SR]\s?)?{_SPEC_NUMBER}|"
    r"§\s*\d+(?:\.\d+)+|"
    r"\bTable\s|\b표\s*\d|\bAnnex\b|\bClause\s*\d+\.\d|"
    r"\bprobe\s*[A-Za-z]?\d)",
    re.IGNORECASE,
)


def _markdown_blocks(text: str):
    """Markdown을 표의 한 행 또는 연속된 일반 줄의 블록으로 나눈다.

    빈 줄, 목록 항목, 제목에서 일반 블록을 구분한다. 호출부는 각 블록 안에서
    검토 판정과 근거 표지가 함께 있는지 검사한다."""
    buf = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.strip().startswith("|"):
            if buf:
                yield "\n".join(buf)
                buf = []
            yield line
            continue
        if not line.strip():
            if buf:
                yield "\n".join(buf)
                buf = []
            continue
        if re.match(r"\s*(?:[-*+]\s|\d+\.\s|#{1,6}\s)", line) and buf:
            yield "\n".join(buf)
            buf = [line]
            continue
        buf.append(line)
    if buf:
        yield "\n".join(buf)


def check_review_independence(text: str) -> dict:
    """REVIEW-INDEPENDENCE — a review disposition settled against the reviewed text (BLOCKING).

    Fire when a block records a DISPOSITION VERDICT on a raised corner/critique
    (기 반영 / 추가 조치 없음 / already covered / no further action) while carrying NO
    RE-OPENED RECEIPT in that same block (chunkId · web: · decode: · spec-id ·
    multi-level §/Table/Annex · named probe). Such a verdict was reached by reading
    the answer itself, so it cannot falsify the answer — the round is confirmatory by
    construction and its cost buys nothing.

    Discharge is cheap and specific: RE-RETRIEVE for the corner and record what came
    back, or state plainly that the corner is under-determined by the corpus. Neither
    is 'already reflected'.
    """
    rule_na = "REVIEW-INDEPENDENCE (n/a — no review disposition verdict recorded)"
    rule = ("REVIEW-INDEPENDENCE (a review disposition discharged against the reviewed text "
            "instead of re-opened evidence — circular review, §0.5)")
    frame_present = False
    violations = []
    for blk in _markdown_blocks(text):
        if not _REVIEW_DISPOSITION_RE.search(blk):
            continue
        frame_present = True
        if _REVIEW_REOPENED_RECEIPT_RE.search(blk):
            continue
        snippet = " ".join(blk.split())
        snippet = snippet[:140] + "…" if len(snippet) > 140 else snippet
        violations.append(
            "a raised corner is disposed of (\"" + snippet + "\") with NO evidence re-opened "
            "for that disposition — no re-retrieved chunkId, no web:/decode: receipt, no "
            "spec-id, no multi-level §/Table/Annex locator, no named probe. The verdict was "
            "therefore reached by reading the answer's own body (or its own structuring "
            "document), which makes the reviewed text its own oracle: the round can only "
            "confirm and never falsify (§0.5 순환논증). DISCHARGE it by RE-RETRIEVING for this "
            "corner and recording what came back, or by stating the corner is under-determined "
            "by the corpus. A single-level '§N' is an ANSWER section, not a binding clause, and "
            "does not discharge anything."
        )
    if not frame_present:
        return _gate_na(rule_na)
    return _gate_fire(rule, violations)


# =============================================================================
# Unprobed-absence — negative-claim forcing function (P-029 / FR-029)
# -----------------------------------------------------------------------------
# 부재 요소의 검색 표지를 확인한다(advisory).

# =============================================================================
_ABSENCE_CLAIM_RES = [
    re.compile(r"retrieve\s*(?:불가|안\s*[됨돼]|불가능|할\s*수\s*없)"),
    re.compile(r"미적재|적재(?:돼|되어)?\s*있지\s*않|색인\s*(?:안|되지)"),
    re.compile(r"코퍼스에?\s*(?:없|미존재|부재)"),
    re.compile(r"not\s+(?:in|present\s+in)\s+(?:the\s+)?corpus", re.I),
    re.compile(r"cannot\s+(?:retrieve|be\s+retrieved)|not\s+retrievable", re.I),
]
# proximity anchors that make an absence phrase a corpus/partition claim (not a generic gap)
_ABSENCE_ANCHOR_RE = re.compile(
    r"\b[RS][1-5]-\d{5,}\b|partition|파티션|collection|컬렉션|_chunks|_sections|corpus|코퍼스|ran[1-5]_")
# per-entity probe discharge: an absence claim is discharged only by a probe
# adjudication of the entity it names — never by a document-wide marker string.
_ABSENCE_ENTITY_RE = re.compile(
    r"\b[RS][1-5]-\d{5,}\b"                              # Tdoc ID
    rf"|\b(?:(?:TS|TR)\s?)?{_SPEC_NUMBER}"
    r"|\b[A-Za-z][\w]*(?:-[\w]+)*-r\d{2}\b")            # release-tagged ASN.1/RRC field
_PROBE_ROW_KEYS = ("present_in", "absent_from")
# entity_id 는 probe_entity_partitions.py --json 이 개체를 적는 필드다.
_PROBE_ROW_ENTITY_FIELDS = ("entity", "entity_id", "id", "tdoc", "tdoc_id", "spec", "spec_id")


def _norm_probe_entity(s: str) -> str:
    return re.sub(r"^(?:TS|TR)\s*", "", s.strip(), flags=re.I).upper()


def _absence_judgment(rec: dict) -> str:
    """판정 기록 하나가 그 개체에 대해 무엇을 판정했는가 — 'absent' · 'partial' · 'none'.

    'absent' = 조회한 범위 어디에도 없다(probe ABSENT-ALL-PARTITIONS, corpus_membership OUT,
    verdict 없이 present_in 이 비고 absent_from 이 찬 기록). 'partial' = 어떤 파티션에는 있고
    어떤 파티션에는 없다(probe RETRIEVABLE 이면서 absent_from 이 찬 기록) — 파티션을 한정한
    부재 주장만 뒷받침하며, 주장의 범위는 산문이라 이 검사가 가르지 않는다. 'none' = 부재를
    판정한 적이 없다: 조회 실패(errored)가 있거나 verdict 가 INCONCLUSIVE 인 probe(조회 실패나
    조회할 컬렉션 0개로 0건이 된 것이다), absent_from 이 빈 probe, IN 조사 결과(적재만 판정한다),
    서술형 verdict.
    """
    verdict = str(rec.get("verdict") or "").strip().upper()
    if any(pk in rec for pk in _PROBE_ROW_KEYS):
        if rec.get("errored") or verdict == "INCONCLUSIVE" or not rec.get("absent_from"):
            return "none"
        return "partial" if rec.get("present_in") else "absent"
    return "absent" if verdict == "OUT" else "none"


def _supports_absence(judgments: list) -> bool:
    """한 개체의 판정 기록들이 부재 주장을 뒷받침하는가. 하나라도 부재를 판정한 적이 없거나,
    'absent'(어디에도 없다)와 'partial'(어딘가에는 있다)이 함께 있으면(서로 반증) 아니다."""
    kinds = set(judgments)
    return bool(kinds) and "none" not in kinds and kinds != {"absent", "partial"}


def _probe_judgments(node, out: dict | None = None) -> dict:
    """retrieval_log 재귀 스캔 — 개체별 판정 기록의 종류(_absence_judgment) 목록.

    개체 단위 기록만 인정: (a) {entity_id: {present_in: [...], absent_from: [...]}} 처럼
    개체를 키로 갖는 dict, (b) entity/entity_id/id/tdoc/spec 필드와 present_in/absent_from 을
    함께 갖는 row dict, (c) corpus_membership 조사 결과처럼 개체 필드와 verdict 를 함께 갖는
    adjudication row(스펙 단위 판정 — OUT 판정은 check_absence_receipts가 라이브 저장소에서 재확인).
    'collections_probed' 같은 컬렉션 이름 열거는 무엇을 검색했는지의 목록일 뿐
    어떤 개체에 대한 판정도 아니므로 수집하지 않는다.
    """
    out = {} if out is None else out
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(v, dict) and (any(pk in v for pk in _PROBE_ROW_KEYS)
                                        or "verdict" in v):
                out.setdefault(_norm_probe_entity(str(k)), []).append(_absence_judgment(v))
            _probe_judgments(v, out)
        if any(pk in node for pk in _PROBE_ROW_KEYS) or "verdict" in node:
            for f in _PROBE_ROW_ENTITY_FIELDS:
                val = node.get(f)
                if isinstance(val, str) and val.strip():
                    out.setdefault(_norm_probe_entity(val), []).append(_absence_judgment(node))
    elif isinstance(node, list):
        for v in node:
            _probe_judgments(v, out)
    return out


def check_unprobed_absence_claims(text: str, retrieval_log: dict | None = None) -> dict:
    """UNPROBED-ABSENCE (P-029/FR-029) — absence 주장은 그 개체에 대한 probe 판정 동반 의무.

    Entity/케이스 무관 일반 검사. 본문이 'retrieve 불가/미적재/not in corpus' 등을
    entity·파티션 맥락에서 단정하면, 부재를 주장한 바로 그 개체에 대한 개체 단위 probe
    판정(retrieval_log 안의 present_in/absent_from 기록)이 있어야 discharge 된다. 그 기록은
    실제로 부재를 판정한 것이어야 한다(_absence_judgment · _supports_absence) — INCONCLUSIVE ·
    조회 실패 · IN 조사 결과 · 서술형 verdict 는 기록이 있어도 부재를 판정한 적이 없고, 같은 개체의
    기록이 서로 반대(어디에도 없다 · 어딘가에는 있다)여도 discharge 되지 않는다.
    RETRIEVABLE 이면서 일부 파티션에 없다는 기록은 파티션을 한정한 주장을 뒷받침하므로 discharge
    한다 — 그 주장이 전체 코퍼스 부재로 넓어졌는지는 산문 범위라 이 검사가 가르지 않는다.

    면제는 개체 단위(per-entity)다 — 문서 단위 면제 금지. 근거(census 전수 실측, 69파일):
    marker 문자열 하나로 문서 전체를 면제하는 방식에서는 면제 10건 중 8건이
    'collections_probed' — 답변 자신의 retrieval_log 가 쓰는 키 이름 — 하나로 성립했고
    (self-supplied standard), 면제된 파일 10개 중 absence 주장을 실제로 담은 파일은
    2개뿐이었다(문서 단위 면제가 개체 단위 현상과 정렬되지 않음). 컬렉션 이름 열거는
    어떤 개체에 대한 판정도 아니고, 본문 prose marker('전수 파티션' 등)는 답변이 스스로
    쓰는 문장이므로, 둘 다 면제 근거가 될 수 없다.

    advisory 유지 이유: probe 기록 자체도 같은 파이프라인이 쓴다 — 이 검사가 강제하는 것은
    enforceability 기준 중 anchoring(주장이 명명한 개체에 의무가 붙는가)과 coverage 뿐이고,
    라이브 저장소의 조회 결과와 대조하는 작업은 blocking 검사 ABSENCE-RECEIPT
    (check_absence_receipts)가 담당한다.
    """
    judged = _probe_judgments(retrieval_log) if retrieval_log else {}
    violations = []
    for i, line in enumerate(text.splitlines(), start=1):
        if not (any(rx.search(line) for rx in _ABSENCE_CLAIM_RES)
                and _ABSENCE_ANCHOR_RE.search(line)):
            continue
        # subject binding: 부재 술어가 붙은 개체만. 파이프 표 행이면 부재 구문을 담은
        # 셀에서만 추출 — 형제 셀의 read:/IN(존재 기록) 스펙을 부재 주장 대상으로
        # 오귀속하는 false-join 차단. 부재 셀이 개체를 명명하지 않으면 행 전체로 fallback.
        segments = re.split(r"\s*\|\s*", line) if "|" in line else [line]
        claim_segs = [s for s in segments if any(rx.search(s) for rx in _ABSENCE_CLAIM_RES)]
        entities = {_norm_probe_entity(m.group(0))
                    for s in claim_segs for m in _ABSENCE_ENTITY_RE.finditer(s)}
        if not entities:
            entities = {_norm_probe_entity(m.group(0))
                        for m in _ABSENCE_ENTITY_RE.finditer(line)}
        unprobed = sorted(e for e in entities if e not in judged)
        unsupported = sorted(e for e in entities if e in judged and not _supports_absence(judged[e]))
        if entities and not unprobed and not unsupported:
            continue  # 명명된 개체 전부가 부재를 뒷받침하는 개체 단위 판정으로 discharge
        if unprobed or not entities:
            subject = ", ".join(unprobed) if unprobed else "(개체 미명명)"
            violations.append(
                f"L{i}: absence/non-retrievability 주장에 개체 단위 probe 판정 없음 [{subject}] — "
                f"probe_entity_partitions.py 로 해당 개체를 모든 파티션에서 확인 후 "
                f"present_in/absent_from 기록 첨부 (단일 파티션 0건 ≠ 부재; collections_probed "
                f"열거·prose marker 는 면제 근거 아님): `{line.strip()[:90]}`")
        if unsupported:
            violations.append(
                f"L{i}: absence/non-retrievability 주장의 개체 판정이 부재를 뒷받침하지 않음 "
                f"[{', '.join(unsupported)}] — probe 가 INCONCLUSIVE(조회 실패·컬렉션 0개)이거나 조회 기록의 판정이 "
                f"IN · 서술형이거나 같은 개체의 기록이 서로 반대다. 실패를 고쳐 다시 조회하거나 주장을 고쳐라: "
                f"`{line.strip()[:90]}`")
    return {"rule": "UNPROBED-ABSENCE (§0.5a — 부정/부재 주장은 개체 단위 probe 판정 동반; advisory)",
            "passed": len(violations) == 0,
            "violations": violations[:8]}


# =============================================================================
# Rule 29 — retrieval-coverage contract (BLOCKING)
# -----------------------------------------------------------------------------
# 점수·method 표지 기록을 검사한다. 검색 범위의 완전성은 입증하지 않는다.

# =============================================================================
_SEMANTIC_HEADER_RE = re.compile(r"의미\s*임베딩|vector\s+similarity", re.I)
_LEXICAL_ONLY_METHOD_RE = re.compile(r"matchtext|full-?text\s+filter|keyword\s+filter", re.I)


_HIT_SHAPE_KEYS = ("chunkId", "spec", "section", "sectionTitle", "collection", "text")


def _log_has_semantic_evidence(node) -> bool:
    """retrieval_log 재귀 스캔 — embedding 의미검색 실행 증거 유무.

    증거 = (a) hit 형태 dict(chunkId/spec/section/... 키 동반)에 숫자 'score'(임베딩 유사도 —
    MatchText/scroll filter hit에는 similarity score가 없음), 또는 (b) method/retrieval_method
    필드에 semantic/embedding/vector similarity 선언. 요약형 log(쿼리 문자열 미보존,
    score-bearing hits만 보존)도 (a)로 인정 — calibration 근거: board sweep에서
    lexical-only log는 전부 score=False, 실제 semantic log는 score=True 또는 method 선언.
    """
    if isinstance(node, dict):
        if _finite_number(node.get("score")) \
                and any(k in node for k in _HIT_SHAPE_KEYS):
            return True
        for key in ("method", "retrieval_method"):
            val = node.get(key)
            if isinstance(val, str) and re.search(
                    r"semantic|embedding|vector\s*similarity", val, re.I):
                return True
        return any(_log_has_semantic_evidence(v) for v in node.values())
    if isinstance(node, list):
        return any(_log_has_semantic_evidence(v) for v in node)
    return False


def check_rule_29_retrieval_coverage(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 29 — retrieval-coverage contract (blocking; primary 전용 wiring)."""
    rule_label = "29 (retrieval-coverage — semantic discovery + header 진실성; blocking)"
    if retrieval_log is None:
        # 정보가 부족한 상태는 unknown으로 유지한다.

        return {"rule": rule_label, "passed": True, "violations": [],
                "unknown": "retrieval_log 미발견 — 판정 재료 부재 (board 답변은 log 동반 의무)"}
    violations = []
    semantic = _log_has_semantic_evidence(retrieval_log)
    if not semantic:
        header = "\n".join(text.splitlines()[:12])
        if _SEMANTIC_HEADER_RE.search(header):
            violations.append(
                "헤더가 '의미 임베딩(vector similarity)' 검색을 주장하나 retrieval_log에 semantic probe "
                "실행 증거(query+score hits / method=semantic|embedding) 0건 — 헤더 주장 ↔ 실제 방법 "
                "불일치 (Rule 29d)")
        try:
            log_blob = json.dumps(retrieval_log, ensure_ascii=False)
        except Exception:
            log_blob = str(retrieval_log)
        if _LEXICAL_ONLY_METHOD_RE.search(log_blob):
            violations.append(
                "retrieval이 deterministic full-text filter(MatchText) 단독 — discovery를 lexical filter만으로 "
                "수행 금지. 핵심 개념마다 semantic probe ≥1 + 서로 다른 어휘 probe ≥2, miss 포함 전체 probe "
                "기록 (Rule 29a/b/c)")
    return {"rule": rule_label, "passed": len(violations) == 0, "violations": violations}


# =============================================================================
# Rule 30 — clause-absence claims require a governing-spec ToC sweep (BLOCKING)
# -----------------------------------------------------------------------------
# 구조화된 기록 또는 연결된 source pack을 요구한다. 단순 본문 표지로 대체하지 않는다.

# =============================================================================
_CLAUSE_ABSENCE_RES = [
    re.compile(r"(?:조항|규정)\s*(?:은|이|을|도)?[^\n.]{0,30}?(?:확인되지\s*않|미발견|발견되지\s*않|존재하지\s*않|없)"),
    re.compile(r"명문[^\n.]{0,30}?(?:요구|강제|규정)[^\n.]{0,15}?(?:아니|않|없)"),
    re.compile(r"no\s+(?:explicit\s+)?(?:clause|provision)\b", re.I),
    re.compile(r"not\s+(?:explicitly\s+)?mandated\s+by\s+any\b", re.I),
]
_INTERPRETATION_BOUNDARY_RE = re.compile(r"규정\s*으로\s*해석할\s*수(?:는|가|도)?\s*없\Z")


def _has_clause_absence_claim(line: str) -> bool:
    # A limit on an interpretation is not an assertion that a provision is absent.
    # Check each match independently: a genuine absence later in the same sentence
    # still needs its own ToC receipt.
    return any(not _INTERPRETATION_BOUNDARY_RE.fullmatch(match.group())
               for pattern in _CLAUSE_ABSENCE_RES for match in pattern.finditer(line))

_TOC_SWEEP_MARKER_RE = re.compile(
    r"toc[_\s-]?sweep|section[-\s]?tree\s+sweep|섹션\s*트리\s*(?:전수|enumerate|sweep|스윕)"
    r"|kg[_\s-]?section[_\s-]?structure", re.I)


def _bound_artifact_bytes(reference: dict) -> bytes | None:
    """Read a repository artifact only when its actual bytes match the recorded binding."""
    if not isinstance(reference, dict):
        return None
    path, digest, size = (reference.get(key) for key in ("path", "sha256", "bytes"))
    if (not isinstance(path, str) or not path or "\\" in path or ":" in path
            or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or type(size) is not int or size < 0):
        return None
    relative = PurePosixPath(path)
    if relative.is_absolute() or str(relative) != path or any(part in (".", "..") for part in relative.parts):
        return None
    target = PROJECT_ROOT / path
    try:
        if PROJECT_ROOT.is_symlink() or any(p.is_symlink() for p in (target, *target.parents)):
            return None
        before = target.stat()
        if not stat.S_ISREG(before.st_mode) or before.st_size != size:
            return None
        raw = target.read_bytes()
        after = target.stat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            return None
        return raw if len(raw) == size and hashlib.sha256(raw).hexdigest() == digest else None
    except (OSError, ValueError):
        return None


def _completed_receipt_time(value) -> datetime.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        timestamp = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return timestamp if timestamp.utcoffset() is not None and timestamp <= datetime.datetime.now(datetime.timezone.utc) else None
    except ValueError:
        return None


_COMPLETE_SECTION_QUERY = (
    "MATCH (sec:Section)-[:BELONGS_TO_SPEC]->(sp:Spec) WHERE sp.specNumber = $spec "
    "OPTIONAL MATCH (sec)<-[:HAS_SUB_SECTION]-(parent:Section) "
    "RETURN sec.sectionId AS sectionId, sec.sectionNumber AS sectionNumber, "
    "sec.sectionTitle AS sectionTitle, sec.level AS level, sp.specNumber AS specNumber, "
    "sp.release AS release, sp.version AS version, parent.sectionNumber AS parentSectionNumber "
    "ORDER BY sectionNumber, sectionId")
_TOC_SPEC_RE = re.compile(r"\d{2}\.\d{3}(?:-\d{1,2})?\Z")


def _bound_source_toc_specs(retrieval_log: dict, answer_path) -> set:
    """Join a same-case frozen ToC pack to actual, completely consumed source bodies.

    The native snapshot enumerates sections without a title filter. Its completed
    run manifest and snapshot must both retain their recorded bytes. Candidate reads
    are checked against the same log's body observations, not against prose flags or
    a neighbouring case's receipt. Edition authority remains the release gates' job.
    """
    if answer_path is None or not isinstance(retrieval_log, dict):
        return set()
    manifests = retrieval_log.get("raw_corpus_manifests")
    consumption = retrieval_log.get("human_full_body_consumption")
    reads = consumption.get("records") if isinstance(consumption, dict) else None
    fetched = retrieval_log.get("full_chunk_reads")
    identity = retrieval_log.get("question_identity")
    questions = identity.get("questions") if isinstance(identity, dict) else None
    if not isinstance(manifests, list) or not isinstance(reads, list) or not reads or not isinstance(fetched, dict) or not isinstance(questions, list):
        return set()
    fetched_rows = fetched.get("records")
    if (not isinstance(fetched_rows, list) or len(fetched_rows) != len(reads)
            or any(type(fetched.get(key)) is not int for key in ("n_records", "n_bodies", "n_missing"))
            or fetched["n_records"] != len(reads) or fetched["n_bodies"] != len(reads) or fetched["n_missing"] != 0):
        return set()
    observations = _retrieval_body_observations(retrieval_log)
    read_ids = set()
    for receipt in reads:
        if not isinstance(receipt, dict):
            return set()
        cid = receipt.get("chunkId")
        chars = receipt.get("chars_displayed", receipt.get("chars"))
        full = receipt.get("whole_body_consumed", receipt.get("consumed_full_body"))
        completed = _completed_receipt_time(receipt.get("completed_utc", receipt.get("read_completed_utc")))
        started = receipt.get("read_started_utc")
        if (not isinstance(cid, str) or cid in read_ids or type(chars) is not int or chars <= 0
                or type(receipt.get("read_chars")) is not int or receipt["read_chars"] != chars or full is not True or completed is None
                or not isinstance(receipt.get("reader_identity", receipt.get("reader")), str)
                or not receipt.get("reader_identity", receipt.get("reader"))
                or (started is not None and (_completed_receipt_time(started) is None or _completed_receipt_time(started) > completed))
                or not any(len(body) == chars and hashlib.sha256(body.encode()).hexdigest() == receipt.get("text_sha256")
                           for body in observations.get(cid, []))):
            return set()
        read_ids.add(cid)
    fetched_ids = [row.get("chunkId") for row in fetched_rows if isinstance(row, dict)]
    if len(fetched_ids) != len(reads) or any(not isinstance(cid, str) for cid in fetched_ids) or read_ids != set(fetched_ids):
        return set()
    swept = set()
    answer_parent = Path(answer_path).absolute().parent
    for manifest in manifests:
        if not isinstance(manifest, dict):
            continue
        question = manifest.get("question")
        if (not isinstance(question, dict) or _bound_artifact_bytes(question) is None
                or (PROJECT_ROOT / question["path"]).absolute().parent != answer_parent
                or not any(isinstance(row, dict) and all(row.get(k) == question.get(k) for k in ("path", "bytes", "sha256")) for row in questions)):
            continue
        references = manifest.get("raw_metadata_refs")
        if not isinstance(references, list):
            continue
        by_path = {row.get("path"): row for row in references if isinstance(row, dict) and isinstance(row.get("path"), str)}
        for reference in references:
            raw = _bound_artifact_bytes(reference)
            if raw is None:
                continue
            try:
                run = json.loads(raw)
            except (ValueError, UnicodeError):
                continue
            if (not isinstance(run, dict) or _completed_receipt_time(run.get("completed_at")) is None
                    or not isinstance(run.get("toc_sweep"), str) or PurePosixPath(run["toc_sweep"]).name != run["toc_sweep"]
                    or not isinstance(run.get("toc_scope"), list) or not run["toc_scope"]
                    or not all(isinstance(spec, str) and _TOC_SPEC_RE.fullmatch(spec) for spec in run["toc_scope"])):
                continue
            snapshot_path = str(PurePosixPath(reference["path"]).parent / run["toc_sweep"])
            snapshot_raw = _bound_artifact_bytes(by_path.get(snapshot_path))
            if snapshot_raw is None:
                continue
            try:
                snapshot = json.loads(snapshot_raw)
            except (ValueError, UnicodeError):
                continue
            if not isinstance(snapshot, list) or len(snapshot) != len(run["toc_scope"]):
                continue
            section_specs = {}
            completed = _completed_receipt_time(run["completed_at"])
            for row in snapshot:
                if not isinstance(row, dict):
                    break
                spec, sections = row.get("spec"), row.get("rows")
                if (not isinstance(spec, str) or spec in section_specs or not _TOC_SPEC_RE.fullmatch(spec)
                        or row.get("complete") is not True or type(row.get("row_count")) is not int
                        or not isinstance(sections, list) or not sections or row["row_count"] != len(sections)
                        or row.get("parameters") != {"spec": spec}
                        or re.sub(r"\s+", " ", str(row.get("query", ""))).strip() != _COMPLETE_SECTION_QUERY
                        or _completed_receipt_time(row.get("retrieved_at")) is None
                        or _completed_receipt_time(row["retrieved_at"]) > completed
                        or not all(isinstance(section, dict) and section.get("specNumber") == spec
                                   and isinstance(section.get("sectionNumber"), str) and section["sectionNumber"]
                                   and isinstance(section.get("sectionTitle"), str) and section["sectionTitle"] for section in sections)):
                    break
                section_specs[spec] = {section["sectionNumber"] for section in sections}
            else:
                if set(section_specs) != set(run["toc_scope"]):
                    continue
                for spec, section_numbers in section_specs.items():
                    prefix = re.compile(re.escape(spec) + r"-(?:Rel-\d+-)?(.+)-\d+\Z")
                    if any((match := prefix.fullmatch(cid)) and match.group(1) in section_numbers for cid in read_ids):
                        swept.add(spec)
    return swept


def _clause_absence_specs(line: str) -> set:
    """Keep part identity, including compact references such as ``38.141-1/2``."""
    specs = set()
    for match in re.finditer(r"(?<![\d.])(\d{2}\.\d{3})(-\d{1,2})?((?:/\d{1,2})*)(?!\d)", line):
        base, part, others = match.groups()
        specs.add(base + (part or ""))
        if part:
            specs.update(base + "-" + number for number in others.split("/") if number)
    return specs


def check_rule_30_clause_absence_toc_sweep(text: str, retrieval_log: dict | None = None,
                                         answer_path=None) -> dict:
    """Rule 30 — clause-absence 단정은 ToC sweep 기록 동반 의무 (blocking)."""
    # Scope the evidence to the claimed governing spec; a marker/null is not a receipt.
    swept_specs = set()
    def walk(value, in_sweep=False):
        if isinstance(value, dict):
            if in_sweep:
                spec = str(value.get("spec") or value.get("specNumber") or "")
                enumerated = value.get("sections_enumerated", value.get("section_count", value.get("sections_count", value.get("sections"))))
                candidates = value.get("candidates_read", value.get("full_reads", value.get("read_candidates")))
                has_sections = (isinstance(enumerated, int) and not isinstance(enumerated, bool) and enumerated > 0) or (isinstance(enumerated, list) and bool(enumerated))
                has_reads = isinstance(candidates, list) and bool(candidates)
                if _TOC_SPEC_RE.fullmatch(spec) and has_sections and has_reads:
                    swept_specs.add(spec)
            for key, child in value.items():
                walk(child, in_sweep or bool(_TOC_SWEEP_MARKER_RE.fullmatch(str(key))))
        elif isinstance(value, list):
            for child in value:
                walk(child, in_sweep)
    walk(retrieval_log or {})
    swept_specs.update(_bound_source_toc_specs(retrieval_log or {}, answer_path))
    violations = []
    for i, line in enumerate(text.splitlines(), start=1):
        if not _has_clause_absence_claim(line):
            continue
        specs = _clause_absence_specs(line)
        if not specs or not specs.issubset(swept_specs):
            violations.append(
                f"L{i}: clause-absence claim lacks a completed governing-spec ToC receipt "
                f"(spec + enumerated sections + candidates read); claim specs={sorted(specs)}, "
                f"verified specs={sorted(swept_specs)}: `{line.strip()[:90]}`")

    return {"rule": "30 (clause-absence — governing-spec ToC sweep 동반 의무; blocking)",
            "passed": len(violations) == 0,
            "violations": violations[:8]}


# =============================================================================
# Rule 33 — retrieved-hit disposition (BLOCKING, primary)
# -----------------------------------------------------------------------------
# Rule 33은 hit의 ID·필드·처리 사유를 확인한다. 실제 읽기 여부는 직접 측정하지 않는다.

# =============================================================================
_DOC_CHUNK_SUFFIX_RE = re.compile(r"[-#][0-9]+$")
_DISPOSITION_REASON_FIELDS = ("reason", "note", "disposition", "outcome", "resolution", "why")
# 역할 필드 패턴
_PROBE_BUCKET_RE = re.compile(r"(?:^|_)probes?$", re.I)
_BODY_FIELD_RE = re.compile(r"(text|body|content|verbatim|quote|excerpt|passage)", re.I)
_TRUNCATED_FIELD_RE = re.compile(r"(head|snippet|preview|trunc|abbrev|summar)", re.I)
_READ_COUNT_RE = re.compile(r"(?:^|_)(?:n_)?(len|length|chars|size)(?:_|$)", re.I)
_SCORE_FIELD_RE = re.compile(r"(score|rank|distance|similarit)", re.I)
_FETCH_BUCKET_RE = re.compile(
    r"(grounding|grounded|fetch|full_chunk|chunk_read|primary_chunk|targeted)", re.I)
_NEGATIVE_BUCKET_RE = re.compile(r"(not_fetch|miss|absent|unavailable|fail)", re.I)
# fetch 선언 접두부와 규격·절 조합을 찾는다. 규격 이름만으로는 충족하지 않는다.

_LOCATOR_FIELD_RE = re.compile(
    r"(prefix|section|clause|annex|table|subclause|ie_?name|field)", re.I)
_SPEC_FIELD_RE = re.compile(r"(spec|tdoc|document)", re.I)
_COUNT_FIELD_RE = re.compile(r"(?:^|_)(hit_count|count|n_hits)(?:_|$)", re.I)
_ID_TOKEN_SPLIT_RE = re.compile(r"[-#_]")
_READ_FLAG_RE = re.compile(r"(?:^|_)(read|opened|fetched|retrieved)(?:_|$)", re.I)


def _body_receipt(node: dict) -> bool:
    """본문이 실제로 손에 들어왔다는 증거를 이 노드가 들고 있는가(내용 또는 분량).

    절단을 스스로 선언하는 이름(`text_head`/`preview`/`snippet` 류)은 제외한다 —
    미리보기를 확보로 세면 "찾고도 안 연 hit" 이 전부 통과한다.
    """
    for k, v in node.items():
        if _TRUNCATED_FIELD_RE.search(k):
            continue
        if isinstance(v, str) and v.strip() and _BODY_FIELD_RE.search(k):
            return True
        if _finite_number(v) \
                and v > 0 and _READ_COUNT_RE.search(k):
            return True
    return False


def _read_receipt_present(node: dict) -> bool:
    """열람 여부를 **기계가 읽을 수 있게** 진술했는가 — 값의 크기가 아니라 진술의 유무.

    `_body_receipt` 와 다른 질문이다: 저쪽은 "본문을 얻었나", 이쪽은 "열어봤는지
    아닌지를 원장에 적었나". 그래서 0/거짓도 인정한다 — `read_chars: 0` 은 "열려고
    했으나 회수 실패" 라는 **명시적 진술**이고, 회수 실패는 정당한 처분 사유다.
    수치 필드는 유한한 0 이상의 값이어야 한다. 진술이 없거나 수치가 잘못됐으면
    열람 후 제외한 기록과 제목·미리보기만 확인한 기록을 구별할 수 없다.
    """
    for k, v in node.items():
        if _TRUNCATED_FIELD_RE.search(k):
            continue
        if isinstance(v, str) and _BODY_FIELD_RE.search(k):
            return True
        if isinstance(v, bool) and _READ_FLAG_RE.search(k) and not _READ_COUNT_RE.search(k):
            return True
        if _finite_number(v) and v >= 0 and _READ_COUNT_RE.search(k):
            return True
    return False


def _decl_matches(chunk_id: str, comps: tuple) -> bool:
    """문서 지시자 성분 전부가 이 chunkId 를 가리키는가.

    성분은 **토큰 경계** 또는 **접두** 로만 일치시킨다. 부분문자열 허용은
    `5.1` 이 `38.331-5.1.2-001` 을 삼켜 상위 절 하나 회수로 하위 절 hit 전부를
    조용히 통과시킨다 — 확보 판정은 문서 입자도에서만 성립해야 한다(`_hit_doc_id`).
    """
    cid = str(chunk_id).strip().casefold()
    tokens = set(_ID_TOKEN_SPLIT_RE.split(cid))
    return all(c.casefold() in tokens or cid.startswith(c.casefold()) for c in comps)


def _fetch_declaration(node: dict) -> tuple | None:
    """chunkId 없이 문서를 지목하는 확보 선언 → 대상 식별 성분 튜플 (아니면 None).

    실측(board log)에서 오래된 원장은 확보를 chunkId 로 적지 않고 조회 좌표로 적는다 —
    `{spec, section, hit_count}` 또는 `{chunkId_prefix, hit_count}`. 이 형태를 못 읽으면
    같은 문서를 실제로 열어 둔 원장이 "아무것도 확보 안 함" 으로 읽혀 무차별 FAIL 이
    된다(hit 쪽·버킷 이름 쪽에 이어 같은 리더 맹점 부류의 세 번째 얼굴).

    성분은 **공백 없는 값**(식별자)만 취한다 — `sectionTitle` 같은 산문 값은 문서를
    지목하는 좌표가 아니다. 좌표 성분이 하나도 없으면 선언으로 인정하지 않는다:
    spec 단독은 그 spec 의 모든 chunk 를 통과시키는 문서-초과 입자도다.
    """
    for k, v in node.items():
        if _COUNT_FIELD_RE.search(k) and (not _finite_number(v) or v <= 0):
            return None  # Zero or malformed counts establish no fetched body.
    loc, spec = [], []
    for k, v in node.items():
        if not isinstance(v, str) or not v.strip() or " " in v.strip():
            continue
        if _LOCATOR_FIELD_RE.search(k):
            loc.append(v.strip())
        elif _SPEC_FIELD_RE.search(k):
            spec.append(v.strip())
    return tuple(spec + loc) if loc else None


def _hit_doc_id(chunk_id: str) -> str:
    """chunkId → 소속 문서 id (말미 chunk 일련번호 **한 그룹만** 제거).

    `R1-1906258-004` → `R1-1906258`.

    말미 숫자 그룹을 반복 제거하면 TDoc 형식 id 가 `R1-1906258-004` → `R1` 로 뭉개져
    모든 RAN1 TDoc 이 한 문서로 충돌한다 — 그러면 아무 TDoc 하나만 회수해도 나머지
    TDoc rank-1 hit 이 전부 "이미 확보됨" 으로 조용히 통과한다(Rule 33 무력화). 그래서
    반복(`+`) 없이 한 그룹만 벗긴다. 형제 chunk 판정은 이 입자도에서만 성립한다.
    """
    return _DOC_CHUNK_SUFFIX_RE.sub("", str(chunk_id).strip())


def _collect_fetched_chunk_ids(retrieval_log: dict) -> tuple:
    """확보 증거 수집 → `(fetched, fetch_decls, n_unreadable)`.

    `fetched`=본문 확보 기록이 있는 chunkId 집합, `fetch_decls`=chunkId 대신 조회 좌표로
    적힌 확보 선언들, `n_unreadable`=리더가 역할을 판정하지 못한 chunk 노드 수.

    확보 여부는 노드의 본문·길이 필드와 로그 내 경로로 판정한다. 특정 버킷
    이름(`grounding_chunks*`)만 읽으면 같은 내용을 다른 키에 적은 log 가 통째로
    "아무것도 확보 안 함"으로 처리될 수 있다. 기존 실측(board log 전수 1,872개 chunk
    노드, 56 shape)에서 확보 증거는 네 형태로 나타났다:
      (a) 본문 인라인 — `text`/`verbatim` 류(길이 중앙값 1.1~1.8K, 상한 없음)
      (b) 본문 길이 기록 — `len`/`char_len`/`read_chars`/`text_len`
      (c) 확보 버킷에 id 만 나열 — `grounding_chunks`/`grounded_chunks`/`targeted_fetch`/
          `full_chunk_reads`/`_direct_fetch_*`
      (d) chunkId 없이 조회 좌표로 지목 — `{spec, section, hit_count}` /
          `{chunkId_prefix, hit_count}` (`_fetch_declaration`)
    `text_head` 류(스스로 절단을 선언하는 이름; 실측 상한 280자)는 본문이 아니다 —
    미리보기를 확보로 세면 "찾고도 안 연 hit" 이 전부 통과한다.

    위 형태로 판독할 수 없는 chunk 노드는 n_unreadable에 집계한다.
    반환값은 기록의 형태를 판독한 결과이며 실제 본문 내용의 정확성 검증과 구분한다.
    """
    fetched, decls, unreadable = set(), [], 0

    def _walk(node, in_bucket: bool):
        nonlocal unreadable
        if isinstance(node, list):
            for e in node:
                if isinstance(e, str) and in_bucket and e.strip():
                    fetched.add(e.strip())
                else:
                    _walk(e, in_bucket)
            return
        if not isinstance(node, dict):
            return
        cid = node.get("chunkId") or node.get("chunk_id")
        if cid:
            if _body_receipt(node) or in_bucket:
                fetched.add(str(cid).strip())
            elif not any(k for k in node
                         if _SCORE_FIELD_RE.search(k) or k in _DISPOSITION_REASON_FIELDS):
                # 점수·처분 사유·본문 확보 기록 중 어느 형태로도 판독하지 못한 노드
                unreadable += 1
        elif in_bucket:
            comps = _fetch_declaration(node)
            if comps:
                decls.append(comps)
        for k, v in node.items():
            if isinstance(v, (dict, list)):
                _walk(v, in_bucket or bool(_FETCH_BUCKET_RE.search(k)
                                           and not _PROBE_BUCKET_RE.search(k)
                                           and not _NEGATIVE_BUCKET_RE.search(k)))

    for key, val in retrieval_log.items():
        if _NEGATIVE_BUCKET_RE.search(key):
            continue
        _walk(val, bool(_FETCH_BUCKET_RE.search(key) and not _PROBE_BUCKET_RE.search(key)))
    return fetched, decls, unreadable


def _collect_hit_dispositions(retrieval_log: dict) -> tuple:
    """제외 기록을 (disposed, unreceipted) ID 집합으로 분류한다.

    _discharge를 충족한 사유가 있는 단일 ID 기록은 열람 관련 필드의 값이 존재하면
     disposed, 없으면 unreceipted로 분류한다. 0·False도 명시한 값으로 인정한다.
    사유가 있는 일괄 ID 기록과 문자열 사유 매핑은 unreceipted에 추가한다.
    일괄 기록 아래의 중첩 객체도 계속 읽으며 disposed에 있는 ID는 최종 unreceipted에서 뺀다.
    입력 대상은 hit_dispositions와 실패·미확보 이름 패턴의 최상위 버킷이다."""
    disposed, unreceipted = set(), set()

    def _has_reason(blob, anchor: str = "") -> bool:
        """현재 기록의 사유 필드 또는 문자열에 _discharge를 적용한다.

        anchor ID를 제거한 뒤 남는 토큰을 세며 다른 기록의 사유를 합치지 않는다."""
        if isinstance(blob, dict):
            return any(_discharge(str(blob.get(f, "")), anchor, scope="block-local")
                       for f in _DISPOSITION_REASON_FIELDS)
        return _discharge(str(blob), anchor, scope="block-local")

    def _walk(node, key=None):
        if isinstance(node, list):
            for e in node:
                _walk(e)
            return
        if isinstance(node, dict):
            cid = node.get("chunkId") or node.get("chunk_id") or node.get("docId") or key
            batch = _node_hit_ids(node)
            if batch and _has_reason(node):
                # batch에 기록 없는 상태를 적용하고 하위 항목을 재귀 확인한다.

                unreceipted.update(batch)







                for k, v in node.items():
                    if isinstance(v, (dict, list)):
                        _walk(v, k)
                return
            if cid and _has_reason(node, str(cid).strip()):
                bucket = disposed if _read_receipt_present(node) else unreceipted
                bucket.add(str(cid).strip())
                return
            for k, v in node.items():
                _walk(v, k)
            return
        if key and _has_reason(node, str(key).strip()):
            unreceipted.add(str(key).strip())

    for key, val in retrieval_log.items():
        # 제외 사유를 기록하는 항목

        if key == "hit_dispositions" or _NEGATIVE_BUCKET_RE.search(key):
            _walk(val)
    return disposed, unreceipted - disposed


_PROBE_LABEL_FIELDS = ("name", "probe", "keyword", "query")
_HIT_ID_FIELDS = ("chunkId", "chunk_id")
_TOP_ID_FIELDS = ("top_chunkId", "top_chunk_id")


def _node_hit_ids(node: dict) -> list:
    """한 노드의 hit ID를 발견 순서대로 반환한다.

    dict 목록의 chunkId·chunk_id, 이름에 chunkid가 있는 문자열 목록,
    top_chunkId·top_chunk_id를 읽는다. 별도 top ID는 목록 앞에 추가한다.
    중복 ID 전체를 제거하거나 기록된 순위를 다시 계산하지 않는다."""
    ids = []
    for key, val in node.items():
        if not isinstance(val, list) or not val:
            continue
        if all(isinstance(e, dict) for e in val):
            for e in val:
                cid = next((e[f] for f in _HIT_ID_FIELDS if e.get(f)), None)
                if cid:
                    ids.append(str(cid).strip())
        elif "chunkid" in key.lower().replace("_", "") and all(isinstance(e, str) for e in val):
            ids.extend(s.strip() for s in val if s.strip())
    for f in _TOP_ID_FIELDS:
        top = node.get(f)
        if isinstance(top, str) and top.strip() and top.strip() not in ids:
            ids.insert(0, top.strip())
    return ids


_HIT_LIST_KEY_RE = re.compile(r"hit|result|match", re.I)
_NON_PROBE_BUCKETS = {
    "provenance", "regenerations", "independent_reviews", "hit_dispositions",
    "full_chunk_reads", "human_full_body_consumption", "targeted_fetch",
    "web_verification", "corpus_membership_receipts", "absence_falsification_scans",
    "toc_sweep", "grounding", "grounded_chunks", "metadata",
}


def _probe_records_and_hits(retrieval_log: dict) -> tuple:
    """Rules 3·8·33이 공유하는 검색 행과 순위별 hit ID 목록을 반환한다.

    probes·discovery_probes 등에는 검색 한 건당 한 행이 있다. 다른 키로
    기록한 검색은 라벨과 결과 필드로 찾는다. 중첩 hit·필터의 라벨은 별도
    검색으로 세지 않는다. 라벨이 없는 hit 목록도 Rule 33의 대조 대상이다.
    """
    records, hit_lists = [], []

    def evidence_bucket(key):
        key = key.lower()
        return (key in _NON_PROBE_BUCKETS or "not_fetched" in key
                or (key.startswith("grounding_chunks") and not _PROBE_BUCKET_RE.search(key)))

    def result_field(name, value):
        if not _HIT_LIST_KEY_RE.search(name) or not isinstance(value, (dict, list)):
            return False
        # A batch can label a list of searches. Count its searches, not the wrapper.
        rows = value if isinstance(value, list) else [value]
        return not any(isinstance(row, dict) and not any(row.get(f) for f in _HIT_ID_FIELDS)
                       and any(row.get(f) for f in _PROBE_LABEL_FIELDS)
                       and any(_COUNT_FIELD_RE.search(k) or _HIT_LIST_KEY_RE.search(k)
                               or k in _TOP_ID_FIELDS for k in row)
                       for row in rows)

    def walk(node, key, label=None, in_probe=False):
        if isinstance(node, list):
            for item in node:
                walk(item, key, label, in_probe)
            return
        if not isinstance(node, dict):
            return
        fields = {k: v for k, v in node.items() if not evidence_bucket(k)}
        own = next((fields[f].strip() for f in _PROBE_LABEL_FIELDS
                    if isinstance(fields.get(f), str) and fields[f].strip()), None)
        here = label or own or key
        ids = _node_hit_ids(fields)
        if ids:
            hit_lists.append((here, ids))
        if not in_probe:
            outcome = ids or any(
                k in ("hit_count", "n_hits") or result_field(k, v)
                or (_COUNT_FIELD_RE.search(k) and any(fields.get(f) for f in ("query", "keyword", "probe")))
                for k, v in fields.items())
            if (_PROBE_BUCKET_RE.search(key) and (own or outcome)) or (own and outcome):
                records.append((here, fields))
                in_probe = True
        for child_key, child in fields.items():
            if isinstance(child, (dict, list)):
                walk(child, child_key, here if in_probe else None, in_probe)

    for key, node in retrieval_log.items():
        if not evidence_bucket(key):
            walk(node, key)
    return records, hit_lists


def _collect_probe_hit_lists(retrieval_log: dict) -> tuple:
    """검색별 (라벨, hit ID 목록)과 전체 검색 기록 수를 반환한다."""
    records, hit_lists = _probe_records_and_hits(retrieval_log)
    return hit_lists, len(records)


def check_rule_33_hit_disposition(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 33 — 검색 결과의 본문 확보·제외 사유 기록을 검사한다(blocking).

    rank-1은 본문 확보 또는 열람 진술이 있는 처리 기록이 필요하다.
    기록된 전체 hit에는 본문 확보나 제외 사유가 있어야 하며, rank-1을 제외한
    hit의 제외 사유에는 열람 진술을 요구하지 않는다. 같은 문서의 다른 청크를
    확보한 경우도 해당 문서를 읽은 것으로 인정한다.

    반환값은 passed와 violations를 포함한다. 검색 기록이 없으면 unknown,
    probe가 있으나 hit ID가 없으면 vacuous를 추가한다. 출력·집계에서는
    이 두 상태와 실제 검사한 결과를 구분한다.
    """
    rule_label = ("33 (UNTRIAGED-HIT — 회수된 hit 무기록 드롭 금지: rank-1=열람 진술 의무, "
                  "기록 리스트 전체=회계 의무; blocking)")
    if retrieval_log is None:
        return {"rule": rule_label, "passed": True, "violations": [],
                "unknown": "retrieval_log 미발견 — 검사 불가(board 답변은 log 동반 의무)"}

    hit_lists, n_probe_records = _collect_probe_hit_lists(retrieval_log)
    if not hit_lists and n_probe_records == 0:
        return {"rule": rule_label, "passed": True, "violations": [],
                "unknown": "log 에 probe 기록 자체가 없음 — 검사 불가(Rule 29 가 probe 기록을 규율)"}

    fetched, fetch_decls, n_unreadable = _collect_fetched_chunk_ids(retrieval_log)
    fetched_docs = {_hit_doc_id(c) for c in fetched}
    disposed, unreceipted = _collect_hit_dispositions(retrieval_log)
    disposed_docs = {_hit_doc_id(c) for c in disposed}
    unreceipted_docs = {_hit_doc_id(c) for c in unreceipted} - disposed_docs

    def _discharged(cid: str, doc: str) -> bool:
        """해당 ID·문서 ID의 본문 확보, 열람 필드가 있는 처리, 확보 선언을 대조한다."""
        return (cid in fetched or doc in fetched_docs
                or cid in disposed or doc in disposed_docs
                or any(_decl_matches(cid, comps) for comps in fetch_decls))

    # rank 1 항목에 필요한 기록 조건
    seen, violations, n_rank1, n_unread = set(), [], 0, 0
    for label, ids in hit_lists:
        top = ids[0]
        if top in seen:
            continue
        seen.add(top)
        n_rank1 += 1
        doc = _hit_doc_id(top)
        if _discharged(top, doc):
            continue
        if top in unreceipted or doc in unreceipted_docs:
            n_unread += 1
            violations.append(
                f"rank-1 hit `{top}` (probe `{label}`) 처분 사유는 있으나 **열람 진술이 없음** — "
                f"열어보고 버린 것인지 제목·미리보기만 보고 버린 것인지 원장이 구별해 주지 못한다. "
                f"실제로 열고 문자수 필드(`read_chars` 류; 회수 실패면 0)를 사유와 함께 기재할 것")
            continue
        violations.append(
            f"rank-1 hit `{top}` (probe `{label}`) 이 본문 확보도 처분 기록도 없음 — "
            f"열어서 grounding 에 넣거나 `hit_dispositions` 에 사유와 함께 기재할 것 "
            f"(형제 chunk 확보 = 문서 열람으로 충족; hit 은 chunk 가 아니라 문서를 가리키는 포인터)")

    # 기록된 전체 hit의 본문 확보·제외 사유를 확인한다.
    # rank-1은 앞에서 열람 진술까지 검사했다. 나머지 hit에는 열람 진술 없이
    # ID와 제외 사유를 기록한 경우도 인정한다. 일괄 제외 사유도 같은 기준을 적용한다.
    seen_all, untriaged, n_hits = set(), [], 0
    for label, ids in hit_lists:
        for rank, cid in enumerate(ids, 1):
            if cid in seen_all:
                continue
            seen_all.add(cid)
            n_hits += 1
            doc = _hit_doc_id(cid)
            if _discharged(cid, doc) or cid in unreceipted or doc in unreceipted_docs:
                continue
            if cid in seen:
                continue  # 이미 보고한 중복 항목은 다시 추가하지 않는다.
            untriaged.append(
                f"hit `{cid}` (probe `{label}` rank {rank}) 이 회수 리스트에 올라왔으나 확보·처분 "
                f"어느 기록도 없음 — 개별 처분이 과하면 같은 사유의 id 목록을 묶은 일괄 처분으로 "
                f"기재할 것(사유 + id 열거). 무엇을 왜 안 열었는지가 남아야 반증할 수 있다")
    # 확보·검색 결과·처리 기록 중 어느 역할인지 판별하지 못한 chunk 노드 수를
    # 별도로 표시한다. 이 수를 본문 확보 건수나 미확보 건수에 임의로 합산하지 않는다.
    residue = (f" · 리더 미판정 chunk 노드 {n_unreadable}건(확보/hit/처분 어느 형태도 아님 — "
               f"log shape 확인 필요)") if n_unreadable else ""
    if violations or untriaged:
        n_drop, n_untri = len(violations), len(untriaged)
        unread = f"(그중 미열람 처분 {n_unread}건)" if n_unread else ""
        out = violations[:8] + untriaged[:4]
        out.append(
            f"[집계] rank-1 고유 {n_rank1}건 중 무기록 드롭 {n_drop}건{unread} · "
            f"기록된 hit 전체 {n_hits}건 중 회계 없는 하위 랭크 {n_untri}건{residue}")
        return {"rule": rule_label, "passed": False, "violations": out}
    if n_rank1 == 0:
        # rank 1 대상이 없으면 적용 대상 없음으로 처리한다.

        return {"rule": rule_label, "passed": True, "violations": [], "vacuous": True,
                "note": f"probe 레코드 {n_probe_records}건이나 hit chunkId 기재 0건 — "
                        f"평가 대상 0건인 공허한 통과(log 결함; 신규 답변은 hit id 기재 의무)"}
    return {"rule": rule_label, "passed": True, "violations": [],
            "note": f"rank-1 고유 {n_rank1}건 전부 본문 확보 또는 열람 진술을 동반한 처분 기록됨 · "
                    f"기록된 hit 전체 {n_hits}건 회계 완료{residue}"}


# =============================================================================
# 회수 원장 ↔ 본문 대조 advisory 6종 (Rule 3 · 6 · 8 · 14+18 · 22 · 28)
# -----------------------------------------------------------------------------
# 전부 retrieval_log 를 원장으로 읽고 답변 본문과 대조하므로 Rule 29/30/33 옆에
# primary 전용으로 등록된다(같은 log 를 trail 쪽에서 다시 읽으면 같은 사실이 두 번
# 보고된다).
#
# Rule 5·15는 별도 구현이 없다. Rule 6은 IE 그룹, Rule 28은 규범 문장 기록을 검사한다.

# =============================================================================

# 검색 누락 표현 패턴

_GAP_DISCLOSURE_RE = re.compile(
    r"honest\s*gap|정직한?\s*(?:공백|한계|간극)"
    r"|미회수|회수(?:하지|되지)\s*(?:못|않)"
    r"|검색(?:되지|하지)\s*(?:못|않)|찾지\s*못|확인되지\s*않"
    r"|미검출|미발견|근거\s*(?:부재|없)"
    r"|0\s*-?\s*hit|no\s+hits?|not\s+retrieved|not\s+found",
    re.IGNORECASE)

def _zero_hit_probe_labels(retrieval_log: dict) -> tuple:
    """정수 count 최댓값이 0이거나 hit/result/match 목록이 빈 검색과 전체 수를 반환한다."""
    records, _ = _probe_records_and_hits(retrieval_log)
    labels = []
    for label, node in records:
        counts = [v for k, v in node.items() if _COUNT_FIELD_RE.search(k)
                  and isinstance(v, int) and not isinstance(v, bool)]
        emptied = any(isinstance(v, list) and not v and _HIT_LIST_KEY_RE.search(k)
                      for k, v in node.items())
        if (counts and max(counts) == 0) or emptied:
            labels.append(label)
    return labels, len(records)


def check_rule_3_zero_hit_gap_disclosure(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 3 — 검색 결과가 0건인 기록과 답변의 검색 공백 표시를 대조한다(advisory).

    _zero_hit_probe_labels가 수집한 0-hit 기록이 있는데 답변 전체에
    _GAP_DISCLOSURE_RE와 일치하는 표현이 없으면 passed=False로 반환한다.
    기록 자체가 없으면 unknown, 0-hit 대상이 없으면 vacuous를 추가한다.

    이 검사는 답변 전체의 표현 유무를 확인한다. 각 probe와 설명 문장을
    일대일로 연결하지 않으며, 정규식에 없는 표현이나 다른 맥락의 부재 표현은
    각각 오탐이나 미탐을 일으킬 수 있다.
    """
    rule_label = "3 (zero-hit gap disclosure; advisory)"
    if retrieval_log is None:
        return {"rule": rule_label, "passed": True, "violations": [],
                "unknown": "retrieval_log 미발견 — 판정 재료 부재 (board 답변은 log 동반 의무)"}
    labels, n_probe_records = _zero_hit_probe_labels(retrieval_log)
    if not labels:
        return {"rule": rule_label, "passed": True, "violations": [], "vacuous": True,
                "note": f"probe 레코드 {n_probe_records}건 중 0-hit 기록 0건 — 평가 대상 0건인 "
                        f"공허한 통과(0-hit 을 애초에 안 적은 log 도 같은 모습이 된다)"}
    if _GAP_DISCLOSURE_RE.search(text):
        return {"rule": rule_label, "passed": True, "violations": [],
                "note": f"0-hit probe {len(labels)}건 · 본문에 검색 공백 표시 있음"}
    return {"rule": rule_label, "passed": False, "violations": [
        f"0-hit probe {len(labels)}건({', '.join(labels[:5])})이 log 에 기록됐으나 본문에 "
        f"검색 공백을 설명하는 문장이 0건 — 결과가 없는 검색 범위를 본문에 명시해야 한다"]}


# lowerCamelCase 식별자 패턴

_IDENT_TOKEN_RE = re.compile(r"\b[a-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*\b")
_CAMEL_HUMP_RE = re.compile(r"[a-z0-9]-?[A-Z]")


def _capability_spec_probe_hits(retrieval_log: dict, cap_spec: str) -> tuple:
    """cap_spec 대상 검색의 (라벨, 결과 수) 목록과 전체 검색 기록 수를 반환한다.

    filter.specNumber가 cap_spec과 같은 검색에서 정수 hit_count를 우선하며,
    없으면 hits 목록 길이를 사용한다. 두 값 모두 읽을 수 없으면 None이다.
    """
    records, _ = _probe_records_and_hits(retrieval_log)
    matches = []
    for label, node in records:
        filt = node.get("filter")
        target = filt.get("specNumber") if isinstance(filt, dict) else None
        if isinstance(target, str) and target.strip() == cap_spec:
            cnt = node.get("hit_count")
            if not isinstance(cnt, int) or isinstance(cnt, bool):
                hits = node.get("hits")
                cnt = len(hits) if isinstance(hits, list) else None
            matches.append((label, cnt))
    return matches, len(records)


def check_rule_8_capability_probe_disclosure(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 8 — capability 규격 검색의 결과 수와 답변의 근거 표시를 검사한다(advisory).

    registry가 지정한 capability 규격과 filter.specNumber가 같은 probe를 고른다.
    양수 hit 수를 기록한 probe가 있으면 검사를 통과한다. 그 외에는 답변의
    검색 공백 표시와 회수 본문에 없는 항목 형태 식별자를 검사한다.
    항목 후보는 길이 6 이상이며 소문자 시작·대문자 전이가 있는 토큰이다.

    반환값은 passed와 violations를 포함한다. 로그·대상 규격을 읽지 못하면
    unknown, 대상 probe가 없으면 vacuous를 추가한다. 현재 구현은 hit 수를
    확인할 수 없는 기록도 양수 hit가 없는 분기로 처리한다.
    식별자의 의미나 해당 원문의 적합성은 별도로 확인해야 한다.
    """
    rule_label = "8 (capability probe disclosure; advisory)"
    if retrieval_log is None:
        return {"rule": rule_label, "passed": True, "violations": [],
                "unknown": "retrieval_log 미발견 — 판정 재료 부재 (board 답변은 log 동반 의무)"}
    try:
        cap_spec = spec_registry.capability_spec()
    except Exception as exc:
        return {"rule": rule_label, "passed": True, "violations": [],
                "unknown": f"registry 에서 capability spec 을 읽지 못함({exc}) — 대상 미확정"}

    records, n_probe = _capability_spec_probe_hits(retrieval_log, cap_spec)
    if not records:
        return {"rule": rule_label, "passed": True, "violations": [], "vacuous": True,
                "note": f"probe 레코드 {n_probe}건 중 대상 spec 을 {cap_spec} 로 적은 것 0건 — "
                        f"평가 대상 0건인 공허한 통과(정규 키 filter.specNumber 를 안 적은 "
                        f"구세대 log 도 같은 모습이 된다)"}
    nonzero = [(lb, c) for lb, c in records if isinstance(c, int) and c > 0]
    if nonzero:
        return {"rule": rule_label, "passed": True, "violations": [],
                "note": f"{cap_spec} 대상 probe {len(records)}건 중 hit 을 되돌린 것 "
                        f"{len(nonzero)}건 — 양수 검색 결과가 있어 공백 검사를 생략함"}

    violations = []
    if not _GAP_DISCLOSURE_RE.search(text):
        violations.append(
            f"{cap_spec} 대상 probe {len(records)}건({', '.join(lb for lb, _ in records[:5])})이 "
            f"양수 hit가 확인된 기록이 없는데 본문에 공백을 명명한 문장이 0건 — "
            f"검색 결과가 없거나 결과 수를 확인할 수 없는 범위를 명시해야 한다")

    _, bodies, _ = _log_clause_index(retrieval_log)
    ungrounded = []
    for tok in dict.fromkeys(_IDENT_TOKEN_RE.findall(text)):
        if len(tok) < 6 or not _CAMEL_HUMP_RE.search(tok):
            continue
        if tok not in bodies:
            ungrounded.append(tok)
    if ungrounded:
        violations.append(
            f"{cap_spec} 검색에서 양수 hit가 확인되지 않았으며 회수 body에도 없는 항목-형태 식별자 "
            f"{len(ungrounded)}건이 본문에 출현: {', '.join(ungrounded[:6])} — "
            f"해당 식별자의 원문 근거를 확인해야 한다")

    return {"rule": rule_label, "passed": not violations, "violations": violations,
            "note": None if violations else
            f"{cap_spec} 대상 probe {len(records)}건에서 양수 hit 미확인 · 검색 공백 표시 있음 · 무근거 "
            f"항목-형태 식별자 0건"}


def _log_probe_query_specs(retrieval_log: dict) -> set:
    """검색 기록의 질의·이름·목적 필드에서 규격 번호를 수집해 집합으로 반환한다.

    query, name, label, probe, purpose, rationale 문자열을 재귀적으로 읽는다.
    결과 수가 0건인 질의도 포함하며, 본문 확보 여부와 구분한 검색 시도 기록이다.
    """
    found: set = set()

    def _walk(node):
        if isinstance(node, list):
            for e in node:
                _walk(e)
            return
        if not isinstance(node, dict):
            return
        for field in ("query", "name", "label", "probe", "purpose", "rationale"):
            val = node.get(field)
            if isinstance(val, str):
                found.update(_SPEC_NUM_RE.findall(val))
        for v in node.values():
            _walk(v)

    _walk(retrieval_log)
    return found


def check_rule_28_multihop_reference_followup(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 28 — 회수 본문의 규범 문장이 참조한 규격의 후속 확인 기록을 검사한다(advisory).

    회수 본문을 문장으로 나누고 규범 서법 정규식과 일치하는 문장에서 규격 번호를 찾는다.
    회수 기록·검색 질의·답변의 검색 공백 설명 중 어디에도 없는 번호가 있으면
    passed=False와 해당 문장을 반환한다. 로그가 없으면 unknown,
    회수 본문이나 규범 문장이 없으면 vacuous를 추가한다.

    규범 서법과 규격 번호는 정규식으로 판별하므로 의미 검토와 구분한다.
    부번호가 다른 규격은 별도로 취급한다. 원문에 규정이 없다고 단정하는 문장은
    Rule 30의 목차 확인 기록 검사도 적용받는다.
    """
    rule_label = "28 (multi-hop reference follow-up; advisory)"
    if retrieval_log is None:
        return {"rule": rule_label, "passed": True, "violations": [],
                "unknown": "retrieval_log 미발견 — 판정 재료 부재 (board 답변은 log 동반 의무)"}

    _, bodies, covered = _log_clause_index(retrieval_log)
    if not bodies.strip():
        return {"rule": rule_label, "passed": True, "violations": [], "vacuous": True,
                "note": "log 에 회수 body 가 0건 — 참조를 읽어낼 본문 자체가 없는 공허한 통과"}

    covered = set(covered) | _log_probe_query_specs(retrieval_log)
    disclosed: set = set()
    for sent in _SENTENCE_SPLIT_RE.split(text or ""):
        if _GAP_DISCLOSURE_RE.search(sent):
            disclosed.update(_SPEC_NUM_RE.findall(sent))

    unchased: dict = {}
    n_norm = 0
    for sent in _SENTENCE_SPLIT_RE.split(bodies):
        if not _NORMATIVE_MODALITY_RE.search(sent):
            continue
        n_norm += 1
        for tok in _SPEC_NUM_RE.findall(sent):
            if tok in covered or tok in disclosed or tok in unchased:
                continue
            unchased[tok] = " ".join(sent.split())[:170]

    if not n_norm:
        return {"rule": rule_label, "passed": True, "violations": [], "vacuous": True,
                "note": "회수 body 에 규범 서법 문장 0건 — 쫓아야 할 규범적 지목이 없는 공허한 통과"}

    violations = [
        f"[미추적 참조 {tok}] 회수 body 의 규범문이 이 문서를 조건으로 지목하는데 회수도 "
        f"probe 질의도 미회수 고백도 그 이름을 부르지 않음 — \"{sent}\""
        for tok, sent in unchased.items()
    ]
    return {"rule": rule_label, "passed": not violations, "violations": violations,
            "note": None if violations else
            f"회수 body 규범문 {n_norm}건이 지목한 타-spec 이 전부 회수·질의·고백 중 하나에 "
            f"닿아 있음 (회수/질의 커버리지 {len(covered)}건)"}


@lru_cache(maxsize=1)
def _clause_citation_res() -> tuple:
    """본문에서 규격 번호와 절 번호가 함께 쓰인 인용을 찾는 정규식 두 개를 반환한다.

    규격→절, 절→규격 순서를 각각 처리한다. 규격 번호 패턴을 registry에서
    읽지 못하면 어떤 문자열에도 일치하지 않는 정규식을 반환한다.
    """
    try:
        spec = spec_registry.spec_number_pattern()
    except Exception:
        return (re.compile(r"(?!)"), re.compile(r"(?!)"))
    forward = re.compile(
        rf"(?:TS|TR)?\s*({spec})\s*[^\n\S]{{0,3}}(?:의|,|`|\*)?\s*"
        rf"(?:§|clause\s+|절\s+)\s*(\d+(?:\.\d+)+)", re.IGNORECASE)
    backward = re.compile(
        rf"(?:§|clause\s+)\s*(\d+(?:\.\d+)+)\s*(?:of|,)?\s*(?:TS|TR)\s*({spec})",
        re.IGNORECASE)
    return (forward, backward)


@lru_cache(maxsize=1)
def _chunkid_spec_section_re() -> "re.Pattern[str]":
    """chunkId/sectionId 접두에서 (spec, 절번호) 를 읽는 정규식 — 절 필드를 따로 안 적은 log 대응.

    spec 과 절 사이에 마커 세그먼트가 끼는 형태를 받는다(`{spec}-{마커}-{절}-{일련}`).
    마커는 알파 토큰 + 선택적 수치 인자(범위 표기 포함)라는 **형태**로만 규정한다 — 마커
    어휘의 닫힌 목록에 기대면 새 마커가 생길 때마다 조용히 미검출로 돌아서기 때문이다.
    """
    try:
        spec = spec_registry.spec_number_pattern()
    except Exception:
        return re.compile(r"(?!)")
    marker = r"(?:-[A-Za-z][A-Za-z0-9]*(?:-\d+(?:\.\.\d+)?)?)*"
    return re.compile(rf"(?P<spec>{spec}){marker}-(?P<section>\d+(?:\.\d+)*)")


def _log_clause_index(retrieval_log: dict) -> tuple:
    """log 전체에서 `(spec → 회수 절 집합, 회수 body 텍스트, 등장 spec 집합)` 을 만든다.

    probe 하위에 중첩된 hit 을 포함해 재귀로 모은다. 절은 spec/section 필드 쌍과
    chunkId 접두에서 읽는다.
    """
    sections, bodies, specs = {}, [], set()
    cid_re = _chunkid_spec_section_re()

    def _add(spec, section):
        sections.setdefault(spec, set()).add(str(section).strip())

    def _walk(node):
        if isinstance(node, list):
            for e in node:
                _walk(e)
            return
        if not isinstance(node, dict):
            return
        spec = node.get("specNumber") or node.get("spec")
        section = node.get("sectionNumber") or node.get("section") or node.get("sec")
        if isinstance(spec, str) and spec.strip():
            specs.add(spec.strip())
            if isinstance(section, (str, int)) and str(section).strip():
                _add(spec.strip(), section)
        for id_field in ("chunkId", "sectionId"):
            cid = node.get(id_field)
            if not isinstance(cid, str):
                continue
            m = cid_re.match(cid.strip())
            if m:
                specs.add(m.group("spec"))
                _add(m.group("spec"), m.group("section"))
        for field in ("text", "text_head", "verbatim", "content", "body", "key_verbatim", "asn1"):
            val = node.get(field)
            if isinstance(val, str):
                bodies.append(val)
            elif isinstance(val, list):
                bodies.extend(v for v in val if isinstance(v, str))
        for v in node.values():
            _walk(v)

    _walk(retrieval_log)
    return sections, "\n".join(bodies), specs


_IE_RELEASE_SUFFIX_RE = re.compile(r"-(?:r\d{2}|v\d{4})$", re.IGNORECASE)
_LOG_IE_NAME_RE = re.compile(r"['\"]ieName['\"]\s*:\s*['\"]([^'\"]+)['\"]")


def _log_ie_names(retrieval_log: dict) -> set:
    """중첩 로그의 ieName 값과 asn1 문자열 안의 ieName 필드를 집합으로 모은다.

    asn1이 dict이면 일반 재귀 탐색에서 그 안의 ieName을 읽는다."""
    found: set = set()

    def _walk(node):
        if isinstance(node, list):
            for e in node:
                _walk(e)
            return
        if not isinstance(node, dict):
            return
        name = node.get("ieName")
        if isinstance(name, str) and name.strip():
            found.add(name.strip())
        asn1 = node.get("asn1")
        if isinstance(asn1, str):
            found.update(m.group(1).strip() for m in _LOG_IE_NAME_RE.finditer(asn1))
        for v in node.values():
            _walk(v)

    _walk(retrieval_log)
    return found


def _answer_names_ie(text: str, ie_name: str) -> bool:
    """답변이 그 IE 를 **그 이름 그대로** 부르는지 — 부분문자열 오인을 막는 경계 판정.

    경계를 ASCII 단어문자와 하이픈으로만 잡는 이유는 한국어 조사가 이름에 곧바로 붙기
    때문이다(`SIB19를`). 유니코드 `\\w` 로 막으면 조사가 붙은 정당한 명명이 미명명으로
    뒤집힌다. 반대로 하이픈을 경계에 넣어야 base 이름이 변이 이름(`-r17`)이나 다른 IE
    (`NTN-ConfigCommon`)의 조각으로 잘못 인정되지 않는다.
    """
    return re.search(r"(?<![A-Za-z0-9_-])" + re.escape(ie_name) + r"(?![A-Za-z0-9_-])",
                     text or "") is not None


def check_rule_6_ie_variant_family_completeness(text: str,
                                                retrieval_log: dict | None = None) -> dict:
    """Rule 6 — 로그의 릴리스 변이 IE 이름과 답변의 이름 표기를 대조한다(advisory).

    -rNN·-vNNNN 접미사가 있는 이름만 같은 기본 이름별로 묶는다. 구성원이 둘 이상인
    그룹에서 답변이 하나를 명명하면 나머지 이름도 경계 일치로 찾아야 한다.
    접미사 없는 이름은 그룹 구성원으로 세지 않는다. 이름의 존재만 검사하므로 정렬,
    제외 사유의 적합성, 릴리스 범위는 별도 검사 대상이다. 로그가 없으면 unknown,
    비교할 그룹이나 명명한 그룹이 없으면 vacuous를 추가한다."""
    rule_label = "6 (IE variant-family enumeration completeness; advisory)"
    if retrieval_log is None:
        return {"rule": rule_label, "passed": True, "violations": [],
                "unknown": "retrieval_log 미발견 — 판정 재료 부재 (board 답변은 log 동반 의무)"}

    names = _log_ie_names(retrieval_log)
    if not names:
        return {"rule": rule_label, "passed": True, "violations": [], "vacuous": True,
                "note": "로그에서 확인한 IE 이름이 0건 — 비교할 이름이 없어 검사 대상 없음"}

    families: dict = {}
    for nm in names:
        if not _IE_RELEASE_SUFFIX_RE.search(nm):
            continue
        families.setdefault(_IE_RELEASE_SUFFIX_RE.sub("", nm), set()).add(nm)
    variant_families = {b: m for b, m in families.items() if len(m) > 1}
    if not variant_families:
        return {"rule": rule_label, "passed": True, "violations": [], "vacuous": True,
                "note": f"원장 IE {len(names)}건 중 release 접미사를 달리하는 형제가 둘 이상인 "
                        f"족이 0건 — 족을 이루는 대상이 없는 공허한 통과"}

    violations = []
    listed = 0
    for base, members in sorted(variant_families.items()):
        named = sorted(m for m in members if _answer_names_ie(text, m))
        if not named:
            continue
        listed += 1
        missing = sorted(m for m in members if m not in named)
        if missing:
            violations.append(
                f"[변이족 {base}] 답변이 {', '.join(named)} 는 명명하면서 원장이 함께 쥔 "
                f"{', '.join(missing)} 는 본문 어디에서도 부르지 않음 — 범위 밖이라는 처분도 없음")

    if not listed:
        return {"rule": rule_label, "passed": True, "violations": [], "vacuous": True,
                "note": f"원장 변이족 {len(variant_families)}건 중 답변이 열거한 족이 0건 — "
                        f"열거 중인 족이 없는 공허한 통과"}

    return {"rule": rule_label, "passed": not violations, "violations": violations,
            "note": None if violations else
            f"답변이 열거한 변이족 {listed}건(원장 변이족 {len(variant_families)}건 중)이 "
            f"형제 전원을 이름으로 부름"}


def check_rule_14_section_citation_grounding(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 14/18 — 답변의 (규격, 절 번호) 인용을 로그의 기록과 대조한다(advisory).

    같은 인용이 있는 문장 중 검색 공백 패턴이 있으면 제외한다. 규격이 추출 집합과
    로그 직렬화 문자열 모두에 없으면 파티션 부재다. 그 외에는 같은 규격의 동급·상위·
    하위 절 또는 회수 본문 전체의 절 번호 문자열을 찾는다. 없으면 절 미회수다.
    본문의 절 번호는 해당 규격에 귀속시키지 않으므로 원문의 의미·출처 검토와 구분한다.
    로그가 없으면 unknown, 짝 인용이 없으면 vacuous를 추가한다."""
    rule_label = "14/18 (clause citation grounding; advisory)"
    if retrieval_log is None:
        return {"rule": rule_label, "passed": True, "violations": [],
                "unknown": "retrieval_log 미발견 — 판정 재료 부재 (board 답변은 log 동반 의무)"}
    forward, backward = _clause_citation_res()
    cites = {}
    for unit in _SENTENCE_SPLIT_RE.split(text):
        if not unit.strip():
            continue
        for m in forward.finditer(unit):
            cites.setdefault((m.group(1), m.group(2)), []).append(unit)
        for m in backward.finditer(unit):
            cites.setdefault((m.group(2), m.group(1)), []).append(unit)
    if not cites:
        return {"rule": rule_label, "passed": True, "violations": [], "vacuous": True,
                "note": "본문에 (spec, 절번호) 명시 짝 인용 0건 — 평가 대상 0건인 공허한 통과"}
    sections, bodies, log_specs = _log_clause_index(retrieval_log)
    try:
        log_blob = json.dumps(retrieval_log, ensure_ascii=False)
    except Exception:
        log_blob = str(retrieval_log)
    violations = []
    for (spec, clause), units in sorted(cites.items()):
        if any(_GAP_DISCLOSURE_RE.search(u) for u in units):
            continue
        if spec not in log_specs and spec not in log_blob:
            violations.append(
                f"[파티션 부재] {spec} §{clause} 를 인용하나 그 spec 파티션이 log 어디에도 "
                f"없음 — 조회하지 않은 파티션의 절은 인용이 아니라 기억이다(미조회 명시 필요)")
            continue
        recorded = sections.get(spec, set())
        if any(s == clause or s.startswith(clause + ".") or clause.startswith(s + ".")
               for s in recorded):
            continue
        if re.search(r"(?<![\d.])" + re.escape(clause) + r"(?![\d])", bodies):
            continue
        violations.append(
            f"[절 미회수] {spec} §{clause} 를 인용하나 회수 절 집합"
            f"({', '.join(sorted(recorded)[:4]) or '없음'})에도 회수 body 에도 없음 — "
            f"전이참조라면 그렇게 표기할 것")
    if violations:
        out = violations[:8]
        out.append(f"[집계] 짝 인용 {len(cites)}건 중 조회 기록과 대조되지 않은 인용 {len(violations)}건")
        return {"rule": rule_label, "passed": False, "violations": out}
    return {"rule": rule_label, "passed": True, "violations": [],
            "note": f"짝 인용 {len(cites)}건 전부 조회한 절 집합·본문에 대응하거나 미조회로 표시됨"}


def _vocab_gap_terms(retrieval_log: dict) -> list:
    """vocab_gap 이름의 목록에서 term 문자열을 모아 (terms, 제외 항목 수)를 반환한다.

    비어 있거나 term 문자열을 갖지 않은 목록 항목은 별도로 센다."""
    terms, unstructured = [], 0

    def _walk(node):
        nonlocal unstructured
        if isinstance(node, dict):
            for key, val in node.items():
                if "vocab_gap" in key.lower() and isinstance(val, list):
                    for e in val:
                        if isinstance(e, dict) and isinstance(e.get("term"), str) and e["term"].strip():
                            terms.append(e["term"].strip())
                        else:
                            unstructured += 1
                else:
                    _walk(val)
        elif isinstance(node, list):
            for e in node:
                _walk(e)

    _walk(retrieval_log)
    return terms, unstructured


def check_rule_22_vocab_gap_accounting(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 22 — 기록된 term과 검색 공백 표시가 같은 문장에 있는지 검사한다.

    각 term을 /로 나눈 부분 중 하나가 _GAP_DISCLOSURE_RE와 같은 문장에
    부분문자열로 나타나야 한다. 표현이 없으면 advisory 위반을 반환한다.
    로그가 없으면 unknown, 구조화 term이 없으면 vacuous와 제외 항목 수를 추가한다."""
    rule_label = "22 (vocab-gap term accounting; advisory)"
    if retrieval_log is None:
        return {"rule": rule_label, "passed": True, "violations": [],
                "unknown": "retrieval_log 미발견 — 판정 재료 부재 (board 답변은 log 동반 의무)"}
    terms, n_unstructured = _vocab_gap_terms(retrieval_log)
    residue = (f" · 자유서술이라 term 을 못 뽑은 항목 {n_unstructured}건"
               if n_unstructured else "")
    if not terms:
        return {"rule": rule_label, "passed": True, "violations": [], "vacuous": True,
                "note": f"term 필드를 가진 vocab-gap 기록 0건 — 평가 대상 0건인 공허한 통과"
                        f"{residue}"}
    units = [u for u in _SENTENCE_SPLIT_RE.split(text) if u.strip()]
    violations = []
    for term in terms:
        parts = [p.strip() for p in term.split("/") if p.strip()] or [term]
        if any(_GAP_DISCLOSURE_RE.search(u) and any(p in u for p in parts) for u in units):
            continue
        violations.append(
            f"어휘 공백으로 기록된 `{term}` 에 대해 본문이 공백을 말한 문장 0건 — "
            f"공백을 기록만 하고 독자에게 넘기지 않으면 회계가 아니다")
    if violations:
        out = violations[:8]
        out.append(f"[집계] 기록된 term {len(terms)}건 중 미회계 {len(violations)}건{residue}")
        return {"rule": rule_label, "passed": False, "violations": out}
    return {"rule": rule_label, "passed": True, "violations": [],
            "note": f"기록된 term {len(terms)}건 전부 본문에서 공백으로 진술됨{residue}"}


# =============================================================================
# Rule 32 — E-layer deliberation consumption (P7 op4, 분리 주입) — BLOCKING, primary
# -----------------------------------------------------------------------------
# Rule 32의 세 가지 deliberation 패턴 조건을 검사한다.

# =============================================================================
_DELIB_CITE_RE = re.compile(r"deliberation=([A-Za-z0-9._#\-]+)")
_DELIB_INTERNAL_FIELD_RE = re.compile(
    r"\b(?:source_tier|relevance_score|deliberation_chunkId|context_chunk_id"
    r"|roundNum|senderKey|threadKey)\b")
_DELIB_FRAMING_RE = re.compile(
    r"숙의|deliberation|잠정|semi-?official|반-?공식|이메일\s*(?:논의|스레드)"
    r"|email\s+thread|E-?layer|E-?계층|rationale", re.I)


def check_rule_32_deliberation_consumption(text: str, retrieval_log: dict | None = None) -> dict:
    """Rule 32 — 숙의 인용 ID, 내부 필드명 노출, 비규범 설명 표지를 검사한다.

    로그가 있으면 인용 ID를 _deliberation_context의 ID 집합과 대조한다.
    내부 필드명은 줄별 정규식으로 검사하며, 인용이 있으면 인용 토큰을 제외한
    본문에서 숙의·잠정 등 설명 표지를 요구한다."""
    RULE = ("32 (DELIBERATION-CONSUMPTION — E-layer 숙의 소비: 날조방지 round-trip + "
            "audience separation + 비규범 framing; blocking)")
    violations = []
    cited_set = set(_DELIB_CITE_RE.findall(text))

    # (A) grounding round-trip — 인용된 hard id 는 주입된 집합 소속이어야 (retrieval_log None → skip A).
    if cited_set and retrieval_log is not None:
        if "_deliberation_context" not in retrieval_log:
            violations.append(
                "답변이 `deliberation=<id>` 인용하나 retrieval_log에 `_deliberation_context` "
                "미주입 — 인용된 숙의 근거의 출처 부재(날조 또는 로그 불일치)")
        else:
            block = retrieval_log.get("_deliberation_context")
            injected = {r.get("deliberation_chunkId") for r in block
                        if isinstance(r, dict) and r.get("deliberation_chunkId")} \
                if isinstance(block, list) else set()
            for cid in sorted(cited_set - injected):
                violations.append(
                    f"인용 `deliberation={cid}` 가 주입된 hard 블록 "
                    f"`_deliberation_context[*].deliberation_chunkId` 집합에 부재 — 날조 금지 "
                    f"(round-trip; validate_grounding.missing_deliberation_ids 짝)")

    # (B) audience separation — E-record 내부 필드명 답변 본문 노출 금지 (Rule 32c).
    for i, line in enumerate(text.splitlines(), start=1):
        m = _DELIB_INTERNAL_FIELD_RE.search(line)
        if m:
            violations.append(
                f"L{i}: E-record 내부 필드명 `{m.group(0)}` 답변 본문 노출 — audience separation "
                f"위반(channel/state/source_tier/relevance_score 등 내부 스키마 비노출; Rule 32c): "
                f"`{line.strip()[:80]}`")

    # (C) 비규범 framing — 숙의 인용 시 semi-official/잠정 framing marker 필수 (Rule 32a/b).
    # 인용 토큰(`deliberation=<id>`) 자체를 제거한 산문에서만 marker 탐색 — 인용문의 "deliberation"
    # 문자열이 framing 을 거짓 충족하지 않도록(bare 인용 dump 를 정확히 검출).
    if cited_set and not _DELIB_FRAMING_RE.search(_DELIB_CITE_RE.sub(" ", text)):
        violations.append(
            "숙의(`deliberation=`) 인용이 있으나 semi-official/잠정/숙의 non-normative framing "
            "marker 부재 — 숙의를 규범 사실로 표면화 금지('왜'만 답하고 '무엇'은 D-layer; Rule 32a/b)")

    return {"rule": RULE, "passed": len(violations) == 0, "violations": violations[:12]}


# =============================================================================
# 규격·artifact 이름의 로그 문자열 포함 여부를 검사한다. 도구 실행을 직접 입증하지 않는다.

# =============================================================================
_RECOGNIZED_SPECID_RE = re.compile(
    r"\bITU[-\s]?T\s+(?:Rec(?:ommendation)?\.?\s+)?[A-Z]\.\d{2,4}"
    r"|\b(?:3GPP\s+)?T[SR]\s*\d{2}\.\d{3}"
    r"|\bETSI\s+(?:EN|TS|TR)\s+\d"
    r"|\bISO/IEC\s+\d{2,5}"
    r"|\bRFC\s+\d{3,5}"
    r"|\b[A-Z]\.\d{3}\b"        # ITU-T bare (e.g. X.691)
    rf"|\b{_SPEC_NUMBER}",
    re.IGNORECASE,
)
_DECODABLE_ARTIFACT_RE = re.compile(
    r"'[0-9A-Fa-f]{4,}'\s*H"    # ASN.1 hex octet string '2240DC567176'H
    r"|0x[0-9A-Fa-f]{4,}"       # 0x literal
    r"|\b[01]{12,}\b",          # explicit bit pattern
    re.IGNORECASE,
)


def _norm_hex(s) -> str:
    return re.sub(r"[^0-9a-f]", "", str(s).lower())


def _specid_digits(s) -> str:
    # collapse a spec-id to its comparable alnum core ("TS 23.032" / "23.032" → "ts23032"/"23032")
    return re.sub(r"[^0-9a-z]", "", str(s).lower())


def _specid_match_keys(sid) -> list[str]:
    """규격 표기의 영숫자 정규화 키와 TS/TR/3GPP 접두를 제거한 키를 반환한다.

    길이 4 이상인 키만 남긴다. 호출부는 직렬화된 로그와 부분문자열로 대조한다."""
    core = _specid_digits(sid)
    keys = {core}
    stripped = re.sub(r"^(?:3gpp)?(?:ts|tr)(?=\d)", "", core)
    keys.add(stripped)
    return [k for k in keys if len(k) >= 4]


def _grounding_fingerprint(log) -> str:
    """chunkId·chunk_id가 있는 노드의 규격 필드와 ID를 정규화해 이어 붙인다.

    중첩 dict/list를 탐색한다. 검색 결과 본문이나 실제 조회 성공 여부는 검사하지 않는다."""
    parts: list[str] = []

    def _walk(node):
        if isinstance(node, dict):
            cid = node.get("chunkId") or node.get("chunk_id")
            if cid:
                parts.append(_specid_digits(
                    f"{node.get('spec', '')} {node.get('specNumber', '')} {cid}"))
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for v in node:
                _walk(v)

    _walk(log or {})
    return "".join(parts)


def check_decisive_evidence_exhaustion(text: str, retrieval_log: dict | None = None) -> dict:
    """판정 유보·결정 근거 부재 표현의 조회·계산 기록 표지를 검사한다.

    해당 표현과 규격 ID 또는 hex/bit 패턴이 함께 있을 때 적용한다.
    규격 ID는 web_verification과 본문·멤버십 기록을 영숫자로 정규화한 문자열에
    일치 키가 하나 이상 있는지 검사한다. artifact는 decode_checks의 정규화
    문자열에 길이 8 이상의 값이 하나 이상 포함되는지 검사한다.
    기록 필드의 완전성, 조회 성공, 계산 정확성은 이 함수에서 검증하지 않는다."""
    ud = bool(_UNDETERMINED_DISCLOSURE_RE.search(text)
              or _DECISIVE_ABSENCE_RE.search(text)
              or _ABSENCE_NEUTRALIZE_RE.search(text))
    if not ud:
        return {"rule": "§0.8a-v (DECISIVE-EXHAUSTION: n/a — no under-determination disclosure)",
                "passed": True, "violations": []}

    specids = sorted({m.group(0).strip() for m in _RECOGNIZED_SPECID_RE.finditer(text)})
    artifacts = sorted({m.group(0).strip() for m in _DECODABLE_ARTIFACT_RE.finditer(text)})
    if not specids and not artifacts:
        return {"rule": "§0.8a-v (DECISIVE-EXHAUSTION: n/a — UD disclosed but no decidable discriminator named)",
                "passed": True, "violations": []}

    log = retrieval_log or {}
    web = log.get("web_verification") or []
    decodes = log.get("decode_checks") or []
    # fingerprint와 정규화한 구성원 정보를 비교한다.

    corpus_blob = _grounding_fingerprint(log)
    for key in ("grounding_chunks", "grounding", "corpus_membership", "membership_receipts", "results"):
        rows = log.get(key) or []
        if isinstance(rows, (list, dict)):
            corpus_blob += _specid_digits(json.dumps(rows, ensure_ascii=False))

    violations = []

    # Arm (a): named recognized-spec-id under a UD verdict → require a web receipt OR corpus chunk.
    if specids:
        web_blob = _specid_digits(json.dumps(web, ensure_ascii=False))
        covered = [sid for sid in specids
                   if any(k in web_blob or k in corpus_blob
                          for k in _specid_match_keys(sid))]
        if not covered:
            violations.append(
                "§0.8a-v(a): under-determination/decisive-absence is disclosed over named recognized-"
                f"spec-id discriminator(s) {specids[:6]} but retrieval_log carries NO matching "
                "web_verification[] receipt (spec_id + locator + verbatim|status) and NO in-corpus "
                "grounding chunk for any of them. A recognized standard (3GPP/ITU-T/ETSI/ISO-IEC/RFC) "
                "is web-retrievable at full external-normative authority — corpus-absence is NOT "
                "sufficient grounds to call it under-determined. Web-retrieve the governing clause "
                "(verbatim + locator) and re-decide, or LOG the genuine retrieval failure as a "
                "web_verification receipt to EARN the UD."
            )

    # Arm (b): named decodable artifact under a UD verdict → require a decode receipt.
    if artifacts:
        decode_blob = _norm_hex(json.dumps(decodes, ensure_ascii=False))
        matched = [art for art in artifacts
                   if len(_norm_hex(art)) >= 8 and _norm_hex(art) in decode_blob]
        if not matched:
            violations.append(
                "§0.8a-v(b): under-determination/decisive-absence is disclosed while a DECODABLE "
                f"artifact {artifacts[:6]} is named, but retrieval_log carries NO decode_checks[] "
                "receipt (input + method + computed + claim + match) whose input matches it. A hex "
                "octet string / bit pattern is settled DETERMINISTICALLY by one arithmetic decode — "
                "declining to run it and retreating to 'under-determined' makes the UD an artifact of "
                "not decoding. Decode the artifact under each candidate reading, record which "
                "reproduces the stated value, and re-decide (or log an ambiguous-decode receipt)."
            )

    return {"rule": "§0.8a-v (DECISIVE-EXHAUSTION: under-determination over a decidable discriminator must carry a retrieve/decode receipt)",
            "passed": len(violations) == 0,
            "violations": violations}


# =============================================================================
# edition 매핑과 수량 집합을 대조한다.

# =============================================================================
_EDITIONED_BODY_RE = re.compile(r"ITU[-\s]?T|ISO/IEC|ETSI\s+EN", re.IGNORECASE)
_CLAUSE_NUM_RE = re.compile(r"§\s*(\d+(?:\.\d+)+)|clause\s+(\d+(?:\.\d+)+)", re.IGNORECASE)
_EDITION_TOKEN_RE = re.compile(r"\b\d{2}/\d{4}\b|\b(?:19|20)\d{2}\s*(?:edition|판)\b", re.IGNORECASE)
# A unit count must be a STANDALONE quantity. A digit glued to a preceding letter,
# digit, or dot is part of a larger token — a ledger row label ("C7 OCTET STRING"),
# a dotted clause/version id ("X.691 §16.1 OCTET STRING"), or an IE suffix — NOT an
# octet/bit count. The lookbehind rejects those tokenization collisions while still
# matching genuine spaced/hyphenated counts ("7 옥텟", "24-bit", "6 octets").
_UNIT_QTY_RE = re.compile(r"(?<![A-Za-z0-9.])(\d+)[\s-]*(옥텟|octets?|bytes?|bits?|비트)", re.IGNORECASE)


def _unit_class(u: str) -> str:
    """octet/byte/옥텟 → 'oct'; bit/비트 → 'bit' (byte ≡ octet for structural counts)."""
    u = u.lower()
    return "bit" if ("bit" in u or "비트" in u) else "oct"


def _qty_set(blob: str) -> set:
    """extract {(int, unit_class)} unit-bearing quantities from a text blob."""
    return {(int(n), _unit_class(u)) for n, u in _UNIT_QTY_RE.findall(blob)}


def _edition_core(s) -> str:
    """collapse an edition string to its comparable digit core ('07/2002'→'072002')."""
    return re.sub(r"[^0-9]", "", str(s))


def _clause_editions_index(edmap: dict) -> dict:
    """editions_clause_map {edition: [clauses] | {clauses:[...]}} → {clause: {editions}}."""
    idx: dict = {}
    for edition, entry in (edmap or {}).items():
        clauses = entry.get("clauses", entry) if isinstance(entry, dict) else entry
        if isinstance(clauses, str):
            clauses = [clauses]
        for c in (clauses or []):
            idx.setdefault(str(c).strip(), set()).add(str(edition).strip())
    return idx


def check_peripheral_specificity_grounding(text: str, retrieval_log: dict | None = None) -> dict:
    """외부 규격의 판·절 표시와 단위 수량의 로그 포함 여부를 검사한다.

    외부 기관명과 절 번호가 있으면 editions_clause_map과 본문의 판 표기를 요구한다.
    맵에서 한 판에만 귀속되는 절들이 여러 판을 가리킬 때에는 절과 같은 줄에서
    해당 판 표기를 찾는다. decode_checks가 참이면 본문의 octet·byte·bit 수량을
    로그 전체 직렬화 문자열의 수량 집합과 대조한다. field 개수나 단위 환산은 검사하지 않는다."""
    log = retrieval_log or {}
    violations = []

    # ---- (a) editioned external-standard clause-number consistency ----
    body_clauses = {(m.group(1) or m.group(2)).strip() for m in _CLAUSE_NUM_RE.finditer(text)}
    if _EDITIONED_BODY_RE.search(text) and body_clauses:
        edmap = log.get("editions_clause_map") or {}
        if not edmap:
            violations.append(
                "§0.8a-vi(a): the answer cites a renumber-prone external standard (ITU-T X-series / "
                "ISO-IEC / ETSI EN) with clause numbers, but retrieval_log carries NO "
                "`editions_clause_map`. Such standards renumber the SAME provision across editions; "
                "without an edition→clause receipt the cited clause number indexes no specific "
                "published document. Add editions_clause_map {edition: [clauses]} and pin the edition."
            )
        else:
            idx = _clause_editions_index(edmap)
            # clauses the map recognizes as editioned-external clauses that pin to ONE edition
            forcing = {c: next(iter(idx[c])) for c in body_clauses if c in idx and len(idx[c]) == 1}
            distinct_editions = set(forcing.values())
            if not _EDITION_TOKEN_RE.search(text):
                violations.append(
                    "§0.8a-vi(a): a renumber-prone external standard is cited with clause numbers "
                    f"{sorted(forcing) or sorted(body_clauses)} but NO edition (MM/YYYY or 'YYYY "
                    "edition') is named in the body — the clause number is unpinned and not "
                    "reproducible against a specific edition. Name the governing edition."
                )
            elif len(distinct_editions) >= 2:
                # body mixes clauses from ≥2 editions → each must carry its CORRECT edition tag adjacent
                unlabeled = []
                lines = text.splitlines()
                for c in sorted(forcing):
                    ec = _edition_core(forcing[c])
                    ok = False
                    for line in lines:
                        if re.search(r"(?:§\s*|clause\s+)" + re.escape(c) + r"\b", line, re.IGNORECASE):
                            for tm in _EDITION_TOKEN_RE.finditer(line):
                                tc = _edition_core(tm.group(0))
                                if ec and tc and (ec in tc or tc in ec):
                                    ok = True
                                    break
                        if ok:
                            break
                    if not ok:
                        unlabeled.append(c)
                if unlabeled:
                    violations.append(
                        "§0.8a-vi(a): clause numbers from ≥2 different editions are mixed without a "
                        f"correct per-clause edition tag — clause(s) {unlabeled} lack an adjacent "
                        "matching edition. Dual-label each (e.g. '§X (02/2021) = §Y (07/2002)') or pin "
                        "a single edition so every cited clause number belongs to it."
                    )

    # ---- (b) unit-bearing structural quantity grounding ----
    if log.get("decode_checks"):
        grounded = _qty_set(json.dumps(log, ensure_ascii=False))
        ungrounded = sorted(_qty_set(text) - grounded)
        if ungrounded:
            pretty = ", ".join(f"{n} {'옥텟/octet' if c == 'oct' else 'bit'}" for n, c in ungrounded)
            violations.append(
                "§0.8a-vi(b): the answer body asserts unit-bearing structural quantities that trace to "
                f"NO grounded receipt value — {pretty}. Every octet/byte/bit/field count is a factual "
                "claim; each must match a decode_checks bit-layout, a web_verification verbatim, a "
                "grounding chunk, or a ledger row. Drop a count you cannot ground (especially one on a "
                "structure the verdict does not turn on), or add the receipt that grounds it."
            )

    return {
        "rule": "§0.8a-vi (PERIPHERAL-SPECIFICITY: editioned-clause edition-pin + unit-bearing quantity grounding)",
        "passed": len(violations) == 0,
        "violations": violations,
    }


# =============================================================================
# R47 QUOTE-PROVENANCE + R48 UNCONSUMED-DECISIVE — the pipeline-provenance pair
# =============================================================================
# R47·48은 span과 본문을 대조한다. 불일치의 작성 원인을 추정하지 않는다.

# 3GPP drafting modality (TR 21.801 §5.3.1 requirement/prohibition/permission verbs) +
# the negative surface forms spec bodies use for prohibitions. Modality, not topic —
# nothing here is keyed to a WG, a spec number, or this case's vocabulary.
_NORMATIVE_MODAL = re.compile(
    r'\b(?:shall|should|may|must|is\s+not\s+expected|are\s+not\s+expected|'
    r'does\s+not|do\s+not|is\s+not|are\s+not|only\s+if|only\s+when|otherwise|'
    r'transmits|does\s+not\s+transmit|is\s+required|expects)\b', re.IGNORECASE)

_HANGUL = re.compile(r'[가-힣]')

# Consumption-accounting block in the trail (the R48 Layer-B carrier).
_CONSUMPTION_MARKERS = ("body-consumption ledger", "회수 본문 소비 원장",
                        "본문 소비 원장", "consumption ledger")


def _answer_quote_spans(text: str) -> list:
    """답변에서 비교할 인용과 주변 문맥을 (span, context) 목록으로 반환한다.

    일반 줄의 따옴표 인용, blockquote의 따옴표 인용 또는 따옴표 없는 각 줄을 읽는다.
    연속된 blockquote 전체는 context로 유지한다. 뒤쪽 대괄호 인용 표기와 가장자리
    마크업을 제거한다. 생략 전후는 한 인용으로 유지해 짧은 부분까지 함께 대조한다.
    한글이 섞여 있어도 길이 기준을 충족하는 원문 구절이 있으면 인용 전체를 대조한다.
    인용의 의미나 실제 원문 여부는 이 함수에서 판정하지 않는다."""
    units: list = []           # (unit_text, is_blockquote, context_block)
    cur: list = []

    def flush():
        if cur:
            ctx = " ".join(cur).strip()
            for line in cur:
                if line.strip():
                    units.append((line.strip(), True, ctx))
            cur.clear()

    for ln in text.split("\n"):
        s = ln.lstrip()
        if s.startswith(">"):
            cur.append(s[1:].strip())
        else:
            flush()
            units.append((ln, False, ln))
    flush()

    pairs: list = []
    for unit, is_quote, ctx in units:
        if not unit.strip():
            continue
        frags = re.findall(r'["“]([^"”\n]+)["”]', unit)
        if frags:
            pairs.extend((f, ctx) for f in frags)
        elif is_quote:
            pairs.append((unit, ctx))
        # ordinary prose without quotation marks asserts nothing verbatim

    out = []
    for s, ctx in pairs:
        core = re.sub(rf'\s+(?!{_OMISSION})\[[^\]]*\]\s*$', '', s).strip().strip('"“”*').strip()
        if any(len(part.strip()) >= _QUOTE_CLAUSE_FLOOR for part in _HANGUL.split(core)):
            out.append((core, ctx))
    return out


def _external_ledger_body_binding(row: list, retrieval_log: dict, observations: dict) -> bool:
    """Keep the declared external-source body tier distinct from indirect corpus rows.

    This checks the retained source observation, not current availability of the
    original download. The quote reader still requires the span in this handle's
    own body; a neighbouring receipt or a corpus CID cannot supply that binding.
    """
    chunk = _clean_cell(row[1])
    if row[-1].strip().lower() != "external-normative" or not chunk.startswith("web:"):
        return False
    handle = chunk[4:]
    records = retrieval_log.get("web_verification")
    if not isinstance(records, list):
        return False
    for record in records:
        if not isinstance(record, dict) or record.get("artifact_handle", record.get("artifact")) != handle:
            continue
        body = record.get("verbatim")
        source = record.get("source_url")
        if (isinstance(body, str) and body and isinstance(source, str)
                and _URL_ONLY_RE.fullmatch(source)
                and source in _receipt_bindings(retrieval_log).get(handle, set())
                and hashlib.sha256(body.encode()).hexdigest() == record.get("verbatim_sha256")
                and body in observations.get(handle, [])
                and _span_in_body(_clean_cell(row[2]), body)
                and record.get("status") == "external-normative"):
            return True
    return False


def _verified_external_pdf_ledger_quote(span: str, context: str, row: list,
                                        retrieval_log: dict, observations: dict,
                                        cache: dict) -> bool:
    """Replay an older external-source receipt through its own retained PDF.

    The source-body receipt supplies its exact body digest; the web receipt supplies
    that handle's PDF digest and official URL. Only the actual cited page's text can
    discharge the quote, so a matching neighbouring body or PDF supplies no authority.
    """
    chunk = _clean_cell(row[1])
    if row[-1].strip().lower() != "external-normative" or not chunk.startswith("web:"):
        return False
    if not _quote_in_body(span, _clean_cell(row[2])):
        return False
    handle = chunk[4:]
    disclosed_handles = set(_ARTIFACT_HANDLE_RE.findall(context))
    if disclosed_handles and disclosed_handles != {handle}:
        return False
    records, sources = retrieval_log.get("web_verification"), retrieval_log.get("external_normative_source_bodies")
    if not isinstance(records, list) or not isinstance(sources, list):
        return False
    for record in records:
        if not isinstance(record, dict) or record.get("artifact_handle", record.get("artifact")) != handle:
            continue
        body, url = record.get("verbatim"), record.get("source_url")
        if (record.get("status") != "external-normative" or not isinstance(body, str)
                or body not in observations.get(handle, []) or not _quote_in_body(span, body)
                or not isinstance(url, str) or url not in _receipt_bindings(retrieval_log).get(handle, set())
                or _completed_receipt_time(record.get("retrieved_at")) is None
                or "selected_complete_pages" in record
                or ("http_status" in record and record["http_status"] != 200)
                or ("content_type" in record and record["content_type"] != "application/pdf")
                or ("whole_pdf_download_hashed" in record and record["whole_pdf_download_hashed"] is not True)):
            continue
        official = re.fullmatch(r"https://www\.etsi\.org/deliver/etsi_(?:ts|tr)/[^?#]+/(?:ts|tr)_1(\d{2})(\d{3})(\d{2})?v(\d{2})(\d{2})(\d{2})p\.pdf", url, re.I)
        if not official:
            continue
        series, number, part, major, minor, patch = official.groups()
        document = f"{series}.{number}" + (f"-{int(part)}" if part else "")
        edition = f"{int(major)}.{int(minor)}.{int(patch)}"
        if (document not in _web_doc_ids_in(context) | {item[1] for item in _designations_in(context)}
                or not re.search(r"\bV" + re.escape(edition) + r"\b", context, re.I)
                or document not in _web_doc_ids_in(str(record.get("spec_id", "")))
                or not re.search(r"\bV" + re.escape(edition) + r"\b", str(record.get("spec_id", "")), re.I)
                or ("edition" in record and not re.search(r"\bV" + re.escape(edition) + r"\b", str(record["edition"]), re.I))):
            continue
        cited_clauses = set(re.findall(r"(?:§|\bclause\s+|\bsection\s+)\s*(\d+(?:\.\d+)+)", context, re.I))
        recorded_clauses = set(re.findall(r"(?:§|\bclause\s+|\bsection\s+)\s*(\d+(?:\.\d+)+)", str(record.get("locator", "")), re.I))
        if cited_clauses and (not recorded_clauses or any(not any(
                cited == section or cited.startswith(section + ".") for section in recorded_clauses)
                for cited in cited_clauses)):
            continue
        if not any(isinstance(source, dict) and source.get("chunkId") == handle
                and source.get("body") == body
                and source.get("sha256") == hashlib.sha256(body.encode()).hexdigest()
                and source.get("source_url") == url
                and source.get("pdf_sha256") == record.get("pdf_sha256")
                and source.get("spec_id") == record.get("spec_id")
                and source.get("locator") == record.get("locator") for source in sources):
            continue
        path, digest = record.get("pdf_path"), record.get("pdf_sha256")
        if not isinstance(path, str) or not isinstance(digest, str):
            continue
        try:
            actual_size = (PROJECT_ROOT / path).lstat().st_size
            if any(type(record[field]) is not int or record[field] != actual_size
                   for field in ("pdf_n_bytes", "pdf_bytes", "n_bytes") if field in record):
                continue
            key = (path, digest, actual_size)
            if key not in cache:
                raw = _bound_artifact_bytes({"path": path, "sha256": digest, "bytes": actual_size})
                from pypdf import PdfReader
                cache[key] = PdfReader(io.BytesIO(raw), strict=True) if raw and raw.startswith(b"%PDF-") else None
            pdf = cache[key]
            if pdf is None or ("pdf_pages" in record and (type(record["pdf_pages"]) is not int or record["pdf_pages"] != len(pdf.pages))):
                continue
            # These older consumed excerpts mark page transitions in the retained
            # body. The initial excerpt, when present, belongs to the preceding page.
            markers = list(re.finditer(r"--- PDF page (\d+) ---", body))
            pages = set()
            for index, marker in enumerate(markers):
                end = markers[index + 1].start() if index + 1 < len(markers) else len(body)
                if _quote_in_body(span, body[marker.end():end]):
                    pages.add(int(marker[1]))
            if markers and _quote_in_body(span, body[:markers[0].start()]):
                pages.add(int(markers[0][1]) - 1)
            disclosed_pages = {int(number) for number in re.findall(r"\bPDF\s*p(?:age)?\.?\s*(\d+)\b", context, re.I)}
            if disclosed_pages:
                pages &= disclosed_pages
            if "pdf_page_one_based" in record:
                selected = record["pdf_page_one_based"]
                if type(selected) is not int:
                    continue
                pages &= {selected}
            for page in sorted(pages):
                if not 1 <= page <= len(pdf.pages):
                    continue
                text_key = (key, page)
                if text_key not in cache:
                    cache[text_key] = pdf.pages[page - 1].extract_text()
                actual = cache[text_key]
                if (isinstance(actual, str)
                        and document in {item[1] for item in _designations_in(actual)}
                        and re.search(r"\bV" + re.escape(edition) + r"\b", actual, re.I)
                        and _quote_in_body(span, actual)):
                    return True
        except Exception:
            continue
    return False


def _verified_pdf_quote(span: str, context: str, retrieval_log: dict,
                        answer_path, cache: dict) -> bool:
    """Verify a disclosed official PDF quote against the actual, hash-bound page.

    A corpus can coincidentally contain the same sentence. That does not change the
    explicitly cited source. This path certifies only the selected page text, and
    requires the receipt, document, edition and page to agree in one source object.
    """
    if answer_path is None or not isinstance(retrieval_log, dict):
        return False
    identity = retrieval_log.get("case_identity")
    if not isinstance(identity, dict) or retrieval_log.get("case") != Path(answer_path).parent.name:
        return False
    question_name = identity.get("question_ref")
    if not isinstance(question_name, str) or Path(question_name).name != question_name:
        return False
    question = Path(answer_path).parent / question_name
    try:
        if question.is_symlink() or hashlib.sha256(question.read_bytes()).hexdigest() != identity.get("question_sha256"):
            return False
    except OSError:
        return False
    records = retrieval_log.get("web_verification")
    if not isinstance(records, list):
        return False
    for disclosure in _WEB_DISCLOSURE_RE.finditer(context):
        inner = disclosure.group(1)
        handles = set(_ARTIFACT_HANDLE_RE.findall(inner))
        documents = _web_doc_ids_in(inner) | {item[1] for item in _designations_in(inner)}
        pages = {int(number) for number in re.findall(r"\bPDF\s*p(?:age)?\.?\s*(\d+)\b", inner, re.I)}
        editions = set(re.findall(r"\bV(\d+\.\d+\.\d+)\b", inner, re.I))
        if len(handles) != 1 or len(documents) != 1 or len(editions) != 1 or not pages:
            continue
        for record in records:
            if not isinstance(record, dict):
                continue
            handle = record.get("artifact_handle", record.get("artifact"))
            source = record.get("source_url")
            if not isinstance(handle, str) or not isinstance(source, str):
                continue
            url = re.fullmatch(r"https://www\.etsi\.org/deliver/etsi_(?:ts|tr)/[^?#]+/(?:ts|tr)_1(\d{2})(\d{3})(\d{2})?v(\d{2})(\d{2})(\d{2})p\.pdf", source, re.I)
            if (handle not in handles or not url or source not in _receipt_bindings(retrieval_log).get(handle, set())
                    or record.get("http_status") != 200 or record.get("content_type") != "application/pdf"
                    or record.get("whole_pdf_download_hashed") is not True
                    or _completed_receipt_time(record.get("retrieved_at")) is None):
                continue
            series, number, part, major, minor, patch = url.groups()
            document = f"{series}.{number}" + (f"-{int(part)}" if part else "")
            edition = f"{int(major)}.{int(minor)}.{int(patch)}"
            if (record.get("spec_id") != document or document not in documents or edition not in editions
                    or not re.search(r"\bV" + re.escape(edition) + r"\b", str(record.get("edition", "")), re.I)):
                continue
            reference = {"path": record.get("current_local_path"), "sha256": record.get("sha256"), "bytes": record.get("n_bytes")}
            if (not isinstance(reference["path"], str) or not isinstance(reference["sha256"], str)
                    or type(reference["bytes"]) is not int):
                continue
            key = (reference["path"], reference["sha256"], reference["bytes"])
            if key not in cache:
                raw = _bound_artifact_bytes(reference)
                try:
                    from pypdf import PdfReader
                    pdf = PdfReader(io.BytesIO(raw), strict=True) if raw is not None and raw.startswith(b"%PDF-") else None
                    cache[key] = pdf
                except Exception:
                    cache[key] = None
            pdf = cache[key]
            selected = record.get("selected_complete_pages")
            if (pdf is None or type(record.get("pdf_pages")) is not int
                    or len(pdf.pages) != record["pdf_pages"] or not isinstance(selected, list)):
                continue
            for page in selected:
                if not isinstance(page, dict):
                    continue
                index, text = page.get("pdf_page_one_based"), page.get("text")
                if type(index) is not int or index not in pages or not 1 <= index <= len(pdf.pages) or not isinstance(text, str):
                    continue
                if hashlib.sha256(text.encode()).hexdigest() != page.get("sha256"):
                    continue
                try:
                    actual = pdf.pages[index - 1].extract_text()
                except Exception:
                    continue
                if (actual != text or document not in {item[1] for item in _designations_in(actual)}
                        or not re.search(r"\bV" + re.escape(edition) + r"\b", actual, re.I)):
                    continue
                if _quote_in_body(span, actual):
                    return True
                # A PDF text operator can split one printed word into multiple runs.
                # Reflow the same verified page by glyph geometry; do not erase word
                # boundaries in either the quote or the stored plain-text receipt.
                try:
                    from pypdf import PdfWriter
                    layout_writer = PdfWriter(clone_from=pdf)
                    layout_page = layout_writer.pages[index - 1]
                    if layout_page.rotation:
                        layout_page.transfer_rotation_to_content()
                    layout = layout_page.extract_text(extraction_mode="layout")
                    if _quote_in_body(span, layout):
                        return True
                except Exception:
                    continue
    return False


def _chunk_full_bodies(retrieval_log: dict | None) -> dict:
    """chunkId별로 관측된 가장 긴 단일 본문 문자열을 반환한다.

    verbatim, body, text, content, asn1, text_head를 재귀적으로 읽는다.
    문자열을 연결하지 않으며 최장 관측이 전체 원문임을 보장하지 않는다."""
    best: dict = {}

    def walk(o):
        if isinstance(o, dict):
            cid = o.get("chunkId")
            if isinstance(cid, str) and cid:
                for k in ("verbatim", "body", "text", "content", "asn1", "text_head"):
                    v = o.get(k)
                    if isinstance(v, str) and len(v) > len(best.get(cid, "")):
                        best[cid] = v
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)

    walk(retrieval_log or {})
    return best


def _sibling_trail_text(answer_path) -> str | None:
    """Read the `_audit_trail.md` that ships with a primary answer, or None."""
    p = Path(answer_path)
    sib = p.with_name(p.stem + "_audit_trail" + p.suffix)
    try:
        return sib.read_text(encoding="utf-8")
    except OSError:
        return None


# Title-shaped metadata keys. A retrieved artifact's own NAME lives under one of these in
# every log shape seen (case_004 alone: `name` 83, `sectionTitle` 43, `title` 29), so the
# set is read off key SHAPE, never off a case's values.
_TITLE_KEY_RE = re.compile(r'(?:^|_|[a-z0-9])(title|name|heading|subject|label)s?$',
                           re.IGNORECASE)


def _retrieval_title_strings(retrieval_log: dict | None) -> list:
    """Canonicalised title-shaped metadata values the retrieval_log itself carries.

    Quoting a document's TITLE is a REFERENCE to an artifact the pipeline retrieved, not an
    assertion about what a clause says — and a chunk body has no obligation to repeat its
    own title, so demanding one appear inside a body reports a provenance violation for a
    correctly-attributed citation. The complementary duty still holds from the other side:
    a ledger's verbatim span must come from a body, never from this metadata.
    """
    out: list = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if (isinstance(k, str) and isinstance(v, str) and v.strip()
                        and _TITLE_KEY_RE.search(k)):
                    out.append(_canon_span(v))
                else:
                    walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)

    walk(retrieval_log or {})
    return [t for t in out if t]


def check_answer_quote_provenance(text: str, retrieval_log: dict | None = None,
                                  trail_text: str | None = None, answer_path=None) -> dict:
    """R47 — 답변 인용을 출처 본문과 원장의 근거 행에 대조한다.

    저장된 단일 관측 본문과 필요 시 같은 chunkId의 라이브 본문에서 인용을 찾는다.
    직접 근거 행의 span·ID와도 대조하며, 명시한 공식 PDF는 해당 파일·페이지와
    같은 case의 조회 기록을 검증하는 별도 경로로 인정한다. 제목·웹 인용 예외도 적용한다.
    본문 보존·접근 상태가 불충분하면 unknown 또는 note로 표시한다.
    비교 실패만으로 인용의 작성·수정 경위나 corpus 전체의 부재를 확정하지 않는다."""
    rule = "R47 (QUOTE-PROVENANCE: primary verbatim ↔ retrieved body ↔ ledger row)"
    if not retrieval_log:
        return {"rule": rule + " — n/a (no retrieval_log supplied)", "passed": True, "violations": []}

    spans = _answer_quote_spans(text)
    if not spans:
        return {"rule": rule, "passed": True, "violations": []}

    bodies = _retrieval_body_observations(retrieval_log)
    corpus = [body for observations in bodies.values() for body in observations]
    coll_map = _chunk_collection_map(retrieval_log)

    live_cache = {}
    def live_body(cid):
        if cid not in live_cache:
            live_cache[cid] = _qdrant_fullbody(cid, coll_map.get(cid))
        return live_cache[cid]

    def body_hit(sp: str) -> str:
        """인용을 저장 본문과 같은 ID의 라이브 본문에서 찾아 상태를 반환한다.

        저장 본문 일치면 stored, 라이브 일치면 live다. 둘 다 없고 조회 불가 ID가
        하나라도 있으면 unreachable, 모든 조회가 완료됐으면 absent다."""
        for cid, observations in bodies.items():
            if any(_quote_in_body(sp, b, asn1=_is_asn1_chunk(cid, coll_map)) for b in observations):
                return "stored"
        blind = False
        for cid in bodies:
            full = live_body(cid)
            if full is None:
                blind = True
                continue
            if _quote_in_body(sp, full, asn1=_is_asn1_chunk(cid, coll_map)):
                return "live"
        return "unreachable" if blind else "absent"

    if not corpus:
        return {"rule": rule, "passed": True, "violations": [],
                "unknown": (f"retrieval_log preserves no chunk body ({len(spans)} quoted span(s) "
                            "unjudgeable) — body-less log (schema_version<2 / no bodies_ref). "
                            "Regenerate the log with a body writer to make this decidable.")}
    titles = _retrieval_title_strings(retrieval_log)
    preserved = {cid for cid, observations in bodies.items() if any(b.strip() for b in observations)}

    ledger_rows = []          # (span cell, [chunkIds the row binds it to])
    external_pdf_rows = []
    if trail_text:
        for row in _claim_grounding_ledger_rows(trail_text):
            if row[-1].strip().lower() == "external-normative":
                external_pdf_rows.append(row)
            if not (_ledger_status_is_direct(row[-1]) or _external_ledger_body_binding(row, retrieval_log, bodies)):
                continue
            cell = _clean_cell(row[2]) if len(row) > 2 else ""
            cids = (_LEDGER_CHUNKID_RE.findall(_clean_cell(row[1]))
                    if len(row) > 1 else [])
            ledger_rows.append((cell, cids))
    pdf_cache = {}

    off_pipeline, unledgered, unjudgeable = [], [], []
    truncated, unreachable = [], []
    for sp, ctx in spans:
        c = _canon_span(sp)
        def matches_ledger(cell):
            if _QUOTE_ELISION_RE.search(sp):
                # A row with only the first fragment cannot bind the entire quote.
                return _quote_in_body(sp, cell)
            canonical = _canon_span(cell)
            return canonical and (canonical in c or c in canonical)

        if (_verified_pdf_quote(sp, ctx, retrieval_log, answer_path, pdf_cache)
                or any(_verified_external_pdf_ledger_quote(sp, ctx, row, retrieval_log, bodies, pdf_cache)
                       for row in external_pdf_rows)):
            continue
        where = body_hit(sp)
        if where == "live":
            # live 본문만으로 확인된 항목을 별도로 센다.

            truncated.append(sp[:120])
        if where != "stored" and where != "live":
            # 같은 웹 본문의 허용 예외를 처리한다.

            if _web_quote_receipt_matches(sp, ctx, retrieval_log):
                continue
            # A quoted TITLE is a reference to a retrieved artifact, not a clause verbatim.
            # One-directional on purpose: the quote must sit INSIDE a title the log carries.
            # The reverse (a title occurring inside a longer quoted sentence) is still a
            # body claim, and still has to trace to a body.
            if any(c == t or c in t for t in titles):
                continue
            # The ledger attributes this quote to a chunk whose body this log never
            # preserved: "absent from every body" would then be a fact about the LOG, not
            # about the answer. Count it, name it, judge nothing.
            src = [cid for cell, cids in ledger_rows
                   if matches_ledger(cell) for cid in cids]
            if src and not any(cid in preserved for cid in src):
                unjudgeable.append((sp[:120], src[0]))
                continue
            if where == "unreachable":
                unreachable.append(sp[:120])
                continue
            off_pipeline.append(sp[:120]); continue
        bound = any(
            matches_ledger(cell) and any(
                any(_quote_in_body(sp, body, asn1=_is_asn1_chunk(cid, coll_map))
                    for body in bodies.get(cid, []))
                or _quote_in_body(sp, live_body(cid) or "",
                                 asn1=_is_asn1_chunk(cid, coll_map))
                for cid in cids if cid in bodies)
            for cell, cids in ledger_rows)
        if not bound:
            unledgered.append(sp[:120])

    violations = []
    for sp in off_pipeline[:6]:
        # 현재 관측 본문의 불일치를 보고한다. 코퍼스 전체 부재나 작성 원인은 확정하지 않는다.

        violations.append(
            "R47(a): primary carries a verbatim that exists in NO retrieved chunk body — "
            "nothing this answer recorded reading can show it, so the receipt does not "
            f"trace: …{sp}…")
    if unledgered and trail_text is None:
        violations.append(
            "R47(b): sibling `_audit_trail.md` not found — a pipeline answer ships its "
            "Claim-Grounding Ledger with it; without the trail no quote can be bound.")
    else:
        for sp in unledgered[:6]:
            violations.append(
                "R47(b): primary verbatim has NO matching Claim-Grounding Ledger row. "
                f"Bind its own chunk and span through retrieval and regeneration: …{sp}…")
    res = {"rule": rule, "passed": len(violations) == 0, "violations": violations}
    notes = []
    if truncated:
        res["log_truncation_spans"] = len(truncated)
        notes.append(
            f"{len(truncated)} verbatim cleared only against the LIVE corpus body — for the "
            "chunk that carries them this retrieval_log stored a truncated head. The quote's "
            "provenance holds; the log's record of it does not, and a receipt that cannot "
            f"show what the answer read is not replayable from the artifact: …{truncated[0]}…")
    if unreachable:
        res["corpus_unreachable_spans"] = len(unreachable)
        notes.append(
            f"{len(unreachable)} quoted span(s) 판정 불가 — absent from every STORED body and the "
            "live corpus could not be reached to re-read the authoritative one. Absence from a "
            "truncated preview is a fact about the log, not about the answer.")
    if unjudgeable:
        notes.append(
            f"{len(unjudgeable)} quoted span(s) 판정 불가 — the ledger binds them to a chunk "
            f"whose body this log did not preserve (e.g. `{unjudgeable[0][1]}`): "
            f"…{unjudgeable[0][0]}…")
    if notes:
        note = " | ".join(notes)
        res["note"] = note
        if not violations and (unjudgeable or unreachable):
            res["unknown"] = note
    return res


def check_fetched_body_consumption(text: str, retrieval_log: dict | None = None,
                                   trail_text: str | None = None) -> dict:
    """R48 — 직접 근거 행의 규범 문장 표지가 답변·trail에 기록됐는지 검사한다.

    직접 상태의 chunkId마다 최장 단일 관측 본문을 문장으로 나눈다.
    길이·규범 서법 기준을 충족한 문장의 앞부분을 정규화해 답변+trail에서 찾는다.
    누락된 문장이 있으면 본문 소비 원장 안의 같은 chunkId 줄에서 _discharge를
    충족하는 사유를 요구한다. 보존 본문이 없으면 unknown 또는 note로 별도 표시한다.
    문장의 의미상 사용 여부나 제외 사유의 타당성을 직접 판정하지 않는다."""
    rule = "R48 (UNCONSUMED-DECISIVE: 적재 body's normative sentences mined or dispositioned)"
    if not retrieval_log or trail_text is None:
        return {"rule": rule + " — n/a (needs retrieval_log + sibling trail)",
                "passed": True, "violations": []}

    rows = _claim_grounding_ledger_rows(trail_text)
    if not rows:
        return {"rule": rule + " — n/a (no ledger rows)", "passed": True, "violations": []}

    loaded = set()
    for row in rows:
        status = _clean_cell(row[3]) if len(row) > 3 else ""
        if not _ledger_status_is_direct(status):
            continue
        for cid in _LEDGER_CHUNKID_RE.findall(_clean_cell(row[1])):
            loaded.add(cid)

    bodies = _chunk_full_bodies(retrieval_log)
    consumed = _canon_span(text + "\n" + trail_text)
    acct_block = _slice_heading_block(trail_text, _CONSUMPTION_MARKERS)

    unmined, unpreserved = [], []
    for cid in sorted(loaded):
        body = bodies.get(cid)
        if not body:
            # 본문을 확인할 수 없으면 unknown으로 처리한다.

            unpreserved.append(cid)
            continue
        misses = []
        for s in re.split(r'(?<=[.;:])\s+', body):
            s = s.strip()
            if len(s) < _NORMATIVE_SENTENCE_FLOOR or not _NORMATIVE_MODAL.search(s):
                continue
            if _canon_span(s)[:_NORMATIVE_SENTENCE_FLOOR] in consumed:
                continue
            misses.append(s)
        if not misses:
            continue
        # 해제 사유가 있는 ID 행을 확인한다.

        row_line = next((ln for ln in acct_block.split("\n")
                         if cid in ln and _discharge(ln, cid, scope="block-local")), None)
        if row_line is None:
            unmined.append((cid, len(misses), misses[0][:110]))

    violations = []
    for cid, n, sample in unmined[:8]:
        violations.append(
            f"R48: `{cid}` is ledgered 적재 but {n} normative sentence(s) of its retrieved body "
            "are neither consumed by the artifacts nor dispositioned in the body-consumption "
            f"ledger — fetched-and-skimmed reads identical to grounded. First unmined: …{sample}…")
    if unmined and not acct_block:
        violations.append(
            "R48: trail carries no `## 회수 본문 소비 원장` — a 적재 claim obliges an accounting "
            "of what in that body was read and what was set aside, with the reason.")
    res = {"rule": rule, "passed": len(violations) == 0, "violations": violations}
    if unpreserved:
        note = (f"{len(unpreserved)}/{len(loaded)} ledgered-적재 chunk(s) 판정 불가 — this "
                f"retrieval_log preserved no body for them (e.g. `{unpreserved[0]}`), so "
                "consumption cannot be checked. Regenerate the log with a body writer "
                "(schema_version 2 / bodies_ref) to make them decidable.")
        res["note"] = note
        if not violations:
            res["unknown"] = note
    return res


# =============================================================================
# retrieval_log body preservation — the artifact side of R47/R48
# -----------------------------------------------------------------------------
# sidecar 스키마·필드를 확인한다. read_bytes로 전체 읽고 해시·길이는 제공된 경우 대조한다.

# =============================================================================
_LOG_SCHEMA_BODIES = 2          # schema_version from which body preservation is mandatory
_BODIES_SIDECAR_SUFFIX = "_bodies.jsonl"


def _log_schema_version(retrieval_log: dict | None) -> int:
    raw = (retrieval_log or {}).get("schema_version", 0)
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def _bodies_ref(retrieval_log: dict | None) -> str:
    fcr = (retrieval_log or {}).get("full_chunk_reads")
    if isinstance(fcr, dict) and isinstance(fcr.get("bodies_ref"), str):
        return fcr["bodies_ref"]
    ref = (retrieval_log or {}).get("bodies_ref")
    return ref if isinstance(ref, str) else ""


_LOG_SCHEMA_WEB_RECEIPTS = 3    # 구조화된 웹 조회 기록 지원을 선언하는 최소 로그 스키마 버전


def _web_receipts_declared(retrieval_log: dict | None) -> bool:
    """로그가 구조화된 웹 조회 기록을 지원한다고 명시했는지 반환한다.

    schema_version이 _LOG_SCHEMA_WEB_RECEIPTS 이상이거나
    web_verification_declared가 True일 때만 True다. web_verification 키의 존재와
    본문 보존 스키마 선언만으로는 웹 조회 기록 지원을 판정하지 않는다."""
    if not isinstance(retrieval_log, dict):
        return False
    if _log_schema_version(retrieval_log) >= _LOG_SCHEMA_WEB_RECEIPTS:
        return True
    return retrieval_log.get("web_verification_declared") is True


def _read_bodies_sidecar(retrieval_log: dict | None, log_path) -> tuple:
    """JSONL sidecar를 읽어 (본문 맵, 파일 SHA256, 오류, 손상 ID 목록)을 반환한다.

    파일 전체를 read_bytes로 읽은 뒤 UTF-8·JSONL을 해석한다. 중복 chunkId나
    구문 오류는 오류로 반환한다. sha256 선언이 있으면 본문 해시를 대조하고,
    normalization=none이며 char_len이 정수이면 길이도 대조해 불일치 레코드를 제외한다.
    .jsonl 확장자는 retrieval_log*.json 자동 선택 대상과 구별하기 위해 사용한다."""
    ref = _bodies_ref(retrieval_log)
    if not ref or log_path is None:
        return {}, "", None, []
    p = Path(log_path).parent / ref
    if not p.exists():
        return {}, "", f"sidecar declared but absent: {ref}", []
    try:
        raw = p.read_bytes()
    except OSError as e:
        return {}, "", f"sidecar unreadable ({ref}): {e}", []
    digest = hashlib.sha256(raw).hexdigest()
    out: dict = {}
    corrupt: list = []
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        return {}, digest, f"sidecar is not UTF-8 ({ref})", []
    seen = set()
    for i, line in enumerate(decoded.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            return out, digest, f"sidecar line {i} is not JSON ({ref})", corrupt
        if not isinstance(rec, dict):
            return out, digest, f"sidecar line {i} is not an object ({ref})", corrupt
        cid = rec.get("chunkId")
        body = rec.get("verbatim")
        if not (isinstance(cid, str) and isinstance(body, str) and body):
            continue
        if cid in seen:
            out.pop(cid, None)
            return out, digest, f"sidecar line {i} has duplicate chunkId {cid!r} ({ref})", corrupt
        seen.add(cid)
        want = rec.get("sha256")
        if isinstance(want, str) and want:
            got = hashlib.sha256(body.encode("utf-8")).hexdigest()
            if got != want:
                corrupt.append(f"{cid} (sha256 {want[:12]}… ≠ body {got[:12]}…)")
                continue
        if rec.get("normalization") == "none" and isinstance(rec.get("char_len"), int) \
                and rec["char_len"] != len(body):
            corrupt.append(f"{cid} (char_len {rec['char_len']} ≠ len(verbatim) {len(body)})")
            continue
        out[cid] = body
    return out, digest, None, corrupt


def _splice_bodies(retrieval_log: dict | None, log_path) -> tuple:
    """Put sidecar bodies back on the `full_chunk_reads` records, IN MEMORY.

    Every collector already reads `verbatim` off a chunk record, so restoring the field is
    the whole integration — no collector, no gate and no on-disk log is touched. Returns
    `(n_spliced, sidecar_sha256, error)`.
    """
    bodies, digest, err, _corrupt = _read_bodies_sidecar(retrieval_log, log_path)
    if not bodies:
        return 0, digest, err
    fcr = (retrieval_log or {}).get("full_chunk_reads")
    records = fcr.get("records") if isinstance(fcr, dict) else None
    n = 0
    if isinstance(records, list):
        for rec in records:
            if not isinstance(rec, dict):
                continue
            body = bodies.get(rec.get("chunkId"))
            if body and not rec.get("verbatim"):
                rec["verbatim"] = body
                n += 1
    return n, digest, err


def check_retrieval_log_body_integrity(retrieval_log: dict | None = None,
                                       log_path=None) -> dict:
    """R51 — a log that DECLARES preserved bodies must actually carry them, hash-bound.

    Legacy logs (schema_version < 2, no bodies_ref) are reported 판정 불가 rather than
    failed: body preservation postdates them. Everything from schema 2 on is judged.
    """
    rule = "R51 (BODY-INTEGRITY: retrieval_log bodies preserved and hash-bound)"
    if not retrieval_log:
        return {"rule": rule + " — n/a (no retrieval_log supplied)",
                "passed": True, "violations": []}
    ver = _log_schema_version(retrieval_log)
    ref = _bodies_ref(retrieval_log)
    if ver < _LOG_SCHEMA_BODIES and not ref:
        return {"rule": rule, "passed": True, "violations": [],
                "unknown": (f"log carries no schema_version ≥ {_LOG_SCHEMA_BODIES} and no "
                            "bodies_ref — body preservation postdates this artifact, so "
                            "there is nothing here to verify (regenerate to make R47/R48 "
                            "decidable).")}

    violations = []
    fcr = retrieval_log.get("full_chunk_reads")
    fcr = fcr if isinstance(fcr, dict) else {}
    if not ref:
        violations.append(
            f"R51: log declares schema_version {ver} (≥{_LOG_SCHEMA_BODIES}) but carries no "
            "`bodies_ref` — a writer that claims the body-preserving schema must emit the "
            "sidecar; without it R47/R48 silently degrade to 판정 불가.")
    bodies, digest, err, corrupt = _read_bodies_sidecar(retrieval_log, log_path)
    if err:
        violations.append(f"R51: {err} — the ledger points at a body file that cannot be read.")
    if corrupt:
        violations.append(
            f"R51: {len(corrupt)} sidecar record(s) fail their own integrity declaration "
            f"(e.g. {corrupt[0]}) — the body no longer matches the hash/length written with "
            "it, so quoting it proves nothing.")
    declared_hash = fcr.get("bodies_sha256") or retrieval_log.get("bodies_sha256")
    if ref and not err:
        if not declared_hash:
            violations.append(
                "R51: `bodies_ref` present but no `bodies_sha256` — nothing binds the ledger "
                "to the body file, so either can be edited without the other noticing.")
        elif declared_hash != digest:
            violations.append(
                f"R51: bodies_sha256 mismatch (log {str(declared_hash)[:16]}… vs file "
                f"{digest[:16]}…) — ledger and body file have drifted apart.")
    recs = fcr.get("records")
    n_actual = len(recs) if isinstance(recs, list) else None
    n_declared = fcr.get("n_records")
    # The header and the list are two statements of the same count; when they disagree the
    # log is already wrong about itself, whichever one a later reader happens to trust.
    if isinstance(n_actual, int) and isinstance(n_declared, int) and n_actual != n_declared:
        violations.append(
            f"R51: ledger declares n_records {n_declared} but carries {n_actual} record(s) "
            "— the count and the list disagree.")
    n_records = n_actual if isinstance(n_actual, int) else n_declared
    n_bodies, n_missing = fcr.get("n_bodies"), fcr.get("n_missing")
    if isinstance(n_records, int) and isinstance(n_bodies, int) and isinstance(n_missing, int):
        if n_bodies + n_missing != n_records:
            violations.append(
                f"R51: body accounting does not close — n_bodies {n_bodies} + n_missing "
                f"{n_missing} ≠ n_records {n_records}. Every fetched chunk is either "
                "preserved or explicitly missing; a third state hides a drop.")
    # corrupt records are counted here as present-but-rejected, so a hash failure is
    # reported once (above) instead of also masquerading as a missing record.
    if ref and not err and isinstance(n_bodies, int) and len(bodies) + len(corrupt) != n_bodies:
        violations.append(
            f"R51: sidecar carries {len(bodies) + len(corrupt)} body record(s) but the ledger "
            f"declares n_bodies {n_bodies}.")
    return {"rule": rule, "passed": len(violations) == 0, "violations": violations}


# =============================================================================
# R56 / §0.6 — [web: …] 인용과 같은 문서의 웹 조회 기록 대조 (BLOCKING)
# -----------------------------------------------------------------------------
# 핸들 검사와 별도로 인용한 문서 식별자를 대조한다. 같은 객체에 문서 식별자·위치·조회 URL을
# 기록해야 해당 문서의 조회 근거로 인정한다. 인용 표기의 위치 정보 유무는 검사 발동 조건이 아니다.
# 구조화된 웹 조회 기록 지원 선언이 없는 기존 로그는 unknown으로 반환한다.
# 이 경우 기록 미지원과 실제 조회 기록 누락을 구분할 수 없기 때문이다.
# =============================================================================

_EXTNORM_ID_PREFIX_RE = re.compile(r"^(?:3gpp|etsi)\s+")
_EXTNORM_TSTR_RE = re.compile(r"^t[sr]\s+(\d{2,3})[\s.](\d{2,3})$")
# 회수 *본문*을 담는 필드 이름들. 본문 안의 문서 번호는 그 문서가 언급한 다른 문서이지
# 해당 조회 기록이 직접 지목한 문서는 아니다(mention ≠ definition).
_RECEIPT_BODY_KEYS = ("verbatim", "body", "text", "quote", "excerpt", "snippet", "content")
_RECEIPT_LOCATOR_KEYS = ("locator", "clause", "section", "table", "anchor")


def _norm_web_doc_id(raw: str) -> str:
    """발행기관 접두·공백·대소문자를 정리한 문서 식별자를 반환한다.

    파트 번호는 유지해 서로 다른 문서 파트를 구분한다."""
    s = re.sub(r"\s+", " ", (raw or "").strip().lower())
    s = _EXTNORM_ID_PREFIX_RE.sub("", s)
    m = _EXTNORM_TSTR_RE.match(s)
    if m:
        return f"{m.group(1)}.{m.group(2)}"
    return s


def _web_doc_ids_in(blob: str) -> set:
    """문자열이 지목하는 문서 식별자 집합(3GPP 숫자형 + 인정 표준체 표기형)."""
    blob = blob or ""
    # 외부 배포처 지정번호는 문서 id 가 아니라 배포본 번호이고, 그 정합은 이미 발급조건
    # 검사(_designations_in)의 관할이다. 여기서 문서 id 로도 세면 같은 표기가 두 게이트에
    # 서로 다른 키로 잡혀, 배포본으로 회수한 정직한 본문이 한쪽에서 반드시 떨어진다.
    skip = [m.span() for m in _EXT_DESIGNATION_RE.finditer(blob)]

    def shadowed(span) -> bool:
        return any(span[0] < end and start < span[1] for start, end in skip)

    ids = {_norm_web_doc_id(m.group(0)) for m in _EXTNORM_SPECID_RE.finditer(blob)
           if not shadowed(m.span())}
    for m in _SPEC_NUMBER_SHAPE_RE.finditer(blob):
        if shadowed(m.span()):
            continue
        series, number, part = m.group(1), m.group(2), m.group(3)
        ids.add(f"{series}.{number}" + (f"-{part}" if part else ""))
    # 두 정규식이 같은 문자열에서 파트 포함 ID와 파트 없는 ID를 추출할 수 있다.
    # 이때 파트 포함 ID만 남겨 같은 인용에 별개 문서의 조회 기록을 요구하지 않도록 한다.
    return {i for i in ids if not any(o != i and o.startswith(i + "-") for o in ids)}


def _disclosure_doc_ids(text: str) -> list:
    """문서 ID를 포함한 [web: …] 표기를 (표기 내용, ID 집합) 목록으로 반환한다.

    _web_doc_ids_in에서 인식한 문서 ID가 있으면 포함하며, 인용 표기의 위치 정보 유무는
    포함 조건으로 사용하지 않는다. 조회 기록 쪽의 위치 정보는 별도 검사한다."""
    out = []
    for m in _WEB_DISCLOSURE_RE.finditer(text or ""):
        inner = m.group(1)
        ids = _web_doc_ids_in(inner)
        if ids:
            out.append((inner.strip(), ids))
    return out


def _bound_receipt_doc_ids(retrieval_log) -> set:
    """문서 식별자·위치·조회 URL을 함께 기록한 객체의 문서 ID 집합을 반환한다.

    인접한 다른 객체의 URL이나 원문에서 언급한 다른 문서 번호는 사용하지 않는다."""
    out = set()

    for record, _, urls in _receipt_records(retrieval_log):
        subject = " ".join(value for key, value in record.items()
                           if key in _RECEIPT_IDENTITY_KEYS and isinstance(value, str))
        has_loc = bool(_EXTNORM_LOCATOR_RE.search(subject)) or any(
            isinstance(key, str) and isinstance(value, str) and value.strip()
            and any(token in key.lower() for token in _RECEIPT_LOCATOR_KEYS)
            for key, value in record.items())
        if has_loc:
            out.update(_receipt_subject_ids(record, urls, _web_doc_ids_in))
    return out


def check_web_receipt_binding(text: str, retrieval_log: dict | None = None) -> dict:
    """R56 — [web: …] 인용마다 같은 문서의 웹 조회 기록이 있는지 검사한다.

    로그가 구조화된 웹 조회 기록 지원을 선언했을 때 누락을 위반으로 기록한다.
    지원 선언이 없으면 unknown, 문서를 지목한 인용이 없으면 검사 대상 없음이다."""
    rule = "R56 (WEB-RECEIPT-BINDING: `[web: …]` 회수 주장 ↔ 같은 문서의 웹 조회 기록)"
    claims = _disclosure_doc_ids(text or "")
    if not claims:
        return {"rule": rule + " — n/a (회수 주장 마킹 없음)",
                "passed": True, "violations": []}
    if not _web_receipts_declared(retrieval_log):
        return {"rule": rule, "passed": True, "violations": [],
                "unknown": (f"retrieval_log 이 구조화된 웹 조회 기록 지원을 선언하지 않음"
                            f"(schema_version ≥ {_LOG_SCHEMA_WEB_RECEIPTS} 도 "
                            "web_verification_declared 도 없음) — 조회 기록 부재가 writer "
                            "세대의 한계인지 실제 누락인지를 로그만으로 가를 수 없다"
                            "(재생성하면 판정 가능해진다).")}
    bound = _bound_receipt_doc_ids(retrieval_log)
    violations = []
    for inner, ids in claims:
        missing = sorted(i for i in ids if i not in bound)
        if missing:
            shown = inner if len(inner) <= 60 else inner[:57] + "…"
            violations.append(
                f"R56: [web: {shown}] — 회수 주장 문서 {', '.join(missing)}에 대한 웹 조회 기록이 "
                "retrieval_log 에 없음(식별자·위치지정·회수 URL 이 한 객체 안에 함께 선 기록 "
                "부재) → corpus 밖 근거가 회수 없이 성립함")
    return {"rule": rule, "passed": len(violations) == 0, "violations": violations}


# =============================================================================
# R49 / doctrine Rule 34 — normative-silence routing (BLOCKING)
# -----------------------------------------------------------------------------
# R49는 규범 부재 진술과 규격·본문·처리 표지를 조합한다.

# =============================================================================
_NORM_SILENCE_RE = re.compile(
    r"규범[^\n]{0,24}(?:침묵|공백)"
    r"|(?:규범|표준|스펙|spec)[^\n]{0,24}본문[^\n]{0,40}"
    r"(?:정하지|규정하지|명시하지|확정하지|결정하지)\s*(?:는\s*)?않"
    r"|(?:규범|표준)[^\n]{0,24}(?:조항|절)[^\n]{0,40}(?:정하지|규정하지|확정하지)\s*(?:는\s*)?않"
    r"|열어\s*두(?:었|고|는)"
    r"|normative\s+silence|(?:normative\s+)?(?:body|text|spec\w*)\s+is\s+silent"
    r"|(?:spec\w*|standard|normative\s+text|clause)[^\n]{0,40}"
    r"does\s+not\s+(?:specify|define|fix|determine|constrain)",
    re.I,
)
# A determination that lives in the deliberation layer: the Rule 32 citation scheme, or
# prose naming a meeting/thread-level conclusion. Structural lexemes only.
_DELIB_DETERMINATION_RE = re.compile(
    r"deliberation="
    r"|(?:회의|의장|숙의|이메일\s*(?:논의|스레드))[^\n]{0,24}(?:결론|합의|정리|확정|노트)"
    r"|chairman(?:'s|’s)?\s+notes?"
    r"|(?:meeting|email\s+thread)[^\n]{0,24}(?:conclusion|agreement)",
    re.I,
)
# …but a clause that DENIES the record is a determination ("…이지 합의문 자체는 아닙니다")
# reports the opposite of trigger ⓑ. Anchored right after the match, short window only.
_DELIB_NEGATION_RE = re.compile(
    r"[^\n]{0,10}(?:아니|아닙|아님|아녜|아냐)"  # 아니다/아닙니다/아님/… 축약형 포함
    r"|[^\n]{0,8}\b(?:is|are|was|were)\s+not\b"
    r"|[^\n]{0,8}\bnot\s+(?:an?\s+)?(?:agreement|conclusion|determination)\b",
    re.I,
)
# Naming the deliberation artifact inside a "we did not follow it to its source" disclosure
# is a statement about retrieval reach, not a claim that Q was determined there. Kept to the
# tracing verb only: absence-of-back-port wording ("…로는 반영되지 않았다") is part of the
# trigger regime (ⓒ) and must keep firing it.
_DELIB_DISCLAIMER_RE = re.compile(
    r"추적하지\s*(?:는\s*)?않|not\s+(?:been\s+)?traced", re.I)
# (b) — the clause must be told WHY it cannot fix Q, in the clause's own terms.
_SILENCE_REASON_RE = re.compile(
    r"위임|상위\s*설정|규율\s*축|축이\s*다르|조건만|값은?\s*(?:비|정하지|주지)"
    r"|범위\s*밖|scope[^\n]{0,20}(?:differ|other)|delegat|leaves?\s+(?:the\s+)?value"
    r"|only\s+(?:the\s+)?condition|configur\w+\s+(?:elsewhere|above)",
    re.I,
)
# (c) — provenance framing vs. normative modality attached to the deliberation record.
_PROVENANCE_FRAMING_RE = re.compile(
    r"경위|정리된|논의(?:됨|되)|숙의|잠정|semi-?official|provenance|came\s+to\s+be", re.I)
_NORMATIVE_MODALITY_RE = re.compile(
    r"규정된다|규정한다|요구한다|의무(?:이다|다)|\bshall\b|\bmust\b|mandat\w+|requires?\b", re.I)
# (e) — a landing sentence that converts the silence back into a normative certainty.
_CONCLUSION_MARKER_RE = re.compile(r"결론|verdict|최종\s*판단|정리하면|conclusion", re.I)
# Partition KINDS (Qdrant collection-name suffixes), not instances.
_CR_PARTITION_TOKEN = "cr_"
# TS·TR 본문을 모은다. ASN.1 구조를 판정하지는 않는다.

_SPEC_BODY_PARTITION_TOKENS = ("ts_section", "tr_section")


def _delib_determination_hit(text: str):
    """숙의 결론 패턴 중 인접 부정·미추적 고지에 제외되지 않는 첫 match를 반환한다.

    없으면 None이다. 실제 합의나 결정의 존재를 로그와 대조하는 검사는 아니다."""
    for m in _DELIB_DETERMINATION_RE.finditer(text or ""):
        if _DELIB_NEGATION_RE.match(text, m.end()):
            continue
        if _DELIB_DISCLAIMER_RE.search(text[m.end():].split("\n", 1)[0]):
            continue
        return m
    return None


def _node_is_score_bearing(node: dict) -> bool:
    """현재 노드에 유한한 score 또는 semantic 계열 method 문자열이 있는지 반환한다."""
    score = node.get("score")
    if _finite_number(score):
        return True
    for key in ("method", "retrieval_method"):
        val = node.get(key)
        if isinstance(val, str) and re.search(r"semantic|embedding|vector\s*similarity", val, re.I):
            return True
    return False


def _score_bearing_partitions(retrieval_log) -> set:
    """score·method 조건을 충족한 노드의 collection 이름 집합을 반환한다.

    부모의 collection을 상속하며 중첩 노드에 collection이 있으면 그 값으로 바꾼다.
    _node_is_score_bearing의 조건을 사용하고 실제 검색 실행은 확인하지 않는다."""
    found = set()

    def walk(node, current):
        if isinstance(node, dict):
            col = node.get("collection")
            cur = col.lower() if isinstance(col, str) and col.strip() else current
            if cur and _node_is_score_bearing(node):
                found.add(cur)
            for v in node.values():
                walk(v, cur)
        elif isinstance(node, list):
            for v in node:
                walk(v, current)

    if retrieval_log:
        walk(retrieval_log, None)
    return found


def check_normative_silence_routing(text: str, retrieval_log: dict | None = None,
                                    trail_text: str = "") -> dict:
    """R49 — 규범상 미정·숙의 결론 표현이 함께 있는 본문과 trail을 검사한다.

    두 trigger 정규식이 일치하면 규격 ID, 미정 사유, 경위 설명 표지를 요구한다.
    숙의 결론과 규범 서법이 같은 줄에 있거나 결론 줄이 규범상 확정을 단정하면 위반이다.
    로그가 있으면 CR·TS/TR 본문 컬렉션 계열의 score/method 기록을 요구하며,
    로그가 없으면 그 검사만 note로 표시한다. trail이 있으면 지정 제목도 요구한다.
    조항의 실제 결정력이나 가장 가까운 규범인지 여부는 직접 판정하지 않는다."""
    RULE = ("R49 (NORMATIVE-SILENCE: 규범 침묵 구간 두 축 병기 라우팅 — 조항 지목·경위 인용·"
            "back-port negative probe; blocking)")
    combined = (text or "") + "\n" + (trail_text or "")
    if not (_NORM_SILENCE_RE.search(combined) and _delib_determination_hit(combined)):
        return _gate_na(RULE + " — n/a (규범-침묵 ∧ 숙의-only 확정 국면 아님)")

    violations, notes = [], []

    # (a) both axes on the table — the normative axis must be NAMED, not gestured at.
    if not _RECOGNIZED_SPECID_RE.search(combined):
        violations.append(
            "R49(a): 규범 침묵을 말하면서 그 수량에 가장 가까운 규범 조항을 하나도 지목하지 않음 — "
            "숙의 축 단독으로 닫는 형태(Rule 32(a) 위반 방향). 두 축 병기가 유일한 통과 경로다.")

    # (b) the clause must be shown to be UNABLE to fix Q, in clause language.
    if not _SILENCE_REASON_RE.search(combined):
        violations.append(
            "R49(b): 지목한 조항이 왜 그 수량을 결정하지 못하는지가 조항 문언으로 진술되지 않음 "
            "(규율 축이 다름 · 값을 상위 설정에 위임 · 조건만 주고 값은 비움 등). 침묵은 부재가 "
            "아니라 범위의 형태이고, 그 형태를 보여야 독자가 재검증할 수 있다(§0.5).")

    # (c) the deliberation record is provenance (how-it-came-to-be), never a requirement.
    for ln in combined.splitlines():
        if _delib_determination_hit(ln) and _NORMATIVE_MODALITY_RE.search(ln):
            violations.append(
                "R49(c): 숙의 확정이 규범 서법으로 진술됨 — 결정 경위(how-it-came-to-be)가 아니라 "
                f"요구사항(what)으로 격상됐다: “{ln.strip()[:90]}…”")
            break
    if not _PROVENANCE_FRAMING_RE.search(combined):
        violations.append(
            "R49(c): 숙의 확정을 '결정 경위'로 묶는 framing 이 없음 — Rule 32 의 semi-official·잠정 "
            "스킴을 그대로 유지해야 한다.")

    # (d) the back-port-absence claim is an absence claim: it must be receipted, on BOTH
    #     partition families, with score-bearing probes (lexical-only does not discharge).
    if retrieval_log is None:
        notes.append("retrieval_log 미발견 — back-port negative probe 2계열(d) 판정 불가.")
    else:
        cols = _score_bearing_partitions(retrieval_log)
        missing = []
        if not any(_CR_PARTITION_TOKEN in c for c in cols):
            missing.append("변경요청(CR) 계열")
        if not any(t in c for t in _SPEC_BODY_PARTITION_TOKENS for c in cols):
            missing.append("spec 본문")
        if missing:
            violations.append(
                f"R49(d): back-port 부재 주장이 {' · '.join(missing)} 파티션의 score-bearing probe "
                "로 입증되지 않음 — 부재 주장은 주장하는 순간 §0.5a 의 대상이다. lexical filter "
                "단독·MatchText 단독은 불충족(§0.6 semantic probe 요건과 동형).")

    # (e) the landing must not convert the silence back into a normative certainty.
    for ln in combined.splitlines():
        if _CONCLUSION_MARKER_RE.search(ln) and re.search(
                r"규범[^\n]{0,20}(?:요구한다|규정한다|확정한다)"
                r"|normatively\s+(?:specified|fixed|required)", ln, re.I):
            violations.append(
                "R49(e): 착지 서법이 규범-확정형이다 — 최상위 근거가 규범 본문이 아닌 이상 착지는 "
                "“규범이 이렇게 요구한다”가 아니라 “규범은 이 지점을 열어 두었고 현행 "
                f"확정은 숙의 층에만 있다”여야 한다: “{ln.strip()[:90]}…”")
            break

    # The audit-side record of the routing (checked only when the trail was supplied).
    if trail_text and "## Normative-silence routing" not in trail_text:
        violations.append(
            "R49: 트레일에 `## Normative-silence routing` 블록 부재 — Q · 가장 가까운 규범 조항과 "
            "불충분 사유 · 숙의 확정 레코드 · back-port negative probe 2계열을 기록해야 한다.")

    out = _gate_fire(RULE, violations)
    if notes:
        out["note"] = " | ".join(notes)
    return out


# =============================================================================
# R50 / doctrine Rule 35 — generated-artifact immutability (BLOCKING)
# -----------------------------------------------------------------------------
# R50은 본문 바이트 해시를 대조한다. 작성자나 변경 원인은 판정하지 않는다.

#
# A missing `answer_sha256` leaves this check unknown, outside the pass/fail counts.
# A declared-but-mismatched hash with no regeneration record is a failure.
# =============================================================================
_REGEN_RECORD_KEYS = ("regenerations", "regeneration", "regenerated", "regeneration_records")


def _declared_answer_hash(retrieval_log) -> tuple:
    prov = (retrieval_log or {}).get("provenance")
    prov = prov if isinstance(prov, dict) else {}
    return prov.get("answer_sha256"), prov


def _has_regeneration_record(retrieval_log, prov: dict) -> bool:
    """provenance 또는 최상위 항목에 비어 있지 않은 재생성 기록이 있는지 반환한다.

    dict가 비어 있지 않거나 list에 비어 있지 않은 dict·문자열이 있으면 True다.
    재생성 사유·재실행 probe 필드의 존재나 실제 실행은 확인하지 않는다."""
    for holder in (prov, retrieval_log or {}):
        if not isinstance(holder, dict):
            continue
        for k in _REGEN_RECORD_KEYS:
            v = holder.get(k)
            if isinstance(v, list) and any(isinstance(e, (dict, str)) and e for e in v):
                return True
            if isinstance(v, dict) and v:
                return True
    return False


_REGEN_POST_HASH_KEYS = ("answer_sha256_after", "answer_sha256")


def _regen_declared_hashes(retrieval_log, prov: dict) -> set:
    """재생성 레코드에 기록된 재생성 후 답변 해시 집합을 반환한다.

    provenance와 최상위 재생성 레코드에서 _REGEN_POST_HASH_KEYS 값을 수집한다.
    공백을 제거하고 소문자로 통일하며, 값이 없으면 빈 집합을 반환한다."""
    out = set()
    for holder in (prov, retrieval_log or {}):
        if not isinstance(holder, dict):
            continue
        for k in _REGEN_RECORD_KEYS:
            v = holder.get(k)
            recs = v if isinstance(v, list) else ([v] if isinstance(v, dict) else [])
            for rec in recs:
                if not isinstance(rec, dict):
                    continue
                for hk in _REGEN_POST_HASH_KEYS:
                    h = rec.get(hk)
                    if isinstance(h, str) and h.strip():
                        out.add(h.strip().lower())
    return out


def check_answer_hand_patch(answer_path, retrieval_log: dict | None = None) -> dict:
    """R50 / Rule 35 — compare the current answer bytes with recorded SHA256 values.

    Validate any registered evidence workflow first, then compare the file hash with
    provenance.answer_sha256. A match passes. On mismatch, a regeneration record
    passes only when a recorded post-regeneration hash matches the file. Missing
    declared hashes or an unreadable answer produce unknown; unknown results are
    excluded from pass/fail counts. Other mismatches produce a blocking violation.
    """
    RULE = "R50 (HAND-PATCH: 최종 답변의 기록되지 않은 변경 — provenance의 답변 해시 대조; blocking)"
    if isinstance(retrieval_log, dict) and "evidence_workflows" in retrieval_log:
        try:
            sys.path.insert(0, str(PROJECT_ROOT / "scripts/common"))
            from common.evidence_workflow import verify_registered
            verify_registered(retrieval_log["evidence_workflows"], Path(answer_path), root=PROJECT_ROOT)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return _gate_fire(RULE, ["Operational evidence workflow binding failed: " + str(exc)])
    declared, prov = _declared_answer_hash(retrieval_log)
    if not isinstance(declared, str) or not declared.strip():
        # 답변의 선언 해시가 없으면 대조할 수 없으므로 unknown으로 반환한다.
        # 검사를 수행하지 못한 결과를 적용 대상 없음(n/a)이나 통과로 집계하지 않는다.
        return {"rule": RULE, "passed": True, "violations": [],
                "unknown": ("provenance.answer_sha256 미기입 — 최종 답변의 변경 여부를 대조할 "
                            "근거가 없다(재생성 시 해시를 남기면 판정 가능해진다).")}
    try:
        actual = hashlib.sha256(Path(answer_path).read_bytes()).hexdigest()
    except OSError as e:
        return {"rule": RULE, "passed": True, "violations": [],
                "unknown": f"답변 파일을 읽을 수 없어 해시 대조 불가 ({e})."}

    declared = declared.strip().lower()
    if declared == actual:
        return _gate_fire(RULE, [])

    if _has_regeneration_record(retrieval_log, prov):
        # 현재 파일 해시가 재생성 후 해시와 일치할 때만 정당한 재생성으로 인정한다.
        # 재생성 레코드의 존재만 확인하면 이후의 기록 없는 변경도 통과할 수 있다.
        after = _regen_declared_hashes(retrieval_log, prov)
        if actual in after:
            out = _gate_fire(RULE, [])
            out["note"] = (f"해시 불일치(log {declared[:16]}… vs 파일 {actual[:16]}…)이나 재생성 "
                           "레코드가 선언한 재생성 후 해시와 파일이 일치해 손보수로 보지 않음 — "
                           "provenance 해시를 갱신해 두면 이 note 도 사라진다(Rule 35(c)).")
            return out
        if not after:
            return {"rule": RULE, "passed": True, "violations": [],
                    "unknown": (f"해시 불일치(log {declared[:16]}… vs 파일 {actual[:16]}…)이고 "
                                "재생성 레코드는 있으나 재생성 후 해시를 선언하지 않아, 이 불일치가 "
                                "재생성 때문인지 손보수 때문인지 가릴 근거가 없다.")}
        return _gate_fire(RULE, [
            f"R50: 현재 답변의 해시가 재생성 이후 기록한 해시와 다르다 — 기록한 해시 "
            f"{sorted(after)[0][:16]}… 와 실제 파일 {actual[:16]}… 이 불일치한다. 최종 답변을 수정하려면 "
            "§0.11에 따라 다시 재생성하고 새 해시를 기록한다."])

    return _gate_fire(RULE, [
        f"R50: 현재 답변의 해시가 최종 기록과 다르다 — provenance.answer_sha256 {declared[:16]}… vs "
        f"실제 파일 {actual[:16]}… 이 불일치하고 재생성 레코드도 없다. 최종 기록 후 본문은 읽기 전용이며 "
        "유일한 수정 경로는 재생성이다(§0.11): 회수부터 다시 하고, 원장을 다시 쓰고, 본문을 "
        "재생성한 뒤 재실행 레코드와 갱신된 해시를 남길 것."])


# =============================================================================
# R52 — cited-spec CR-partition routing (BLOCKING)
# -----------------------------------------------------------------------------
# CR 컬렉션·WG·처리 기록·고지를 확인한다.

# =============================================================================
# "CR" must be the token, not a substring of a longer identifier — a bare `CR` inside an
# IE or feature name is not a change-request mention, and matching it would fire the gate
# on answers that never discuss change requests at all.
# Case-sensitive on the acronym even though the surrounding pattern is case-folded:
# case-folded `CRs?` swallows the leading `CRS` of unrelated identifiers.
_CR_TOKEN = r"(?:(?<![A-Za-z])(?-i:CRs?)(?![A-Za-z])|변경\s*요청|change\s*requests?|back-?port)"
# The absence must attach TO the change request, so the connecting span may not cross a
# clause break — "…(Rel-17 CR)에 해당하며, 그 분기는 없다" cites a CR and denies something
# else, and reading it as a no-change claim invents a claim the answer never made.
_CR_LINK = r"[^\n,;()]{0,26}"
_CR_ABSENCE_CLAIM_RE = re.compile(
    _CR_TOKEN + _CR_LINK + r"(?:없|부재|미반영|미적용|반영되지\s*않|도입되지\s*않|확인되지\s*않"
    r"|not\s+(?:yet\s+)?(?:been\s+)?(?:made|applied|reflected|issued)"
    r"|no\s+(?:such\s+)?change|unchanged)"
    r"|(?:없|부재|미반영|미적용|확인되지\s*않)" + _CR_LINK + _CR_TOKEN,
    re.I,
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。])\s+|\n+")
_PARTITION_NONQUERY_DISCLOSURE_RE = re.compile(
    r"조회하지\s*않|미조회|질의하지\s*않|검색하지\s*않|probe\s*(?:하지\s*않|되지\s*않)"
    r"|던지지\s*않|not\s+(?:been\s+)?(?:queried|probed|searched)|no\s+probes?\b",
    re.I,
)
_CR_PARTITION_LEXEME_RE = re.compile(
    r"CR|변경\s*요청|change\s*request|파티션|partition|컬렉션|collection", re.I)


@lru_cache(maxsize=1)
def _spec_ref_re() -> re.Pattern:
    """Spec-number regex built from the registry's own series list (no literals here)."""
    return spec_registry.spec_reference_regex()


def _cited_specs_with_wg(text: str) -> dict:
    """Cited spec → owning WG label, for corpus specs the registry can actually place."""
    out = {}
    for m in _spec_ref_re().finditer(text or ""):
        spec = m.group(1)
        if spec in out or not spec_registry.is_in_corpus(spec):
            continue
        wg = spec_registry.wg_for_spec(spec, default=None)
        if wg:
            out[spec] = wg
    return out


def _partition_disclosed(text: str, collection: str, wg: str) -> bool:
    """같은 줄에 컬렉션명 또는 WG, 미조회 표현, CR 관련 표현이 있는지 반환한다."""
    needles = (collection.lower(), str(wg).lower())
    for ln in (text or "").splitlines():
        low = ln.lower()
        if not any(n and n in low for n in needles):
            continue
        if _PARTITION_NONQUERY_DISCLOSURE_RE.search(ln) and _CR_PARTITION_LEXEME_RE.search(ln):
            return True
    return False


def check_cr_partition_routing(text: str, retrieval_log: dict | None = None,
                               trail_text: str = "") -> dict:
    """R52 — a no-change claim about a cited spec requires that spec's OWN CR partition.

    Fires only where the answer both cites a corpus spec with a resolvable owning WG and
    makes a change-request/back-port absence claim. Then each cited spec's owning-WG
    change-request collection must carry a score-bearing probe, or the answer must
    disclose that partition as un-queried. Neither = blocking.
    """
    RULE = ("R52 (CR-PARTITION-ROUTING: 인용 spec 소유 WG 의 CR 파티션 미조회를 부재로 "
            "오인시킴 — probe 또는 미조회 공시; blocking)")
    # Reader-facing prose only: the un-queried-reads-as-absent misreading happens in the
    # deliverable, and the trail is where the audit talks ABOUT change requests (citation
    # bookkeeping, disposition notes) in ways that are not claims to the reader at all.
    cited = _cited_specs_with_wg(text)
    if not cited:
        return _gate_na(RULE + " — n/a (WG 확정 가능한 corpus spec 인용 없음)")
    # Sentence-scoped: the change-request token and the absence must land in one sentence,
    # or adjacent unrelated statements ("…is absent. The CR that introduced…") read as a
    # claim nobody made.
    if not any(_CR_ABSENCE_CLAIM_RE.search(s) for s in _SENTENCE_SPLIT_RE.split(text or "")):
        return _gate_na(RULE + " — n/a (CR/back-port 부재·미변경 주장 없음)")
    if retrieval_log is None:
        return {"rule": RULE, "passed": True, "violations": [],
                "unknown": "retrieval_log 미발견 — CR 파티션 라우팅 판정 불가."}

    probed = _score_bearing_partitions(retrieval_log)
    unprobed = {}  # "collection (WG)" → [specs]
    for spec, wg in sorted(cited.items()):
        col = spec_registry.collection_for_spec(spec, kind="cr_chunks")
        if col.lower() not in probed:
            unprobed.setdefault((col, wg), []).append(spec)
    if not unprobed:
        return _gate_fire(RULE, [])

    disclosed, undisclosed = [], {}
    for (col, wg), sp in sorted(unprobed.items()):
        if _partition_disclosed(text or "", col, wg):
            disclosed.append(f"{col} ({wg})")
        else:
            undisclosed[f"{col} ({wg})"] = sp
    if not undisclosed:
        out = _gate_fire(RULE, [])
        out["note"] = ("미조회 CR 파티션 " + ", ".join(disclosed)
                       + " — 답변이 미조회로 명시 공시하고 있어 부재 오인 위험은 해소됨.")
        return out

    detail = "; ".join(f"{col} ← 인용 spec {', '.join(sp)}" for col, sp in sorted(undisclosed.items()))
    out = _gate_fire(RULE, [
        f"R52: {detail}. 그 spec 을 근거로 인용하면서 CR/back-port 부재를 말하는데, 정작 그 spec 을 "
        "소유한 WG 의 변경요청 파티션에는 score-bearing probe 가 한 번도 없다. 다른 WG 의 CR 을 "
        "조회한 것은 이 spec 에 대해 아무것도 discharge 하지 않는다(파티션이 WG 로 나뉘어 있음). "
        "그 CR 이 무엇을 바꿨고 무엇을 바꾸지 않았는지가 통째로 빠진 채 독자에게는 '없음'으로 "
        "읽힌다 — 조회하거나, 불확실성 절에 미조회 파티션으로 명시 공시할 것(§0.5a)."])
    if disclosed:
        out["note"] = "공시된 미조회 파티션(위반 아님): " + ", ".join(disclosed)
    return out


# blocking 대상 토큰을 분류한다. 모든 실제 결함의 탐지를 뜻하지 않는다.

_BLOCKING_RULE_TOKENS = (
    "13 (RP-*", "25 (disjoint",
    "AUDIENCE-LEAK", "FR-022", "FR-031",
    "CITATION-EXISTENCE", "CLAIM-GROUNDING", "ABSENCE-RECEIPT",
    "29 (retrieval-coverage", "30 (clause-absence",
    "CONFLICT-ADJUDICATION", "EXTERNAL-NORMATIVE", "DECISIVE-ABSENCE",
    "DECISIVE-EXHAUSTION", "PERIPHERAL-SPECIFICITY", "COEQUAL-NORMATIVE",
    "COEQUAL-OVERESCALATION", "WORSTCASE-FEASIBILITY", "CROSS-RAT-PREMISE",
    "READING-COLLAPSE", "UNWORKED-CORNER", "ATTRIBUTION-RECEIPT",
    "DELIBERATION-CONSUMPTION", "REVIEW-INDEPENDENCE", "UNTRIAGED-HIT",
    "QUOTE-PROVENANCE", "UNCONSUMED-DECISIVE", "BODY-INTEGRITY",
    "NORMATIVE-SILENCE", "HAND-PATCH", "CR-PARTITION-ROUTING",
    "RELEASE-SCOPE (§0.2b — release-pinned answer",
    "WEB-RECEIPT-BINDING",
    # Meta-guards on the pipeline's own doctrine/code. They are reached through their own
    # CLI flags (--doctrine-scan / --code-neutrality) and exit non-zero on violation, so
    # they never travel through the per-answer results list. Their labels nevertheless
    # announce themselves as blocking, and a label that claims a tier the token table
    # cannot corroborate is exactly the rule↔tool drift this table exists to make visible.
    "DOCTRINE-NEUTRALITY", "CODE-NEUTRALITY",
)

# The count of blocking tokens is printed by --rule-inventory rather than written into any
# prose, because a number recorded somewhere else is a number that goes stale in silence.
_RULE_NUM_RE = re.compile(r'\bR(\d+)\b')

# --- doctrine ↔ gate cross-check -------------------------------------------------
# 규칙 등록부의 분류 축

_REGISTRY_PATH = (PROJECT_ROOT
                  / "docs/capability/answer/flywheel/lessons/rule_registry.yaml")
_DOCTRINE_RULE_HEADING_RE = re.compile(r'^(\d+)\.\s+\*\*(.+?)\*\*', re.MULTILINE)
_DOCTRINE_RULE_SECTION = "## Critical rules"


def _doctrine_rules() -> dict:
    """Numbered doctrine Rules → title, read from the doctrine SoT.

    Scoped to the `## Critical rules` section so that numbered lists elsewhere in the
    prose (procedure steps, examples) cannot masquerade as Rules.
    """
    sp = Path(__file__).resolve().parent / "system_prompt.md"
    try:
        body = sp.read_text(encoding="utf-8")
    except OSError:
        return {}
    start = body.find(_DOCTRINE_RULE_SECTION)
    if start == -1:
        return {}
    nxt = re.search(r'^## ', body[start + len(_DOCTRINE_RULE_SECTION):], re.MULTILINE)
    section = body[start:start + len(_DOCTRINE_RULE_SECTION) + (nxt.start() if nxt else len(body))]
    return {int(m.group(1)): m.group(2).strip() for m in _DOCTRINE_RULE_HEADING_RE.finditer(section)}


def _load_rule_registry() -> dict:
    """규칙 등록부를 dict로 읽고, 파일·해석 오류나 다른 자료형이면 빈 dict를 반환한다."""
    try:
        loaded = yaml.safe_load(_REGISTRY_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _doctrine_rules_without_gate() -> dict:
    """규칙 번호 중 코드 이름·등록부의 gate 연결에 없는 번호를 산출한다.

    check_* 이름의 rule_N 번호와 gate_fn이 있는 등록부 항목의 doctrine_rule 번호를
    합쳐 제외한다. 파생 목록과 등록부의 선언 목록을 함께 반환한다."""
    rules = _doctrine_rules()
    reg = _load_rule_registry()
    gated: set = set()
    # 전역 이름 중 check_rule_N 함수를 수집한다.

    for name in globals():
        if not name.startswith("check_"):
            continue
        m = re.search(r'rule_(\d+)', name)
        if m:
            gated.add(int(m.group(1)))
    for e in (reg.get("entries") or []):
        if not isinstance(e, dict) or not e.get("gate_fn"):
            continue
        raw = e.get("doctrine_rule")
        # 단일 값·목록에서 규칙 번호를 추출한다.

        items = raw if isinstance(raw, list) else [raw]
        for item in items:
            if item is None:
                continue
            gated.update(int(n) for n in re.findall(r'\d+', str(item)))
    derived = [{"rule": n, "title": rules[n]} for n in sorted(rules) if n not in gated]
    declared = (reg.get("unmapped") or {}).get("doctrine_rule_without_gate")
    return {
        "axis": "doctrine_rule_without_gate",
        "derived": derived,
        "declared": declared if isinstance(declared, list) else None,
        "doctrine_rules_total": len(rules),
        "gated_rules_total": len(gated & set(rules)),
        "registry_present": bool(reg),
    }


_REGISTRY_AXIS_LABELS = {
    "doctrine_rule_without_gate": "doctrine Rule with no gate",
    "doctrine_rule_without_taxonomy_entry": "doctrine Rule with no registry entry",
    "taxonomy_without_gate": "registry entry with no gate",
    "taxonomy_without_doctrine_rule": "registry entry with no numbered doctrine Rule",
    "gate_without_taxonomy_entry": "gate function with no registry entry",
}


def _as_axis_list(v) -> list:
    return v if isinstance(v, list) else ([] if v is None else [v])


def _declared_axis_keys(declared) -> set:
    """Fold one declared axis list to comparison keys.

    Each axis was written in the shape it reads best — a bare `R1`, a bare function
    name, a `{rule, title}` mapping. Comparison needs a single form, and the shape a
    maintainer picked is not a difference in content.
    """
    keys = set()
    for x in declared or []:
        if isinstance(x, dict):
            if x.get("rule") is not None:
                keys.add(str(x["rule"]))
        elif x is not None:
            keys.add(str(x))
    return keys


def _registry_axes() -> list:
    """Every `unmapped` axis, derived here and compared against what the registry declares.

    Only the doctrine↔gate direction used to be derived, so the other four could be read
    back only from the artifact that asserts them — a map able to go stale about its own
    code without anything saying so. Each axis is therefore recomputed from the primary
    sources (doctrine text, this module's gate functions, the registry's own entries) and
    the declaration is treated as a claim under test, never as the value.

    An absent registry is an ordinary state and yields no verdict. A registry that is
    present but omits an axis is drift, not silence: dropping the key would otherwise be
    a way to switch the check off from the side it is checking.
    """
    rules = _doctrine_rules()
    reg = _load_rule_registry()
    if not reg:
        return [{"axis": a, "status": "no_registry", "derived": {}, "declared": set()}
                for a in _REGISTRY_AXIS_LABELS]

    entries = [e for e in (reg.get("entries") or []) if isinstance(e, dict)]
    unmapped = reg.get("unmapped") if isinstance(reg.get("unmapped"), dict) else {}
    code_gates = {n for n, v in globals().items() if n.startswith("check_") and callable(v)}
    mapped_gates = {g for e in entries for g in _as_axis_list(e.get("gate_fn"))
                    if isinstance(g, str)}
    entry_rules = set()
    for e in entries:
        for item in _as_axis_list(e.get("doctrine_rule")):
            entry_rules.update(int(n) for n in re.findall(r'\d+', str(item)))

    derived = {
        "doctrine_rule_without_gate": {
            str(e["rule"]): f"Rule {e['rule']:2d}. {e['title']}"
            for e in _doctrine_rules_without_gate()["derived"]},
        "doctrine_rule_without_taxonomy_entry": {
            str(n): f"Rule {n:2d}. {rules[n]}" for n in sorted(rules) if n not in entry_rules},
        "taxonomy_without_gate": {
            e["taxonomy_id"]: e["taxonomy_id"] for e in entries
            if e.get("taxonomy_id") and not e.get("gate_fn")},
        "taxonomy_without_doctrine_rule": {
            e["taxonomy_id"]: e["taxonomy_id"] for e in entries
            if e.get("taxonomy_id") and not e.get("doctrine_rule")},
        "gate_without_taxonomy_entry": {g: g for g in sorted(code_gates - mapped_gates)},
    }

    out = []
    for axis, items in derived.items():
        # doctrine을 읽을 수 없는 상태를 별도로 반환한다.

        if not rules and axis.startswith("doctrine_rule"):
            out.append({"axis": axis, "status": "doctrine_unreadable",
                        "derived": items, "declared": set()})
            continue
        if axis not in unmapped:
            out.append({"axis": axis, "status": "undeclared",
                        "derived": items, "declared": set()})
            continue
        dec = _declared_axis_keys(unmapped.get(axis))
        out.append({"axis": axis, "derived": items, "declared": dec,
                    "status": "ok" if dec == set(items) else "drift"})
    return out


def _gate_label_literals() -> dict:
    """Gate function name → the string literals in its body, docstring excluded.

    A gate's tier is decided by whether its fired label carries a blocking token, and the
    label is a literal (or the literal part of an f-string) inside the function. The
    docstring is prose about the gate, not a label, so it is left out: a docstring that
    names a sibling rule would otherwise read as that sibling's tier.
    """
    import ast as _ast
    out = {}
    # A facade retains the gate name while its engine owns the verdict label.
    # Merge by name so extraction changes neither the measured tier nor gate count.
    for source_path in (Path(__file__), Path(_code_neutrality.__file__)):
        tree = _ast.parse(source_path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not (isinstance(node, _ast.FunctionDef) and node.name.startswith("check_")):
                continue
            docstrings = set()
            for n in _ast.walk(node):
                if (isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef))
                        and n.body and isinstance(n.body[0], _ast.Expr)
                        and isinstance(n.body[0].value, _ast.Constant)):
                    docstrings.add(id(n.body[0].value))
            out.setdefault(node.name, []).extend(
                n.value for n in _ast.walk(node)
                if isinstance(n, _ast.Constant) and isinstance(n.value, str)
                and id(n) not in docstrings)
    return out


def _registry_tier_drift() -> list:
    """Registry `tier` / `blocking_token` / `counts` measured against this module.

    The five `unmapped` axes compare which entries exist; none of them reads the tier an
    entry claims. A gate whose label joined the token table stayed `advisory` in the map,
    so the map under-stated what --strict blocks on and nothing said so. Each entry's tier
    is therefore derived from its gates' label literals, and every number under `counts`
    from the source it counts. Gates that live outside this module (the feature-planning
    scripts) are enforced by their own exit codes and are not judged here.
    """
    reg = _load_rule_registry()
    if not reg:
        return []
    entries = [e for e in (reg.get("entries") or []) if isinstance(e, dict)]
    literals = _gate_label_literals()
    toks = _blocking_tokens_canon()
    problems = []
    for e in entries:
        gates = [g for g in _as_axis_list(e.get("gate_fn")) if isinstance(g, str)]
        local = [g for g in gates if g in literals]
        if not local:
            continue
        blocking = any(t in _canon_rule_text(s) for g in local for s in literals[g] for t in toks)
        derived = "blocking" if blocking else "advisory"
        who = e.get("taxonomy_id") or ",".join(local)
        if e.get("tier") != derived:
            problems.append(f"{who}: tier {e.get('tier')} — gate labels say {derived}")
        for bt in _as_axis_list(e.get("blocking_token")):
            if bt not in _BLOCKING_RULE_TOKENS:
                problems.append(f"{who}: blocking_token {bt!r} is not in _BLOCKING_RULE_TOKENS")
        if derived == "blocking" and not _as_axis_list(e.get("blocking_token")):
            problems.append(f"{who}: blocking gate with no blocking_token")

    taxonomy = {}
    tax_rel = (reg.get("source_of_truth") or {}).get("taxonomy")
    if tax_rel:
        try:
            taxonomy = yaml.safe_load((PROJECT_ROOT / tax_rel).read_text(encoding="utf-8")) or {}
        except Exception:
            taxonomy = {}
    measured = {
        "doctrine_rules": len(_doctrine_rules()),
        "gate_functions": len(literals),
        "blocking_tokens": len(_BLOCKING_RULE_TOKENS),
        "entries_total": len(entries),
        "entries_with_gate": sum(1 for e in entries if e.get("gate_fn")),
        "entries_blocking": sum(1 for e in entries if e.get("tier") == "blocking"),
        "entries_advisory": sum(1 for e in entries if e.get("tier") == "advisory"),
        "entries_unenforced": sum(1 for e in entries if not e.get("gate_fn")),
        "doctrine_rules_without_gate": len(_doctrine_rules_without_gate()["derived"]),
    }
    if isinstance(taxonomy.get("categories"), list):
        measured["taxonomy_entries"] = len(taxonomy["categories"])
    counts = reg.get("counts") if isinstance(reg.get("counts"), dict) else {}
    for key, value in measured.items():
        if key in counts and counts[key] != value:
            problems.append(f"counts.{key}: declares {counts[key]} — measured {value}")
    return problems


_TIER_CANON_RE = re.compile(r"[\s_\-]+")


def _canon_rule_text(s: str) -> str:
    """Fold a rule label / blocking token to one comparison form.

    Whether a gate writes its name as `CONFLICT-ADJUDICATION` when it fires or as
    `conflict adjudication` in its not-applicable label is a message-wording
    choice. Matching the token case- and separator-sensitively turned that wording
    choice into a TIER choice: one and the same gate came out `block` on the fired
    label and `advisory` on the n/a label, so a check silently changed severity
    depending on which branch it took. Case and the space/hyphen/underscore
    distinction carry no meaning here, so they are folded away before comparison.
    """
    return _TIER_CANON_RE.sub(" ", s or "").casefold()


@lru_cache(maxsize=1)
def _blocking_tokens_canon() -> tuple:
    return tuple(_canon_rule_text(t) for t in _BLOCKING_RULE_TOKENS)


def _tier(rule_label: str) -> str:
    label = _canon_rule_text(rule_label)
    return "block" if any(tok in label for tok in _blocking_tokens_canon()) else "advisory"


def _rule_number(rule_label: str) -> int | None:
    m = _RULE_NUM_RE.search(rule_label or "")
    return int(m.group(1)) if m else None


def _rule_postdates_artifact(rule_label: str, provenance: dict | None) -> bool:
    """규칙 번호가 산출물에 기록한 taxonomy_max_rule 정수보다 큰지 반환한다.

    최대 번호가 정수가 아니거나 라벨에서 규칙 번호를 읽지 못하면 False다.
    실제 작성·규칙 도입 날짜를 비교하는 검사는 아니다."""
    fp = ((provenance or {}).get("ruleset_fingerprint") or {})
    ceiling = fp.get("taxonomy_max_rule")
    n = _rule_number(rule_label)
    if type(ceiling) is not int or n is None:
        return False
    return n > ceiling


# =============================================================================
# Doctrine neutrality — system_prompt.md teaching-to-the-test / provenance scan
# -----------------------------------------------------------------------------
# 무조건·조건부 규정 패턴과 근처 기준 표지를 구분한다.

# =============================================================================
_TTT_UNCONDITIONAL = [
    (re.compile(r"\bCP_SW_\d"), "eval-case ID (CP_SW_*)"),
    (re.compile(r"\bCP_modem_\d"), "eval-case ID (CP_modem_*)"),
    (re.compile(r"\bRAN\d_case_\d"), "eval-case ID (RAN*_case_*)"),
    (re.compile(r"\bcycle-0?\d"), "cycle code (cycle-NN — provenance, belongs in git/lessons)"),
    (re.compile(r"\(added \d{4}"), "header provenance cruft '(added DATE)'"),
    (re.compile(r"—\s*added 20\d\d"), "header provenance cruft '— added DATE'"),
    (re.compile(r"reviewer-friendly fix"), "header provenance cruft 'reviewer-friendly fix'"),
    (re.compile(r"\bR[1-6]-\d{6,}\b"), "concrete TDoc number (R*-NNNNNN — worked example)"),
    (re.compile(r"\bS[1-6]-\d{6,}\b"), "concrete TDoc number (S*-NNNNNN — worked example)"),
    (re.compile(r"\bRP-\d{6}\b"), "concrete RP/WID number (worked example)"),
    # A REAL retrieval chunkId pasted into doctrine is a worked-example fingerprint
    # (domain-independent: any concrete chunk id, not the schematic `<chunkId>` placeholder
    # the citation-format rules legitimately teach). Value must start alnum so `chunkId=<id>`
    # template lines stay exempt.
    (re.compile(r"chunkid\s*=\s*[A-Za-z0-9]", re.I), "pasted retrieval chunkId value (worked example — keep concrete instances in the lessons store)"),
]
_TTT_CONDITIONAL = [
    (re.compile(r"-r1[5-9]\b"), "concrete release-suffix worked example (-r1N) — use schematic -rNN, move case to lessons store (P1)"),
    (re.compile(r"\bD-[A-Z]\b"), "defect-fix code (D-A/D-B/D-X) — provenance, belongs in lessons store (P7)"),
    (re.compile(r"\bD1[0-9]\b"), "defect-fix code (D1x) — provenance, belongs in lessons store (P7)"),
    (re.compile(r"\bD[2-9]\b"), "defect-fix code (Dx) — provenance, belongs in lessons store (P7)"),
]
# Lines carrying one of these substrings are the doctrine's own ban-list / negative
# example → the conditional tokens on them are legitimate (they teach what NOT to do).
_TTT_BAN_CONTEXT_ANCHORS = (
    "PRIMARY_FORBIDDEN_TERMS",   # audience-separation SoT lines (enumerate forbidden terms)
    "Representative classes",    # OUTPUT AUDIENCE forbidden-term listing
    "Never expose",              # §0.5 audience-separation ban
    "release-scope 미검증",       # §0.5 negative example ("-r17 → Rel-15" is illustrative-of-error)
    "Reviewer feedback D-X",     # forbidden-term listing
)


def check_system_prompt_neutrality(text: str) -> dict:
    """system_prompt.md teaching-to-the-test / provenance-cruft scan (P1/P3/P7 — BLOCKING).

    Pairs the doctrine neutralization with machine enforcement (P0). Unconditional patterns
    (eval-case IDs, cycle codes, header date cruft, concrete TDoc/RP numbers) are flagged
    anywhere; conditional patterns (concrete -r1N, defect codes) are flagged unless the line
    is the doctrine's own ban-list / negative example (a ban-context anchor is present).

    강제 경로 = per-answer results 가 아니라 프로세스 종료 코드(--doctrine-scan). 판정 대상이
    답변이 아니라 파이프라인 자신(doctrine 산문)이라 답변 audit 에 얹을 자리가 없다 — 얹으면
    같은 위반이 답변 수만큼 재보고되고, 케이스 verdict 가 그 시점 파이프라인 소스 상태에
    종속되어 과거 답변의 재감사 결과가 소스 편집만으로 뒤집힌다.
    """
    violations = []
    anchors_low = tuple(a.lower() for a in _TTT_BAN_CONTEXT_ANCHORS)
    for i, line in enumerate(text.splitlines(), start=1):
        for rx, label in _TTT_UNCONDITIONAL:
            m = rx.search(line)
            if m:
                violations.append(f"L{i}: {label} — matched `{m.group(0)}`")
        line_low = line.lower()
        if not any(a in line_low for a in anchors_low):
            for rx, label in _TTT_CONDITIONAL:
                m = rx.search(line)
                if m:
                    violations.append(f"L{i}: {label} — matched `{m.group(0)}`")
    return {
        "rule": "DOCTRINE-NEUTRALITY (system_prompt teaching-to-the-test / provenance cruft; P1/P3/P7 — blocking)",
        "passed": len(violations) == 0,
        "violations": violations[:25],
    }


# The code-neutrality engine is independent of answer and retrieval-log auditing.
# Keep the historical helper names here: callers can replace a recognizer, pattern
# source collector, or registry cache and the complete scan uses that replacement.
_CODE_IE_INSTANCE_RE = _code_neutrality._CODE_IE_INSTANCE_RE
_CODE_BARE_SPEC_RE = _code_neutrality._CODE_BARE_SPEC_RE
_CODE_PATTERN_FUNCS = _code_neutrality._CODE_PATTERN_FUNCS
_CODE_PATTERN_META_RE = _code_neutrality._CODE_PATTERN_META_RE
_CODE_PATTERN_CLASS_ESC = _code_neutrality._CODE_PATTERN_CLASS_ESC
_CODE_PATTERN_SENTINEL = _code_neutrality._CODE_PATTERN_SENTINEL


def _is_domain_instance_literal(s: str) -> str | None:
    return _code_neutrality._is_domain_instance_literal(
        s, ie_instance_re=_CODE_IE_INSTANCE_RE, bare_spec_re=_CODE_BARE_SPEC_RE)


def _regex_literal_skeleton(pat: str) -> str:
    return _code_neutrality._regex_literal_skeleton(
        pat, sentinel=_CODE_PATTERN_SENTINEL, class_esc=_CODE_PATTERN_CLASS_ESC)


@lru_cache(maxsize=1)
def _code_series_instance_re() -> "re.Pattern[str]":
    """등록부의 숫자 시리즈를 숫자 경계로 감싼 정규식을 반환한다.

    등록된 숫자 시리즈가 없으면 어떤 문자열에도 일치하지 않는 패턴을 반환한다."""
    series = sorted((s for s in _registered_spec_series() if s.isdigit()),
                    key=len, reverse=True)
    if not series:
        return re.compile(r"(?!)")
    alt = "|".join(re.escape(s) for s in series)
    return re.compile(r"(?<![0-9])(" + alt + r")(?![0-9])")


def _is_domain_instance_pattern(pat: str) -> str | None:
    return _code_neutrality._is_domain_instance_pattern(
        pat, series_pattern_factory=_code_series_instance_re,
        literal_skeleton=_regex_literal_skeleton, ie_instance_re=_CODE_IE_INSTANCE_RE)


def _pattern_sources(tree):
    return _code_neutrality._pattern_sources(
        tree, pattern_meta_re=_CODE_PATTERN_META_RE, pattern_funcs=_CODE_PATTERN_FUNCS)


def check_pipeline_code_neutrality(py_paths) -> dict:
    return _code_neutrality.check_pipeline_code_neutrality(
        py_paths, literal_classifier=_is_domain_instance_literal,
        pattern_classifier=_is_domain_instance_pattern, pattern_sources=_pattern_sources)


# 현재 디렉터리의 *.py를 검사한다. 하위 디렉터리는 재귀 탐색하지 않는다.

def _pipeline_py_files() -> list:
    return sorted((Path(__file__).resolve().parent).glob("*.py"))


def _is_test_module(p: Path) -> bool:
    return p.name.startswith("test_") or p.name.endswith("_test.py")


def _code_neutrality_targets() -> list:
    return [p for p in _pipeline_py_files() if not _is_test_module(p)]


def _code_neutrality_exempt() -> list:
    return [p for p in _pipeline_py_files() if _is_test_module(p)]


# =============================================================================
# Meta-guard — doctrine QUESTION-FAMILY DEDICATION scan
# -----------------------------------------------------------------------------
# 전용 적용 기준의 A·B·C 유형과 범위·예외를 검사한다. 조건은 아래 패턴과 strict 인수에 따른다.

# =============================================================================
_DEDICATION_MATCH_PRED = (
    (re.compile(r"발견하면|보이면|포함하[면는고]|들어\s?있으면|나타나면"), "appearance test (KO)"),
    (re.compile(r"같은\s*(키워드|토큰|표현|용어|단어|패턴)"), "'keywords like' enumeration (KO)"),
    (re.compile(r"\bcontains?\b|\bcheck whether\b|\bwords like\b|\bsuch as\b|\blook for\b"
                r"|\bmatch(es|ing)?\b"), "containment test (EN)"),
    (re.compile(r"찾아야\s*할|찾으면"), "'must find' enumeration (KO)"),
    (re.compile(r"컨텍스트가\s|맥락이\s"), "context-shape test (KO)"),
)
# A line that DISPATCHES on a key rather than merely mentioning one.
_DEDICATION_ROUTE_OP = re.compile(
    r"표는|인용\s*시|일\s*때|→|\blist under\b|\bInspect\b|\bhandling\b|\brouted?\b")
# 대상 범위 안과 밖의 처리를 구분한다.

_DEDICATION_DISPATCH_OP = re.compile(
    r"→|\blist under\b|\bInspect\b|\bhandling\b|\brouted?\b")
_DEDICATION_QUOTED = re.compile(
    r"`([^`\n]{1,160})`|\"([^\"\n]{1,160})\"|“([^”\n]{1,160})”")
# Schematic forms teach a SHAPE, not an instance — `<chunkId>`, `-rNN`, `R*-NNNNNN`.
# The N-run needs no left word boundary — the schematic tail rides on a real prefix
# (`-rNN`, `R*-NNNNNN`) — but a preceding capital would make it part of a word (`CONN`).
_DEDICATION_PLACEHOLDER = re.compile(r"[<>]|X{3,}|(?<![A-Z])N{2,}(?![A-Za-z0-9_])|\bN\b|\.\.\.|…")
# The doctrine naming its OWN contract. Fixed by construction, hence never dedication.
_DEDICATION_SCHEMA_SHAPES = (
    (re.compile(r"^_"), "leading-underscore schema field"),
    (re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)+$"), "snake_case log/schema field"),
    (re.compile(r"^#+\s"), "artifact section heading"),
    (re.compile(r"^check_"), "gate function name"),
    (re.compile(r"\.(py|md|ya?ml|json)\b"), "SoT / code file reference"),
    (re.compile(r"^[A-Z][A-Z0-9]+(-[A-Z0-9]+)+$"), "blocking rule token"),
    (re.compile(r"^\[(audit|primary|web:?)\]$"), "audience tag"),
)
# --- exemption: a list the rule has explicitly demoted to non-exhaustive examples ---
# 적용 기준과 비전수 목록 표현이 함께 있으면 A 유형 예외로 처리한다.

_DEDICATION_NONEXHAUSTIVE_RE = re.compile(
    r"non-?exhaustive|not\s+exhaustive|hint\s+only|only\s+a\s+hint|merely\s+a\s+hint"
    r"|illustrative|not\s+(?:a\s+)?closed\s+(?:list|set)|not\s+limited\s+to|among\s+others"
    r"|\be\.g\.|\bfor\s+example\b"
    r"|예시(?:일\s*뿐|일뿐|이며|에\s*불과|에\s*지나지|에\s*지나|가\s*아닌)"
    r"|망라적이지\s*않|닫힌\s*(?:목록|집합)\s*이?\s*아니|경계가\s*아니|전부가\s*아니"
    r"|한정되지\s*않|국한되지\s*않|면제되지\s*않|빠짐없\w*\s*열거가\s*아니",
    re.IGNORECASE)
# The rule naming its own decision criterion...
_DEDICATION_CRITERION_CUE_RE = re.compile(
    r"\btest\s+is\b|\bcriteri(?:on|a)\b|\bdecide\s+from\b|\bdecided?\s+by\b"
    r"|\bclassif\w+\s+by\b|판별\s*기준|판단\s*기준|기준은|판독(?:으로|은|한다)",
    re.IGNORECASE)
# ...and placing it on an axis that is NOT the surface form.
_DEDICATION_NONSURFACE_AXIS_RE = re.compile(
    r"\bstructural(?:ly)?\b|\bbehaviou?ral(?:ly)?\b|\bsemantic(?:ally)?\b"
    r"|\bfunctional(?:ly)?\b|\bwhat\s+(?:it|the\s+\w+)\s+does\b"
    r"|\bretrieved\b[^.\n]{0,40}\bbody\b"
    r"|구조적|의미(?:적|론)|무엇을\s*하는가|문장\s*단위|회수(?:된|한)\s*본문",
    re.IGNORECASE)
# --- exemption: identifier matched in runtime source/config text -------------
# 코드·설정 텍스트의 토큰을 대조한다. 필드 선언이나 실행 결과를 검사하지 않는다.

_DEDICATION_FIELD_SOT_FILES = (
    "ontology/config/feature_catalog.yaml",
    "docs/tsg/build/standards/spec_chapter_map.yaml",
)
_DEDICATION_FIELD_SOT_TREES = (
    ("ontology/config", "domain_synonyms*.json"),
)


@lru_cache(maxsize=1)
def _pipeline_field_name_corpus() -> str:
    """Text of the pipeline sources + the config SoT they read, for field-name lookup.

    Test modules are excluded on purpose: a fixture that mentions a token must not be
    able to mint an exemption for it. A SoT that cannot be read contributes nothing
    rather than raising — a missing config narrows the exemption (more findings), it
    never widens it.
    """
    parts = []
    for p in _code_neutrality_targets():
        try:
            parts.append(p.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
    root = getattr(spec_registry, "PROJECT_ROOT", None)
    if root is not None:
        paths = [Path(root) / rel for rel in _DEDICATION_FIELD_SOT_FILES]
        for sub, pattern in _DEDICATION_FIELD_SOT_TREES:
            paths.extend(sorted((Path(root) / sub).rglob(pattern)))
        for fp in paths:
            try:
                parts.append(fp.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                continue
    return "\n".join(parts)


def _is_pipeline_field_name(token: str, corpus: str | None = None) -> bool:
    """True when `token` occurs as a standalone identifier in the code/config corpus."""
    if not token:
        return False
    blob = _pipeline_field_name_corpus() if corpus is None else corpus
    return re.search(r"(?<![A-Za-z0-9_])" + re.escape(token) + r"(?![A-Za-z0-9_])",
                     blob) is not None


@lru_cache(maxsize=1)
def _spec_embedded_identifier_re():
    """Identifiers that carry a registered spec number inside their NAME.

    Derived from the spec registry rather than listed, so the set tracks the SoT
    instead of freezing whichever specs happened to be in the doctrine when this
    was written. Flattened forms cover the shapes a name can take (`38_331`,
    `38331`, and the bare series-less number as used in probe/config names).
    """
    forms = set()
    for s in spec_registry.specs():
        forms.add(s.replace(".", "_").replace("-", "_"))
        forms.add(s.replace(".", "").replace("-", ""))
        forms.add(s.split(".")[-1].split("-")[0])
    forms = {f for f in forms if f}
    if not forms:
        return re.compile(r"(?!)")  # registry unreadable → match nothing, never everything
    alt = "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True))
    return re.compile(r"(?<![0-9])(" + alt + r")(?![0-9])")


def _doctrine_rule_section_lines(text: str) -> tuple:
    """(lo, hi, lines) — half-open line span of the `## Critical rules` section.

    Absent section → an empty span. The span bounds the form-A scan only: a closed
    literal list is a *decision criterion* claim only inside a numbered rule block, and
    widening form A to the whole file reports illustrative prose as if it were criteria.
    Spec-number keying (forms B/C) is keying wherever it sits, so it scans the whole file.
    """
    lines = text.splitlines()
    start, end = None, len(lines)
    for i, ln in enumerate(lines):
        if ln.startswith(_DOCTRINE_RULE_SECTION):
            start = i
        elif start is not None and ln.startswith("## "):
            end = i
            break
    return (0, 0, lines) if start is None else (start, end, lines)


def _dedication_body_lines(lines, lo, hi):
    """(index, line, rule-heading-match) over the non-fenced lines of the rules section."""
    in_fence = False
    for i in range(lo, hi):
        ln = lines[i]
        if ln.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        yield i, ln, _DOCTRINE_RULE_HEADING_RE.match(ln)


def _dedication_demoted_rules(lines, lo, hi) -> set:
    """같은 규칙 블록에 구조적 기준과 예시 목록 표지가 있는 규칙 번호를 반환한다.

    기준·비표면형 패턴이 같은 줄에 있는 번호와 non-exhaustive 표지가 있는 번호의
    교집합이다. 해당 목록이 실제로 판정에서 제외됐는지는 검증하지 않는다."""
    cur = None
    criterion, qualified = set(), set()
    for _i, ln, head in _dedication_body_lines(lines, lo, hi):
        if head:
            cur = int(head.group(1))
        if cur is None:
            continue
        if (_DEDICATION_CRITERION_CUE_RE.search(ln)
                and _DEDICATION_NONSURFACE_AXIS_RE.search(ln)):
            criterion.add(cur)
        if _DEDICATION_NONEXHAUSTIVE_RE.search(ln):
            qualified.add(cur)
    return criterion & qualified


def check_doctrine_question_family_dedication(
        text: str, field_name_corpus: str | None = None) -> dict:
    """doctrine 규칙이 특정 question family 표면형에 결속됐는지 검출 (meta-guard, advisory).

    스캔 범위는 형태별로 다르다(펜스 코드는 공통 제외). 닫힌 목록이 *판정 기준*이라는
    주장은 번호 Rule 블록 안에서만 성립하므로 형태 A 는 `## Critical rules` 구간에
    한정하고, 규격번호로 keying 하는 형태 B/C 는 도리 문서 전체를 본다 — 규격번호를
    routing key 로 쓰면 그게 §0 이든 규칙 절이든 똑같이 다음 질문에 대한 추측이기
    때문이다(형태 A 를 전체로 넓히면 예시 산문의 인용부호가 판정 기준으로 오인된다).
    단 규칙 블록 밖에서는 실제로 분기시키는 연산자만 keying 으로 센다(`_DEDICATION_DISPATCH_OP`).
    판정 기준이 도메인 표면형의 닫힌 목록에 걸려 있는 줄을 세 형태로 flag —
    (A) 유입 자료에 대한 match predicate + 구체 인용 리터럴,
    (B) 등록된 spec 번호가 keying 위치(Rule 제목 / routing 연산자 앞)에 등장,
    (C) spec 번호를 이름에 품은 식별자 + routing 연산자.
    파이프라인이 스스로 만들어 내는 계약(로그 필드·게이트 함수명·산출물 제목·audience
    태그·blocking 토큰·SoT 경로)과 도식 placeholder 는 면제 — 그것들은 다음 질문에 대한
    추측이 아니라 자기 스키마다. 여기에 더해 두 부류를 면제한다:
    ① 코드·config SoT 에 실제로 존재하는 런타임 필드명(이름을 바꾸면 면제도 따라 움직인다),
    ② 규칙 블록이 판정 기준을 구조·행위 축으로 명시하고 그 목록을 non-exhaustive 로
       한정한 경우(형태 A 만 — routing key 는 disclaimer 로 사라지지 않는다).

    `field_name_corpus` 를 주면 코드/config 조회 대신 그 텍스트를 쓴다(테스트 격리용).
    """
    lo, hi, lines = _doctrine_rule_section_lines(text)
    spec_re = spec_registry.spec_reference_regex()
    embed_re = _spec_embedded_identifier_re()
    demoted = _dedication_demoted_rules(lines, lo, hi)
    violations = []
    cur = None
    for i, ln, head in _dedication_body_lines(lines, 0, len(lines)):
        in_rules = lo <= i < hi
        if head:
            cur = int(head.group(1))
        rid = f"Rule {cur}" if in_rules and cur is not None else "doctrine prose"
        concrete, exempted = [], []
        for m in _DEDICATION_QUOTED.finditer(ln):
            v = (m.group(1) or m.group(2) or m.group(3) or "").strip()
            if not v:
                continue
            if _DEDICATION_PLACEHOLDER.search(v):
                exempted.append(v)
                continue
            if any(rx.search(v) for rx, _ in _DEDICATION_SCHEMA_SHAPES):
                exempted.append(v)
                continue
            concrete.append(v)
        pred = next((lab for rx, lab in _DEDICATION_MATCH_PRED if rx.search(ln)), None)
        route = (_DEDICATION_ROUTE_OP if in_rules else _DEDICATION_DISPATCH_OP).search(ln)
        specs = [s for s in spec_re.findall(ln) if spec_registry.is_registered(s)]
        frag = ln.strip()
        frag = frag[:100] + "…" if len(frag) > 100 else frag
        if in_rules and pred and concrete and cur not in demoted:
            violations.append(
                f"L{i + 1} [{rid}] form A — {pred} keyed on a closed literal list "
                f"{concrete[:5]}: {frag}")
        b_fired = bool(specs) and bool(head or (route and ln.find(specs[0]) < route.start()))
        if b_fired:
            where = "rule heading" if head else f"ahead of routing operator `{route.group(0)}`"
            violations.append(
                f"L{i + 1} [{rid}] form B — registered spec number {sorted(set(specs))} "
                f"in keying position ({where}): {frag}")
        # Form C is independent of form B — the spec hides INSIDE the identifier, so a
        # line can carry a bare spec number that keys nothing (e.g. as the destination
        # after the arrow) while the key itself is a spec-dedicated name. Only an
        # already-reported form B suppresses it, and only to avoid double-reporting.
        if route and not b_fired:
            emb = [v for v in concrete + exempted
                   if embed_re.search(v)
                   and not _is_pipeline_field_name(v, field_name_corpus)]
            if emb:
                violations.append(
                    f"L{i + 1} [{rid}] form C — identifier embedding a registered spec "
                    f"{emb[:5]} + routing operator `{route.group(0)}`: {frag}")
    return {
        "rule": "DOCTRINE-DEDICATION (system_prompt rule keyed on a closed list of "
                "domain surface forms — question-family dedication; advisory)",
        "passed": len(violations) == 0,
        "violations": violations[:25],
        # Full count beside the displayed slice, so an overflowing scan cannot look
        # smaller than it is (same contract as the code-neutrality guard).
        "violation_total": len(violations),
    }


# =============================================================================
# Archetype applicability — n/a tier (generalization fix)
# -----------------------------------------------------------------------------
# 검출한 표지를 archetype별로 분류한다.

_IE_NAME_RE = re.compile(r'\b[A-Z][A-Za-z0-9]+(?:-[A-Za-z0-9]+)*-[rv]1[0-9]\b')


def _wg_digits_in_text(text: str) -> set:
    """답변의 규격 참조를 registry의 WG 번호로 변환한 집합을 반환한다.

    WG를 확인할 수 없는 규격은 제외한다."""
    out = set()
    for m in _spec_ref_re().finditer(text or ""):
        n = spec_registry.wg_number_for_spec(m.group(1), default=None)
        if n:
            out.add(str(n))
    return out


def _retrieval_collections(retrieval_log) -> set:
    """retrieval_log에서 등장한 collection 이름 집합(소문자) — cross-WG span/ASN.1 신호용."""
    cols = set()

    def walk(o):
        if isinstance(o, dict):
            c = o.get("collection")
            if isinstance(c, str):
                cols.add(c.lower())
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)

    if retrieval_log:
        walk(retrieval_log)
    return cols


def _archetype_applicability(text: str, retrieval_log) -> dict:
    """답변 content + retrieval 구조에서 적용 archetype family를 판정. 질문 ID/결함 리터럴 미사용."""
    t = text.lower()
    cols = _retrieval_collections(retrieval_log)
    blob = t + " " + " ".join(cols)
    wgs = _wg_digits_in_text(text)
    for c in cols:
        m = re.match(r'ran([1-5])_', c)
        if m:
            wgs.add(m.group(1))
    rel_tokens = set(re.findall(r'\brel-1[0-9]\b', t))
    return {
        "ie_asn1": ("asn1" in blob) or ("```asn1" in t) or ("asn.1" in t)
        or bool(_IE_NAME_RE.search(text)) or ("information element" in t),
        "capability": (spec_registry.capability_spec() in blob) or ("capabilit" in t),
        "cross_wg": len(wgs) >= 2,
        "release_history": len(rel_tokens) >= 2
        or any(k in t for k in ["변천", "evolution", "introduced in rel",
                                "도입부터", "release history", "across releases"]),
        "wid_provenance": ("wid" in t) or ("work item" in t) or ("work-item" in t)
        or bool(re.search(r'\brp-\d', t)),
    }


# rule-label substring → required archetype family (라벨에 없으면 항상 적용).
# Rule 25는 카탈로그 구성원·그룹 절의 출현 조건을 자체 검사하므로 별도 family를 지정하지 않는다.
_RULE_FAMILY = {
    "9 (WID": "wid_provenance",
    "16 (Feature-aware IE": "ie_asn1",
    "19 (IE body verbatim": "ie_asn1",
    "20 (Capability": "capability",
    "21 (Domain vocab": "capability",
    "23 (Cross-WG": "cross_wg",
    "26 (capability_enums": "capability",
}


def _family_for(rule_label: str):
    for tok, fam in _RULE_FAMILY.items():
        if tok in rule_label:
            return fam
    return None


def audit_answer_file(answer_path: Path, retrieval_log_path: Path | None = None) -> dict:
    """단일 답변 파일과 대응 회수 원장을 판정 계층별로 감사한다."""
    text = answer_path.read_text(encoding="utf-8")
    retrieval_log = None
    if retrieval_log_path is not None:
        try:
            retrieval_log = json.loads(retrieval_log_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"Cannot read retrieval log {retrieval_log_path}: {exc}") from exc
        if not isinstance(retrieval_log, dict):
            raise ValueError(f"Retrieval log must be a JSON object: {retrieval_log_path}")
    # hit 수집 전에 sidecar 본문을 주입한다.

    _splice_bodies(retrieval_log, retrieval_log_path)
    provenance = (retrieval_log or {}).get("provenance") if isinstance(retrieval_log, dict) else None
    provenance = provenance if isinstance(provenance, dict) else None

    # 판정 계층의 정본은 _BLOCKING_RULE_TOKENS 와 _tier()다.
    # 적용 archetype 과 근거 부재는 아래 후처리에서 na/unknown 으로 분리한다.
    # 각 게이트의 적용 범위·판정 조건은 해당 check_* 설명과 호출 분기에서 관리한다.
    checks = [
        check_rule_9_wid_honest_disclosure,
        check_rule_13_specific_rp_citation,
        check_rule_16_ie_enum,
        check_rule_19_ie_verbatim,
        check_rule_20_capability_verbatim,
        check_rule_25_disjoint_features,
        check_verbatim_completeness,
        check_release_provenance,
    ]
    results = [chk(text) for chk in checks]
    # RELEASE-SCOPE reads the asker's release, so it needs the case question — the only
    # check here whose standard is set outside the answer.
    # PRIMARY only. §0.2b governs what the answer PRESENTS to the reader; the trail's ledger
    # is a receipt of what retrieval returned, and a receipt is supposed to record post-scope
    # material it retrieved. Scoring the record by the rule that governs the claim would make
    # honest bookkeeping the violation.
    if "_audit_trail" not in answer_path.name:
        results.append(check_release_scope_leak(
            text, _case_question_text(answer_path) or
            ((retrieval_log or {}).get("question_summary") or "" if isinstance(retrieval_log, dict) else "")))
    # Rule 4 takes retrieval_log (generalized invented-label grounding)
    results.append(check_rule_4_no_invented_label(text, retrieval_log))
    # Rule 21 checks retrieval_log structure (vocab consultation), not answer body (§4.5)
    results.append(check_rule_21_vocab_gap_disclosure(text, retrieval_log))
    # Rule 23 derives expected cross-WG specs from theme×WG matrix SoT, not a literal spec number
    results.append(check_rule_23_cross_wg(text, retrieval_log))
    # Rule 24 는 audit trail 전용 요구(self-bias 표지 존재)만 본다. 본문 누출 금지 방향은
    # PRIMARY_FORBIDDEN_TERMS + AUDIENCE-LEAK 이 같은 리터럴로 이미 덮는다.
    is_primary = "_audit_trail" not in answer_path.name
    if not is_primary:
        results.append(check_rule_24_feature_catalog(text))
    # Rule 26 takes retrieval_log
    results.append(check_rule_26_capability_enums_verbatim(text, retrieval_log))
    # UNPROBED-ABSENCE (P-029/FR-029) — absence/non-retrievability 주장은 전수 probe 동반 (advisory)
    results.append(check_unprobed_absence_claims(text, retrieval_log))
    # CITATION-EXISTENCE (날조 차단) — blocking
    results.append(check_citation_existence(text, retrieval_log))
    # 웹 인용의 문서 ID와 연결 정보를 검사한다.

    results.append(check_web_receipt_binding(text, retrieval_log))
    # ATTRIBUTION-RECEIPT (per-identifier defining receipt) — blocking. A location/
    # granularity claim about identifier X must be backed by X's OWN defining receipt;
    # a sibling identifier's receipt or a mid-verbatim mention of X does not ground it
    # (mention ≠ definition). Runs on BOTH files — the attribution surface lives in the
    # primary prose/tables and in the trail's correction blocks alike.
    results.append(check_attribution_defining_receipts(text, retrieval_log))
    # EXTERNAL-NORMATIVE (§0.4.7d / Rule 1 C) — recognized-spec-id external standard cited at
    # full authority must carry spec-id + locator + verbatim and may not solely override the
    # corpus verdict. Runs on BOTH files (primary verdict line + audit_trail ledger rows). blocking.
    results.append(check_external_normative_citation(text))
    # 부재 진술의 DIRECT 행을 확인한다.

    results.append(check_decisive_absence_overclaim(text, retrieval_log))
    # UD 규격·artifact 이름의 문자열 포함 여부를 확인한다.

    results.append(check_decisive_evidence_exhaustion(text, retrieval_log))
    # edition과 수량을 대조한다.

    results.append(check_peripheral_specificity_grounding(text, retrieval_log))
    # 규칙별 검사 함수 호출

    for _gate in _ARCHETYPE_GATES:
        results.append(_gate(text))
    # AUDIENCE LEAK — primary only / FR-022 artifact check — audit-trail only
    if is_primary:
        results.append(check_audience_leak_primary(text))
        # Rule 29·30 검사

        results.append(check_rule_29_retrieval_coverage(text, retrieval_log))
        results.append(check_rule_30_clause_absence_toc_sweep(text, retrieval_log, answer_path))
        # Rule 33 검사

        results.append(check_rule_33_hit_disposition(text, retrieval_log))
        # 회수 원장 ↔ 본문 대조 advisory 게이트는 Rule 29/30/33 과 같은 log 를 읽는다.
        # 같은 사실의 중복 보고를 줄이도록 primary 에서 실행한다. 원장에 보존된 범위가
        # 대조 범위를 정하므로 원장이 얇은 답변에서는 advisory 신호로 해석한다.
        results.append(check_rule_3_zero_hit_gap_disclosure(text, retrieval_log))
        results.append(check_rule_8_capability_probe_disclosure(text, retrieval_log))
        results.append(check_rule_14_section_citation_grounding(text, retrieval_log))
        results.append(check_rule_22_vocab_gap_accounting(text, retrieval_log))
        results.append(check_rule_28_multihop_reference_followup(text, retrieval_log))
        results.append(check_rule_6_ie_variant_family_completeness(text, retrieval_log))
        # Rule 32 검사

        results.append(check_rule_32_deliberation_consumption(text, retrieval_log))
        # R47·48의 span과 본문 대조

        _trail = _sibling_trail_text(answer_path)
        results.append(check_answer_quote_provenance(text, retrieval_log, _trail, answer_path))
        results.append(check_fetched_body_consumption(text, retrieval_log, _trail))
        # R51 — the artifact-side precondition of the two above: a log that DECLARES
        # preserved bodies must carry them, hash-bound to the ledger that points at them.
        results.append(check_retrieval_log_body_integrity(retrieval_log, retrieval_log_path))
        # §0.8a (blocking) — conflict-framed answer must not reframe an out-of-corpus
        # opposing authority as verdict strength (primary carries the verdict sentence).
        results.append(check_conflict_adjudication(text))
        # R49 / Rule 34 (blocking, trigger-conditional) — where the normative body does not
        # fix the quantity, both axes must be stated and the back-port absence receipted.
        # primary + trail: the routing claim lives in the reader-facing prose, its probe
        # record in the trail, so the pair is judged together.
        results.append(check_normative_silence_routing(text, retrieval_log, _trail or ""))
        # R50 산출물 해시 대조

        results.append(check_answer_hand_patch(answer_path, retrieval_log))
        # R52 (blocking, trigger-conditional) — a no-change claim about a cited spec needs
        # THAT spec's owning-WG change-request partition probed, or disclosed as unopened.
        results.append(check_cr_partition_routing(text, retrieval_log, _trail or ""))
    else:
        results.append(check_audit_trail_artifacts(text))  # FR-022 record→check closure
        results.append(check_audit_trail_quant_grounding(text))  # FR-031 §0.8 quant-verdict grounding
        results.append(check_claim_grounding(text, retrieval_log))  # CLAIM-GROUNDING (Rule 17 enforced)
        results.append(check_absence_receipts(text, retrieval_log))  # ABSENCE-RECEIPT (§0.5 enforced)
        results.append(check_attempt_log(text))  # ATTEMPT-LOG (advisory, §0.4.7b / R25)
        # REVIEW-INDEPENDENCE (blocking) — a review round's disposition verdicts must be
        # settled against evidence RE-OPENED for the disposition, never against the answer's
        # own body or its own structuring document. trail-only: dispositions are an internal-
        # audit surface (audience separation keeps them out of the primary).
        results.append(check_review_independence(text))
        # §0.8a-ii (advisory) — self-refutation log adjudicated by a single shared test
        # oracle = circular self-test (the trail carries the self-refutation block).
        results.append(check_conflict_self_refutation(text))

    # 결과를 tier로 분류한다. 적용 대상 없음과 unknown은 개별 상태를 유지한다.

    applic = _archetype_applicability(text, retrieval_log)
    for r in results:
        r["tier"] = _tier(r["rule"])
        fam = _family_for(r["rule"])
        r["applicable"] = True
        if fam is not None and not applic.get(fam, True):
            r["tier"] = "na"          # archetype not present in this answer
            r["applicable"] = False
            continue
        if _rule_postdates_artifact(r["rule"], provenance):
            r["tier"] = "unknown"
            # 기존 판정 불가 사유가 있으면 구분자 뒤에 규칙 도입 시점 사유를 추가한다.
            note = ("rule postdates artifact (produced against taxonomy_max_rule "
                    f"{provenance['ruleset_fingerprint']['taxonomy_max_rule']})")
            prior = (r.get("unknown") or "").strip()
            r["unknown"] = f"{prior} | {note}" if prior else note
        elif r.get("unknown"):
            r["tier"] = "unknown"
    blocking = [r for r in results if r["tier"] == "block"]
    advisory = [r for r in results if r["tier"] == "advisory"]
    na = [r for r in results if r["tier"] == "na"]
    unknown = [r for r in results if r["tier"] == "unknown"]
    scored = [r for r in results if r["tier"] not in ("na", "unknown")]
    passed = sum(1 for r in scored if r["passed"])
    total = len(scored)
    block_passed = sum(1 for r in blocking if r["passed"])
    return {
        "answer": str(answer_path.relative_to(PROJECT_ROOT)
                      if answer_path.is_relative_to(PROJECT_ROOT) else answer_path),
        "lines": len(text.splitlines()),
        "passed": passed,
        "total": total,
        "na_total": len(na),
        "unknown_total": len(unknown),
        "ratio": f"{passed}/{total} ({100*passed/total:.0f}%)" if total else "0/0 (n/a)",
        "block_passed": block_passed,
        "block_total": len(blocking),
        "block_failed": [r for r in blocking if not r["passed"]],
        "advisory_failed": [r for r in advisory if not r["passed"]],
        "unknown_checks": unknown,
        "results": results,
    }


def _infer_retrieval_log_path(answer_path: Path) -> Path | None:
    """답변 path → 대응 retrieval log path 추론.

    1순위: 같은 case 디렉토리의 retrieval_log*.json (sr_standards_board fresh-session).
    2순위: 레거시 q1-q4 명명 (logs/capability/answer/improvements/).
    없으면 None — Rule 26은 retrieval_log 없이도 meta-only 패턴으로 동작.
    """
    # 1) same case directory (sr_standards_board fresh-session deliverables)
    for c in sorted(answer_path.parent.glob("retrieval_log*.json")):
        return c
    # 2) legacy q[1-4] naming
    name = answer_path.name.lower()
    m = re.search(r"q([1-4])", name)
    if not m:
        return None
    q = f"q{m.group(1)}"
    candidates = [
        PROJECT_ROOT / f"logs/capability/answer/improvements/{q}_retrieval_log_v3_dryrun.json",
        PROJECT_ROOT / f"logs/capability/answer/improvements/{q}_retrieval_log.json",
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--answer", help="Single answer .md path")
    ap.add_argument("--all", action="store_true", help="Audit all board deliverables (docs/capability/answer/cases/**/*spectra_answer*.md)")
    ap.add_argument("--strict", action="store_true", help="blocking 계층 실패(block_passed < block_total) 시 exit 1. advisory · n/a · 판정 불가는 exit 에 영향 없음")
    ap.add_argument("--retrieval-log", help='명시적으로 사용할 retrieval log 경로. 로그를 받는 각 규칙에 전달')
    ap.add_argument("--verbose", "-v", action="store_true",
                    help='통과·n/a를 포함한 모든 rule 결과 출력. 기본 출력에도 실패·note·unknown·vacuous 포함')
    ap.add_argument("--doctrine-scan", action="store_true",
                    help="Scan system_prompt.md for teaching-to-the-test / provenance cruft (P1/P3/P7, BLOCKING)")
    ap.add_argument("--code-neutrality", action="store_true",
                    help="Scan pipeline CODE (audit/retrieve/generate) for teaching-to-the-test instance literals (meta-guard, BLOCKING)")
    ap.add_argument("--doctrine-dedication", action="store_true",
                    help="Scan system_prompt.md rules for question-family dedication — a decision "
                         "criterion keyed on a closed list of domain surface forms (meta-guard, "
                         "ADVISORY; add --strict to gate)")
    ap.add_argument("--rule-inventory", action="store_true",
                    help="Print the blocking-tier token table and its count (measured, not asserted)")
    args = ap.parse_args()

    if args.rule_inventory:
        print("=" * 78)
        print("Blocking-tier rule tokens (--strict gates on these only)")
        print("=" * 78)
        for i, tok in enumerate(_BLOCKING_RULE_TOKENS, 1):
            print(f"  {i:2d}. {tok}")
        print(f"\n_BLOCKING_RULE_TOKENS: {len(_BLOCKING_RULE_TOKENS)} entries, "
              f"{len(set(_BLOCKING_RULE_TOKENS))} unique")

        base = _doctrine_rules_without_gate()
        drifted = []
        for ax in _registry_axes():
            der = ax["derived"]
            print()
            print("=" * 78)
            print(f"Cross-check axis: {ax['axis']} ({_REGISTRY_AXIS_LABELS[ax['axis']]})")
            print("=" * 78)
            for k in sorted(der, key=lambda s: (len(s), s)):
                print(f"  {der[k]}")
            print(f"\n  derived: {len(der)}")
            if ax["status"] == "no_registry":
                print("  registry: absent/unreadable — axis derived alone, not cross-checked")
            elif ax["status"] == "doctrine_unreadable":
                print("  doctrine SoT unreadable — axis not computed")
            elif ax["status"] == "undeclared":
                print("  🔴 registry: present but does NOT declare this axis — DRIFT")
                drifted.append(ax["axis"])
            elif ax["status"] == "ok":
                print(f"  registry: declares the same {len(ax['declared'])} ✅")
            else:
                dec, keys = ax["declared"], set(der)
                print(f"  🔴 registry: declares {len(dec)} — DRIFT vs derived {len(keys)} "
                      f"(derived-only {sorted(keys - dec)}, declared-only {sorted(dec - keys)})")
                drifted.append(ax["axis"])
        tier_drift = _registry_tier_drift()
        print()
        print("=" * 78)
        print("Cross-check: registry tier / blocking_token / counts vs this module")
        print("=" * 78)
        for p in tier_drift:
            print(f"  {p}")
        if tier_drift:
            print(f"\n  🔴 {len(tier_drift)} disagreement(s) — DRIFT")
            drifted.append("tier_and_counts")
        else:
            print("  registry agrees ✅")
        print(f"\n  doctrine Rules: {base['doctrine_rules_total']}, "
              f"gated: {base['gated_rules_total']}")
        # 등록부와 구현이 불일치하면 실패를 반환한다.

        if drifted:
            print(f"\n🔴 REGISTRY DRIFT on {len(drifted)} axis/axes: {', '.join(drifted)}")
            sys.exit(1)
        sys.exit(0)

    if args.code_neutrality:
        targets = _code_neutrality_targets()
        exempt = _code_neutrality_exempt()
        res = check_pipeline_code_neutrality(targets)
        print("=" * 78)
        print("Code neutrality scan — pipeline CODE (meta-guard: instance literal in comparison / regex source)")
        print("=" * 78)
        print(f"scanned {len(targets)} module(s): {', '.join(t.name for t in targets)}")
        if exempt:
            print(f"exempt  {len(exempt)} test module(s): {', '.join(t.name for t in exempt)}")
        mark = "✅" if res["passed"] else "🔴"
        print(f"{mark} {res['rule']}")
        for v in res["violations"]:
            print(f"   ↳ {v}")
        if res["passed"]:
            print('\n0 violations — no configured instance-literal patterns found in the scanned comparison and regex source.')
        else:
            print(f"\n🔴 {len(res['violations'])} violation(s): derive the value from a SoT "
                  f"(feature_catalog / cross_wg matrix / domain_synonyms), do not hardcode the instance.")
        sys.exit(0 if res["passed"] else 1)

    if args.doctrine_scan:
        sp = Path(__file__).resolve().parent / "system_prompt.md"
        res = check_system_prompt_neutrality(sp.read_text())
        print("=" * 78)
        print("Doctrine neutrality scan — system_prompt.md (P1/P3/P7 teaching-to-the-test)")
        print("=" * 78)
        mark = "✅" if res["passed"] else "🔴"
        print(f"{mark} {res['rule']}")
        for v in res["violations"]:
            print(f"   ↳ {v}")
        if res["passed"]:
            print('\n0 violations — no configured P1/P3/P7 evaluation-instance or provenance patterns found.')
        else:
            print(f"\n🔴 {len(res['violations'])} violation(s): move worked examples to the lessons "
                  f"store, strip header provenance cruft (P1/P3/P7).")
        sys.exit(0 if res["passed"] else 1)

    if args.doctrine_dedication:
        sp = Path(__file__).resolve().parent / "system_prompt.md"
        res = check_doctrine_question_family_dedication(sp.read_text(encoding="utf-8"))
        print("=" * 78)
        print("Doctrine dedication scan — system_prompt.md rules keyed on a closed surface-form list")
        print("=" * 78)
        mark = "✅" if res["passed"] else "⚠️"
        print(f"{mark} {res['rule']}")
        for v in res["violations"]:
            print(f"   ↳ {v}")
        if res["passed"]:
            print('\n0 findings — no configured question-family dedication patterns found in the scanned rules.')
        else:
            shown, total = len(res["violations"]), res["violation_total"]
            more = f" (showing {shown})" if total > shown else ""
            print(f"\n⚠️  {total} finding(s){more}: restate the criterion as the structural property "
                  f"being tested, or derive the vocabulary from a data SoT "
                  f"(spec_registry / domain_synonyms / feature_catalog).")
        # Advisory tier: the findings are a doctrine-refactor backlog, not a defect that
        # must stop the run. --strict is the opt-in that turns the signal into a gate.
        sys.exit(1 if (args.strict and not res["passed"]) else 0)

    if args.all:
        # 실제 case 디렉터리를 glob으로 찾는다.

        targets = sorted(
            (PROJECT_ROOT / "docs/capability/answer/cases").rglob("*spectra_answer*.md")
        )
    elif args.answer:
        targets = [Path(args.answer).resolve()]
    else:
        ap.error("--answer or --all required")

    if not targets:
        ap.error("감사할 답변 파일이 없습니다. --answer로 실제 답변 파일을 지정하세요.")

    print("=" * 78)
    print("답변 자동 audit (auto-verifiable Rule subset + advisory backstops)")
    print("=" * 78)

    all_results = []
    for t in targets:
        log_path = Path(args.retrieval_log) if args.retrieval_log else _infer_retrieval_log_path(t)
        try:
            r = audit_answer_file(t, log_path)
        except (OSError, ValueError) as exc:
            ap.error(str(exc))
        all_results.append(r)
        block = f"{r['block_passed']}/{r['block_total']} blocking"
        na_tag = f"  |  {r['na_total']} n/a" if r.get("na_total") else ""
        unk_tag = f"  |  {r['unknown_total']} 판정 불가" if r.get("unknown_total") else ""
        print(f"\n[{t.name}] {r['ratio']}  |  {block}{na_tag}{unk_tag}  ({r['lines']} lines)")
        for chk in r["results"]:
            # 기본 출력에는 실패 외 notes·unknown·vacuous도 포함한다.
            if chk["tier"] == "na":
                if args.verbose:
                    print(f"  ➖ Rule {chk['rule']} [n/a — archetype not present]")
                continue
            # 판정 불가는 verbose 와 무관하게 항상 사유와 함께 찍는다 — 검사할 근거가
            # 없었다는 사실을 조용히 넘기는 것이 이 게이트가 고치려는 결함 자체다.
            if chk["tier"] == "unknown":
                print(f"  ❔ Rule {chk['rule']} [판정 불가 — 검사 근거 부재]")
                print(f"     ↳ {chk.get('unknown') or chk.get('note') or '사유 미기재'}")
                continue
            # 적용 대상 없음 결과를 별도로 출력한다.

            vacuous = bool(chk.get("vacuous"))
            if chk["passed"] and not args.verbose and not vacuous:
                # notes는 verbose와 관계없이 출력한다.

                if chk.get("note"):
                    print(f"  ✅ Rule {chk['rule']}")
                    print(f"     ↳ {chk['note']}")
                continue
            if chk["passed"]:
                mark = "◻️" if vacuous else "✅"
            else:
                mark = "🔴" if chk["tier"] == "block" else "⚠️"
            tag = " [BLOCKING]" if chk["tier"] == "block" else " [advisory]"
            state = " [공허한 통과 — 대상 0건]" if vacuous else ""
            print(f"  {mark} Rule {chk['rule']}{tag}{state}")
            if not chk["passed"]:
                for v in chk["violations"]:
                    print(f"     ↳ {v}")
            if chk.get("note") and (vacuous or not chk["passed"]):
                # A partially-unjudgeable check prints its unjudged count even when it
                # FAILED on the rest: "8 violations" and "8 violations + 12 unchecked" are
                # different findings, and only one of them is honest about its coverage.
                print(f"     ↳ {chk['note']}")

    # Summary — strict exit gates ONLY on blocking-tier failures (advisory = informational)
    total_passed = sum(r["passed"] for r in all_results)
    total_total = sum(r["total"] for r in all_results)
    total_na = sum(r.get("na_total", 0) for r in all_results)
    block_passed = sum(r["block_passed"] for r in all_results)
    block_total = sum(r["block_total"] for r in all_results)
    n_block_fail = sum(len(r["block_failed"]) for r in all_results)
    n_adv_fail = sum(len(r["advisory_failed"]) for r in all_results)
    # vacuous(검사 대상 0건)를 blocking/advisory별로 별도 집계한다.
    # 이 결과도 위 통과 수에는 포함되므로, 실제 대상을 검사한 통과와 구분해 출력한다.
    # unknown은 앞선 집계에서 통과 수와 전체 수에서 제외된다.
    # 아래 집계는 표시용이며 각 규칙의 판정과 종료 코드를 변경하지 않는다.
    vacuous_by_tier = {"block": [], "advisory": []}
    evaluated_by_rule = {}
    for r in all_results:
        for chk in r["results"]:
            if chk["tier"] not in vacuous_by_tier:
                continue
            key = (chk["tier"], chk["rule"].split(" ")[0])
            tally = evaluated_by_rule.setdefault(key, [0, 0])
            tally[0] += 1
            if chk.get("vacuous"):
                tally[1] += 1
                vacuous_by_tier[chk["tier"]].append((r, chk))
    unchecked = vacuous_by_tier["block"]
    pct = f"{100*total_passed/total_total:.0f}%" if total_total else "n/a"
    print(f"\n{'=' * 78}")
    total_unknown = sum(r.get("unknown_total", 0) for r in all_results)
    print(f"Overall: {total_passed}/{total_total} ({pct})  |  {total_na} n/a (archetype-excluded)")
    if total_unknown:
        print(f"판정 불가: {total_unknown}건 — 검사 근거(본문/원장)가 산출물에 없어 통과·실패 "
              "어느 쪽으로도 세지 않음 (위 ❔ 사유 참조)")
    print(f"BLOCKING: {block_passed}/{block_total} passed  |  {n_block_fail} blocking fail, "
          f"{n_adv_fail} advisory fail (advisory = non-gating)")
    for tier, tier_label in (("block", "blocking"), ("advisory", "advisory")):
        rows = vacuous_by_tier[tier]
        if not rows:
            continue
        print(f"공허한 통과 {tier_label}: {len(rows)}건 ◻️ (대상 0건) "
              f"— 위 통과 수에 포함돼 있으나 '검사해서 통과'가 아님")
        by_rule = {}
        for r, c in rows:
            by_rule.setdefault(c["rule"].split(" ")[0], []).append(
                Path(r["answer"]).parent.name)
        for rule_id, cases in sorted(by_rule.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            evaluated, _vac = evaluated_by_rule[(tier, rule_id)]
            head = ", ".join(sorted(set(cases))[:4])
            more = f" 외 {len(set(cases)) - 4}건" if len(set(cases)) > 4 else ""
            # 모든 검사 대상이 없는 경우를 별도로 요약한다.

            all_tag = " ← 전건 공허(판정 0건)" if len(cases) == evaluated else ""
            print(f"  ◻️ Rule {rule_id}: {len(cases)}/{evaluated}건 — {head}{more}{all_tag}")

    if args.strict and block_passed < block_total:
        print(f"\n🔴 STRICT FAIL: {n_block_fail} blocking-tier violation(s).")
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
