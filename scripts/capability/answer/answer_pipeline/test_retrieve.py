#!/usr/bin/env python3
"""test_retrieve.py — retrieve / generate_answer 통합 작동 검증.

Spec: scripts/capability/answer/answer_pipeline/retrieve.py + generate_answer.py
Cycle: 2026-05-29 cycle-05 (파일명 v3 suffix 제거 + import 정정)
LLM 호출: 0건 (Qdrant + filesystem만).

배경: Phase α 진단에서 `expand_query_with_synonyms` 함수가 정의만 있고
callee 0건 (dead code)이었음. 이런 "기능 분류 ↔ 실제 작동" gap을 통합 테스트로 감시.

기본 명령은 RAN1~5의 실제 사전과 기능 카탈로그, Qdrant를 대조한다.
--portable과 unittest discover는 배포한 규격 선언과 임시 입력을 사용한다.
실제 조회 결과와 의미 검색 품질은 이 범위에서 측정하지 않는다.

실행:
  python3 scripts/capability/answer/answer_pipeline/test_retrieve.py --portable
  python3 scripts/capability/answer/answer_pipeline/test_retrieve.py

종료 코드: 0=선택한 범위 전부 성공, 1=실패·오류·건너뛴 검사 있음

## Changelog

- v1.2: live partition 불일치의 AssertionError 전파 + 생성 로그를 임시 디렉토리에 격리
- cross-lingual bridge: 순한국어 query → 영문 ts_terms 확장 회귀 가드 2종 추가
  (matcher 가 사전의 기존 `korean` 표면형을 activator 로 읽는지 + str-typed korean 비충돌)
- cycle-05 (2026-05-29): rename test_retrieve_v3.py → test_retrieve.py + import path 정정
- cycle-01 (2026-05-14): D16/dead-code 회귀 방지 11 cases 추가
"""

from __future__ import annotations

__version__ = "1.2.0"

import argparse
from contextlib import redirect_stdout
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
PIPELINE_DIR = PROJECT_ROOT / "scripts/capability/answer/answer_pipeline"
SPEC_CHAPTER_MAP_PATH = PROJECT_ROOT / "docs/tsg/build/standards/spec_chapter_map.yaml"
sys.path.insert(0, str(PIPELINE_DIR))


def _wg_label_number(label):
    """"RAN{N}" 라벨 → WG 번호."""
    m = re.fullmatch(r"RAN([1-5])", str(label or "").strip())
    return int(m.group(1)) if m else None


def _sot_wg_number(entry: dict, spec: str, wg_block: dict):
    """SoT YAML 만으로 계산한 기대 WG 번호.

    검증 대상 코드(spec_registry / retrieve)를 쓰지 않고 YAML 을 직접 읽는다 — 같은 함수로
    기대값과 실제값을 만들면 dispatch 회귀를 못 잡는 동어반복 테스트가 된다.
    """
    label = entry.get("wg")
    if not label:
        m = re.match(r"\d{2}\.(\d)\d{2}(?:-\d+)?$", str(spec).strip())
        label = wg_block.get(m.group(1), "") if m else ""
    return _wg_label_number(label)


def _seed_specs(cfg: dict) -> set:
    """retrieval seed 묶음에서 참조된 spec 번호 집합."""
    return ({s for s, _ in cfg.get("section_prefixes", [])}
            | {s for s, _ in cfg.get("capability_patterns", [])})


def _live_qdrant(test: unittest.TestCase):
    """가용성 확인이 실패하거나 시험이 SKIP해도 생성한 client를 정리한다."""
    from qdrant_client import QdrantClient
    client = QdrantClient(host="localhost", port=6333, timeout=2)
    test.addCleanup(client.close)
    collections = client.get_collections()
    return client, collections


class TestDomainVocabIntegration(unittest.TestCase):
    """Rule 21/22 — domain vocab consultation의 코드 레벨 동작 검증."""

    def test_load_domain_synonyms_returns_non_empty_for_all_ran(self):
        """RAN1~5 모두 domain_synonyms.json이 로드 가능해야 한다."""
        from retrieve import load_domain_synonyms

        for ran in [1, 2, 3, 4, 5]:
            d = load_domain_synonyms(ran)
            self.assertTrue(d, f"RAN{ran} domain_synonyms.json 로드 실패")
            self.assertIn("synonyms", d, f"RAN{ran} 'synonyms' key 없음")
            self.assertGreater(len(d["synonyms"]), 0,
                               f"RAN{ran} synonym group 0개")

    def test_expand_query_includes_original(self):
        """expand_query 결과는 원본 query를 항상 포함해야 한다."""
        from retrieve import expand_query_with_synonyms

        q = "Rel-16 eType-II codebook"
        out = expand_query_with_synonyms(q, ran_number=1)
        self.assertIn(q, out, "expanded queries에 원본 query 누락")

    def test_expand_query_expands_via_synonyms(self):
        """ts_terms에 일치하는 query면 다른 ts_terms도 추가되어야 한다."""
        from retrieve import expand_query_with_synonyms

        # 'beam'은 사전에 등재된 ts_term이어야 함
        out = expand_query_with_synonyms("beam management", ran_number=1)
        # 'beam' 매칭 → 다른 beam-related terms (TCI, QCL, SSB 등)가 추가됨
        self.assertGreater(len(out), 1,
                           "beam-related query에 대해 expansion 발생 안 함 (dead code 가능)")

    def test_korean_query_triggers_english_expansion(self):
        """순한국어 query도 영문 ts_terms 확장을 트리거해야 한다 (cross-lingual bridge).

        근본 결함: 과거 matcher가 영문 ts_terms 만 query 와 대조 → 순한국어 query는
        구조적으로 synonym 확장을 못 일으킴. fix = 사전의 기존 `korean` 표면형을
        activator 로 함께 읽음. 본 테스트는 특정 용어가 아니라 메커니즘을 검증한다
        (teaching-to-the-test 회피): korean 리스트가 있는 임의 group 의 한국어 표면형으로
        질의하면 그 group 의 영문 ts_terms 가 확장 결과에 등장해야 한다.
        """
        from retrieve import load_domain_synonyms, expand_query_with_synonyms

        d = load_domain_synonyms(1)
        # korean list 표면형과 영문 ts_terms 를 모두 가진 group 하나를 데이터에서 선택
        target = None
        for name, info in d["synonyms"].items():
            if not isinstance(info, dict):
                continue
            korean = info.get("korean", [])
            if isinstance(korean, list) and korean and info.get("ts_terms"):
                target = (name, korean[0], info["ts_terms"])
                break
        self.assertIsNotNone(target, "RAN1 사전에 korean 리스트+ts_terms 보유 group 부재")
        name, ko_surface, ts_terms = target

        out = expand_query_with_synonyms(ko_surface, ran_number=1)
        self.assertIn(ko_surface, out, "확장 결과에 원본 한국어 query 누락")
        # 그 group 의 영문 ts_terms 중 적어도 하나가 확장에 포함돼야 (cross-lingual bridge)
        self.assertTrue(any(t in out for t in ts_terms),
                        f"🔴 순한국어 '{ko_surface}'({name}) → 영문 ts_terms 확장 실패 "
                        f"(cross-lingual matcher 회귀). out={out}")

    def test_korean_field_str_typed_no_crash(self):
        """korean 필드가 str(RAN5 설명문 관례)이어도 list+str TypeError 없이 동작해야 한다."""
        from retrieve import expand_query_with_synonyms, identify_activated_groups

        # RAN5 는 korean 이 str(설명문) — str→[str] coercion 검증 (crash 없으면 PASS)
        try:
            expand_query_with_synonyms("test environment", ran_number=5)
            identify_activated_groups("test environment", ran_number=5)
        except TypeError as e:
            self.fail(f"🔴 str-typed korean 필드에서 TypeError: {e}")

    def test_build_vocab_snapshot_structure(self):
        """build_vocab_snapshot이 Rule 21/22가 요구하는 필드를 모두 반환해야 한다."""
        from retrieve import build_vocab_snapshot

        snap = build_vocab_snapshot("Rel-16 eType-II codebook", ran_number=1)
        # Required keys per Rule 21/22
        required_keys = [
            "ran_number", "synonyms_version", "activated_synonym_groups",
            "spec_mappings", "work_item_mappings", "expanded_queries",
            "capability_alias_map", "vocab_gaps",
        ]
        for k in required_keys:
            self.assertIn(k, snap, f"vocab snapshot에 '{k}' field 누락 (Rule 21/22 위반)")

    def test_vocab_gaps_or_alias_present(self):
        """Q1 critical term: 사전에 alias 등재됐거나 (F-2.0 후) vocab_gaps에 disclose돼야 한다 (F-2.0 전).

        F-2.0 fix 후 BASE/RAN1-5 v2.1.0부터 eType-II/typeII-r16/paramCombination이
        codebook_typeII synonym group에 등재됨 → gap 0건이 정상.
        F-2.0 전에는 미등재 → gap disclose가 정상.

        Either case → PASS (시스템 상태와 일관성 검증).
        """
        from retrieve import build_vocab_snapshot, identify_activated_groups

        query = "Rel-16 Enhanced Type-II eType-II typeII-r16"
        snap = build_vocab_snapshot(query, ran_number=1)
        gaps_text = " ".join(snap["vocab_gaps"])
        groups = identify_activated_groups(query, ran_number=1)
        group_names = [g["group"] for g in groups]

        # Case A (F-2.0 후): codebook_typeII group이 매칭되고 gap 0건
        case_a = ("codebook_typeII" in group_names) and (len(snap["vocab_gaps"]) == 0)
        # Case B (F-2.0 전): vocab_gaps에 eType-II disclose
        case_b = "eType-II" in gaps_text

        self.assertTrue(case_a or case_b,
                        f"🔴 사전 alias도 미등재 & vocab_gaps에도 disclose 안 됨. "
                        f"matched_groups={group_names}, gaps_count={len(snap['vocab_gaps'])}")
        # 정보: 현재 상태가 Case A인지 B인지 표시
        if case_a:
            print(f" [F-2.0 ✅ 적용 상태 — codebook_typeII alias 등재]", end="")
        else:
            print(f" [F-2.0 미적용 — gap disclose]", end="")

    def test_capability_alias_map_carries_registered_aliases(self):
        """사전 그룹의 capability_aliases 가 capability_alias_map 으로 옮겨져야 한다.

        활성 그룹의 별칭은 전부, 그룹을 활성화하지 않는 별칭 키는 질문에 나왔을 때 실린다.
        기대값은 실제 사전에서 읽는다(사전이 바뀌어도 이 시험은 투영만 본다).
        """
        from retrieve import DOMAIN_SYNONYMS_PATH_TEMPLATE, build_vocab_snapshot

        syn = json.loads(Path(str(DOMAIN_SYNONYMS_PATH_TEMPLATE).format(N=1)).read_text())
        aliases = syn["synonyms"]["codebook_typeII"]["capability_aliases"]
        ts_lower = {t.lower() for t in syn["synonyms"]["codebook_typeII"]["ts_terms"]}

        snap = build_vocab_snapshot("Rel-16 eType-II codebook", ran_number=1)
        self.assertEqual(snap["capability_alias_map"].get("eType-II"), aliases["eType-II"])
        for key in aliases:
            self.assertIn(key, snap["capability_alias_map"])

        non_activators = [k for k in aliases if k.lower() not in ts_lower]
        self.assertTrue(non_activators, "그룹을 활성화하지 않는 별칭 키가 사전에 없다 — 대조 대상 재선정 필요")
        key = non_activators[0]
        snap = build_vocab_snapshot(f"{key} support", ran_number=1)
        self.assertEqual(snap["capability_alias_map"].get(key), aliases[key])

    def test_ascii_terms_match_on_token_boundaries_only(self):
        """영문 사전 용어는 다른 단어 안쪽에 묻혀 있을 때 그룹을 활성화하지 않아야 한다.

        부분문자열 매칭이면 comparison → RI, calendar → CA 처럼 일반 단어가 무관한 그룹의
        맥락을 답변에 싣는다. 특정 단어 목록이 아니라 메커니즘을 본다: 다섯 WG 사전의 영문
        용어 전부를 영문자 사이에 끼우면 활성이 없어야 하고, 같은 용어를 괄호 · 복수 s ·
        한국어 조사 · camelCase 이음과 함께 쓰면 그 그룹이 활성화돼야 한다.
        """
        from retrieve import load_domain_synonyms, identify_activated_groups, _term_in_query

        checked = 0
        for ran in range(1, 6):
            for group, info in load_domain_synonyms(ran).get("synonyms", {}).items():
                if not isinstance(info, dict):
                    continue
                for term in info.get("ts_terms", []):
                    if not (term.isascii() and term[:1].isalpha() and term[-1:].isalpha()):
                        continue
                    checked += 1
                    self.assertFalse(_term_in_query(term, f"zq{term.lower()}qz"),
                                     f"RAN{ran} {group}: '{term}' 가 단어 안쪽에서 맞음")
                    for surface in (f"({term})", f"{term}s", f"{term}에서", f"the {term} case"):
                        self.assertTrue(_term_in_query(term, surface),
                                        f"RAN{ran} {group}: '{term}' 가 '{surface}' 에서 안 맞음")
                    groups = {g["group"] for g in identify_activated_groups(f"({term}) 관련", ran)}
                    self.assertIn(group, groups, f"RAN{ran} {group}: '({term})' 로 활성화 안 됨")
        self.assertGreater(checked, 0, "영문 사전 용어가 하나도 없다 — 대조 대상 재선정 필요")
        self.assertTrue(_term_in_query("codebook", "codebookParametersAddition-r16"))
        self.assertFalse(_term_in_query("CA", "calendar"))

    def test_v3_log_contains_domain_vocab_field(self):
        """generate_answer.build_v3_retrieval_log이 _domain_vocab field를 생성해야 한다.

        실제 Qdrant 호출 — 인프라 살아있어야 함. 실패 시 SKIP.
        """
        # Qdrant 인프라 check
        try:
            _live_qdrant(self)
        except Exception as e:
            self.skipTest(f"Qdrant 인프라 미가용: {e}")

        # base log 존재 check (Q1 기준)
        v2_path = PROJECT_ROOT / "logs/capability/answer/improvements/q1_retrieval_log.json"
        if not v2_path.exists():
            self.skipTest(f"v2 base log 부재: {v2_path}")

        from generate_answer import build_v3_retrieval_log
        with tempfile.TemporaryDirectory() as td:
            out_path = Path(td) / "q1_retrieval_log_v3_test.json"
            v3 = build_v3_retrieval_log("Q1", out_path,
                                      question_text="Rel-16 Enhanced Type-II codebook eType-II")
        # 핵심 검증
        self.assertIn("_domain_vocab", v3, "v3_log에 _domain_vocab field 누락")
        self.assertIn("domain_vocab_snapshot", v3["metadata"]["augmentations"],
                      "metadata.augmentations에 'domain_vocab_snapshot' 누락")

        vocab = v3["_domain_vocab"]
        self.assertEqual(vocab["ran_number"], 1)
        self.assertIsInstance(vocab["activated_synonym_groups"], list)
        self.assertIsInstance(vocab["expanded_queries"], list)
        self.assertIsInstance(vocab["vocab_gaps"], list)

class TestChapterContextIntegration(unittest.TestCase):
    """D8 — chapter context annotation 작동 검증."""

    def test_chapter_topic_inference_for_known_specs(self):
        from retrieve import infer_chapter_topic

        # 38.211 §7 = DL, §8 = SL (Q1 root cause ❷ fix)
        ctx_dl = infer_chapter_topic("38.211", "7.4.1.5.3")
        self.assertEqual(ctx_dl.get("topic"), "DL",
                         "38.211 §7.x이 DL topic으로 인식 안 됨")
        ctx_sl = infer_chapter_topic("38.211", "8.4.1.5.3")
        self.assertEqual(ctx_sl.get("topic"), "SL",
                         "38.211 §8.x이 SL topic으로 인식 안 됨")


class TestCatalogEnumeration(unittest.TestCase):
    """D5 — catalog full-enum 작동 검증."""

    def setUp(self):
        try:
            self.qc, _ = _live_qdrant(self)
        except Exception as e:
            self.skipTest(f"Qdrant 인프라 미가용: {e}")

    def test_search_with_catalog_enum_returns_required_keys(self):
        from retrieve import search_with_catalog_enum

        out = search_with_catalog_enum(
            self.qc, ran_number=1, question="Q1 test",
            ie_prefixes=["CodebookConfig"],
            section_prefixes=[("38.214", "5.2.2.2")],
            capability_patterns=[],
            top_k=5,
        )
        for k in ["semantic_queries", "ie_enums", "section_enums", "capability_enums"]:
            self.assertIn(k, out, f"catalog enum 결과에 '{k}' 누락")


class TestFeatureCatalog(unittest.TestCase):
    """F-1.0 시범 — verified feature_catalog.yaml 통합 작동."""

    def test_feature_catalog_loads(self):
        from retrieve import load_feature_catalog
        cat = load_feature_catalog()
        features = cat.get("features", [])
        self.assertGreater(len(features), 0,
                           "🔴 feature_catalog.yaml 로드 실패 또는 features 빈")
        # 각 feature는 schema 필수 필드 보유
        required = ["name", "introduced_in_release", "spec_body_terms", "related_sections"]
        for f in features:
            for k in required:
                self.assertIn(k, f, f"🔴 Feature '{f.get('name','?')}'에 필수 필드 '{k}' 누락")

    def test_q1_question_matches_typeii_features(self):
        from retrieve import identify_relevant_features
        feats = identify_relevant_features("Rel-16 Enhanced Type-II codebook eType-II")
        names = [f["name"] for f in feats]
        # Q1 핵심 feature 매칭
        has_rel16 = any("Rel-16" in n and "Type-II" in n for n in names)
        self.assertTrue(has_rel16,
                        f"🔴 Q1 query에 Rel-16 Enhanced Type-II 매칭 안 됨. matched={names}")

    def test_q3_question_matches_bfr_features(self):
        from retrieve import identify_relevant_features
        feats = identify_relevant_features("Beam Failure Detection Recovery Rel-17 multi-set")
        names = [f["name"] for f in feats]
        has_bfd = any("BFD" in n or "BFR" in n or "Beam Failure" in n for n in names)
        self.assertTrue(has_bfd,
                        f"🔴 Q3 query에 BFD/BFR feature 매칭 안 됨. matched={names}")

    def test_vocab_snapshot_includes_matched_features(self):
        from retrieve import build_vocab_snapshot
        snap = build_vocab_snapshot("Rel-16 Enhanced Type-II codebook", ran_number=1)
        self.assertIn("matched_features", snap,
                      "🔴 vocab_snapshot에 matched_features field 누락")
        self.assertGreater(len(snap["matched_features"]), 0,
                           "🔴 Q1 vocab_snapshot에 매칭된 feature 0건")

    def test_feature_carries_curator_metadata(self):
        """Feature 카탈로그가 큐레이터(Claude 자기 큐레이션)를 메타데이터로 밝히는지 확인한다."""
        from retrieve import build_vocab_snapshot
        snap = build_vocab_snapshot("Rel-16 Enhanced Type-II codebook", ran_number=1)
        for f in snap.get("matched_features", []):
            self.assertEqual(f.get("_curator"), "Claude (self-bias acknowledged)",
                              f"🔴 Feature '{f['name']}'에 curator self-bias 메타 누락")


class TestCrossWGRetrieval(unittest.TestCase):
    """D16 — spec → WG dispatch 와 cross-WG seed 도달성 검증.

    기대값은 SoT(spec_chapter_map.yaml)를 이 테스트가 직접 파싱해 만든다. assertion 에는
    spec 번호 리터럴을 쓰지 않는다: 특정 번호를 박으면 그 번호에만 맞춘 fix 가 통과하고
    (teaching-to-the-test) SoT 에 spec 이 늘어도 검증 범위가 따라 늘지 않는다.
    """

    @classmethod
    def setUpClass(cls):
        cls.raw = yaml.safe_load(SPEC_CHAPTER_MAP_PATH.read_text(encoding="utf-8")) or {}
        cls.entries = {s: (e or {}) for s, e in (cls.raw.get("spec_chapter_map") or {}).items()}
        cls.wg_block = cls.raw.get("wg_number_block") or {}
        cls.expected_wg = {s: _sot_wg_number(e, s, cls.wg_block) for s, e in cls.entries.items()}

    def test_sot_registry_resolves_wg_for_every_corpus_spec(self):
        """SoT 에 등재된 corpus spec 은 전부 WG 해석이 되어야 한다 (미해석 = fallback 오적재)."""
        self.assertGreater(len(self.entries), 0, f"🔴 SoT 비어 있음: {SPEC_CHAPTER_MAP_PATH}")
        unresolved = sorted(s for s, e in self.entries.items()
                            if e.get("in_corpus") and self.expected_wg[s] is None)
        self.assertEqual(unresolved, [], f"🔴 WG 해석 불가 corpus spec: {unresolved}")

    def test_collection_dispatch_matches_sot_for_every_registered_spec(self):
        """등재된 모든 spec 이 자기 WG 파티션 collection 으로 dispatch 되어야 한다."""
        from retrieve import get_collection_for_spec

        mismatched = []
        for spec, n in sorted(self.expected_wg.items()):
            if n is None:
                continue
            got = get_collection_for_spec(spec)
            if got != f"ran{n}_ts_sections":
                mismatched.append((spec, got, f"ran{n}_ts_sections"))
        self.assertEqual(mismatched, [], f"🔴 SoT WG 와 불일치한 dispatch: {mismatched}")

    def test_registered_specs_span_multiple_wgs(self):
        """SoT 가 2개 이상 WG 를 덮어야 cross-WG retrieval 자체가 성립한다."""
        from retrieve import get_collection_for_spec

        colls = {get_collection_for_spec(s) for s, n in self.expected_wg.items() if n}
        self.assertGreaterEqual(len(colls), 2,
                                f"🔴 dispatch 결과가 단일 collection ({colls}) — cross-WG 불가")

    def test_asn1_dispatch_targets_a_partition_that_has_asn1(self):
        """ASN.1 조회는 asn1 collection 이 실재하는 파티션으로만 가야 한다.

        없는 collection 을 조회하면 조용한 0-hit 이라 회귀가 안 보인다. 기준은 Qdrant 실측
        collection 목록(가용 시) 또는 SoT `asn1_partitions` 이며, 어느 쪽도 spec 리터럴이 아니다.
        """
        from retrieve import get_collection_for_spec

        rrc_specs = sorted(s for s, e in self.entries.items()
                           if e.get("role") == "rrc" and e.get("in_corpus"))
        self.assertEqual(len(rrc_specs), 1,
                         f"🔴 SoT 의 role=rrc spec 이 {len(rrc_specs)}개 ({rrc_specs}) — 1개여야")

        declared = {f"ran{_wg_label_number(lbl)}_ts_asn1_chunks"
                    for lbl in (self.raw.get("asn1_partitions") or [])
                    if _wg_label_number(lbl)}
        self.assertTrue(declared, "🔴 SoT 에 asn1_partitions 미기재")
        try:
            _, collections = _live_qdrant(self)
            live = {c.name for c in collections.collections}
        except unittest.SkipTest:
            raise
        except Exception:
            allowed = declared
        else:
            self.assertEqual(declared - live, set(),
                             f"🔴 SoT asn1_partitions 가 Qdrant 실측과 불일치: {declared - live}")
            allowed = declared & live

        for spec, n in sorted(self.expected_wg.items()):
            if n is None:
                continue
            got = get_collection_for_spec(spec, kind="asn1_chunks")
            self.assertIn(got, allowed, f"🔴 {spec}(RAN{n}) asn1 dispatch → 부재 collection {got}")
        # rrc spec 자신은 자기 WG 파티션에서 조회돼야 한다 (재라우팅 대상이 아님)
        rrc_wg = self.expected_wg[rrc_specs[0]]
        self.assertEqual(get_collection_for_spec(rrc_specs[0], kind="asn1_chunks"),
                         f"ran{rrc_wg}_ts_asn1_chunks",
                         "🔴 role=rrc spec 이 자기 WG asn1 collection 으로 안 감")

    def test_feature_seeds_reference_only_registered_specs_and_span_wgs(self):
        """catalog → seed 경로가 SoT 미등재 spec 을 만들지 않고, 합집합이 cross-WG 여야 한다."""
        from retrieve import feature_to_retrieval_seeds, load_feature_catalog

        feats = load_feature_catalog().get("features", [])
        self.assertGreater(len(feats), 0, "🔴 feature catalog 비어 seed 도출 경로 검증 불가")

        unregistered, wgs, seeded = set(), set(), 0
        for feat in feats:
            for spec in _seed_specs(feature_to_retrieval_seeds([feat])):
                seeded += 1
                if spec not in self.expected_wg:
                    unregistered.add(spec)
                    continue
                wgs.add(self.expected_wg[spec])
        self.assertEqual(sorted(unregistered), [],
                         f"🔴 SoT 미등재 spec 이 seed 로 생성됨 (fallback WG 로 조용히 오적재): "
                         f"{sorted(unregistered)}")
        self.assertGreater(seeded, 0, "🔴 catalog 전체에서 retrieval seed 0건")
        self.assertGreaterEqual(len(wgs), 2,
                                f"🔴 catalog seed 가 단일 WG ({wgs}) — cross-WG 답변 불가")

    def test_dry_run_enumerates_hits_in_sot_declared_wg(self):
        """cross-WG seed 를 갖는 catalog feature 로 dry-run → 실제 hit 도 SoT WG 에서 나와야."""
        try:
            _live_qdrant(self)
        except Exception as e:
            self.skipTest(f"Qdrant 인프라 미가용: {e}")

        from generate_answer import build_v3_retrieval_log
        from retrieve import feature_to_retrieval_seeds, load_feature_catalog

        def span(feat):
            return {self.expected_wg.get(s)
                    for s in _seed_specs(feature_to_retrieval_seeds([feat]))} - {None}

        feats = sorted(load_feature_catalog().get("features", []), key=lambda f: f["name"])
        if not feats:
            self.skipTest("feature catalog 비어 dry-run probe 선택 불가")
        probe = max(feats, key=lambda f: len(span(f)))
        if len(span(probe)) < 2:
            self.skipTest("cross-WG seed 를 갖는 feature 가 catalog 에 없음")

        with tempfile.TemporaryDirectory() as td:
            v3 = build_v3_retrieval_log("dry_run", Path(td) / "dry_run_retrieval_log.json",
                                        question_text=probe["name"])

        enums = v3["v3_catalog_enum"]["section_enums"]
        self.assertGreater(len(enums), 0,
                           f"🔴 '{probe['name']}' dry-run 의 section_enums 0건 (D16 회귀)")
        for e in enums:
            n = self.expected_wg.get(e["spec"])
            self.assertIsNotNone(n, f"🔴 hit spec {e['spec']} 이 SoT 미등재")
            self.assertTrue(e["collection"].startswith(f"ran{n}_"),
                            f"🔴 {e['spec']} hit 이 {e['collection']} 에서 옴 (SoT WG=RAN{n})")
            self.assertGreater(e["count"], 0, f"🔴 {e['spec']} §{e['section_prefix']} hit count 0")
        hit_wgs = {self.expected_wg[e["spec"]] for e in enums}
        self.assertGreaterEqual(len(hit_wgs), 2,
                                f"🔴 cross-WG seed 를 넣었는데 hit 이 단일 WG ({hit_wgs})")


class TestPortableVocabulary(unittest.TestCase):
    """실제 질문 CLI가 임시 사전과 기능 카탈로그에서 만드는 조회 기록을 확인한다."""

    def test_dictionary_gap_and_recovery_with_same_question(self):
        import generate_answer
        import retrieve

        query = "fixture"
        client = mock.Mock()
        catalog = mock.Mock()
        catalog.enumerate_ies_by_prefix.return_value = []
        catalog.enumerate_sections_by_prefix.return_value = [
            {"sectionNumber": "7.4.1.5", "sectionTitle": "Fixture", "chunkId": "fixture-1"}]
        modules = {
            "qdrant_client": SimpleNamespace(QdrantClient=mock.Mock(return_value=client)),
            "catalog_helpers": catalog,
            "deliberation_context": SimpleNamespace(build_deliberation_context=mock.Mock(return_value={})),
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            features = root / "feature_catalog.yaml"
            features.write_text(yaml.safe_dump({"features": [{
                "name": "Synthetic feature", "spec_body_terms": [query],
                "related_sections": [{"spec": "38.211", "section": "7.4.1.5"}],
            }]}), encoding="utf-8")
            output = root / "logs/capability/answer/improvements/sample_retrieval_log_v3_dryrun.json"

            def run_cli():
                captured = io.StringIO()
                argv = ["generate_answer.py", "--q", "sample", "--question-text", query, "--ran-number", "1"]
                with mock.patch.object(sys, "argv", argv), redirect_stdout(captured):
                    generate_answer.main()
                return captured.getvalue(), json.loads(output.read_text(encoding="utf-8"))

            with (
                mock.patch.dict(sys.modules, modules),
                mock.patch.object(generate_answer, "PROJECT_ROOT", root),
                mock.patch.object(retrieve, "DOMAIN_SYNONYMS_PATH_TEMPLATE", root / "RAN{N}.json"),
                mock.patch.object(retrieve, "FEATURE_CATALOG_VERIFIED_PATH", features),
                mock.patch.object(retrieve, "_feature_catalog", None),
            ):
                # A matching shared feature exists, but the WG dictionary is missing.
                text, log = run_cli()
                vocab = log["_domain_vocab"]
                self.assertEqual(vocab["expanded_queries"], [query])
                self.assertEqual(vocab["activated_synonym_groups"], [])
                self.assertIsNone(vocab["synonyms_version"])
                self.assertIn("domain_synonyms.json", vocab["vocab_gaps"][0])
                self.assertIn("RAN1", vocab["vocab_gaps"][0])
                self.assertIn("0 activated groups / 1 expanded queries / 1 known gaps", text)
                self.assertIn("0 IE / 0 sections / 0 cap chunks", text)
                for key in ("ie_enums", "section_enums", "capability_enums"):
                    self.assertEqual(log["v3_catalog_enum"][key], [])
                self.assertEqual(catalog.method_calls, [])
                client.close.assert_called_once_with()

                (root / "RAN1.json").write_text(json.dumps({
                    "metadata": {"version": "synthetic"},
                    "synonyms": {"example": {"ts_terms": [query, "alternative"],
                                              "related_ies_38_331": ["FixtureConfig-r17"]}},
                }), encoding="utf-8")
                text, log = run_cli()
                self.assertEqual(log["_domain_vocab"]["expanded_queries"], [query, "alternative"])
                self.assertEqual(log["_domain_vocab"]["vocab_gaps"], [])
                self.assertEqual(log["_catalog_candidate_seeds"]["ie_prefixes"], ["FixtureConfig"])
                self.assertIn("1 activated groups / 2 expanded queries / 0 known gaps", text)
                self.assertIn("0 IE / 1 sections / 0 cap chunks", text)
                catalog.enumerate_ies_by_prefix.assert_called_once_with(client, "ran2_ts_asn1_chunks", "FixtureConfig")
                catalog.enumerate_sections_by_prefix.assert_called_once_with(
                    client, "ran1_ts_sections", "7.4.1", spec="38.211")
                row, = log["v3_catalog_enum"]["ie_enums"]
                self.assertEqual((row["status"], row["count"]), ("completed", 0))
                self.assertEqual(client.close.call_count, 2)


class TestOfflineRetrievalLifecycle(unittest.TestCase):
    def test_invalid_dictionary_and_catalog_do_not_poison_corrected_retry(self):
        import retrieve
        with tempfile.TemporaryDirectory() as directory:
            dictionary = Path(directory) / "synonyms.json"
            catalog = Path(directory) / "features.yaml"
            with mock.patch.object(retrieve, "DOMAIN_SYNONYMS_PATH_TEMPLATE", dictionary), \
                    mock.patch.object(retrieve, "FEATURE_CATALOG_VERIFIED_PATH", catalog), \
                    mock.patch.object(retrieve, "_feature_catalog", None):
                for invalid in ("{", "[]", "null", '{"synonyms": []}'):
                    dictionary.write_text(invalid, encoding="utf-8")
                    self.assertEqual(retrieve.load_domain_synonyms(1), {})
                    snapshot = retrieve.build_vocab_snapshot("fixture", 1)
                    self.assertTrue(snapshot["vocab_gaps"])
                for invalid in ("", "[]", "features: null\n", "features: {}\n"):
                    catalog.write_text(invalid, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "features list"):
                        retrieve.load_feature_catalog()
                    self.assertIsNone(retrieve._feature_catalog)
                dictionary.write_text(json.dumps({"synonyms": {}}), encoding="utf-8")
                catalog.write_text("features: []\n", encoding="utf-8")
                self.assertEqual(retrieve.load_domain_synonyms(1), {"synonyms": {}})
                self.assertEqual(retrieve.load_feature_catalog(), {"features": []})

    def test_snapshot_reads_one_dictionary_version_and_reuses_matching_groups(self):
        import retrieve
        dictionary = {"metadata": {"version": "fixture"}, "synonyms": {
            "fixture_group": {"ts_terms": ["fixture", "alternative", "alternative"],
                              "korean": ["표본"]}}}
        with mock.patch.object(retrieve, "load_domain_synonyms", return_value=dictionary) as load, \
                mock.patch.object(retrieve, "load_feature_catalog", return_value={"features": []}):
            snapshot = retrieve.build_vocab_snapshot("표본", 1)
        self.assertEqual(load.call_count, 1)
        self.assertEqual(snapshot["synonyms_version"], "fixture")
        self.assertEqual(snapshot["expanded_queries"], ["표본", "fixture", "alternative"])
        self.assertEqual(snapshot["activated_synonym_groups"][0]["matched_terms"], ["표본"])

    def test_vocab_module_import_needs_no_qdrant_dependency(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("retrieve_without_qdrant", PIPELINE_DIR / "retrieve.py")
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {"qdrant_client": None}):
            spec.loader.exec_module(module)
        self.assertTrue(module._term_in_query("fixture", "fixture에서"))

    def test_live_probe_closes_client_after_success_or_unavailable_service(self):
        for unavailable in (False, True):
            client = mock.Mock()
            if unavailable:
                client.get_collections.side_effect = OSError("synthetic unavailable")
            case = unittest.TestCase()
            with self.subTest(unavailable=unavailable), \
                    mock.patch.dict(sys.modules, {"qdrant_client": SimpleNamespace(
                        QdrantClient=mock.Mock(return_value=client))}):
                try:
                    if unavailable:
                        with self.assertRaises(OSError):
                            _live_qdrant(case)
                    else:
                        opened, collections = _live_qdrant(case)
                        self.assertIs(opened, client)
                        self.assertIs(collections, client.get_collections.return_value)
                finally:
                    self.assertTrue(case.doCleanups())
            client.close.assert_called_once_with()

    def test_self_test_closes_client_on_success_failure_interrupt_and_empty_catalog(self):
        import retrieve
        feature = {"name": "synthetic", "related_sections": []}
        empty = {"ie_enums": [], "section_enums": [], "capability_enums": []}
        seeds = {"ie_prefixes": [], "section_prefixes": [], "capability_patterns": []}
        for failure in (None, RuntimeError("synthetic query error"), KeyboardInterrupt(), SystemExit()):
            client = mock.Mock()
            catalog = {"features": [] if isinstance(failure, SystemExit) else [feature]}
            search = {"side_effect": failure} if failure and not isinstance(failure, SystemExit) else {"return_value": empty}
            with self.subTest(failure=type(failure).__name__), \
                    mock.patch.dict(sys.modules, {"qdrant_client": SimpleNamespace(
                        QdrantClient=mock.Mock(return_value=client))}), \
                    mock.patch.object(retrieve, "load_feature_catalog", return_value=catalog), \
                    mock.patch.object(retrieve, "feature_to_retrieval_seeds", return_value=seeds), \
                    mock.patch.object(retrieve, "search_with_catalog_enum", **search) as query, \
                    mock.patch.object(retrieve.spec_registry, "specs", return_value=[]), \
                    redirect_stdout(io.StringIO()):
                if failure is None:
                    self.assertEqual(retrieve.main(), 0)
                else:
                    with self.assertRaises(type(failure)):
                        retrieve.main()
                client.close.assert_called_once_with()
                if isinstance(failure, SystemExit):
                    query.assert_not_called()
                with mock.patch.object(retrieve, "load_feature_catalog", return_value={"features": [feature]}), \
                        mock.patch.object(retrieve, "search_with_catalog_enum", return_value=empty):
                    self.assertEqual(retrieve.main(), 0)
                self.assertEqual(client.close.call_count, 2)


def _suite(loader, *, portable):
    if portable:
        cases = (TestChapterContextIntegration, TestPortableVocabulary, TestOfflineRetrievalLifecycle)
    else:
        cases = (TestDomainVocabIntegration, TestChapterContextIntegration, TestCatalogEnumeration,
                 TestCrossWGRetrieval, TestFeatureCatalog, TestPortableVocabulary, TestOfflineRetrievalLifecycle)
    suite = unittest.TestSuite(loader.loadTestsFromTestCase(case) for case in cases)
    if portable:
        # Explicitly select only registry checks. Other cross-WG tests inspect live partitions.
        registry_checks = {
            "test_sot_registry_resolves_wg_for_every_corpus_spec",
            "test_collection_dispatch_matches_sot_for_every_registered_spec",
            "test_registered_specs_span_multiple_wgs",
        }
        for method in loader.getTestCaseNames(TestCrossWGRetrieval):
            if method in registry_checks:
                suite.addTest(TestCrossWGRetrieval(method))
    return suite


def load_tests(loader, standard_tests, pattern):
    """Keep unittest discovery offline. Invoke the script directly for the live suite."""
    print("test_retrieve.py --portable (unittest, DB 연결 없음)", file=sys.stderr)
    return _suite(loader, portable=True)


class _CompleteResult(unittest.TextTestResult):
    """Keep individual skips visible and reserve CLI success for a complete run."""

    def wasSuccessful(self):
        return super().wasSuccessful() and not self.skipped


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--portable", action="store_true",
                        help="배포한 규격 선언과 합성 조회 기록만 검증한다 (DB 연결 없음)")
    args = parser.parse_args(argv)
    scope = "--portable (DB 연결 없음)" if args.portable else "전체 통합 (RAN1~5 사전 및 Qdrant)"
    print(f"test_retrieve.py {scope}", file=sys.stderr)
    runner = unittest.TextTestRunner(verbosity=2, resultclass=_CompleteResult)
    result = runner.run(_suite(unittest.TestLoader(), portable=args.portable))
    if result.skipped:
        print(f"검사 미완료 — 건너뛴 검사 {len(result.skipped)}건", file=sys.stderr)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
