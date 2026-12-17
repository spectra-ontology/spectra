#!/usr/bin/env python3
"""test_audit_gates.py — audit_answer.py 감사 게이트 회귀 테스트.

Spec: scripts/capability/answer/answer_pipeline/audit_answer.py
Cycle: cycle-32 (Rule 33 / R44 `UNTRIAGED-HIT` 2층화)
LLM 호출: 0건 (순수 함수 + 합성 원장. Qdrant/Neo4j 불필요, 인프라 없이 실행 가능).

왜 필요한가: 게이트는 doctrine 의 enforcement 짝이므로(FR-022), 게이트가 조용히
회귀하면 doctrine 은 문서에 남고 강제력만 사라진다 — 가장 알아채기 어려운 실패다.
실제로 이 사이클에서 Rule 33 최초 랜딩본은 사고 원장을 FAIL 로 내면서도 **결정 문서를
지목하지 못했다**(문서 id 헬퍼가 말미 숫자 그룹을 반복 제거해 TDoc id 를 한 키로 뭉갬).
"FAIL 이 나왔다"만 확인했으면 통과했을 결함이다. 그래서 여기의 assert 는 판정
(`passed`)뿐 아니라 **무엇을 지목했는가**(violation 본문)까지 본다.

fixture 는 두 층이다:
  (1) 합성 원장 — 도메인 중립 placeholder id 로 규칙의 *부류* 를 고정한다. 특정 사건에
      매이지 않고, 코퍼스·인프라 없이 어디서나 돈다.
  (2) 사고 replay — 동결 원장에서 사고 당시 상태를 재구성해 결정 문서 지목을 확인한다.
      동결 원본은 필수 입력이고, 현재 개발 원장의 판정 가능성 검사는 해당 원장이 있을 때 실행한다.
      --portable 은 개발 replay 2건을 선택에서 제외하고 합성 회귀를 실행한다.

시험체에 구체 id 가 있는 것은 code-neutrality meta-guard 와 무관하다 — 그 검사는
파이프라인의 테스트 이외 Python 모듈 전체를 스캔하며, 게이트 CODE 쪽에 사건
리터럴이 0건이어야 한다는 요구다. 시험체는 구체적인 대조군으로 판별력을 지킨다.

실행:
  python3 scripts/capability/answer/answer_pipeline/test_audit_gates.py
  (또는 pytest)

종료 코드: 0=PASS, 1=FAIL

## Changelog

- cycle-32: Rule 33 2층(rank-1 열람 진술 의무 / 기록 리스트 전체 회계 의무) +
  리더 shape 대칭 + 3상태 판정 + 문서 입자도 회귀 fixture 신설
- cycle-32: §0.8 계열 trigger 의 산문-전용 독해(inline code 는 인용이지 주장이 아님)와
  ESCAPE 는 raw 본문에서 읽는 비대칭을 양방향 대조군으로 고정
"""

from __future__ import annotations

__version__ = "1.0.0"

import copy
import argparse
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
PIPELINE_DIR = PROJECT_ROOT / "scripts/capability/answer/answer_pipeline"
sys.path.insert(0, str(PIPELINE_DIR))

import audit_answer as aa  # noqa: E402
import spec_registry  # noqa: E402  (spec 및 패턴 SoT 를 fixture 에서 함께 검증)

# 합성 원장용 중립 id — 어떤 실제 문서도 가리키지 않는다(부류 고정이 목적).
HIT = "AB-1000001-001"          # probe 가 되돌려 준 hit
SIB = "AB-1000001-007"          # 같은 문서의 형제 chunk
OTHER = "CD-2000002-001"        # 다른 문서

# 사고 replay 입력(시험체 데이터 — 게이트 CODE 가 아니라 이 파일에만 존재한다).
#
# REPLAY_SOURCE = 재현의 원본 원장(동결본). 살아 있는 케이스 원장은 재생성될 때마다
# 내용이 바뀌므로 재현 원본으로 쓸 수 없다 — 재생성 한 번이 사고 증거를 지우고,
# 그러면 이 재현은 조용히 무력해진다. 그래서 원본을 시험체로 동결해 분리한다.
# ACCIDENT_LOG(살아 있는 원장)는 "지금 원장이 판정 가능한가"만 본다.
REPLAY_SOURCE = PIPELINE_DIR / "testdata" / "rule33_replay_source_ledger.json"
ACCIDENT_LOG = (PROJECT_ROOT / "docs/capability/answer/cases/CP_modem_team"
                / "CP_modem_case_004_powercontroloffset_cdm2_epre/retrieval_log.json")
ACCIDENT_DOC = "R1-1906258"     # 사고 당시 열지 않고 버린 결정 문서
# 사고 *후* 추가된 probe 를 걸러내는 방어적 접두 필터. 동결 원본에서 이 접두로
# 걸리는 probe 는 0 건이므로 지금은 실질 무동작이다 — 재현의 충실성을 지탱하는
# 것은 이 필터가 아니라 아래 두 자기단언(확보기록 0 · 결정문서 discovery 잔존)이다.
ACCIDENT_PROBE_PREFIX = "p96b-"


def _probe(*ids, name="p1"):
    """rank 순서를 보존한 probe 레코드 1건."""
    return {"discovery_probes": [{"name": name, "all_chunkIds": list(ids)}]}


def _run(log):
    return aa.check_rule_33_hit_disposition("", log)


def _lines(res):
    return (list(res.get("violations", []))
            + ([res["note"]] if res.get("note") else [])
            + ([res["unknown"]] if res.get("unknown") else []))


class TestAuditReceiptBoundaries(unittest.TestCase):
    """An invalid receipt or a sibling collection cannot establish grounding."""

    def test_attached_particles_keep_the_spec_and_its_part_in_absence_checks(self):
        for spec, particle in (("38.331", "에"), ("38.331", "에는"), ("38.141-2", "에서")):
            with self.subTest(spec=spec, particle=particle):
                claim = f"TS {spec}{particle} 해당 조항이 없다."
                trail = _ledger(cid="—", span="—", status="미적재", claim=claim)
                row = {"spec": spec, "verdict": "OUT"}
                log = {"corpus_membership_receipts": {"records": [row]}}
                with patch.object(aa, "_qdrant_identifier_hits", return_value=[]) as live:
                    self.assertTrue(aa.check_absence_receipts(trail, log)["passed"])
                    live.assert_called_once_with(spec)
                self.assertTrue(aa.check_unprobed_absence_claims(f"{spec}은 코퍼스에 없음", log)["passed"])
                row["verdict"] = "IN"
                self.assertFalse(aa.check_absence_receipts(trail, log)["passed"])
                sweep = {"spec": spec, "sections_enumerated": 1, "candidates_read": ["1"]}
                self.assertTrue(aa.check_rule_30_clause_absence_toc_sweep(
                    claim, {"toc_sweep": sweep})["passed"])
                sweep["spec"] = "38.999"
                self.assertFalse(aa.check_rule_30_clause_absence_toc_sweep(
                    claim, {"toc_sweep": sweep})["passed"])

    def test_spec_boundaries_reject_embedded_ids_and_longer_numbers(self):
        self.assertEqual(aa._SPEC_NUM_RE.findall(
            "38.331에 138.331과 X38.331 38.3310은 38.331A 38.331_"), ["38.331"])
        trail = "## Granularity ledger\n## Adversarial counterexample\n38.331에서 확인했다."
        self.assertTrue(aa.check_audit_trail_quant_grounding(trail)["passed"])
        for invalid in ("38.3310에서", "38.331초", "38.331밀리초를"):
            self.assertFalse(aa.check_audit_trail_quant_grounding(
                trail.replace("38.331에서", invalid))["passed"])
        self.assertEqual(aa._SPEC_NUM_RE.findall(
            "TS38.331에 TR38.999에서는 TS38.141-2로부터 38.331초 38.331밀리초를"),
            ["38.331", "38.999", "38.141-2"])

    def test_external_grounding_status_uses_shared_token_boundaries(self):
        cases = (
            ("web:source-1", "loaded", False),
            ("web:source-1", "national loaded", False),
            ("—", "external-normative loaded", False),
            ("—", "external normative direct", False),
            ("web:source-1", "external-normative not loaded", True),
            ("web:source-1", "미적재", True),
        )
        for chunk, status, passed in cases:
            with self.subTest(chunk=chunk, status=status):
                result = aa.check_claim_grounding(
                    _ledger(cid=chunk, status=status), _grounded_log())
                self.assertEqual(result["passed"], passed, result)

    def test_decode_grounding_preserves_indirect_and_corroboration_statuses(self):
        cases = (
            ("loaded", False), ("national loaded", False),
            ("not loaded", True), ("미적재", True),
            ("ungrounded", True), ("decode(corroboration_only)", True),
            ("loaded decode(corroboration_only)", True),
        )
        for status, passed in cases:
            with self.subTest(status=status):
                result = aa.check_claim_grounding(
                    _ledger(cid="decode:sample-1", status=status), _grounded_log())
                self.assertEqual(result["passed"], passed, result)

    def test_scores_must_be_finite_real_numbers(self):
        for score in (float("nan"), float("inf"), -float("inf"), True):
            with self.subTest(score=score):
                node = {"chunkId": HIT, "score": score}
                self.assertFalse(aa._log_has_semantic_evidence(node))
                self.assertFalse(aa._node_is_score_bearing(node))
        for score in (0, -0.2, 0.8):
            self.assertTrue(aa._node_is_score_bearing({"score": score}))

    def test_read_counts_reject_impossible_values_and_preserve_zero_receipt(self):
        for count in (-1, float("nan"), float("inf"), True):
            with self.subTest(count=count):
                self.assertFalse(aa._read_receipt_present({"read_chars": count}))
                self.assertFalse(aa._body_receipt({"read_chars": count}))
                self.assertIsNone(aa._fetch_declaration(
                    {"chunkId_prefix": "AB-1000001", "hit_count": count}))
        self.assertTrue(aa._read_receipt_present({"read_chars": 0}))
        self.assertFalse(aa._body_receipt({"read_chars": 0}))

    def test_live_body_cache_is_collection_scoped_and_hints_are_binding(self):
        def response(path, payload):
            collection = path.split("/")[2]
            return {"result": {"points": [{"payload": {
                "chunkId": HIT, "text": collection + " source body"}}]}}

        with patch.object(aa, "_QDRANT_FULLBODY_CACHE", {}), \
                patch.object(aa, "_qdrant_post", side_effect=response) as post, \
                patch.object(aa, "_qdrant_all_collections", return_value=["first", "second"]):
            self.assertEqual(aa._qdrant_fullbody(HIT, "first"), "first source body")
            self.assertEqual(aa._qdrant_fullbody(HIT, "second"), "second source body")
            self.assertEqual(post.call_count, 2)
        with patch.object(aa, "_QDRANT_FULLBODY_CACHE", {}), \
                patch.object(aa, "_qdrant_post", return_value={"result": {"points": []}}) as post, \
                patch.object(aa, "_qdrant_all_collections", return_value=["sibling"]):
            self.assertEqual(aa._qdrant_fullbody(HIT, "declared"), "")
            self.assertEqual(post.call_count, 1)

    def test_live_body_never_splices_distinct_observations(self):
        points = [{"payload": {"chunkId": HIT, "text": body}}
                  for body in ("first source sentence", "second source sentence")]
        with patch.object(aa, "_QDRANT_FULLBODY_CACHE", {}), \
                patch.object(aa, "_qdrant_post", return_value={"result": {"points": points}}):
            self.assertIsNone(aa._qdrant_fullbody(HIT, "declared"))

    def test_failed_body_lookup_can_be_retried_and_malformed_results_are_unknown(self):
        valid = {"result": {"points": [{"payload": {"chunkId": HIT, "text": BODY}}]}}
        for invalid in ({}, {"result": {"points": None}},
                        {"result": {"points": [], "next_page_offset": "more"}},
                        {"result": {"points": [{"payload": {"chunkId": OTHER, "text": BODY}}]}}):
            with self.subTest(response=invalid), \
                    patch.object(aa, "_QDRANT_FULLBODY_CACHE", {}), \
                    patch.object(aa, "_qdrant_post", side_effect=[invalid, valid]):
                self.assertIsNone(aa._qdrant_fullbody(HIT, "declared"))
                self.assertEqual(aa._qdrant_fullbody(HIT, "declared"), BODY)

    def test_unhinted_lookup_requires_an_unambiguous_body(self):
        def response(path, payload):
            return {"result": {"points": [{"payload": {"chunkId": HIT, "text": path}}]}}

        with patch.object(aa, "_QDRANT_FULLBODY_CACHE", {}), \
                patch.object(aa, "_qdrant_all_collections", return_value=["first", "second"]), \
                patch.object(aa, "_qdrant_post", side_effect=response):
            self.assertIsNone(aa._qdrant_fullbody(HIT))

    def test_empty_batch_is_reported_as_an_input_error(self):
        import contextlib
        import io
        import tempfile
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(aa, "PROJECT_ROOT", Path(directory)), \
                patch.object(sys, "argv", ["audit_answer.py", "--all", "--strict"]), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as result:
            aa.main()
        self.assertEqual(result.exception.code, 2)

    def test_explicit_invalid_logs_are_rejected_and_external_answers_supported(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            answer = Path(directory) / "01_spectra_answer.md"
            log = Path(directory) / "retrieval_log.json"
            answer.write_text("# 답변\n본문입니다.\n", encoding="utf-8")
            for content in ("[]", "null", "{broken"):
                log.write_text(content, encoding="utf-8")
                with self.subTest(content=content), self.assertRaises(ValueError):
                    aa.audit_answer_file(answer, log)
            log.unlink()
            with self.assertRaises(ValueError):
                aa.audit_answer_file(answer, log)
            result = aa.audit_answer_file(answer)
            self.assertEqual(result["answer"], str(answer))


class TestRule33TierA(unittest.TestCase):
    """층 A — rank-1 hit 은 **열람 진술을 동반한** 해소만 인정한다."""

    def test_unfetched_rank1_fails_and_names_the_hit(self):
        res = _run(_probe(HIT))
        self.assertFalse(res["passed"], "🔴 rank-1 무기록 드롭이 통과함")
        self.assertTrue(any(HIT in v for v in res["violations"]),
                        f"🔴 판정은 FAIL 이나 어느 hit 인지 지목 못 함: {res['violations']}")

    def test_fetched_rank1_passes(self):
        log = _probe(HIT)
        log["grounding_chunks"] = [{"chunkId": HIT}]
        self.assertTrue(_run(log)["passed"])

    def test_sibling_chunk_discharges_at_document_granularity(self):
        """같은 문서의 다른 chunk를 읽은 기록도 해당 문서의 열람 기록으로 인정한다."""
        log = _probe(HIT)
        log["grounding_chunks"] = [{"chunkId": SIB}]
        self.assertTrue(_run(log)["passed"], "🔴 같은 문서의 형제 chunk 확보를 인정하지 않음")

    def test_other_document_does_not_discharge(self):
        log = _probe(HIT)
        log["grounding_chunks"] = [{"chunkId": OTHER}]
        self.assertFalse(_run(log)["passed"], "🔴 무관 문서 확보로 rank-1 이 해소됨")

    def test_reason_without_read_receipt_fails(self):
        """사고의 실제 형태 = 열지 않은 채 내린 처분. 사유 산문만으로는 해소 불가."""
        log = _probe(HIT)
        log["hit_dispositions"] = {HIT: "판정축과 무관하다고 보아 제외"}
        res = _run(log)
        self.assertFalse(res["passed"], "🔴 열람 진술 없는 처분이 rank-1 을 해소함")
        self.assertTrue(any("열람 진술" in v for v in res["violations"]),
                        f"🔴 결손 사유(열람 진술 부재)를 표면화하지 않음: {res['violations']}")

    def test_long_prose_reason_still_needs_a_receipt(self):
        """길이는 판정 기준이 아니다(§0.1 임의 임계값 금지) — 구조(진술 유무)만 본다."""
        log = _probe(HIT)
        log["hit_dispositions"] = {HIT: "제목과 미리보기를 살펴본 결과 " * 20}
        self.assertFalse(_run(log)["passed"], "🔴 긴 산문이 열람 진술을 대신함")

    def test_record_form_disposition_without_receipt_field_fails(self):
        """레코드 형태여도 열람 진술 필드가 없으면 미열람 처분이다(문자열 형태와 동일 취급)."""
        log = _probe(HIT)
        log["hit_dispositions"] = [{"chunkId": HIT, "reason": "판정축과 무관"}]
        res = _run(log)
        self.assertFalse(res["passed"], "🔴 진술 필드 없는 레코드 처분이 rank-1 을 해소함")
        self.assertTrue(any("열람 진술" in v for v in res["violations"]),
                        f"🔴 결손 사유를 표면화하지 않음: {res['violations']}")

    def test_zero_read_receipt_is_a_valid_statement(self):
        """회수 실패(0)도 명시적 진술이다 — 인정하지 않는 것은 *무진술* 뿐."""
        log = _probe(HIT)
        log["hit_dispositions"] = [{"chunkId": HIT, "reason": "본문 회수 실패", "read_chars": 0}]
        self.assertTrue(_run(log)["passed"], "🔴 read_chars=0 진술을 처분으로 인정하지 않음")

    def test_preview_outside_a_fetch_bucket_is_not_a_fetch(self):
        """스스로 절단을 선언하는 필드(preview/text_head)를 확보로 세면 사고가 그대로 통과한다."""
        log = _probe(HIT)
        log["probe_previews"] = [{"chunkId": HIT, "text_head": "앞부분만…", "score": 0.9}]
        self.assertFalse(_run(log)["passed"], "🔴 미리보기를 본문 확보로 인정함")


class TestRule33TierB(unittest.TestCase):
    """Rule 33의 층 B에서 기록된 모든 hit의 처리 내역을 확인한다."""

    def test_decisive_hit_at_rank_two_is_not_silently_passed(self):
        log = _probe(OTHER, HIT)
        log["grounding_chunks"] = [{"chunkId": OTHER}]
        res = _run(log)
        self.assertFalse(res["passed"], "🔴 rank-2 결정 hit 이 무기록으로 통과함")
        self.assertTrue(any(HIT in v for v in res["violations"]),
                        f"🔴 하위 랭크 무회계를 지목 못 함: {res['violations']}")

    def test_batch_disposition_accounts_for_lower_ranks(self):
        """개별 처분이 과할 때의 정규 경로 = 사유 + id 목록 일괄 기재(반증 가능성 확보)."""
        log = _probe(OTHER, HIT)
        log["grounding_chunks"] = [{"chunkId": OTHER}]
        log["hit_dispositions"] = [{"chunkIds": [HIT], "reason": "판정축 밖 계층 — 미열람"}]
        self.assertTrue(_run(log)["passed"], "🔴 일괄 처분을 하위 랭크 회계로 인정하지 않음")

    def test_batch_disposition_cannot_discharge_rank1(self):
        """일괄 처분은 층 B의 처리 내역에 포함되지만 층 A의 개별 열람 진술을 대신하지 못한다."""
        log = _probe(HIT)
        log["hit_dispositions"] = [{"chunkIds": [HIT], "reason": "판정축 밖 계층 — 미열람"}]
        self.assertFalse(_run(log)["passed"], "🔴 일괄 처분이 rank-1 을 해소함")

    def test_same_hit_is_not_counted_by_both_tiers(self):
        log = {"discovery_probes": [{"name": "p1", "all_chunkIds": [HIT]},
                                    {"name": "p2", "all_chunkIds": [OTHER, HIT]}]}
        log["grounding_chunks"] = [{"chunkId": OTHER}]
        res = _run(log)
        named = [v for v in res["violations"] if HIT in v]
        self.assertEqual(len(named), 1, f"🔴 같은 hit 이 두 층에서 중복 계상됨: {named}")


class TestRule33TriState(unittest.TestCase):
    """검사 결과의 unknown(기록 부재)·vacuous(대상 0건) 표시를 확인한다."""

    def test_missing_log_is_unjudgeable_not_a_clean_pass(self):
        res = aa.check_rule_33_hit_disposition("", None)
        self.assertTrue(res.get("unknown"), "🔴 log 부재가 깨끗한 통과로 보임")

    def test_no_probe_record_is_unjudgeable(self):
        res = _run({"grounding_chunks": [{"chunkId": HIT}]})
        self.assertTrue(res.get("unknown"), "🔴 probe 기록 0건이 통과로 보임")

    def test_probe_without_hit_ids_is_vacuous(self):
        res = _run({"discovery_probes": [{"name": "p1", "hit_count": 12}]})
        self.assertTrue(res.get("vacuous"), "🔴 hit id 미기재(평가 대상 0건)가 실검사와 구별되지 않음")


class TestRule33ReaderShapes(unittest.TestCase):
    """중첩 hits·top_chunkId·targeted_fetch 등 검색·확보 기록 형식의 처리를 검사한다."""

    def test_probe_totals_exclude_named_metadata_and_body_read_records(self):
        log = {"probes": [{"name": f"p{i}", "query": "fixture", "hit_count": 1}
                          for i in range(24)],
               "provenance": {"regenerations": [{"name": "first"}]},
               "full_chunk_reads": {"records": [{"chunkId": OTHER}]},
               "web_verification": [{"query": "source", "hits": []}],
               "toc_sweep": {"query": "sections", "hit_count": 0},
               "case": {"name": "fixture"}}
        self.assertEqual(aa._collect_probe_hit_lists(log), ([], 24))
        self.assertEqual(aa._zero_hit_probe_labels(log), ([], 24))
        self.assertEqual(aa._capability_spec_probe_hits(log, "38.999"), ([], 24))
        for gate in (_run, lambda data: aa.check_rule_3_zero_hit_gap_disclosure("", data),
                     lambda data: aa.check_rule_8_capability_probe_disclosure("", data)):
            self.assertIn("probe 레코드 24건", gate(log)["note"])

    def test_nested_hits_and_custom_search_rows_count_once_per_search(self):
        log = {"batch": {"probes": [
            {"name": "repeat", "filter": {"name": "test", "specNumber": "38.999"},
             "hits": [{"chunkId": HIT, "name": "named hit", "hit_count": 0}]},
            {"name": "repeat", "hits": []}]},
            "extra": [{"query": "other", "top_chunkId": OTHER}],
            "unnamed": {"hits": [{"chunkId": SIB}]}}
        self.assertEqual(aa._collect_probe_hit_lists(log),
                         ([("repeat", [HIT]), ("other", [OTHER]), ("unnamed", [SIB])], 3))
        self.assertEqual(aa._zero_hit_probe_labels(log), (["repeat"], 3))
        self.assertEqual(aa._capability_spec_probe_hits(log, "38.999"), ([("repeat", 1)], 3))
        self.assertFalse(_run(log)["passed"])

    def test_named_search_batch_keeps_individual_zero_hit_records(self):
        log = {"batch": {"name": "batch", "results": [
            {"name": "p1", "hits": []}, {"name": "p2", "hits": []}]},
            "custom": [{"query": "find", "count": 0}],
            "metadata": {"name": "batch", "count": 7}}
        self.assertEqual(aa._zero_hit_probe_labels(log), (["p1", "p2", "find"], 3))
        self.assertEqual(aa._collect_probe_hit_lists(log), ([], 3))
        self.assertFalse(aa.check_rule_3_zero_hit_gap_disclosure("", log)["passed"])

    def test_grounding_probes_are_searches_not_body_reads(self):
        for result in ({"top_chunkId": HIT}, {"hits": [{"chunkId": HIT}]}):
            log = {"grounding_probes": [{"name": "query", **result}]}
            self.assertEqual(aa._collect_probe_hit_lists(log), ([("query", [HIT])], 1))
            self.assertFalse(_run(log)["passed"])

    def test_hits_read_from_nested_records(self):
        log = {"probes": [{"name": "p1", "top_hits": [{"chunkId": HIT, "score": 0.9}]}]}
        self.assertFalse(_run(log)["passed"], "🔴 중첩 레코드 shape 의 hit 을 못 읽음")

    def test_hits_read_from_top_chunkid_only(self):
        log = {"discovery_probes": [{"name": "p1", "top_chunkId": HIT}]}
        self.assertFalse(_run(log)["passed"], "🔴 top_chunkId shape 의 hit 을 못 읽음")

    def test_fetch_declaration_without_chunkid_discharges(self):
        """오래된 원장은 확보를 chunkId 가 아니라 조회 좌표로 적는다."""
        log = _probe(HIT)
        log["targeted_fetch"] = [{"chunkId_prefix": "AB-1000001", "hit_count": 3}]
        self.assertTrue(_run(log)["passed"], "🔴 조회 좌표형 확보 선언을 못 읽음")

    def test_zero_hit_declaration_is_not_a_fetch(self):
        log = _probe(HIT)
        log["targeted_fetch"] = [{"chunkId_prefix": "AB-1000001", "hit_count": 0}]
        self.assertFalse(_run(log)["passed"], "🔴 0건 조회를 확보로 인정함")

    def test_unreadable_chunk_nodes_are_surfaced_not_silently_bucketed(self):
        log = _probe(HIT)
        log["grounding_chunks"] = [{"chunkId": HIT, "text": "본문"}]
        log["misc"] = [{"chunkId": OTHER}]  # 확보·hit·처분 어느 형태도 아님
        self.assertTrue(any("리더 미판정" in s for s in _lines(_run(log))),
                        "🔴 리더가 못 알아본 노드 수를 표면화하지 않음")


class TestHitDocumentGranularity(unittest.TestCase):
    """chunk ID에서 말미 일련번호 한 그룹만 제거해 서로 다른 문서 ID를 구분하는지 검사한다."""

    def test_single_suffix_group_stripped(self):
        self.assertEqual(aa._hit_doc_id("AB-1000001-004"), "AB-1000001")

    def test_distinct_documents_do_not_collide(self):
        """이 충돌이 최초 랜딩본의 실제 결함 — 아무 문서 하나 확보로 나머지가 조용히 통과했다."""
        self.assertNotEqual(aa._hit_doc_id("AB-1000001-004"), aa._hit_doc_id("AB-9000009-002"))


class TestRule33PortableReplay(unittest.TestCase):
    """중립 식별자의 합성 입력으로 미열람 검색 결과의 차단을 검사한다."""

    def test_unread_deciding_document_is_rejected_and_identified(self):
        result = _run(_probe(HIT))
        self.assertFalse(result["passed"])
        self.assertTrue(any("AB-1000001" in text for text in result["violations"]), result)

    def test_another_fetched_document_does_not_clear_the_unread_hit(self):
        log = _probe(HIT, OTHER)
        log["grounding_chunks"] = [{"chunkId": OTHER, "text": "Synthetic source text."}]
        result = _run(log)
        self.assertFalse(result["passed"])
        self.assertTrue(any("AB-1000001" in text for text in result["violations"]), result)


class TestRule33AccidentReplay(unittest.TestCase):
    """사고 원장 replay — 판정뿐 아니라 **결정 문서를 지목하는지**까지 본다."""

    @unittest.skipUnless(REPLAY_SOURCE.exists(), "별도 보관한 개발 재현 입력 없음; 합성 회귀는 항상 실행")
    def test_accident_state_fails_and_names_the_deciding_document(self):
        # 개인 개발 입력의 재검사는 선택 사항이며, 위 합성 회귀는 배포본에서도 실행한다.
        self.assertTrue(REPLAY_SOURCE.exists(),
                        f"🔴 재현 원본 시험체 부재: {REPLAY_SOURCE}")
        log = json.loads(REPLAY_SOURCE.read_text(encoding="utf-8"))
        cf = copy.deepcopy(log)
        cf["discovery_probes"] = [
            p for p in cf.get("discovery_probes", [])
            if not str(p.get("name", "")).startswith(ACCIDENT_PROBE_PREFIX)
        ]
        cf.pop("hit_dispositions", None)

        def _strip(node):
            """사고 *후* 회수된 결정 문서의 흔적을 확보 기록에서 제거."""
            if isinstance(node, dict):
                out = {}
                for k, v in node.items():
                    if isinstance(v, str) and ACCIDENT_DOC in v:
                        return None
                    sv = _strip(v)
                    if sv is not None:
                        out[k] = sv
                return out
            if isinstance(node, list):
                return [x for x in (_strip(i) for i in node) if x is not None]
            if isinstance(node, str) and ACCIDENT_DOC in node:
                return None
            return node

        # 확보 버킷은 `grounding_chunks*` 하나가 아니다 — `full_chunk_reads` 도
        # _FETCH_BUCKET_RE 가 확보로 읽는다. 한 버킷만 지우면 사고 *후* 열람 기록이
        # 남아 재현이 "이미 연 상태"가 되고, 게이트는 정당하게 통과한다(이 재현의
        # 첫 판본이 실제로 그랬다). probe 만 남기고 나머지 전 키에서 지운다.
        for key in list(cf.keys()):
            if key == "discovery_probes":
                continue
            cf[key] = _strip(cf[key])

        fetched, _, _ = aa._collect_fetched_chunk_ids(cf)
        self.assertFalse([c for c in fetched if ACCIDENT_DOC in c],
                         "🔴 재현이 결정 문서의 확보 기록을 남김 — 사고 상태가 아님")
        # 반대 방향의 자기단언: 결정 문서가 probe 결과에 *남아* 있어야 사고다.
        # 사라졌다면 게이트가 볼 대상 자체가 없어 재현이 공허해진다. 판별은 게이트가
        # 쓰는 리더 그대로 한다 — 시험이 probe shape 를 따로 가정하면 시험 쪽 가정이
        # 틀렸을 때 원장이 결함으로 오인된다.
        hit_lists, _ = aa._collect_probe_hit_lists(cf)
        discovered = [cid for _, ids in hit_lists for cid in ids if ACCIDENT_DOC in cid]
        self.assertTrue(discovered,
                        "🔴 재현에서 결정 문서가 discovery 결과에서도 사라짐 — 공허한 재현")

        res = _run(cf)
        self.assertFalse(res["passed"], "🔴 사고 당시 상태가 게이트를 통과함")
        self.assertTrue(any(ACCIDENT_DOC in v for v in res["violations"]),
                        f"🔴 FAIL 은 났으나 결정 문서를 지목 못 함: {res['violations'][:3]}")

    @unittest.skipUnless(ACCIDENT_LOG.exists(), "사고 원장 부재")
    def test_current_ledger_is_read_not_skipped(self):
        """현재 개발 원장이 unknown이나 vacuous로 분류되지 않는지 확인한다."""
        res = _run(json.loads(ACCIDENT_LOG.read_text(encoding="utf-8")))
        self.assertFalse(res.get("unknown"), "🔴 현재 원장이 검사 불가로 분류됨")
        self.assertFalse(res.get("vacuous"), "🔴 현재 원장이 공허한 통과로 분류됨")


class TestRule33DocumentedOpenLimit(unittest.TestCase):
    """검색 결과로 기록된 문서만 검사하는 현재 동작을 확인한다."""

    def test_never_probed_document_is_invisible_to_this_gate(self):
        """OTHER의 검색·확보만 기록한 로그는 통과해야 한다.

        이 검사는 검색되지 않은 문서를 찾지 않는다. 검색 범위의 충분성은
        Rule 29와 별도의 근거 검토 절차에서 확인한다."""
        log = _probe(OTHER)
        log["grounding_chunks"] = [{"chunkId": OTHER}]
        self.assertTrue(_run(log)["passed"],
                        "한계가 닫혔다면 이 fixture 와 한계 기술을 함께 갱신할 것")


class TestProseOnlyTriggers(unittest.TestCase):
    """§0.8의 주장 표현은 인라인 코드 구간을 제외한 산문에서 검사한다.

    IE 이름과 인용문에 포함된 subset·always·case 없음 등을 답변 작성자의 주장으로
    오인하지 않아야 한다. 반면 절 위치·spec ID·TDoc 번호 등의 근거 표기는
    인라인 코드 구간을 포함한 원문에서 인식해야 한다.
    """

    # 양성 대조군: 같은 어휘가 산문에 있으면 반드시 FIRE 해야 한다. 이것이 없으면
    # "masking 이 게이트를 죽였다" 와 "false positive 만 제거했다" 를 구분할 수 없다.
    FEASIBILITY = ("구현 관점에서 단말이 최대 후보를 모두 동시에 처리할 수 있는지 묻는 "
                   "질문입니다. 최대 cardinality 를 그대로 잡으면 worst case 에서 동작 "
                   "가능한지가 쟁점입니다. 그러나 네트워크가 그렇게 많은 후보를 모두 "
                   "설정하는 것은 {D} 이므로 문제가 없습니다.")
    MULTIREADING = ("질문은 어떤 조합에서 그런 경우가 생기는지 예시를 하나 들어 달라는 "
                    "것이었습니다. 요소 단위로 볼 것인지 집계 단위로 볼 것인지에 따라 "
                    "입자도가 달라집니다. 결론부터 말하면 {D}.")

    def test_offsets_and_newlines_survive_masking(self):
        raw = "앞 `IE-Name` 뒤\n둘째 줄 `x`"
        masked = aa._mask_inline_code(raw)
        self.assertEqual(len(masked), len(raw))
        self.assertEqual(masked.count("\n"), raw.count("\n"))
        self.assertNotIn("IE-Name", masked)
        self.assertTrue(masked.startswith("앞 "), "code span 밖 본문은 손대지 않는다")

    def test_worstcase_dismissal_fires_in_prose(self):
        res = aa.check_worstcase_feasibility_normalization(
            self.FEASIBILITY.format(D="일반적이지 않"))
        self.assertFalse(res["passed"])
        self.assertIn("일반적이지 않", " ".join(res["violations"]),
                      "위반 메시지는 masking 후가 아니라 ORIGINAL 본문을 인용해야 한다")

    def test_worstcase_dismissal_inside_inline_code_does_not_fire(self):
        res = aa.check_worstcase_feasibility_normalization(
            self.FEASIBILITY.format(D="`일반적이지 않`"))
        self.assertTrue(res["passed"])

    def test_worstcase_escape_inside_inline_code_still_discharges(self):
        """비대칭의 반대편 — ESCAPE 는 code span 안에 있어도 세어야 한다."""
        text = (self.FEASIBILITY.format(D="일반적이지 않")
                + " 그래도 `최악의 경우를 가정` 하고 규격의 성공 조건을 다시 확인했습니다.")
        self.assertTrue(aa.check_worstcase_feasibility_normalization(text)["passed"])

    def test_categorical_denial_fires_in_prose(self):
        res = aa.check_reading_collapse_overclaim(
            self.MULTIREADING.format(D="그런 case는 없습니다"))
        self.assertFalse(res["passed"])

    def test_categorical_denial_inside_inline_code_does_not_fire(self):
        res = aa.check_reading_collapse_overclaim(
            self.MULTIREADING.format(D="`그런 case는 없습니다`"))
        self.assertTrue(res["passed"])


# Authored synthetic prose tests quote matching and consumption; it is not a source excerpt.
BODY = ("A fixture UE may transmit one or two PUCCH probes on a synthetic test cell. "
        "The synthetic test cell uses fixture PUCCH format 7 for at least one probe. "
        "The fixture UE shall keep separate test tokens in every PUCCH transmission "
        "with repetitions.")
QUOTED = "A fixture UE may transmit one or two PUCCH probes on a synthetic test cell"
SPLICED = "A fixture UE always retransmits its invented probe after a sample collision"


def _grounded_log(body=BODY, cid=HIT):
    return {"grounding_chunks_ts_asn1": [{"chunkId": cid, "verbatim": body}]}


def _ledger(cid=HIT, span=QUOTED, status="적재", claim="두 PUCCH 전송 허용"):
    return ("## Claim-Grounding Ledger\n\n"
            "| claim | chunkId | verbatim span | status |\n"
            "|---|---|---|---|\n"
            f"| {claim} | `{cid}` | {span} | {status} |\n")


class TestR47QuoteProvenance(unittest.TestCase):
    """R47 — reader-facing verbatim 은 회수 본문에도, 원장에도 있어야 한다."""

    def setUp(self):
        self.authoritative_body = BODY

        def fixture_body(chunk_id, collection_hint=None):
            self.assertEqual(chunk_id, HIT, "Unexpected fixture chunk identity")
            return self.authoritative_body

        patcher = patch.object(aa, "_qdrant_fullbody", side_effect=fixture_body)
        self.addCleanup(patcher.stop)
        self.fullbody = patcher.start()

    def test_quote_in_body_and_ledger_passes(self):
        res = aa.check_answer_quote_provenance(
            f'> "{QUOTED}" [38.213 §9.2]\n', _grounded_log(), _ledger())
        self.assertTrue(res["passed"], res["violations"][:2])

    def test_subscript_presentation_keeps_the_entire_value(self):
        source = "The receiver shall retain the value N<sub>RB</sub> for interval K<sub>1</sub>"
        log = _grounded_log(body=source)
        self.authoritative_body = source
        for token in ("K1", "K₁", "K<sub>1</sub>"):
            quote = f"The receiver shall retain the value NRB for interval {token}"
            with self.subTest(token=token):
                self.assertTrue(aa.check_answer_quote_provenance(
                    f'> "{quote}"', log, _ledger(span=source))["passed"])
                self.assertTrue(aa.check_claim_grounding(_ledger(span=quote), log)["passed"])
        for wrong in ("N", "NRA", "N<sub>RB", "N<sup>RB</sup>", "N…"):
            quote = source.replace("N<sub>RB</sub>", wrong)
            with self.subTest(wrong=wrong):
                self.assertFalse(aa.check_answer_quote_provenance(
                    f'> "{quote}"', log, _ledger(span=source))["passed"])

    def test_short_omission_fragments_need_one_ordered_body_and_ledger_row(self):
        left, right = "The receiver shall retain", "the configured interval."
        source = f"{left} its state throughout {right}"
        log = _grounded_log(body=source)
        self.authoritative_body = source
        for mark in ("[…]", "[...]"):
            quote = f"{left} {mark} {right}"
            for row in (source, quote):
                with self.subTest(quote=quote, row=row):
                    self.assertTrue(aa.check_answer_quote_provenance(
                        f'> "{quote}" [TS 38.999 §1]', log, _ledger(span=row))["passed"])
                    self.assertTrue(aa.check_claim_grounding(_ledger(span=quote), log)["passed"])
            self.assertFalse(aa.check_answer_quote_provenance(
                f'> "{quote}"', log, _ledger(span=left))["passed"])
        for quote in (f"{right} […] {left}", f"{left} […] a fabricated interval.",
                      f"{left} {right}", f"{left} … {right}", f"{left} ... {right}"):
            with self.subTest(quote=quote):
                self.assertFalse(aa.check_answer_quote_provenance(
                    f'> "{quote}"', log, _ledger(span=quote))["passed"])
        # Even two observations of the same chunk cannot supply opposite halves.
        log = {"probes": [{"hits": [{"chunkId": HIT, "text": part} for part in (left, right)]}]}
        self.authoritative_body = ""
        quote = f"{left} […] {right}"
        self.assertFalse(aa.check_answer_quote_provenance(
            f'> "{quote}"', log, _ledger(span=quote))["passed"])

    def test_subscript_must_survive_quote_and_omission_boundaries(self):
        prefix = "The receiver shall retain the value of the interval "
        body = prefix + "K<sub>12</sub> before reporting."
        for wrong in ("K", "K1", "K₁", "K¹²", "K1 […] before reporting."):
            with self.subTest(wrong=wrong):
                self.assertFalse(aa._quote_in_body(prefix + wrong, body))
        self.assertTrue(aa._quote_in_body(prefix + "K₁₂", body))
        self.assertTrue(aa._quote_in_body(prefix + "K12 […] reporting.", body))
        for source in ("K<sub>1,<sub>2</sub></sub>", "K</sub><sub>1"):
            self.assertFalse(aa._quote_in_body(prefix + "K1", prefix + source))
        self.assertTrue(aa._quote_in_body(prefix + "K1", body + " " + prefix + "K<sub>1</sub>"))

    def test_compound_indices_and_superscript_letters_are_distinct(self):
        prefix = "The receiver shall retain the value of the interval "
        for index, wrong in (("1,2", "K1"), ("1-2", "K1"), ("i", "Kⁱ"), ("x", "Kˣ")):
            source = prefix + f"K<sub>{index}</sub> before reporting."
            self.authoritative_body = source
            log = _grounded_log(body=source)
            for token, expected in (("K" + index, True), (wrong, False),
                                    (wrong + " […] before reporting.", False)):
                with self.subTest(index=index, token=token):
                    result = aa.check_answer_quote_provenance(
                        f'> "{prefix}{token}"', log, _ledger(span=source))
                    self.assertEqual(result["passed"], expected, result)

    def test_mixed_language_ellipsis_keeps_the_english_clause_and_literal_index(self):
        prefix = "The receiver shall retain the value of the interval parameter"
        source = prefix + "[2] as specified in the original."
        self.authoritative_body = source
        for suffix in ("[1]", "[1] … 중략 … the original."):
            quote = prefix + suffix
            text = f'> "{quote}"'
            self.assertEqual(aa._answer_quote_spans(text), [(quote, f'"{quote}"')])
            self.assertFalse(aa.check_answer_quote_provenance(
                text, _grounded_log(body=source), _ledger(span=source))["passed"])

    def test_bare_ellipsis_is_literal_in_source_and_quotation(self):
        source = "The fixture lists the permitted values as { 1, 2, ..., 8 }."
        self.assertTrue(aa.check_answer_quote_provenance(
            f'> "{source}"', _grounded_log(body=source), _ledger(span=source))["passed"])

    def test_spliced_quote_absent_from_every_body_fails_and_names_itself(self):
        """확보 본문에 없는 인용문을 위반으로 검출하고 해당 문장을 표시한다."""
        log = _grounded_log()
        bodies, _ = aa._collect_retrieval_chunks(log)
        self.assertFalse([b for b in bodies.values() if SPLICED in b],
                         "🔴 재현이 실패했다 — 끼워 넣은 문장이 이미 회수 본문에 있음")

        res = aa.check_answer_quote_provenance(
            f'> "{SPLICED}" [38.213 §9.2.4]\n', log, _ledger())
        self.assertFalse(res["passed"], "🔴 파이프라인 밖 인용이 통과함")
        self.assertTrue(any(SPLICED[:40] in v for v in res["violations"]),
                        f"🔴 FAIL 은 났으나 문장을 지목 못 함: {res['violations'][:2]}")

    def test_body_quote_without_ledger_row_fails(self):
        """확보 본문에 있는 인용문도 근거 원장에 해당 인용 행이 없으면 위반한다."""
        res = aa.check_answer_quote_provenance(
            '> "The synthetic test cell uses fixture PUCCH format 7 for at least one probe" '
            "[38.213 §9.2]\n", _grounded_log(), _ledger())
        self.assertFalse(res["passed"], "🔴 원장에 없는 인용이 통과함")
        self.assertTrue(any("R47(b)" in v for v in res["violations"]))

    def test_blockquote_block_is_split_per_quotation_not_merged(self):
        """연속된 두 인용문을 각각 추출하고 각 문장의 원문 포함 여부를 확인한다."""
        text = (f'> "{QUOTED}" [38.213 §9.2]\n>\n'
                '> "The synthetic test cell uses fixture PUCCH format 7 for at least one probe"'
                " [38.213 §9.2]\n")
        spans = [s for s, _ in aa._answer_quote_spans(text)]
        self.assertEqual(len(spans), 2, spans)
        self.assertTrue(all(s in BODY for s in spans), spans)

    def test_web_receipt_escape_needs_BOTH_disclosure_and_log_record(self):
        """코퍼스 밖 원문 인용에는 본문의 [web:] 표기와 로그의 조회 기록을 모두 요구한다."""
        out_of_corpus = "An invented fixture flag identifies the sample receiver state"
        disclosed = f'> "{out_of_corpus}" [38.213 §9.2.5.1 — [web: ATIS 재간행본]]\n'
        undisclosed = f'> "{out_of_corpus}" [38.213 §9.2.5.1]\n'

        with_receipt = _grounded_log()
        with_receipt["web_verification"] = {"sources": [{
            "label": "ATIS", "spec_id": "TS 38.213", "locator": "9.2.5.1",
            "source_url": "https://example.invalid/38.213.txt", "verbatim": out_of_corpus,
        }]}

        self.assertTrue(aa.check_answer_quote_provenance(
            disclosed, with_receipt, _ledger(span=out_of_corpus))["passed"])
        self.assertFalse(aa.check_answer_quote_provenance(
            disclosed, _grounded_log(), _ledger(span=out_of_corpus))["passed"],
            "🔴 로그의 조회 기록 없이 본문 표기만으로 통과함")
        self.assertFalse(aa.check_answer_quote_provenance(
            undisclosed, with_receipt, _ledger(span=out_of_corpus))["passed"],
            "🔴 본문 표기 없이 로그의 조회 기록만으로 통과함")

    def test_korean_prose_in_blockquote_is_not_a_verbatim_claim(self):
        res = aa.check_answer_quote_provenance(
            "> 검색 방식: 의미 임베딩 검색과 Knowledge Graph 교차검증을 함께 사용.\n",
            _grounded_log(), _ledger())
        self.assertTrue(res["passed"], res["violations"][:2])

    def test_truncated_stored_head_is_rechecked_against_same_live_body(self):
        res = aa.check_answer_quote_provenance(
            f'> "{QUOTED}" [38.213 §9.2]\n',
            _grounded_log(body="A fixture UE may transmit"), _ledger())
        self.assertTrue(res["passed"], res["violations"])
        self.assertFalse(res.get("unknown"), res)
        self.assertEqual(res["violations"], [])
        self.assertEqual(res["log_truncation_spans"], 1)
        self.fullbody.assert_called_once_with(HIT, None)

    def test_unreachable_live_body_is_unknown_not_verified_absent(self):
        self.authoritative_body = None
        res = aa.check_answer_quote_provenance(
            f'> "{SPLICED}" [38.213 §9.2.4]\n',
            _grounded_log(), _ledger(span=SPLICED))
        self.assertTrue(res.get("unknown"), res)
        self.assertEqual(res["corpus_unreachable_spans"], 1)
        self.assertEqual(res["violations"], [])
        self.assertFalse(res.get("log_truncation_spans"), res)
        self.fullbody.assert_called_once_with(HIT, None)

    def test_reachable_empty_live_body_rejects_the_spliced_quote(self):
        self.authoritative_body = ""
        res = aa.check_answer_quote_provenance(
            f'> "{SPLICED}" [38.213 §9.2.4]\n',
            _grounded_log(), _ledger(span=SPLICED))
        self.assertFalse(res["passed"], res)
        self.assertFalse(res.get("unknown"), res)
        self.assertTrue(any("R47(a)" in v and SPLICED[:40] in v
                            for v in res["violations"]), res)
        self.assertFalse(res.get("corpus_unreachable_spans"), res)
        self.fullbody.assert_called_once_with(HIT, None)


class TestR48UnconsumedDecisive(unittest.TestCase):
    """직접 근거로 지정한 본문의 활용 내역 또는 제외 사유를 검사한다."""

    TRAIL_NO_ACCT = _ledger()

    def test_unmined_normative_sentence_fails_and_names_the_chunk(self):
        res = aa.check_fetched_body_consumption(
            f'> "{QUOTED}" [38.213 §9.2]\n', _grounded_log(), self.TRAIL_NO_ACCT)
        self.assertFalse(res["passed"], "🔴 미채굴 본문이 통과함")
        self.assertTrue(any(HIT in v for v in res["violations"]),
                        f"🔴 FAIL 은 났으나 chunk 를 지목 못 함: {res['violations'][:2]}")

    def test_disposition_row_with_a_reason_discharges(self):
        trail = self.TRAIL_NO_ACCT + (
            "\n## 회수 본문 소비 원장\n\n"
            "| chunkId | 소비 | 미소비 처분 사유 |\n|---|---|---|\n"
            f"| `{HIT}` | 2문장 | 나머지는 repetition 조합 규정으로 본 질문 범위 밖 |\n")
        res = aa.check_fetched_body_consumption(
            f'> "{QUOTED}" [38.213 §9.2]\n', _grounded_log(), trail)
        self.assertTrue(res["passed"], res["violations"][:2])

    def test_jeonghwang_row_is_not_a_loaded_claim(self):
        """정황(cognate) 상태의 행에는 직접 근거 본문 활용 검사를 적용하지 않는다."""
        res = aa.check_fetched_body_consumption(
            "", _grounded_log(), _ledger(status="정황"))
        self.assertTrue(res["passed"], res["violations"][:2])

    def test_negated_status_is_not_read_as_the_claim_it_negates(self):
        """"미적재"/"not loaded" 는 적재 주장의 부정이다 — 부분문자열로 읽으면
        정직하게 미적재라고 쓴 행이 blocking FAIL 을 맞는다."""
        for status in ("미적재", "not loaded", "out-of-corpus"):
            with self.subTest(status=status):
                res = aa.check_fetched_body_consumption(
                    "", _grounded_log(), _ledger(status=status))
                self.assertTrue(res["passed"],
                                f"🔴 {status!r} 행을 적재로 오분류: {res['violations'][:2]}")

    def test_ledger_status_classifier_agrees_across_gates(self):
        """원장 status 판정은 한 군데서만 내려야 한다 — 같은 셀이 게이트마다
        다른 뜻이 되면 한쪽을 만족시키는 표기가 다른 쪽을 깨뜨린다."""
        for status in ("적재", "loaded", "direct", "in-corpus"):
            self.assertTrue(aa._ledger_status_is_direct(status), status)
        for status in ("미적재", "not loaded", "out-of-corpus", "정황", "추론", "n/a"):
            self.assertFalse(aa._ledger_status_is_direct(status), status)
            self.assertTrue(any(t in status.lower() for t in aa._GROUNDING_INDIRECT),
                            f"🔴 {status!r} 가 INDIRECT 어휘에 없음")

    def test_truncated_discovery_snippet_is_not_spliced_onto_the_full_body(self):
        """cid별 확보 본문은 가장 긴 단일 관측을 사용한다.
        잘린 검색 snippet과 본문을 연결한 문자열은 확보 본문으로 반환하지 않아야 한다."""
        log = _grounded_log()
        log["discovery_probes"] = [{"name": "p1", "hits": [
            {"chunkId": HIT, "text_head": "A fixture UE may tra"}]}]
        merged, _ = aa._collect_retrieval_chunks(log)
        phantom = "with repetitions. A fixture UE may tra"   # 이음매를 가로지르는 문장
        self.assertIn(phantom, merged[HIT],
                      "🔴 재현 전제가 깨졌다 — 연결 수집이 더는 이어 붙이지 않음")
        self.assertNotIn(phantom, BODY, "🔴 연결해 만든 문장이 실제 본문에 있어 재현 조건을 충족하지 못함")
        self.assertEqual(aa._chunk_full_bodies(log)[HIT], BODY)


class TestDischargePredicate(unittest.TestCase):
    """_discharge가 식별자 반복·표 마크업·공백과 실제 사유 진술을 구분하는지 검사한다.

    사유의 길이만으로 처리 완료를 인정하지 않으며, 짧아도 실제 진술인 사유는 인정해야 한다.
    """

    def test_row_that_only_repeats_the_identifier_does_not_discharge(self):
        for scope in aa._DISCHARGE_SCOPES:
            with self.subTest(scope=scope):
                self.assertFalse(aa._discharge(f"| `{HIT}` |  |  |", HIT, scope=scope),
                                 "🔴 식별자만 반복한 행이 해소로 인정됨")

    def test_markup_only_row_does_not_discharge(self):
        self.assertFalse(aa._discharge("|---|---|---|", "", scope="block-local"))
        self.assertFalse(aa._discharge("   \n  ", "", scope="corner-local"))

    def test_short_but_actual_statement_discharges(self):
        """길이가 아니라 *진술인가* 가 기준이다(§0.1 임의 임계값 금지)."""
        self.assertTrue(aa._discharge(f"| `{HIT}` | 2문장 | 범위 밖 |", HIT,
                                      scope="block-local"))

    def test_unknown_scope_is_a_programming_error_not_a_silent_default(self):
        with self.assertRaises(ValueError):
            aa._discharge("아무 말", "", scope="whatever")


class TestR47ScopeDefects(unittest.TestCase):
    """R47 — 무엇이 '규격 인용'인가의 경계 두 곳(문서 제목 / 인용 단위)."""

    TITLE = "Discussion on collision handling for the two-PUCCH case"

    def setUp(self):
        def fixture_body(chunk_id, collection_hint=None):
            self.assertEqual(chunk_id, HIT, "Unexpected fixture chunk identity")
            return BODY

        patcher = patch.object(aa, "_qdrant_fullbody", side_effect=fixture_body)
        self.addCleanup(patcher.stop)
        patcher.start()

    def _log_with_title(self):
        log = _grounded_log()
        log["discovery_probes"] = [{"name": "p1", "hits": [
            {"chunkId": OTHER, "docTitle": self.TITLE}]}]
        return log

    def test_document_title_echo_is_not_a_spec_verbatim(self):
        """회수 로그가 스스로 들고 있는 문서 *제목* 을 답변이 되뇐 것은 규격 인용이 아니다."""
        res = aa.check_answer_quote_provenance(
            f'> "{self.TITLE}" [TDoc]\n', self._log_with_title(), _ledger())
        self.assertTrue(res["passed"], res["violations"][:2])

    def test_carveout_is_not_a_blanket_amnesty(self):
        """문서 제목 인용은 허용하면서 원문에 없는 일반 문장 인용은 계속 위반으로 검출한다."""
        res = aa.check_answer_quote_provenance(
            f'> "{SPLICED}" [38.213 §9.2.4]\n', self._log_with_title(), _ledger())
        self.assertFalse(res["passed"], "🔴 제목 예외가 일반 사면으로 새어 나감")
        self.assertTrue(any(SPLICED[:40] in v for v in res["violations"]),
                        res["violations"][:2])

    def test_unquoted_blockquote_lines_are_judged_one_by_one(self):
        """인용 부호 없는 연속 blockquote도 행별로 대조해 원문에 없는 행만 위반으로 표시한다."""
        text = f"> {QUOTED}\n> {SPLICED}\n"
        spans = [s for s, _ in aa._answer_quote_spans(text)]
        self.assertEqual(len(spans), 2, spans)

        res = aa.check_answer_quote_provenance(text, _grounded_log(), _ledger())
        self.assertFalse(res["passed"])
        self.assertEqual(len(res["violations"]), 1, res["violations"])
        self.assertIn(SPLICED[:40], res["violations"][0])
        self.assertNotIn(QUOTED[:40], res["violations"][0],
                         "🔴 근거 있는 인용행이 이웃 때문에 같이 위반이 됨")


class TestBodyLessLogIsUnknownNotPassed(unittest.TestCase):
    """본문이 보존되지 않은 로그의 본문 대조 결과는 unknown이어야 한다.

    과거 본문을 14%만 남긴 로그에서 두 게이트가 통과한 사례를 재현하며,
    대조 자료 누락과 실제 통과를 구분하는지 검사한다.
    """

    BODYLESS = {"full_chunk_reads": {"records": [{"chunkId": HIT, "char_len": 4096}]}}

    def test_R47_reports_unknown_when_no_body_survived(self):
        res = aa.check_answer_quote_provenance(
            f'> "{SPLICED}" [38.213 §9.2.4]\n', copy.deepcopy(self.BODYLESS), _ledger())
        self.assertTrue(res.get("unknown"), "🔴 본문 0건 로그에서 R47 이 판정을 주장함")
        self.assertFalse(res["violations"], res["violations"][:2])

    def test_R48_counts_unpreserved_chunks_instead_of_skipping_them(self):
        res = aa.check_fetched_body_consumption(
            "", copy.deepcopy(self.BODYLESS), _ledger())
        self.assertTrue(res.get("unknown") or res.get("note"),
                        "🔴 본문 미보존 chunk 를 조용히 넘어감(사고의 기전)")
        self.assertIn(HIT, (res.get("note") or "") + " ".join(res.get("violations", [])))

    def test_unknown_branch_does_not_swallow_a_real_defect(self):
        """확보 본문이 있는 경우에는 본문 활용 내역 누락을 FAIL로 판정해야 한다."""
        res = aa.check_fetched_body_consumption(
            f'> "{QUOTED}" [38.213 §9.2]\n', _grounded_log(), _ledger())
        self.assertFalse(res["passed"], "🔴 판정 불가 분기가 실제 결함까지 삼킴")


class TestR51BodyIntegrity(unittest.TestCase):
    """R51에서 본문 파일의 존재, 저장 해시, 레코드별 본문 보존 상태를 검사한다."""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.log_path = self.dir / "retrieval_log.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _write_sidecar(self, bodies):
        import hashlib
        lines = []
        for cid, body in bodies.items():
            lines.append(json.dumps({
                "chunkId": cid, "collection": "c", "char_len": len(body),
                "sha256": hashlib.sha256(body.encode()).hexdigest(),
                "normalization": "none", "verbatim": body}, ensure_ascii=False))
        p = self.dir / "retrieval_log_bodies.jsonl"
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return p, hashlib.sha256(p.read_bytes()).hexdigest()

    def _log(self, **fcr):
        base = {"schema_version": aa._LOG_SCHEMA_BODIES,
                "full_chunk_reads": {"records": [{"chunkId": HIT, "char_len": len(BODY)}],
                                     "n_records": 1, "n_bodies": 1, "n_missing": 0}}
        base["full_chunk_reads"].update(fcr)
        return base

    def test_legacy_log_is_unknown_not_failed(self):
        res = aa.check_retrieval_log_body_integrity({"full_chunk_reads": {"records": []}},
                                                    self.log_path)
        self.assertTrue(res.get("unknown"), res)
        self.assertFalse(res["violations"], "🔴 본문 보존 이전 산출물을 소급 FAIL 로 처벌함")

    def test_declared_schema_without_bodies_ref_fails(self):
        res = aa.check_retrieval_log_body_integrity(self._log(), self.log_path)
        self.assertFalse(res["passed"])
        self.assertTrue(any("bodies_ref" in v for v in res["violations"]), res["violations"])

    def test_declared_sidecar_that_is_absent_fails(self):
        res = aa.check_retrieval_log_body_integrity(
            self._log(bodies_ref="retrieval_log_bodies.jsonl", bodies_sha256="0" * 64),
            self.log_path)
        self.assertFalse(res["passed"])
        self.assertTrue(any("absent" in v for v in res["violations"]), res["violations"])

    def test_intact_sidecar_passes(self):
        _, digest = self._write_sidecar({HIT: BODY})
        res = aa.check_retrieval_log_body_integrity(
            self._log(bodies_ref="retrieval_log_bodies.jsonl", bodies_sha256=digest),
            self.log_path)
        self.assertTrue(res["passed"], res["violations"])

    def test_duplicate_chunk_identity_cannot_overwrite_a_preserved_body(self):
        import hashlib
        p, _ = self._write_sidecar({HIT: BODY})
        original = json.loads(p.read_text().splitlines()[0])
        duplicate = dict(original, collection="sibling", verbatim=SPLICED,
                         char_len=len(SPLICED), sha256=hashlib.sha256(SPLICED.encode()).hexdigest())
        p.write_text(json.dumps(original) + "\n" + json.dumps(duplicate) + "\n", encoding="utf-8")
        log = self._log(bodies_ref=p.name, bodies_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        result = aa.check_retrieval_log_body_integrity(log, self.log_path)
        self.assertFalse(result["passed"])
        count, _, error = aa._splice_bodies(log, self.log_path)
        self.assertEqual(count, 0)
        self.assertIn("duplicate", error or "")

    def test_edited_body_is_caught_by_its_own_record_hash(self):
        """반증 probe — 파일 해시만 맞춰 놓고 본문 한 줄을 바꿔치기하면 레코드 해시가 잡는다."""
        p, _ = self._write_sidecar({HIT: BODY})
        rec = json.loads(p.read_text().splitlines()[0])
        rec["verbatim"] = SPLICED                      # 해시는 그대로 둔다
        p.write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
        import hashlib
        digest = hashlib.sha256(p.read_bytes()).hexdigest()   # 파일 해시는 다시 맞춘다
        res = aa.check_retrieval_log_body_integrity(
            self._log(bodies_ref=p.name, bodies_sha256=digest), self.log_path)
        self.assertFalse(res["passed"], "🔴 본문 바꿔치기가 파일 해시 갱신만으로 통과함")
        self.assertTrue(any("integrity" in v for v in res["violations"]), res["violations"])

    def test_file_hash_drift_is_caught(self):
        p, digest = self._write_sidecar({HIT: BODY})
        p.write_text(p.read_text() + "\n", encoding="utf-8")
        res = aa.check_retrieval_log_body_integrity(
            self._log(bodies_ref=p.name, bodies_sha256=digest), self.log_path)
        self.assertFalse(res["passed"])
        self.assertTrue(any("mismatch" in v for v in res["violations"]), res["violations"])

    def test_accounting_that_does_not_close_fails(self):
        """전체 레코드 수가 보존 본문 수와 누락 본문 수의 합과 다르면 위반한다."""
        p, digest = self._write_sidecar({HIT: BODY})
        res = aa.check_retrieval_log_body_integrity(
            self._log(bodies_ref=p.name, bodies_sha256=digest,
                      records=[{"chunkId": HIT}, {"chunkId": OTHER}],
                      n_records=2, n_bodies=1, n_missing=0), self.log_path)
        self.assertFalse(res["passed"])
        self.assertTrue(any("accounting" in v for v in res["violations"]), res["violations"])

    def test_declared_count_that_contradicts_the_record_list_fails(self):
        p, digest = self._write_sidecar({HIT: BODY})
        res = aa.check_retrieval_log_body_integrity(
            self._log(bodies_ref=p.name, bodies_sha256=digest, n_records=3), self.log_path)
        self.assertFalse(res["passed"])
        self.assertTrue(any("disagree" in v for v in res["violations"]), res["violations"])

    def test_invalid_sidecar_records_fail_without_aborting_body_splice(self):
        import hashlib
        cases = (("array", "[]"), ("null", "null"), ("number", "42"),
                 ("string", '"record"'), ("invalid_json", "{"))
        for name, line in cases:
            with self.subTest(record=name):
                p = self.dir / "retrieval_log_bodies.jsonl"
                p.write_text(line + "\n", encoding="utf-8")
                log = self._log(bodies_ref=p.name,
                                bodies_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
                n, _, err = aa._splice_bodies(log, self.log_path)
                self.assertEqual(n, 0)
                self.assertIn("sidecar line 1", err or "")
                res = aa.check_retrieval_log_body_integrity(log, self.log_path)
                self.assertFalse(res["passed"])
                self.assertTrue(any("sidecar line 1" in v for v in res["violations"]), res)


class TestWriterRoundTrip(unittest.TestCase):
    """fetch 산출물을 로그로 기록한 뒤 audit에서 동일 본문을 확인할 수 있는지 검사한다."""

    WRITER = PIPELINE_DIR / "board_write_retrieval_log.py"

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.chunks = self.dir / "case_chunks.json"
        self.chunks.write_text(json.dumps([
            {"collection": "x_chunks", "chunkId": HIT, "text": BODY, "char_len": len(BODY)},
            {"collection": "x_chunks", "chunkId": OTHER, "text": None, "char_len": 0},
        ], ensure_ascii=False), encoding="utf-8")
        self.log_path = self.dir / "retrieval_log.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, *extra):
        import subprocess
        return subprocess.run(
            [sys.executable, str(self.WRITER), "--chunks", str(self.chunks),
             "--log", str(self.log_path), *extra],
            capture_output=True, text=True, timeout=180)

    def test_bodies_survive_the_writer_and_come_back_on_the_records(self):
        self.assertEqual(self._write().returncode, 0)
        log = json.loads(self.log_path.read_text())
        fcr = log["full_chunk_reads"]
        self.assertEqual((fcr["n_records"], fcr["n_bodies"], fcr["n_missing"]), (2, 1, 1),
                         "🔴 회수 실패 chunk 가 계수에서 사라짐")

        side = self.dir / fcr["bodies_ref"]
        rec = json.loads(side.read_text().splitlines()[0])
        self.assertIn("verbatim", rec, "🔴 본문 필드명이 `verbatim` 이 아니면 리더가 못 읽는다")
        self.assertFalse(aa._TRUNCATED_FIELD_RE.search(" ".join(rec)),
                         f"🔴 절단 뉘앙스 필드명이 섞임: {list(rec)}")

        n, _, err = aa._splice_bodies(log, self.log_path)
        self.assertIsNone(err)
        self.assertEqual(n, 1)
        self.assertEqual(aa._chunk_full_bodies(log)[HIT], BODY,
                         "🔴 왕복 후 본문이 원본과 다름")
        self.assertTrue(aa.check_retrieval_log_body_integrity(log, self.log_path)["passed"])

    def test_sidecar_extension_must_not_shadow_the_log(self):
        """본문 sidecar가 retrieval_log*.json 검색에 포함되어 주 로그로 선택되지 않아야 한다."""
        self.assertEqual(self._write().returncode, 0)
        answer = self.dir / "01_spectra_answer.md"
        answer.write_text("# answer\n", encoding="utf-8")
        self.assertEqual(aa._infer_retrieval_log_path(answer), self.log_path)

    def test_quote_becomes_decidable_only_after_the_bodies_are_restored(self):
        """반증 probe — 같은 인용이 본문 없는 로그에선 판정 불가, 복원 후엔 판정된다."""
        self.assertEqual(self._write().returncode, 0)
        log = json.loads(self.log_path.read_text())
        before = aa.check_answer_quote_provenance(f'> "{QUOTED}" [38.213 §9.2]\n',
                                                  copy.deepcopy(log), _ledger())
        self.assertTrue(before.get("unknown"), "🔴 splice 전인데 판정을 주장함")

        aa._splice_bodies(log, self.log_path)
        after = aa.check_answer_quote_provenance(f'> "{QUOTED}" [38.213 §9.2]\n',
                                                 log, _ledger())
        self.assertFalse(after.get("unknown"))
        self.assertTrue(after["passed"], after["violations"][:2])

    def test_existing_bodyless_log_is_not_rewritten_without_an_explicit_flag(self):
        """기존 로그는 --regenerate 없이 덮어쓰지 않으며 거부 시 sidecar도 생성하지 않는다."""
        legacy = {"case": "keep-me", "full_chunk_reads": {"records": []}}
        self.log_path.write_text(json.dumps(legacy), encoding="utf-8")
        r = self._write()
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertEqual(json.loads(self.log_path.read_text()), legacy,
                         "🔴 legacy 원장이 조용히 재작성됨")
        self.assertFalse((self.dir / "retrieval_log_bodies.jsonl").exists(),
                         "🔴 거부하면서 sidecar 는 남김")
        self.assertEqual(self._write("--regenerate").returncode, 0)

    def test_provenance_records_the_ruleset_the_artifact_was_written_against(self):
        self.assertEqual(self._write().returncode, 0)
        fp = json.loads(self.log_path.read_text())["provenance"]["ruleset_fingerprint"]
        self.assertEqual(fp["blocking_rule_tokens_n"], len(aa._BLOCKING_RULE_TOKENS))
        self.assertIsInstance(fp["taxonomy_max_rule"], int)


class TestRulePostdatesArtifact(unittest.TestCase):
    """규칙 번호와 산출물에 기록된 taxonomy_max_rule을 비교하는 판정을 검사한다."""

    def _prov(self, ceiling):
        return {"ruleset_fingerprint": {"taxonomy_max_rule": ceiling}}

    def test_rule_newer_than_the_recorded_ruleset_is_unknown(self):
        self.assertTrue(aa._rule_postdates_artifact("R51 (BODY-INTEGRITY: …)", self._prov(40)))

    def test_rule_within_the_recorded_ruleset_still_applies(self):
        self.assertFalse(aa._rule_postdates_artifact("R33 (…)", self._prov(40)))

    def test_without_a_declaration_nothing_is_assumed(self):
        self.assertFalse(aa._rule_postdates_artifact("R51 (…)", None))
        self.assertFalse(aa._rule_postdates_artifact("R51 (…)", self._prov(None)))


# -----------------------------------------------------------------------------
# 고의-위반 픽스처 — 도리 Rule 34 / 35 / CR-파티션 라우팅
#
# 픽스처의 spec 번호와 collection 이름은 리터럴로 적지 않고 spec_registry(SoT
# spec_chapter_map.yaml)에서 뽑는다. SoT 가 바뀌면 픽스처가 같이 움직여야 부류를
# 시험하는 것이고, 박아 두면 그 순간부터 특정 케이스를 시험하는 것이 된다.
# -----------------------------------------------------------------------------
def _corpus_specs_by_wg():
    reg = aa.spec_registry
    out = {}
    for spec in sorted(reg.specs()):
        if not reg.is_in_corpus(spec):
            continue
        wg = reg.wg_for_spec(spec, default=None)
        if wg:
            out.setdefault(wg, spec)
    return out


def _scored(collection, score=0.71):
    """이 파티션에 score-bearing(semantic) probe 가 1건 있었다는 최소 원장 조각."""
    return {"discovery_probes": [{"name": "p1", "collection": collection,
                                  "hits": [{"chunkId": HIT, "score": score}]}]}


class TestR49NormativeSilenceRouting(unittest.TestCase):
    """R49의 적용 조건과 필수 근거를 검사한다. 규범의 수량 미규정과 회의 기록에 의한 확정 주장이 함께 있을 때 적용하고, 해당 조건이 없으면 n/a로 반환해야 한다."""

    SILENCE = "규범 본문은 이 수량을 정하지 않았습니다."
    DELIB = "회의 결론으로 정리된 경위가 있습니다."

    def test_silence_regime_without_the_two_axes_fails(self):
        res = aa.check_normative_silence_routing(
            f"{self.SILENCE} {self.DELIB}\n", {"discovery_probes": []}, "")
        self.assertFalse(res["passed"], res["rule"])
        joined = " ".join(res["violations"])
        self.assertIn("R49(a)", joined, "규범 조항 미지목이 잡히지 않음")
        self.assertIn("R49(b)", joined, "조항이 왜 Q 를 못 정하는지 미진술이 잡히지 않음")
        self.assertIn("R49(d)", joined, "back-port negative probe 결손이 잡히지 않음")

    def test_both_axes_stated_and_receipted_passes(self):
        text = (
            "TS 38.300 §5.1 은 이 수량의 조건만 주고 값은 상위 설정에 위임합니다 — "
            f"{self.SILENCE}\n"
            f"{self.DELIB} 이는 결정 경위이며 잠정 기록입니다.\n")
        log = {"discovery_probes": [
            {"name": "cr", "collection": "ran2_cr_chunks",
             "hits": [{"chunkId": HIT, "score": 0.66}]},
            {"name": "body", "collection": "ran2_ts_sections",
             "hits": [{"chunkId": SIB, "score": 0.58}]}]}
        res = aa.check_normative_silence_routing(
            text, log, "## Normative-silence routing\n- Q: …\n")
        self.assertTrue(res["passed"], res["violations"][:3])

    def test_answer_outside_the_regime_is_not_applicable(self):
        res = aa.check_normative_silence_routing(
            "TS 38.300 §5.1 은 이 값을 3 으로 규정합니다.\n", {"discovery_probes": []}, "")
        self.assertIn("n/a", res["rule"])
        self.assertTrue(res["passed"])

    def test_a_record_denied_to_be_a_determination_does_not_arm_the_trigger(self):
        """인용한 회의 기록을 합의문으로 인정하지 않는 문장에는 R49를 적용하지 않는다."""
        res = aa.check_normative_silence_routing(
            f"{self.SILENCE}\n인용한 회의 기고문은 제안 문서이지 합의문 자체는 아닙니다.\n",
            {"discovery_probes": []}, "")
        self.assertIn("n/a", res["rule"])


class TestR50AnswerHandPatch(unittest.TestCase):
    """R50에서 현재 답변 해시를 기록된 해시·재생성 후 해시와 대조하는지 검사한다."""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.answer = self.dir / "01_spectra_answer.md"
        self.answer.write_text("# 답변\n본문 한 줄.\n", encoding="utf-8")
        import hashlib
        self.sha = hashlib.sha256(self.answer.read_bytes()).hexdigest()

    def test_body_moved_after_closing_without_a_regeneration_record_fails(self):
        log = {"provenance": {"answer_sha256": self.sha}}
        self.answer.write_text("# 답변\n본문 한 줄.\n손으로 덧댄 문장.\n", encoding="utf-8")
        res = aa.check_answer_hand_patch(self.answer, log)
        self.assertFalse(res["passed"], res["rule"])
        self.assertIn("R50", res["violations"][0])

    def test_untouched_body_passes(self):
        res = aa.check_answer_hand_patch(self.answer, {"provenance": {"answer_sha256": self.sha}})
        self.assertTrue(res["passed"], res["violations"][:2])
        self.assertNotIn("n/a", res["rule"])

    def test_artifact_without_the_provenance_field_is_undecidable_not_passed(self):
        """기존 답변 해시가 없는 로그와 로그 자체가 없는 입력은 위반 목록 없이 unknown으로 반환해야 한다."""
        for log in ({"case": "x"}, None):
            res = aa.check_answer_hand_patch(self.answer, log)
            self.assertEqual(res["violations"], [])
            self.assertTrue(res.get("unknown"),
                            f"🔴 근거 없이 blocking 통과로 계수됨: {res['rule']}")

    def test_regeneration_escape_binds_to_the_declared_post_hash(self):
        log = {"provenance": {"answer_sha256": "0" * 64},
               "regenerations": [{"reason": "재유도", "reprobed": ["p1"],
                                  "answer_sha256_after": self.sha}]}
        res = aa.check_answer_hand_patch(self.answer, log)
        self.assertTrue(res["passed"], res["violations"][:2])
        self.assertIn("재생성", res.get("note", ""))

    def test_a_record_without_a_post_hash_binds_nothing(self):
        """면책이 레코드의 '존재'에만 걸리면 한 번 재생성한 산출물은 영구 면책된다."""
        log = {"provenance": {"answer_sha256": "0" * 64},
               "regenerations": [{"reason": "재유도", "reprobed": ["p1"]}]}
        res = aa.check_answer_hand_patch(self.answer, log)
        self.assertEqual(res["violations"], [])
        self.assertTrue(res.get("unknown"),
                        "🔴 재생성 후 해시가 없는 기록을 통과 근거로 사용함")

    def test_body_moved_after_the_regeneration_still_fails(self):
        log = {"provenance": {"answer_sha256": "0" * 64},
               "regenerations": [{"reason": "재유도", "answer_sha256_after": "1" * 64}]}
        res = aa.check_answer_hand_patch(self.answer, log)
        self.assertFalse(res["passed"], res["rule"])
        self.assertIn("재생성 이후", res["violations"][0])

    def test_an_empty_regeneration_field_is_not_a_record(self):
        log = {"provenance": {"answer_sha256": "0" * 64}, "regenerations": []}
        self.assertFalse(aa.check_answer_hand_patch(self.answer, log)["passed"])

    def _seal(self):
        import subprocess
        return subprocess.run(
            [sys.executable, str(PIPELINE_DIR / "board_write_retrieval_log.py"),
             "--log", str(self.dir / "retrieval_log.json"), "--seal-answer"],
            capture_output=True, text=True, timeout=180)

    def test_resealing_a_hand_edited_body_is_refused(self):
        """재생성 기록 없이 수정한 본문의 해시 갱신을 거부하고 기존 로그를 보존한다."""
        log_path = self.dir / "retrieval_log.json"
        log_path.write_text(json.dumps({"provenance": {"answer_sha256": self.sha}}), encoding="utf-8")
        self.answer.write_text("# 답변\n본문 한 줄.\n손으로 덧댄 문장.\n", encoding="utf-8")
        before = log_path.read_text(encoding="utf-8")
        r = self._seal()
        self.assertNotEqual(r.returncode, 0, "🔴 손보수한 본문의 해시를 기록 없이 다시 적었다")
        self.assertEqual(log_path.read_text(encoding="utf-8"), before)
        self.assertFalse(aa.check_answer_hand_patch(self.answer, json.loads(before))["passed"])

    def test_reseal_follows_the_regeneration_record_post_hash(self):
        import hashlib
        log_path = self.dir / "retrieval_log.json"
        new = "# 답변\n다시 만든 본문.\n"
        after = hashlib.sha256(new.encode("utf-8")).hexdigest()
        log_path.write_text(json.dumps({
            "provenance": {"answer_sha256": self.sha},
            "regenerations": [{"reason": "재유도", "reprobed": ["p1"],
                               "answer_sha256_after": after}]}), encoding="utf-8")
        self.answer.write_text(new, encoding="utf-8")
        self.assertEqual(self._seal().returncode, 0)
        sealed = json.loads(log_path.read_text(encoding="utf-8"))
        self.assertEqual(sealed["provenance"]["answer_sha256"], after)
        self.assertTrue(aa.check_answer_hand_patch(self.answer, sealed)["passed"])


class TestR52CrPartitionRouting(unittest.TestCase):
    """규격 소유 WG의 CR 검색 기록 또는 검색 범위 표시를 검사한다.

    규격 번호로부터 spec_registry를 통해 대상 WG의 CR collection을 구한다."""

    def setUp(self):
        by_wg = _corpus_specs_by_wg()
        self.assertGreaterEqual(len(by_wg), 2, "WG 2개 이상이 있어야 오조회를 시험할 수 있다")
        wgs = sorted(by_wg)
        self.spec, self.other_spec = by_wg[wgs[0]], by_wg[wgs[1]]
        self.wg = wgs[0]
        self.col = aa.spec_registry.collection_for_spec(self.spec, kind="cr_chunks")
        self.other_col = aa.spec_registry.collection_for_spec(self.other_spec, kind="cr_chunks")
        self.claim = (f"TS {self.spec} 의 해당 IE 를 근거로 보면, 이 결론을 본문에 반영하는 "
                      "CR 은 확인되지 않았습니다.\n")

    def test_owning_wg_partition_never_probed_and_never_disclosed_fails(self):
        res = aa.check_cr_partition_routing(self.claim, _scored(self.other_col), "")
        self.assertFalse(res["passed"], res["rule"])
        joined = " ".join(res["violations"])
        self.assertIn(self.col, joined, "미조회 파티션을 이름으로 지목하지 않음")
        self.assertIn(self.spec, joined)

    def test_owning_wg_partition_probed_passes(self):
        res = aa.check_cr_partition_routing(self.claim, _scored(self.col), "")
        self.assertTrue(res["passed"], res["violations"][:2])

    def test_partition_disclosed_as_unqueried_passes(self):
        text = self.claim + (f"다만 {self.col} 파티션에는 이번 회수에서 질의하지 않았으므로, "
                             "그 WG 의 변경요청 이력에 대한 부재 증명은 아닙니다.\n")
        res = aa.check_cr_partition_routing(text, _scored(self.other_col), "")
        self.assertTrue(res["passed"], res["violations"][:2])

    def test_answer_with_no_absence_claim_is_not_applicable(self):
        res = aa.check_cr_partition_routing(
            f"TS {self.spec} §5.1 은 이 절차를 규정합니다.\n", _scored(self.other_col), "")
        self.assertIn("n/a", res["rule"])
        self.assertTrue(res["passed"])

    def test_lexical_only_probe_does_not_discharge_the_partition(self):
        """MatchText 결과만으로는 점수가 있는 의미검색 기록 요건을 충족하지 못한다."""
        lexical = {"discovery_probes": [{"name": "p1", "collection": self.col,
                                         "hits": [{"chunkId": HIT}], "method": "MatchText"}]}
        self.assertFalse(aa.check_cr_partition_routing(self.claim, lexical, "")["passed"])

    def test_missing_ledger_is_unknown_not_a_pass(self):
        res = aa.check_cr_partition_routing(self.claim, None, "")
        self.assertTrue(res.get("unknown"), res)


class TestConflictFrameLabelIndependence(unittest.TestCase):
    """충돌 판정의 라벨을 바꿔도 같은 위반을 검출하는지 검사한다.

    같은 위반 본문에서 (A)/(B), 규칙 1/규칙 2 등의 라벨만 바꾼다.
    우선순위 판정이 없는 일반 열거는 검사 대상 없음으로 유지해야 한다."""

    # 두 규범 권위가 대안으로 제시되고 + 우선순위 판정이 내려지는 본문.
    BODY = ("## 판정\n"
            "{a} 와 {b} 가 서로 다른 값을 규정한다. 어느 규칙이 지배하는지는 계층으로 갈린다.\n"
            "{a} 는 상위 계층을 규정하고, {b} 는 하위 계층을 규정한다. 따라서 {a} 가 우선한다.\n"
            "{b} 의 해당 조항은 보유 범위 밖(미적재)이라 본문을 확인하지 못했다.\n"
            "그러나 이 외부 참조 없이도 결론은 독립 성립한다.\n")

    LABEL_SCHEMES = {
        "괄호 도식":      ("(A)", "(B)"),
        "규칙+숫자":      ("규칙 1", "규칙 2"),
        "규칙+알파벳":    ("규칙 A", "규칙 B"),
        "권위 측":        ("ASN.1 측", "필드정의 측"),
        "서수":           ("첫째 기준", "둘째 기준"),
        "옵션":           ("옵션 1", "옵션 2"),
        "경쟁 spec-id":   ("38.331 규정", "38.214 규정"),
    }

    def test_same_body_fails_under_every_label_scheme(self):
        for scheme, (a, b) in self.LABEL_SCHEMES.items():
            with self.subTest(scheme=scheme):
                text = self.BODY.format(a=a, b=b)
                self.assertTrue(aa._conflict_frame(text), f"{scheme}: 프레임 미인식")
                res = aa.check_conflict_adjudication(text)
                self.assertFalse(res["passed"], f"{scheme}: 라벨만 바꿔 FAIL 을 회피함")

    def test_ordinary_enumeration_without_verdict_stays_na(self):
        benign = ("## 답변\n"
                  "절차는 세 단계다. 첫 단계는 측정 설정이고, 두 번째는 보고이며, 세 번째는 해제다.\n"
                  "관련 조항은 38.331 및 38.214 에 있다. 옵션 1 과 옵션 2 는 모두 지원된다.\n")
        self.assertFalse(aa._conflict_frame(benign), "판정 없는 열거를 충돌로 오인")
        res = aa.check_conflict_adjudication(benign)
        self.assertTrue(res["passed"], res.get("violations", [])[:2])
        self.assertIn("n/a", res["rule"])

    def test_verdict_alone_is_not_a_conflict_frame(self):
        """서로 충돌하는 두 항목 없이 판정문만 있으면 충돌 프레임으로 인식하지 않는다."""
        text = "## 판정\n38.331 의 해당 규정이 우선한다. 다른 후보 규칙은 제시되지 않았다.\n"
        self.assertFalse(aa._conflict_frame(text))


class TestCrossRatSiblingFamilies(unittest.TestCase):
    """§0.8c 형제-RAT 전제 기각 게이트는 LTE↔NR 한 쌍이 아니라 세대 가족 일반이다.

    왜: 전제 기각이라는 잘못된 move 는 RAT 쌍을 고르지 않는다. 인식이 LTE/NR 어휘에만
    묶여 있으면 UMTS·GERAN·SA core 를 상대로 한 같은 move 가 통째로 통과한다.
    corpus 에 25/45 계열이 없다는 것은 수집 범위에 대한 사실이지 인식 가능성에 대한
    사실이 아니므로, 계열 번호는 shape 로도 읽혀야 한다.
    """

    BODY = ("## 판정\n"
            "질문의 전제가 잘못되었습니다. {x} 에는 그러한 메커니즘이 애초에 존재하지 않습니다.\n"
            "{y} 에서만 정의된 개념입니다. 따라서 질문을 {y} 기준으로 재구성해 답합니다.\n")

    PAIRS = {
        "LTE↔NR (기존 분기)":   ("LTE", "NR"),
        "36↔38 계열":           ("36.331", "38.331"),
        "UMTS↔NR":              ("UMTS(25.331)", "NR"),
        "GERAN↔NR":             ("GERAN(45.008)", "NR"),
        "SA core↔RAN":          ("23.501 시리즈", "38.331"),
    }

    def test_premise_dismissal_fails_for_every_sibling_pair(self):
        for label, (x, y) in self.PAIRS.items():
            with self.subTest(pair=label):
                res = aa.check_crossrat_premise_dismissal(self.BODY.format(x=x, y=y))
                self.assertFalse(res["passed"], f"{label}: 형제 가족 전제 기각이 통과함")

    def test_single_family_answer_is_not_applicable(self):
        single = ("## 답변\n"
                  "NR 의 measurement 설정은 38.331 에 규정되어 있습니다. "
                  "해당 절차는 38.331 §5.5 에서 정의됩니다.\n"
                  "설정이 없으면 UE 는 보고하지 않습니다.\n")
        res = aa.check_crossrat_premise_dismissal(single)
        self.assertTrue(res["passed"], res.get("violations", [])[:2])
        self.assertEqual(1, len(aa._rat_families_present(single)),
                         "단일 가족 답변이 제 이름과 제 계열 때문에 대조로 집계됨")

    def test_family_and_own_series_are_counted_separately(self):
        """한 가족이 제 이름과 제 계열로 두 번 세어지면 모든 단일-RAT 답변이 대조가 된다."""
        text = "LTE 의 RRC 설정은 36.331 에 있습니다.\n"
        self.assertFalse(aa._cross_rat_contrast(text))


class TestReleaseScopeSelfDating(unittest.TestCase):
    """§0.2b — 선언한 pin 보다 늦은 release 태그를 단 요소는 구획 없이 실릴 수 없다."""

    def test_later_tag_without_demarcation_fails(self):
        text = ("본 답변은 Rel-15 기준으로 정리했습니다.\n"
                "해당 동작은 `someConfigField-r17` 로 지시됩니다.\n")
        res = aa.check_release_scope_leak(text)
        self.assertFalse(res["passed"], res["rule"])
        self.assertIn("-r17", " ".join(res["violations"]))

    def test_later_tag_with_demarcation_passes(self):
        text = ("본 답변은 Rel-15 기준으로 정리했습니다.\n"
                "`someConfigField-r17` 은 Rel-17 추가분으로 Rel-15 scope 밖입니다.\n")
        self.assertTrue(aa.check_release_scope_leak(text)["passed"])

    def test_tag_at_or_below_pin_is_not_flagged(self):
        text = ("본 답변은 Rel-17 기준으로 정리했습니다.\n"
                "해당 동작은 `someConfigField-r17` 로 지시됩니다.\n")
        self.assertTrue(aa.check_release_scope_leak(text)["passed"])

    def test_unpinned_answer_is_not_applicable(self):
        res = aa.check_release_scope_leak("`someConfigField-r17` 이 설정되면 동작합니다.\n")
        self.assertIn("n/a", res["rule"])
        self.assertTrue(res["passed"])


class TestTierCanonicalization(unittest.TestCase):
    """게이트 라벨의 대소문자·구분자와 n/a 표기가 달라도 기본 계층을 일관되게 판정하는지 검사한다.

    같은 게이트가 라벨 표기만으로 block과 advisory 사이에서 달라지지 않아야 한다.
    """

    def test_case_and_separator_variants_agree(self):
        for tok in aa._BLOCKING_RULE_TOKENS:
            with self.subTest(token=tok):
                self.assertEqual("block", aa._tier(f"{tok} (fired)"))
                self.assertEqual("block", aa._tier(f"{tok.lower()} (n/a — tier not invoked)"))
                self.assertEqual("block", aa._tier(f"{tok.replace('-', ' ')} (n/a)"))

    def test_unrelated_label_stays_advisory(self):
        self.assertEqual("advisory", aa._tier("SOME-HEURISTIC (advisory backstop)"))


class TestDoctrineRuleWithoutGateAxis(unittest.TestCase):
    """레지스트리와 별도로 규칙 본문과 게이트 함수를 대조해 미구현 규칙을 찾는지 검사한다.

    레지스트리가 없거나 오래됐다는 이유로 누락 규칙 수를 0으로 처리하지 않아야 한다.
    """

    def test_axis_is_derived_from_doctrine_text(self):
        axis = aa._doctrine_rules_without_gate()
        self.assertGreater(axis["doctrine_rules_total"], 0, "doctrine SoT 를 읽지 못함")
        self.assertTrue(all(isinstance(e.get("rule"), int) and e.get("title")
                            for e in axis["derived"]), axis["derived"][:3])

    def test_absent_registry_key_does_not_break_the_axis(self):
        orig = aa._load_rule_registry
        try:
            aa._load_rule_registry = lambda: {k: v for k, v in orig().items() if k != "unmapped"}
            axis = aa._doctrine_rules_without_gate()
            self.assertIsNone(axis["declared"])
            self.assertTrue(axis["derived"], "키가 없다고 축 자체가 비면 갭이 은폐된다")
        finally:
            aa._load_rule_registry = orig

    def test_absent_registry_file_does_not_break_the_axis(self):
        orig = aa._load_rule_registry
        try:
            aa._load_rule_registry = dict
            axis = aa._doctrine_rules_without_gate()
            self.assertFalse(axis["registry_present"])
            self.assertTrue(axis["derived"])
        finally:
            aa._load_rule_registry = orig

    def test_rule_numbered_gates_count_as_enforcement(self):
        """check_rule_NN_* 함수가 있는 규칙은 미구현 규칙 목록에서 제외한다."""
        axis = aa._doctrine_rules_without_gate()
        ungated = {e["rule"] for e in axis["derived"]}
        coded = {int(n) for name in dir(aa) if name.startswith("check_rule_")
                 for n in [name.split("_")[2]] if n.isdigit()}
        self.assertFalse(coded & ungated, sorted(coded & ungated))


class TestCodeNeutralityCoverage(unittest.TestCase):
    """검사 대상 Python 파일 목록과 코드중립성 구문 판정을 확인한다."""

    def test_every_non_test_module_is_scanned(self):
        targets = {p.name for p in aa._code_neutrality_targets()}
        allpy = {p.name for p in aa._pipeline_py_files()}
        exempt = {p.name for p in aa._code_neutrality_exempt()}
        self.assertEqual(allpy, targets | exempt)
        self.assertTrue(all(n.startswith("test_") or n.endswith("_test.py") for n in exempt))
        self.assertGreater(len(targets), 3, "스캔 대상이 여전히 소수 파일에 고정돼 있음")

    def _scan(self, source: str):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            probe = Path(d) / "zz_probe_module.py"
            probe.write_text(source, encoding="utf-8")
            return aa.check_pipeline_code_neutrality([probe])

    def test_instance_literal_in_a_direct_comparison_is_flagged(self):
        res = self._scan("def f(t):\n    return '38.999' in t\n")
        self.assertFalse(res["passed"], f"🔴 직접 비교의 인스턴스 리터럴을 놓침: {res}")

    def test_literal_hidden_behind_a_name_is_flagged(self):
        """리스트에 저장한 리터럴을 지역 변수로 참조하는 비교식도 위반으로 검출한다."""
        res = self._scan("def f(t):\n    pats = ['38.999', 'x']\n    return any(p in t for p in pats)\n")
        self.assertFalse(res["passed"], f"🔴 이름 바인딩 뒤에 숨은 리터럴을 놓침: {res}")

    def test_literal_in_a_comprehension_iterable_is_flagged(self):
        res = self._scan("def f(t):\n    return any(p in t for p in ['synthProbe-r99'])\n")
        self.assertFalse(res["passed"], f"🔴 순회 iterable 의 리터럴을 놓침: {res}")

    def test_notation_variants_do_not_escape_the_recognizer(self):
        """파트 접미·하이픈 IE 는 같은 부류다 — 구분자 하나로 부류가 바뀌지 않는다."""
        for literal in ("38.999-7", "synth-Probe-r99"):
            self.assertIsNotNone(aa._is_domain_instance_literal(literal), literal)

    def test_structural_keys_and_release_codes_stay_exempt(self):
        """일반 스키마 필드명을 특정 사례의 식별자로 오인하지 않는다."""
        for literal in ("ieName", "chunkId", "sectionTitle", "tdocNumber"):
            self.assertIsNone(aa._is_domain_instance_literal(literal), literal)

    def test_local_name_does_not_leak_into_module_scope(self):
        """함수 지역 이름을 모듈 이름으로 착각하면 무관한 동명 비교가 위반으로 뒤집힌다.

        같은 이름 `pats` 를 두 함수가 각자 다른 리터럴로 묶는다. 위반은 a 의 것 하나뿐이며,
        지역 바인딩이 스코프 밖으로 새면 b 의 비교까지 뒤집혀 건수가 늘어난다.
        """
        res = self._scan("def a(t):\n    pats = ['38.999']\n    return any(p in t for p in pats)\n\n"
                         "def b(t):\n    pats = ['generic']\n    return any(p in t for p in pats)\n")
        self.assertEqual(1, res["violation_total"], f"🔴 지역 이름이 새어 나감: {res}")

    def test_nested_unused_binding_does_not_contaminate_outer_comparison(self):
        source = ("def outer(text):\n    pats = ['generic']\n"
                  "    def inner():\n        pats = ['synthProbe-r99']\n"
                  "    return text in pats\n")
        self.assertTrue(self._scan(source)["passed"])

    def test_local_and_parameter_bindings_shadow_module_literals(self):
        for body in ("def f(text):\n    pats = ['generic']\n    return text in pats\n",
                     "def f(text, pats):\n    return text in pats\n",
                     "def f(text):\n    pats: list = ['generic']\n    return text in pats\n",
                     "f = lambda text, pats: text in pats\n",
                     "def f(text):\n    import something as pats\n    return text in pats\n",
                     "def f(text):\n    from somewhere import pats\n    return text in pats\n",
                     "def f(text):\n    try:\n        operation()\n    except Exception as pats:\n        return text in pats\n"):
            with self.subTest(body=body):
                self.assertTrue(self._scan("pats = ['38.999']\n" + body)["passed"])

    def test_global_and_closure_literals_remain_visible(self):
        for source in ("pats = ['38.999']\ndef f(text):\n    return text in pats\n",
                       "def outer(text):\n    pats = ['38.999']\n    def inner():\n        return text in pats\n    return inner\n",
                       "pats = ['38.999']\ndef outer(text):\n    pats = ['generic']\n    def inner():\n        global pats\n        return text in pats\n    return inner\n"):
            with self.subTest(source=source):
                self.assertEqual(self._scan(source)["violation_total"], 1)

    def test_class_bindings_do_not_become_method_globals(self):
        safe_method = ("pats = ['generic']\nclass C:\n    pats = ['38.999']\n"
                       "    def method(self, text):\n        return text in pats\n")
        self.assertTrue(self._scan(safe_method)["passed"])
        self.assertFalse(self._scan(safe_method.replace("pats = ['generic']", "pats = ['38.999']", 1))["passed"])

    def test_comprehension_targets_have_their_own_scope(self):
        source = ("SPEC = '38.331'\ndef f(text):\n"
                  "    unused = [SPEC for SPEC in ()]\n    return SPEC in text\n")
        self.assertFalse(self._scan(source)["passed"])
        for expression in ("[SPEC in text for SPEC in items]",
                           "{SPEC in text for SPEC in items}",
                           "{SPEC: SPEC in text for SPEC in items}",
                           "any(SPEC in text for SPEC in items)"):
            with self.subTest(expression=expression):
                source = f"SPEC = '38.331'\ndef f(text, items):\n    return {expression}\n"
                self.assertTrue(self._scan(source)["passed"])

    def test_first_comprehension_iterable_uses_outer_bindings(self):
        self.assertFalse(self._scan("SPEC = ['38.331']\nresult = [SPEC for SPEC in SPEC]\n")["passed"])

    def test_comprehension_named_expressions_bind_to_the_enclosing_scope(self):
        source = ("def f(text):\n    unused = [(SPEC := '38.331') for _ in (0,)]\n"
                  "    return SPEC in text\n")
        self.assertFalse(self._scan(source)["passed"])
        self.assertTrue(self._scan("SPEC = '38.331'\n" + source.replace("'38.331'", "'generic'"))["passed"])
        nested = ("SPEC = '38.331'\ndef f(text):\n"
                  "    unused = [lambda: (SPEC := 'generic') for _ in (0,)]\n"
                  "    return SPEC in text\n")
        self.assertFalse(self._scan(nested)["passed"])

    def test_match_capture_names_shadow_outer_literals(self):
        for pattern in ("{'value': SPEC}", "[first, *SPEC]", "{'value': first, **SPEC}"):
            with self.subTest(pattern=pattern):
                source = ("SPEC = '38.331'\ndef f(text, item):\n"
                          f"    match item:\n        case {pattern}:\n            return SPEC in text\n")
                self.assertTrue(self._scan(source)["passed"])

    def test_annotations_follow_eager_or_future_evaluation(self):
        for signature in ("value: ('38.331' in text)", "*value: ('38.331' in text)",
                          "**value: ('38.331' in text)", "value) -> ('38.331' in text"):
            with self.subTest(signature=signature):
                source = f"def f({signature}):\n    pass\n"
                self.assertFalse(self._scan(source)["passed"])
                self.assertTrue(self._scan("from __future__ import annotations\n" + source)["passed"])

    def test_default_argument_expression_is_checked_in_outer_scope(self):
        result = self._scan("pats = ['38.999']\ndef f(value=('x' in pats)):\n    pass\n")
        self.assertEqual(result["violation_total"], 1)

    def test_default_expression_does_not_inherit_function_local_literals(self):
        source = ("pats = ['generic']\ndef f(value=('x' in pats)):\n"
                  "    pats = ['38.999']\n    return value\n")
        self.assertTrue(self._scan(source)["passed"])

    def test_named_expression_and_async_iteration_keep_literal_detection(self):
        for source in ("if (pats := ['38.999']):\n    result = 'x' in pats\n",
                       "async def f(text):\n    pats = ['38.999']\n    async for item in pats:\n        pass\n"):
            with self.subTest(source=source):
                self.assertFalse(self._scan(source)["passed"])

    def test_unreadable_source_is_a_failed_result(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'invalid.py'
            path.write_bytes(b'\xff\xfe')
            result = aa.check_pipeline_code_neutrality([path])
        self.assertFalse(result['passed'])
        self.assertEqual(result['violation_total'], 1)
        self.assertIn('parse 실패', result['violations'][0])


# 이 토큰은 오직 이 시험 모듈에만 존재한다 — 필드명 코퍼스가 시험 모듈을 제외하는지
# 확인하는 대조군이다(시험체가 스스로 면제를 발급할 수 있으면 면제 규칙이 무의미해진다).
DEDICATION_TEST_ONLY_TOKEN = "dedication_probe_token_present_only_in_tests"


class TestCodeNeutralityFacadeCompatibility(unittest.TestCase):
    """The extracted engine must use the audit module's replaceable recognizers."""

    def _scan(self, source):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            probe = Path(directory) / "probe.py"
            probe.write_text(source, encoding="utf-8")
            return aa.check_pipeline_code_neutrality([probe])

    def test_literal_classifier_replacement_reaches_complete_scan(self):
        with patch.object(aa, "_is_domain_instance_literal", return_value="custom literal"):
            result = self._scan("'generic' in text\n")
        self.assertEqual(result["violations"], ["probe.py:L1: custom literal"])

    def test_pattern_classifier_replacement_reaches_complete_scan(self):
        with patch.object(aa, "_is_domain_instance_pattern", return_value="custom pattern"):
            result = self._scan("import re\nre.compile('generic')\n")
        self.assertEqual(result["violations"], ["probe.py:L2: custom pattern"])

    def test_source_collector_replacement_preserves_its_location(self):
        with patch.object(aa, "_pattern_sources", return_value=[(17, "custom")]), \
                patch.object(aa, "_is_domain_instance_pattern", return_value="custom source"):
            result = self._scan("pass\n")
        self.assertEqual(result["violations"], ["probe.py:L17: custom source"])

    def test_pattern_classifier_uses_facade_skeleton_and_registry(self):
        import re
        with patch.object(aa, "_regex_literal_skeleton", return_value="77.777"), \
                patch.object(aa, "_code_series_instance_re", return_value=re.compile(r"(77)")):
            reason = aa._is_domain_instance_pattern("generic")
        self.assertIn("number frozen", reason)
        self.assertIn("77.777", reason)

    def test_replaced_recognizer_is_shared_by_literal_and_pattern_checks(self):
        import re
        with patch.object(aa, "_CODE_IE_INSTANCE_RE", re.compile("customIdentifier")):
            self.assertIsNotNone(aa._is_domain_instance_literal("customIdentifier"))
            self.assertIsNotNone(aa._is_domain_instance_pattern("customIdentifier"))

    def test_ie_pattern_does_not_consult_unneeded_registry(self):
        with patch.object(aa, "_code_series_instance_re", side_effect=RuntimeError("unavailable")):
            self.assertIn("concrete IE", aa._is_domain_instance_pattern("synthProbe-r99"))


class TestDoctrineDedicationGuard(unittest.TestCase):
    """질문 유형에 종속된 규칙을 검출하고 일반 규칙과 구분하는지 검사한다.

    시험용 spec 번호는 spec_registry에서 가져와 현재 규격 목록을 기준으로 입력을 구성한다.
    """

    RRC = spec_registry.rrc_spec()
    CAP = spec_registry.capability_spec()
    FLAT = spec_registry.rrc_spec().replace(".", "_")

    @staticmethod
    def doctrine(body, before="", after=""):
        return (f"# doctrine\n\n{before}\n\n## Critical rules\n\n{body}\n"
                f"\n## Something else\n\n{after}\n")

    def scan(self, body, corpus="", **kw):
        return aa.check_doctrine_question_family_dedication(
            self.doctrine(body, **kw), field_name_corpus=corpus)

    def assertFindings(self, res, n, msg=""):
        self.assertEqual(res["violation_total"], n,
                         f"{msg} :: {res['violations']}")

    # --- 결과 계약 / 등급 ------------------------------------------------
    def test_result_contract(self):
        res = self.scan("1. **Nothing**:\n   - 회수된 본문을 읽는다.\n")
        self.assertEqual(set(res), {"rule", "passed", "violations", "violation_total"})
        self.assertTrue(res["passed"])
        self.assertEqual(res["violations"], [])

    def test_tier_is_advisory_and_token_absent_from_blocking_table(self):
        """이 검사를 advisory로 분류하고 blocking 토큰 목록에는 포함하지 않는다."""
        res = self.scan("1. **Nothing**:\n   - 회수된 본문을 읽는다.\n")
        self.assertEqual(aa._tier(res["rule"]), "advisory")
        self.assertNotIn("DOCTRINE-DEDICATION", aa._BLOCKING_RULE_TOKENS)

    # --- 형태 A: 유입물에 대한 일치 술어 + 닫힌 리터럴 목록 --------------
    def test_form_a_containment_test_on_literal_list(self):
        res = self.scan("7. **Widget classification**:\n"
                        "   - Check whether the name contains words like "
                        "`Alpha` / `Beta` / `Gamma`.\n")
        self.assertFindings(res, 1, "form A")
        self.assertIn("form A", res["violations"][0])
        self.assertFalse(res["passed"])

    # --- 형태 B: 등록된 spec 번호가 keying 위치에 ------------------------
    def test_form_b_spec_number_in_rule_heading(self):
        res = self.scan(f"8. **{self.CAP} capability item handling**:\n"
                        "   - 회수된 본문을 읽는다.\n")
        self.assertFindings(res, 1, "form B heading")
        self.assertIn(self.CAP, res["violations"][0])

    def test_form_b_spec_number_ahead_of_routing_operator(self):
        res = self.scan("9. **Family routing**:\n"
                        f"   - {self.RRC} IE 표는 `ie_enums` 로 전부 열거한다.\n")
        self.assertFindings(res, 1, "form B route")

    def test_spec_number_merely_cited_is_not_flagged(self):
        """인용은 판정이 아니다 — keying 위치가 아니면 통과."""
        res = self.scan("15. **Citation shape**:\n"
                        f"   - 인용 형식 예: `[{self.RRC} §6.3.2]`.\n")
        self.assertFindings(res, 0, "cited-not-keying")

    # --- 형태 C: spec 번호를 품은 식별자 + 라우팅 연산자 -----------------
    def test_form_c_spec_embedded_identifier(self):
        res = self.scan("10. **Probe routing**:\n"
                        "   - Inspect the widget section of the context "
                        f"(`related_widgets_{self.FLAT}`).\n")
        self.assertFindings(res, 1, "form C")
        self.assertIn("form C", res["violations"][0])

    # --- 면제 1: 실제 런타임 필드명(코드/config SoT 조회) ----------------
    def test_class1_identifier_found_in_pipeline_source_is_data_not_dedication(self):
        body = ("10. **Probe routing**:\n"
                "   - Inspect the widget section of the context "
                f"(`related_widgets_{self.FLAT}`).\n")
        self.assertFindings(self.scan(body, corpus=""), 1, "코퍼스에 없으면 발화")
        self.assertFindings(
            self.scan(body, corpus=f"feat.get('related_widgets_{self.FLAT}', [])"),
            0, "코퍼스에 있으면 면제")

    def test_class1_lookup_requires_whole_identifier(self):
        """부분 문자열은 필드명 일치로 인정하지 않고 전체 식별자를 대조한다."""
        self.assertFalse(aa._is_pipeline_field_name(
            "related_widgets_x", "related_widgets_xyz = 1"))
        self.assertTrue(aa._is_pipeline_field_name(
            "related_widgets_x", "feat['related_widgets_x']"))

    def test_class1_corpus_excludes_test_modules(self):
        """테스트 전용 토큰을 운영 코드의 필드명으로 인정하지 않는다."""
        blob = aa._pipeline_field_name_corpus()
        self.assertNotIn(DEDICATION_TEST_ONLY_TOKEN, blob)
        self.assertTrue(aa._is_pipeline_field_name("check_audience_leak_primary"),
                        "파이프라인 코드에 실재하는 이름이 조회되지 않음")

    # --- 면제 2: 판정 기준을 목록에서 떼어낸 블록 -----------------------
    def test_class2_criterion_plus_nonexhaustive_qualifier_exempts(self):
        res = self.scan(
            "7. **Widget classification**:\n"
            "   - The test is **structural, not lexical**: a composite aggregates parts.\n"
            "   - Name morphology is a hint only: check whether the name contains words\n"
            "     like `Alpha` / `Beta`; the list is **not exhaustive**.\n")
        self.assertFindings(res, 0, "두 반쪽 모두 있으면 면제")

    def test_class2_qualifier_alone_does_not_exempt(self):
        res = self.scan(
            "7. **Widget classification**:\n"
            "   - Check whether the name contains words like `Alpha` / `Beta`;\n"
            "     the list is **not exhaustive**.\n")
        self.assertFindings(res, 1, "면책 문구만으로는 면제 불가")

    def test_class2_criterion_alone_does_not_exempt(self):
        res = self.scan(
            "7. **Widget classification**:\n"
            "   - The test is **structural, not lexical**: a composite aggregates parts.\n"
            "   - Check whether the name contains words like `Alpha` / `Beta`.\n")
        self.assertFindings(res, 1, "기준 문장만으로는 면제 불가")

    def test_class2_is_bilingual(self):
        res = self.scan(
            "7. **Widget classification**:\n"
            "   - 판별 기준은 문장이 무엇을 하는가이지 어떤 표현을 쓰는가가 아니다.\n"
            "   - 아래는 자주 보이는 예시일 뿐 부류의 경계가 아니다: "
            "`Alpha` / `Beta` 를 포함하면 후보.\n")
        self.assertFindings(res, 0, "한국어 doctrine 도 같은 면제를 받아야 한다")

    def test_class2_does_not_exempt_a_routing_key(self):
        """비한정 예시라는 설명이 있어도 규격 번호에 따른 라우팅은 위반으로 검출한다."""
        res = self.scan(
            "7. **Widget classification**:\n"
            "   - The test is **structural, not lexical**: a composite aggregates parts.\n"
            "   - Name morphology is a hint only: the list is **not exhaustive**.\n"
            f"   - {self.RRC} IE 표는 `ie_enums` 로 전부 열거한다.\n")
        self.assertFindings(res, 1, "routing key 는 남아야 한다")
        self.assertIn("form B", res["violations"][0])

    def test_class2_tracks_the_text_not_a_rule_number(self):
        """면제는 규칙 번호가 아니라 그 블록이 실제로 쓴 문장을 따라간다."""
        lines = ("7. **Widget classification**:\n"
                 "   - The test is **structural, not lexical**: it aggregates parts.\n"
                 "   - Name morphology is a hint only; the list is **not exhaustive**.\n"
                 ).splitlines()
        self.assertEqual(aa._dedication_demoted_rules(lines, 0, len(lines)), {7})
        self.assertEqual(aa._dedication_demoted_rules(lines[:2], 0, 2), set())

    # --- 오탐 억제: 스키마·플레이스홀더·코드펜스·스코프 ------------------
    def test_own_schema_field_names_are_not_dedication(self):
        res = self.scan("11. **Ledger fields**:\n"
                        "   - Check whether the ledger contains `probe_terms` / "
                        "`hit_disposition`.\n")
        self.assertFindings(res, 0, "자기 스키마")

    def test_schematic_placeholders_are_not_instances(self):
        res = self.scan("12. **Tag shapes**:\n"
                        "   - Check whether the body contains words like "
                        "`<band>` / `-rNN`.\n")
        self.assertFindings(res, 0, "형태만 가르치는 placeholder")

    def test_fenced_example_block_is_not_a_decision_line(self):
        res = self.scan("13. **Example block**:\n\n```\n"
                        "Check whether the name contains words like `Alpha` / `Beta`.\n"
                        "```\n")
        self.assertFindings(res, 0, "코드펜스 예시")

    def test_scope_is_the_rules_section_only(self):
        res = self.scan(
            "14. **Nothing here**:\n   - 회수된 본문을 읽는다.\n",
            before="Check whether the name contains words like `Alpha` / `Beta`.",
            after=f"{self.CAP} 표는 아래와 같다.")
        self.assertFindings(res, 0, "규칙 섹션 밖 산문")

    def test_missing_rules_section_yields_no_findings(self):
        res = aa.check_doctrine_question_family_dedication(
            "# doctrine\n\nCheck whether the name contains words like `Alpha` / `Beta`.\n")
        self.assertFindings(res, 0, "섹션 부재")

    # --- 실제 doctrine 에 대한 계약(개수는 고정하지 않는다) --------------
    def test_live_doctrine_scan_shape(self):
        """살아 있는 doctrine 은 다른 세션이 편집한다 — 개수가 아니라 형식을 고정."""
        sp = Path(aa.__file__).resolve().parent / "system_prompt.md"
        if not sp.exists():
            self.skipTest("system_prompt.md 없음")
        res = aa.check_doctrine_question_family_dedication(sp.read_text(encoding="utf-8"))
        self.assertEqual(res["passed"], res["violation_total"] == 0)
        self.assertGreaterEqual(res["violation_total"], len(res["violations"]))
        for v in res["violations"]:
            self.assertRegex(v, r"^L\d+ \[")


class TestPrimaryForbiddenTermAdditions(unittest.TestCase):
    """`[primary]` 금칙어 목록이 doctrine 의 금지 항목을 실제로 덮는가."""

    def test_disjoint_rule_internal_fields_are_forbidden(self):
        for tok in ("disjoint_with", "disjoint_feature_groups", "co_located_sections"):
            with self.subTest(tok=tok):
                res = aa.check_audience_leak_primary(f"본문에서 {tok} 를 그대로 노출한다.")
                self.assertFalse(res["passed"])
                self.assertTrue(any(tok in v for v in res["violations"]))

    def test_bare_hop_count_is_forbidden(self):
        for bad in ("hop 2 에서 회수했다", "2-hop 확장을 적용했다", "hop2 결과"):
            with self.subTest(text=bad):
                self.assertFalse(aa.check_audience_leak_primary(bad)["passed"])

    def test_domain_words_containing_hop_stay_clean(self):
        """`hopping`·`first hop` 은 도메인 산문이다 — 숫자가 붙어야 내부 용어."""
        for ok in ("주파수 hopping 은 정상 표현이다", "the first hop of the chain"):
            with self.subTest(text=ok):
                self.assertTrue(aa.check_audience_leak_primary(ok)["passed"])

    def test_internal_history_refs_are_matched_by_shape_not_by_instance(self):
        """금칙어를 특정 번호로 박아두면 다음 번호가 조용히 통과한다 —
        누출인 것은 'cycle-01' 이 아니라 '내부 이력을 번호로 지목하는 형태'다."""
        for bad in ("cycle-01 결과", "cycle-32 결과", "D-A (설명)", "D-C (설명)",
                    "교훈 6 참조", "교훈 12 참조",
                    "Feature catalog v2. 기준", "Feature catalog v9. 기준"):
            with self.subTest(text=bad):
                self.assertFalse(aa.check_audience_leak_primary(bad)["passed"], bad)

    def test_domain_prose_resembling_history_refs_stays_clean(self):
        """형태 확장이 도메인 산문을 잡아먹으면 안 된다. `TDD-A (` 는 결함 라벨이
        아니라 도메인 구성이며, 부분문자열 `D-A (` 로는 오히려 오검출됐다."""
        for ok in ("duty cycle 은 50% 입니다", "TDD-A (구성) 을 사용한다"):
            with self.subTest(text=ok):
                self.assertTrue(aa.check_audience_leak_primary(ok)["passed"], ok)


class TestReleaseTagShapeNotWindow(unittest.TestCase):
    """고정된 릴리스 번호 범위 대신 Rel-N·Release N 형태를 인식하는지 검사한다."""

    IE_TABLE = "| ieName | value |\n| --- | --- |\n| x | y |\n"

    def test_release_beyond_the_old_window_still_counts_as_mapping(self):
        for tag in ("Rel-15", "Rel-19", "Rel-20", "Rel-24", "Release 20"):
            with self.subTest(tag=tag):
                res = aa.check_rule_16_ie_enum(self.IE_TABLE + f"scope: {tag}")
                self.assertTrue(res["passed"], f"{tag} 를 릴리스 매핑으로 못 읽음")

    def test_absent_release_still_fails(self):
        self.assertFalse(aa.check_rule_16_ie_enum(self.IE_TABLE + "scope: 없음")["passed"])

    def test_scope_demarcation_window_has_no_hardcoded_ceiling(self):
        """베이스라인 '이후' 라는 의미는 유지하되 위쪽 끝은 열려 있어야 한다."""
        for after in ("Rel-16", "Rel-29", "Rel-30", "-r17", "-r21"):
            with self.subTest(tok=after):
                self.assertTrue(aa._SCOPE_DEMARC.search(after), after)
        for at_or_before in ("Rel-15", "-r15"):
            with self.subTest(tok=at_or_before):
                self.assertIsNone(aa._SCOPE_DEMARC.search(at_or_before), at_or_before)


class TestRootCornerAnchoredOnDismissalNotProximity(unittest.TestCase):
    """R41이 경계 사례를 배제하는 문장 자체를 검사하는지 확인한다.

    전체 판정 문구가 같은 문장 근처에 없어도 근거 없는 배제를 검출해야 한다.
    과거 152문서 점검에서는 두 문구의 근접성을 요구했을 때 검출이 1건에서 0건으로 줄었다.
    """

    DISMISS_ONLY = ("판정: 값은 절반입니다.\n\n"
                    "경계 사례 정직 명시: 특정 조건이 겹치면 요구량이 용량에 도달·초과할 수 "
                    "있으나, 이는 과적일 뿐 문제의 구성이 아닙니다.\n")

    def test_dismissal_without_nearby_categorical_token_still_fires(self):
        res = aa.check_categorical_corner_overclaim(self.DISMISS_ONLY)
        self.assertFalse(res["passed"], "근방 categorical 토큰 없다고 corner 처분을 놓치면 안 된다")

    def test_worked_corner_with_resolved_arithmetic_passes(self):
        earned = ("판정: 값은 절반입니다.\n\n"
                  "경계 사례: 특정 조건이 겹치면 요구량이 용량에 도달할 수 있으나, 실제로는 "
                  "4·3 = 12 개로 한도 16 개 아래여서 초과가 아닙니다.\n")
        self.assertTrue(aa.check_categorical_corner_overclaim(earned)["passed"])


class TestRPCitationInventoryRead(unittest.TestCase):
    """RP 인용이 있을 때만 코퍼스 식별자 목록을 읽는다."""

    def test_no_rp_citation_avoids_inventory_scan(self):
        with patch.object(aa, "_load_corpus_tdoc_ids", side_effect=AssertionError("unexpected scan")):
            self.assertTrue(aa.check_rule_13_specific_rp_citation("일반 규격 설명입니다.")["passed"])

    def test_existing_and_disclosed_ids_retain_their_result(self):
        with patch.object(aa, "_load_corpus_tdoc_ids", return_value={"RP-123456"}):
            self.assertTrue(aa.check_rule_13_specific_rp_citation("RP-123456")["passed"])
            self.assertTrue(aa.check_rule_13_specific_rp_citation("RP-654321 (not indexed)")["passed"])
            self.assertFalse(aa.check_rule_13_specific_rp_citation("RP-654321")["passed"])


class TestSpanTransportNormalization(unittest.TestCase):
    """마크다운 이스케이프·중간 생략을 허용하면서 인용 조각의 내용과 순서를 대조한다.

    표의 이스케이프된 구분자와 순서가 유지된 생략 인용은 인정하고,
    원문에 없는 조각이나 순서가 뒤바뀐 인용은 FAIL로 판정해야 한다.
    """

    BODY = ("Parameter | Unit | Value\n"
            "Ratio of alpha to beta | dB | 0\n"
            "FieldOne INTEGER (-8..15),\n"
            "FieldTwo ENUMERATED {a, b} OPTIONAL , -- Need R\n")

    def test_markdown_escaped_pipes_match_raw_body(self):
        self.assertTrue(aa._span_in_body(r"Ratio of alpha to beta \| dB \| 0", self.BODY))

    def test_elided_runs_match_in_order(self):
        self.assertTrue(aa._span_in_body(
            "FieldOne INTEGER (-8..15), … FieldTwo ENUMERATED {a, b} OPTIONAL", self.BODY))

    def test_elided_run_absent_still_fails(self):
        """생략 허용이 '아무 조각이나 붙여도 통과'가 되면 안 된다."""
        self.assertFalse(aa._span_in_body(
            "FieldOne INTEGER (-8..15), … FieldThree BOOLEAN DEFAULT true", self.BODY))

    def test_elided_runs_out_of_order_still_fail(self):
        """생략 표시는 '사이가 빠졌다'는 주장이다 — 순서가 뒤집히면 다른 주장이다."""
        self.assertFalse(aa._span_in_body(
            "FieldTwo ENUMERATED {a, b} OPTIONAL … FieldOne INTEGER (-8..15),", self.BODY))

    def test_paraphrase_still_fails(self):
        self.assertFalse(aa._span_in_body(r"Ratio of alpha to gamma \| dB \| 0", self.BODY))

    def test_backslash_before_word_char_is_content(self):
        """CommonMark escapable 집합 밖의 역슬래시는 본문이므로 지워지면 안 된다."""
        self.assertNotEqual(aa._canon_span(r"a\bc"), aa._canon_span("abc"))

    def test_ledger_row_keeps_escaped_pipes_inside_one_cell(self):
        """표 행을 인용하면 셀 안에 `\\|` 가 들어온다 — 구분자로 쪼개면 span 이 잘린다."""
        row = (r"| claim text | `chunk-id-0001` | "
               r"`Ratio of alpha to beta \| dB \| 0` | 적재 |")
        cells = aa._parse_ledger_rows(row)
        self.assertEqual(1, len(cells), cells)
        self.assertEqual(4, len(cells[0]), cells[0])
        self.assertTrue(aa._span_in_body(aa._clean_cell(cells[0][2]), self.BODY))

    def test_unescaped_pipes_still_delimit_columns(self):
        """완화가 표 구조 자체를 무너뜨리면 안 된다."""
        cells = aa._parse_ledger_rows("| a | b | c | d |")
        self.assertEqual([["a", "b", "c", "d"]], cells)

    def test_explicit_elision_is_shared_and_legacy_ledger_is_readable(self):
        for marker in ("[…]", "[...]"):
            for pattern in (aa._ELISION_RE, aa._QUOTE_ELISION_RE):
                self.assertEqual(["a", "b"], pattern.split(f"a {marker} b"))
        self.assertEqual(["a", "b"], aa._ELISION_RE.split("a … b"))
        self.assertEqual(["a", "b"], aa._ELISION_RE.split("a ... b"))

    def test_code_span_backticks_are_transport_not_apostrophes(self):
        """인용 런을 코드-스팬으로 감싸는 건 활자체지 낱말이 아니다."""
        span = ("`FieldOne INTEGER (-8..15),` … "
                "`FieldTwo ENUMERATED {a, b} OPTIONAL , -- Need R`")
        self.assertTrue(aa._span_in_body(span, self.BODY))
        # 아포스트로피로 접히면 본문에 없는 글자가 생겨 무조건 불일치가 된다
        self.assertNotIn("'", aa._canon_span("`FieldOne`"))

    def test_backticked_span_that_is_absent_still_fails(self):
        """마크업을 벗긴다고 없는 문장이 통과하면 안 된다."""
        self.assertFalse(aa._span_in_body("`FieldThree BOOLEAN OPTIONAL`", self.BODY))

    def test_literal_multiplication_is_preserved(self):
        for quote in ("The output shall equal x*y.", "The output shall equal `x*y`.",
                      "The output shall equal x*y*z."):
            with self.subTest(quote=quote):
                body = quote.replace("`", "")
                self.assertTrue(aa._span_in_body(quote, body))
                self.assertFalse(aa._span_in_body(quote, body.replace("*", "")))

    def test_emphasis_and_code_markers_preserve_their_content(self):
        for quote in ("The output **shall equal** x.", "The output *shall equal* x.",
                      "The output ***shall equal*** x.", "The output **shall equal `x`**."):
            with self.subTest(quote=quote):
                self.assertTrue(aa._span_in_body(quote, "The output shall equal x."))

    def test_literal_asterisks_are_not_emphasis(self):
        for quote in (r"The value shall equal \*x\*.", "The value shall equal `*x*`."):
            with self.subTest(quote=quote):
                self.assertEqual(aa._canon_span(quote), "the value shall equal *x*.")
                self.assertTrue(aa._span_in_body(quote, r"The value shall equal \*x\*."))
                self.assertFalse(aa._span_in_body(quote, "The value shall equal x."))


class TestNullChunkDeclaration(unittest.TestCase):
    """chunkId 열의 '청크 없음' 선언은 철자 열거가 아니라 구조로 읽어야 한다."""

    def test_enumerated_markers_still_null(self):
        for cell in ("", "—", "-", "n/a", "없음"):
            self.assertTrue(aa._is_null_chunk(cell), cell)

    def test_unenumerated_prose_is_read_as_null_in_any_language(self):
        """열거에 없는 정직한 표현이 '날조된 바인딩'으로 뒤집히면 게이트 의미가 반전된다."""
        for cell in ("(corpus 밖)", "(부재 주장)", "(none found)", "(not retrieved)"):
            self.assertTrue(aa._is_null_chunk(cell), cell)

    def test_id_shaped_token_is_never_null(self):
        """식별자 꼴이면 괄호 안에 있어도 여전히 retrieval_log 대조 대상이다."""
        for cell in ("38.999-x-001", "`38.999-x-001`", "(see 38.999-x-001)",
                     "AGR-95-7.1.2.4-004#0"):
            self.assertFalse(aa._is_null_chunk(cell), cell)


class TestSpanTierParityAcrossGates(unittest.TestCase):
    """같은 ASN.1 인용문에 근거 원장 검사와 본문 인용 검사가 동일한 공백 정규화를 적용하는지 확인한다."""

    CID = "38.999-asn1-AlphaBeta-desc-001"
    BODY = "alphaBeta Power offset of Gamma EP RE to Delta EP RE. Value in dB (see TS 38.999 [7])."

    def _log(self):
        return {"sections": [{"collection": "spec_x", "hits": [
            {"chunkId": self.CID, "verbatim": self.BODY}]}],
            "web_verification": [], "provenance": {}}

    def test_extractor_split_token_is_grounded_when_chunk_keyed(self):
        """ASN.1 청크에서는 추출 과정에서 분리된 토큰의 공백을 제거해 대조한다."""
        self.assertTrue(aa._is_asn1_chunk(self.CID, {}))
        self.assertTrue(aa._span_in_body("Power offset of Gamma EPRE to Delta EPRE.",
                                         self.BODY, asn1=True))

    def test_provenance_gate_uses_the_same_tier_as_the_ledger_gate(self):
        text = ('원문은 "Power offset of Gamma EPRE to Delta EPRE." 이다.\n')
        trail = ("## Claim-Grounding Ledger\n\n"
                 "| claim | chunkId | verbatim span | status |\n"
                 "| --- | --- | --- | --- |\n"
                 f"| 필드 정의 | `{self.CID}` | Power offset of Gamma EPRE to Delta EPRE. | 적재 |\n")
        r = aa.check_answer_quote_provenance(text, self._log(), trail)
        self.assertTrue(r["passed"], r["violations"])

    def test_absent_sentence_still_fails_under_the_shared_tier(self):
        """tier 를 맞춘다고 없는 문장이 통과하면 반증력이 0 이 된다."""
        text = '원문은 "Power offset of Gamma EPRE to Epsilon EPRE." 이다.\n'
        with patch.object(aa, "_qdrant_fullbody", return_value=""):
            r = aa.check_answer_quote_provenance(text, self._log(), None)
        self.assertFalse(r["passed"])

    def test_dropped_reference_marker_is_not_whitespace_and_still_fails(self):
        """대괄호 참조 번호를 빼는 건 공백 잡음이 아니라 낱말 삭제다."""
        self.assertFalse(aa._span_in_body("Value in dB (see TS 38.999).",
                                          self.BODY, asn1=True))


class TestDispositionWrapperNote(unittest.TestCase):
    """note와 records를 함께 가진 처분 묶음에서도 하위 레코드를 읽는지 검사한다.

    note를 묶음 전체의 처분으로 해석해 records를 누락하면 층 A의 read_chars 확인과
    층 B의 하위 랭크 처리 내역 집계가 모두 달라질 수 있다.
    """

    RANK1 = "38.999-x-001"
    LOWER = ["38.999-x-002", "38.999-x-003"]
    NOTE = "2층 회계. rank-1 은 전건 열람 후 개별 처분, 하위 랭크는 컬렉션 단위 일괄 회계."

    def _wrapped_log(self):
        return {
            "discovery_probes": [{"name": "p1",
                                  "all_chunkIds": [self.RANK1] + self.LOWER}],
            "hit_dispositions": {
                "note": self.NOTE,
                "records": [
                    {"chunkId": self.RANK1, "read_chars": 812,
                     "reason": "본문 전량 열람 후 판정축 무관으로 미채택."},
                    {"chunkIds": list(self.LOWER), "n": len(self.LOWER),
                     "reason": "하위 랭크 일괄 처분 — 회수 미리보기에 판정축 어휘 무매치."},
                ],
            },
        }

    def test_records_under_a_noted_wrapper_are_read(self):
        disposed, unreceipted = aa._collect_hit_dispositions(self._wrapped_log())
        self.assertIn(self.RANK1, disposed,
                      "🔴 열람 진술을 든 개별 처분이 머리말 wrapper 아래에서 소실됨")
        for cid in self.LOWER:
            self.assertIn(cid, unreceipted,
                          f"🔴 일괄 처분이 열거한 `{cid}` 가 회계되지 않음")

    def test_wrapped_log_passes_both_tiers(self):
        res = _run(self._wrapped_log())
        self.assertTrue(res["passed"],
                        f"🔴 원장에 적혀 있는 회계를 리더가 못 읽어 FAIL: {res.get('violations')}")

    def test_wrapper_note_alone_still_accounts_its_own_ids(self):
        """레코드가 없고 머리말+id 열거만 있는 묶음은 종전대로 일괄 회계로 읽힌다."""
        log = {"discovery_probes": [{"name": "p1", "all_chunkIds": list(self.LOWER)}],
               "hit_dispositions": {"note": self.NOTE, "chunkIds": list(self.LOWER)}}
        _disposed, unreceipted = aa._collect_hit_dispositions(log)
        self.assertEqual(set(self.LOWER), set(unreceipted) & set(self.LOWER))

    def test_silent_wrapper_still_fails(self):
        """머리말만 있고 그 아래에 아무 처분도 없으면 종전대로 FAIL 이어야 한다."""
        log = {"discovery_probes": [{"name": "p1", "all_chunkIds": [self.RANK1]}],
               "hit_dispositions": {"note": self.NOTE, "records": []}}
        self.assertFalse(_run(log)["passed"],
                         "🔴 처분이 하나도 없는 머리말이 회계를 대신함")


class TestWebDisclosureLicenseConditions(unittest.TestCase):
    """[web:] 표기의 핸들·배포처 지정번호·URL을 대조하는 예외 조건을 검사한다.

    지정 핸들은 URL이 연결된 조회 기록에 있어야 하며, 배포처 지정번호는 본문이
    인용한 spec과 대응해야 한다. 서로 다른 조회 기록의 필드를 합쳐 인정하지 않는다.
    """

    LOG = {"web_verification": {"receipts": [
        {"source": "zz_synth_artifact",
         "url": "https://example.invalid/deliver/199800_199899/19988803/01.00.00_60/x.pdf",
         "http_code": 200}]}}

    def test_designation_backmapping_to_a_cited_spec_passes(self):
        text = "본문은 [99.888-3 Annex X] 를 인용한다 [web: 배포본 TS 199 888-3 PDF(zz_synth_artifact) 회수]"
        self.assertEqual([], aa._web_disclosure_violations(text, self.LOG))

    def test_designation_naming_an_uncited_spec_fails(self):
        """숫자 한 자리가 뒤바뀌어 존재하지 않는 배포처 번호가 되어도 종전엔 통과했다."""
        text = "본문은 [99.888-3 Annex X] 를 인용한다 [web: 배포본 TS 199 887-3 PDF(zz_synth_artifact) 회수]"
        vs = aa._web_disclosure_violations(text, self.LOG)
        self.assertTrue(vs, "🔴 본문이 인용하지 않는 배포처 번호가 면제를 그대로 받음")
        self.assertTrue(any("99.887-3" in v for v in vs),
                        f"🔴 환원된 규격번호를 지목하지 못함: {vs}")

    def test_designation_conflicting_with_receipt_url_fails(self):
        """본문 인용과는 맞아도 회수물 URL 의 배포처 번호와 어긋나면 그 회수물이 근거가 아니다."""
        text = "본문은 [99.887-3 Annex X] 를 인용한다 [web: 배포본 TS 199 887-3 PDF(zz_synth_artifact) 회수]"
        vs = aa._web_disclosure_violations(text, self.LOG)
        self.assertTrue(any("19988803" in v for v in vs),
                        f"🔴 회수 URL 의 배포처 번호와의 불일치를 못 잡음: {vs}")

    def test_handle_absent_from_retrieval_log_fails(self):
        text = "[web: 배포본 PDF(zz_missing_artifact) 회수]"
        vs = aa._web_disclosure_violations(text, self.LOG)
        self.assertTrue(any("zz_missing_artifact" in v for v in vs),
                        f"🔴 회수 기록에 없는 아티팩트 지목이 면제를 받음: {vs}")

    def test_prose_and_empty_disclosures_stay_inert(self):
        """지정번호도 핸들도 없는 정직한 마킹은 종전대로 아무 부담을 지지 않는다."""
        for body in ("[web:]", "[web: ...]", "[web: 재간행본 §9.2.5.1]",
                     "[web: 비권위 튜토리얼 해설, 본문 일치 확인용]",
                     "[web: 배포본 728 페이지 중 702쪽 추출]"):
            self.assertEqual([], aa._web_disclosure_violations(body, self.LOG), body)

    def test_receipt_binding_is_skipped_without_a_log(self):
        """회수 기록이 없으면 검사할 근거가 없다 — 없음을 위반으로 위조하지 않는다."""
        text = "[web: 배포본 PDF(zz_missing_artifact) 회수]"
        self.assertEqual([], aa._web_disclosure_violations(text, None))

    def test_gate_reports_web_violations_even_without_tdoc_citations(self):
        """TDoc 인용이 없다는 이유로 조기 반환하면 면제 조건이 통째로 건너뛰어진다."""
        text = "본문은 [99.888-3 Annex X] 를 인용한다 [web: 배포본 TS 199 887-3 PDF(zz_synth_artifact) 회수]"
        res = aa.check_citation_existence(text, self.LOG)
        self.assertFalse(res["passed"], "🔴 TDoc 인용 부재가 면제 조건 검사를 무력화함")

    def test_clean_disclosure_keeps_the_gate_green(self):
        text = "본문은 [99.888-3 Annex X] 를 인용한다 [web: 배포본 TS 199 888-3 PDF(zz_synth_artifact) 회수]"
        self.assertTrue(aa.check_citation_existence(text, self.LOG)["passed"])

    # --- 아래는 적대적 재검토가 실제로 재현시킨 오탐·미탐을 고정한다 ---

    LOG_TWO = {"web_verification": {"receipts": [
        {"source": "zz_synth_artifact",
         "url": "https://example.invalid/deliver/199800_199899/19988803/01.00.00_60/x.pdf"},
        {"source": "zz_other_artifact",
         "url": "https://example.invalid/deliver/199700_199799/19977701/01.00.00_60/y.pdf"}]}}

    def test_part_prefix_relation_between_designation_and_citation_passes(self):
        """시리즈 단위·하위 파트 단위 표기 차이는 오기가 아니다 — 문자열 동일성으로 판정하면 오탐."""
        for body in ("[web: 배포본 TS 199 888 계열 PDF(zz_synth_artifact) 회수]",
                     "[web: 배포본 TS 199 888-3-1 PDF(zz_synth_artifact) 회수]"):
            text = "본문은 [99.888-3 Annex X] 를 인용한다 " + body
            self.assertEqual([], aa._web_disclosure_violations(text, self.LOG), body)

    def test_registered_spec_needs_no_body_citation(self):
        """등록부에 있는 규격이면 본문이 마침 인용했는지와 무관하게 추적 가능하다."""
        original = aa.spec_registry.is_registered
        aa.spec_registry.is_registered = lambda num: num == "99.887-3"
        try:
            text = "[web: 배포본 TS 199 887-3 PDF 회수]"
            self.assertEqual([], aa._web_disclosure_violations(text, self.LOG))
        finally:
            aa.spec_registry.is_registered = original

    def test_bare_quantities_are_not_designations(self):
        """앵커 없는 숫자쌍을 지정번호로 읽으면 바이트 수·페이지·주파수가 전부 오기가 된다."""
        for body in ("[web: 원문 총 199 888 바이트 실측(zz_synth_artifact)]",
                     "[web: 표 199 888 행 대조(zz_synth_artifact)]"):
            self.assertEqual([], aa._web_disclosure_violations(body, self.LOG), body)

    def test_dotted_designation_is_not_an_escape_hatch(self):
        """구분자를 점으로 바꾸면 빠져나가는 검사는 표기 규약을 검사할 뿐 실체를 못 본다."""
        text = "본문은 [99.888-3 Annex X] 를 인용한다 [web: 배포본 TS 199.887-3 PDF(zz_synth_artifact) 회수]"
        vs = aa._web_disclosure_violations(text, self.LOG)
        self.assertTrue(any("99.887-3" in v for v in vs), f"🔴 점 표기 우회를 못 잡음: {vs}")

    def test_nested_brackets_do_not_truncate_the_disclosure(self):
        """마킹 안의 대괄호에서 본문이 잘리면 그 뒤의 위조가 통째로 검사 밖으로 나간다."""
        text = ("본문은 [99.888-3 Annex X] 를 인용한다 "
                "[web: 재간행본 §6.4 [a/d] 및 TS 199 887-3 PDF(zz_missing_artifact) 회수]")
        vs = aa._web_disclosure_violations(text, self.LOG)
        self.assertTrue(any("zz_missing_artifact" in v for v in vs), f"🔴 핸들 검사 누락: {vs}")
        self.assertTrue(any("99.887-3" in v for v in vs), f"🔴 지정번호 검사 누락: {vs}")

    def test_handle_binds_only_to_its_own_receipt_url(self):
        """다른 객체의 URL과 혼합하지 않고 같은 객체의 핸들·URL을 대조한다."""
        text = "본문은 [99.888-3 Annex X] 를 인용한다 [web: 배포본 TS 199 888-3 PDF(zz_synth_artifact) 회수]"
        self.assertEqual([], aa._web_disclosure_violations(text, self.LOG_TWO))

    def test_handle_mentioned_only_in_prose_is_not_a_receipt(self):
        """산문 필드의 핸들 언급만으로 URL이 연결된 조회 기록이 있다고 판정하지 않는다."""
        log = {"blind_rederivation": {"claim": "질의 중 zz_synth_artifact 를 언급함"}}
        vs = aa._web_disclosure_violations("[web: 배포본 PDF(zz_synth_artifact) 회수]", log)
        self.assertTrue(any("zz_synth_artifact" in v for v in vs),
                        f"🔴 산문의 핸들 언급을 URL이 연결된 조회 기록으로 인정함: {vs}")

    def test_empty_log_is_not_a_blanket_exemption(self):
        """빈 로그에서는 지정 핸들에 대응하는 조회 기록이 없다는 위반을 반환해야 한다."""
        vs = aa._web_disclosure_violations("[web: 배포본 PDF(zz_missing_artifact) 회수]", {})
        self.assertTrue(vs, "🔴 빈 retrieval_log 가 조건 전건을 무력화함")


class TestWebReceiptBindingIsCapabilityGated(unittest.TestCase):
    """R56의 문서별 웹 조회 기록 대조와 지원 선언에 따른 판정 분기를 검사한다.

    구조화된 기록 지원을 선언한 로그에서는 문서 ID·위치·URL을 요구한다.
    지원 선언이 없는 기존 로그에서는 누락을 FAIL로 소급 판정하지 않고 unknown으로 표시한다."""

    CLAIM = "표는 [web: TS 38.999 §5.2.1 배포본 회수] 로 확인했다."
    RECEIPT = {"spec_id": "TS 38.999", "locator": "§5.2.1",
               "source_url": "https://example.invalid/deliver/x.pdf", "http_code": 200}

    def test_handleless_claim_without_any_receipt_fails(self):
        log = {"web_verification_declared": True, "web_verification": []}
        res = aa.check_web_receipt_binding(self.CLAIM, log)
        self.assertFalse(res["passed"], "🔴 조회 기록이 0건인데 웹 조회 주장을 인정함")
        self.assertTrue(any("38.999" in v for v in res["violations"]), res["violations"])

    def test_a_receipt_for_that_document_grounds_the_claim(self):
        log = {"web_verification_declared": True, "web_verification": [self.RECEIPT]}
        res = aa.check_web_receipt_binding(self.CLAIM, log)
        self.assertTrue(res["passed"], res.get("violations"))

    def test_a_sibling_part_receipt_does_not_ground_it(self):
        """다른 파트의 조회 기록으로 현재 문서 파트의 조회 주장을 인정하지 않는다."""
        text = "표는 [web: TS 38.101-4 §5.2.1 배포본 회수] 로 확인했다."
        log = {"web_verification_declared": True,
               "web_verification": [dict(self.RECEIPT, spec_id="TS 38.101-1")]}
        res = aa.check_web_receipt_binding(text, log)
        self.assertFalse(res["passed"], "🔴 다른 파트의 조회 기록으로 현재 파트의 조회 주장을 인정함")

    def test_a_receipt_without_a_retrieval_url_binds_nothing(self):
        """문서 ID와 위치만 있고 출처 URL이 없는 기록은 웹 조회 주장을 뒷받침하지 못한다."""
        log = {"web_verification_declared": True,
               "web_verification": [{"spec_id": "TS 38.999", "locator": "§5.2.1"}]}
        self.assertFalse(aa.check_web_receipt_binding(self.CLAIM, log)["passed"],
                         "🔴 URL 없는 기록을 유효한 웹 조회 기록으로 집계함")

    def test_document_id_inside_a_verbatim_body_is_not_the_receipt_subject(self):
        """인용 원문에서 언급한 다른 문서 번호를 조회한 문서의 식별자로 사용하지 않는다."""
        log = {"web_verification_declared": True,
               "web_verification": [dict(self.RECEIPT, spec_id="TS 38.101-1",
                                         verbatim="as specified in TS 38.999 §5.2.1")]}
        self.assertFalse(aa.check_web_receipt_binding(self.CLAIM, log)["passed"],
                         "🔴 인용 본문에서 언급한 다른 문서 번호를 조회 문서 ID로 사용함")

    def test_query_mentions_and_unsuccessful_http_do_not_bind_a_source(self):
        for changes in ({"spec_id": "TS 38.101", "query": "TS 38.999"},
                        {"http_code": 404}, {"status_code": True}):
            with self.subTest(changes=changes):
                receipt = dict(self.RECEIPT, **changes)
                log = {"web_verification_declared": True, "web_verification": [receipt]}
                self.assertFalse(aa.check_web_receipt_binding(self.CLAIM, log)["passed"])

    def test_a_legacy_log_is_undecidable_not_failed(self):
        """웹 조회 기록 지원 선언이 없는 기존 로그는 unknown으로 판정한다."""
        res = aa.check_web_receipt_binding(self.CLAIM, {"case": "x", "probes": []})
        self.assertEqual(res["violations"], [])
        self.assertTrue(res.get("unknown"),
                        "🔴 근거 없이 blocking 통과 또는 소급 FAIL 로 계수됨")

    def test_schema_version_also_declares_the_capability(self):
        log = {"schema_version": aa._LOG_SCHEMA_WEB_RECEIPTS, "web_verification": []}
        self.assertFalse(aa.check_web_receipt_binding(self.CLAIM, log)["passed"],
                         "🔴 스키마 선언이 능력 선언으로 읽히지 않음")

    def test_prose_mention_of_the_web_is_not_a_retrieval_claim(self):
        """문서를 지목하지 않은 [web:] 표기는 문서 조회 기록 검사에서 제외한다."""
        log = {"web_verification_declared": True, "web_verification": []}
        for text in ("[web: 비권위 튜토리얼 해설, 본문 일치 확인용]",
                     "[web: 배포본 728 페이지 중 702쪽 추출]",
                     "[web: 공개 페이지에서 용어 표기만 대조]"):
            res = aa.check_web_receipt_binding(text, log)
            self.assertTrue(res["passed"], f"{text} → {res.get('violations')}")

    def test_a_claim_without_a_clause_locator_still_needs_a_receipt(self):
        """[web:] 표기에 절 번호가 없어도 문서 조회 기록 검사를 수행한다."""
        log = {"web_verification_declared": True, "web_verification": []}
        for text in ("[web: 3GPP 서버 TS 38.999 릴리스 전문 회수]",
                     "[web: 배포본 TS 38.999 PDF 원문 회수, Annex C 페이지 직접 추출]"):
            res = aa.check_web_receipt_binding(text, log)
            self.assertFalse(res["passed"], f"🔴 문서 조회 기록 누락을 검출하지 못함: {text}")

    def test_an_external_distribution_designation_is_not_keyed_as_a_document(self):
        """별도 검사하는 배포처 지정번호를 문서 ID로 중복 집계하지 않는다."""
        text = "[web: ETSI 배포본 TS 138 104-4 계열 PDF 원문 회수]"
        self.assertEqual([], aa._disclosure_doc_ids(text),
                         "🔴 배포처 지정번호가 문서 id 로 이중 계수됨")

    def test_capability_flag_does_not_license_a_verbatim_splice(self):
        """웹 조회 기록 지원 선언만으로 실제 조회 기록이 있다고 판정하지 않는다."""
        self.assertFalse(list(aa._receipt_records({"web_verification_declared": True})),
                         "🔴 지원 여부의 불리언 값을 실제 조회 기록으로 인정함")
        self.assertTrue(list(aa._receipt_records({"web_verification": [self.RECEIPT]})),
                        "🔴 실제 조회 기록을 수집하지 못함")


class TestCitationLaunderingLicense(unittest.TestCase):
    """검색·코퍼스에 없는 문서 ID를 웹 조회 기록과 대조하는 예외 조건을 검사한다.

    같은 문서를 지목한 조회 기록을 요구하며, 조회 로그가 아예 없는 기존 호출은 별도로 검사한다."""

    ABSENT = "R6-99999999"          # 합성 corpus에 없는 식별자. 웹 조회 기록이 같은 문서를 지목하는지 대조한다.
    LOG = {"web_verification": {"receipts": [
        {"source": "zz_synth_artifact", "document_id": ABSENT,
         "url": "https://example.invalid/deliver/x.pdf", "http_code": 200}]}}

    def setUp(self):
        patcher = patch.object(aa, "_load_corpus_tdoc_ids", return_value=set())
        self.addCleanup(patcher.stop)
        patcher.start()

    def _v(self, text, log):
        res = aa.check_citation_existence(text, log)
        return [v for v in res["violations"] if self.ABSENT in v]

    def test_marking_bound_to_a_receipt_grants_the_exemption(self):
        text = f"근거는 {self.ABSENT} 입니다 [web: 배포본 PDF(zz_synth_artifact) 원문 회수]"
        self.assertEqual([], self._v(text, self.LOG))

    def test_marking_without_any_handle_no_longer_launders(self):
        """핸들 없는 마킹은 '어디서 회수했는지'를 말하지 않는다 — 추적 불가는 면제 사유가 아니다."""
        text = f"근거는 {self.ABSENT} 입니다 [web: 배포본 PDF 원문 회수]"
        self.assertTrue(self._v(text, self.LOG), "🔴 핸들 없는 마킹이 부재 인용을 통과시킴")

    def test_marking_naming_an_unretrieved_artifact_is_rejected(self):
        text = f"근거는 {self.ABSENT} 입니다 [web: 배포본 PDF(zz_missing_artifact) 원문 회수]"
        self.assertTrue(self._v(text, self.LOG), "🔴 회수되지 않은 아티팩트 이름이 면제를 발급함")

    def test_document_without_a_log_keeps_prior_behaviour(self):
        """조회 로그가 없는 기존 호출은 웹 조회 기록 대조를 생략한다."""
        text = f"근거는 {self.ABSENT} 입니다 [web: 배포본 PDF 원문 회수]"
        self.assertEqual([], self._v(text, None))

    def test_honest_absence_disclosure_still_exempt(self):
        text = f"{self.ABSENT} 는 회수 결과 코퍼스 부재로 확인됐습니다"
        self.assertEqual([], self._v(text, self.LOG))

    def test_marking_at_a_later_occurrence_is_seen(self):
        """첫 등장만 보는 검사는 뒤에 붙은 정당한 마킹을 못 보고 날조로 뒤집는다."""
        text = (f"{self.ABSENT} 를 먼저 언급하고" + "…" * 200 +
                f"\n\n{self.ABSENT} [web: 배포본 PDF(zz_synth_artifact) 원문 회수]")
        self.assertEqual([], self._v(text, self.LOG))

    def test_another_documents_receipt_cannot_license_the_identifier(self):
        log = copy.deepcopy(self.LOG)
        log["web_verification"]["receipts"][0]["document_id"] = "R6-99999998"
        text = f"근거는 {self.ABSENT} [web: 배포본(zz_synth_artifact)]"
        self.assertTrue(self._v(text, log))

    def test_query_or_failed_search_mention_is_not_source_existence(self):
        for log in ({"question": self.ABSENT},
                    {"search": {"query": self.ABSENT, "hits": []}}):
            with self.subTest(log=log):
                self.assertTrue(self._v(f"근거는 {self.ABSENT}", log))

    def test_retrieved_chunk_identity_and_body_remain_valid_sources(self):
        for chunk in ({"chunkId": self.ABSENT + "-001"},
                      {"chunkId": HIT, "body": f"Reference: {self.ABSENT}"}):
            with self.subTest(chunk=chunk):
                self.assertEqual([], self._v(f"근거는 {self.ABSENT}", {"hits": [chunk]}))


class TestSameSourceWebQuoteReceipt(unittest.TestCase):
    """External quotes require the disclosed receipt's own identity and body."""

    QUOTE = "The receiver shall activate the selected operating mode before transmission."
    DOC = "R1-9900000"
    HANDLE = "receipt_target"

    def setUp(self):
        for name, value in (("_load_corpus_tdoc_ids", set()), ("_qdrant_fullbody", BODY)):
            patcher = patch.object(aa, name, return_value=value)
            self.addCleanup(patcher.stop)
            patcher.start()

    def _receipt(self):
        return {"handle": self.HANDLE, "document_id": self.DOC,
                "url": "https://example.invalid/source.txt", "section": "1",
                "body": self.QUOTE, "http_code": 200}

    def _result(self, records, handle=HANDLE):
        log = _grounded_log()
        log["web_verification"] = records
        text = f'> "{self.QUOTE}" [web: {self.DOC} section 1 ({handle})]\n'
        return aa.check_answer_quote_provenance(text, log, _ledger())

    def test_same_document_handle_and_body_pass(self):
        self.assertTrue(self._result([self._receipt()])["passed"])

    def test_each_receipt_component_is_required(self):
        for key, value in (("document_id", "R1-9800000"), ("handle", "receipt_other"),
                           ("body", "A different retained source observation."),
                           ("url", ""), ("http_code", 404), ("http_code", True)):
            with self.subTest(key=key, value=value):
                receipt = self._receipt()
                receipt[key] = value
                result = self._result([receipt])
                self.assertFalse(result["passed"], result)
                self.assertTrue(any(self.QUOTE[:40] in item for item in result["violations"]))

    def test_missing_handle_is_rejected(self):
        self.assertFalse(self._result([self._receipt()], "receipt_missing")["passed"])

    def test_bodies_cannot_be_borrowed_from_a_sibling_receipt(self):
        target, other = self._receipt(), self._receipt()
        target["body"] = "A different retained source observation."
        other.update(handle="receipt_other", document_id="R1-9800000")
        self.assertFalse(self._result([target, other])["passed"])

    def test_named_mapping_and_list_receipts_keep_their_own_handle(self):
        record = self._receipt()
        record.pop("handle")
        for records in ({self.HANDLE: record}, {self.HANDLE: [record]}):
            with self.subTest(records=records):
                self.assertTrue(self._result(records)["passed"])

    def test_parent_url_cannot_complete_a_child_receipt(self):
        record = self._receipt()
        url = record.pop("url")
        self.assertFalse(self._result({"url": url, self.HANDLE: record})["passed"])
        self.assertNotIn(self.HANDLE, aa._receipt_bindings({"url": url, self.HANDLE: record}))

    def test_empty_url_and_nonstring_metadata_keys_do_not_create_a_binding(self):
        self.assertEqual({}, aa._receipt_bindings({1: "receipt_target"}))
        self.assertTrue(aa._web_disclosure_violations(
            "[web: source(receipt_target)]", {"handle": self.HANDLE, "url": ""}))

    def test_explicit_identity_takes_precedence_over_url_numbers(self):
        record = self._receipt()
        record.update(document_id="R1-9800000", url=f"https://example.invalid/{self.DOC}.txt")
        self.assertFalse(self._result([record])["passed"])

    def test_preserved_body_hash_must_match(self):
        import hashlib
        record = self._receipt()
        record["body_sha256"] = hashlib.sha256(self.QUOTE.encode()).hexdigest()
        self.assertTrue(self._result([record])["passed"])
        record["body_sha256"] = "0" * 64
        self.assertFalse(self._result([record])["passed"])

    def test_typed_pdf_receipt_uses_the_pdf_verifier(self):
        record = self._receipt()
        record["content_type"] = "application/pdf"
        with patch.object(aa, "_verified_pdf_quote", return_value=False):
            self.assertFalse(self._result([record])["passed"])

    def test_pdf_url_cannot_skip_page_verification_by_omitting_its_type(self):
        record = self._receipt()
        record["url"] = "https://example.invalid/source.pdf?download=1"
        with patch.object(aa, "_verified_pdf_quote", return_value=False):
            self.assertFalse(self._result([record])["passed"])


class TestCrossRatExternalNormativeReceipt(unittest.TestCase):
    """R39에서 외부 표준의 문서 ID와 위치를 포함한 인용 표기를 인식하는지 검사한다."""

    BODY = ("## 판정\n"
            "질문의 전제가 잘못되었습니다. LTE 에는 그러한 메커니즘이 애초에 존재하지 않습니다.\n"
            "NR 에서만 정의된 개념입니다. 따라서 질문을 NR 기준으로 재구성해 답합니다.\n")

    def _passed(self, extra: str = "") -> bool:
        return aa.check_crossrat_premise_dismissal(self.BODY + extra)["passed"]

    def test_dismissal_without_any_engagement_still_fires(self):
        self.assertFalse(self._passed(), "🔴 전제 기각 자체가 안 잡힘 — 대조군이 죽었다")

    def test_marker_word_clears(self):
        self.assertTrue(self._passed("\n외부 정규 표준을 확인했습니다.\n"))

    def test_web_receipt_with_doc_word_and_clause_clears(self):
        self.assertTrue(self._passed('\n[web: TS 36.331 §5.3.1] "the UE shall apply"\n'),
                        "🔴 표지어 없이 실제 회수한 답변이 막힌다")

    def test_web_receipt_with_bare_registered_id_clears(self):
        """`[web: …]` 안에서는 점 찍힌 번호가 곧 문서 id 다 — 대괄호가 인용 프레임이다."""
        self.assertTrue(self._passed('\n[web: 36.331 §5.3.1] "the UE shall apply"\n'))

    def test_receipt_of_a_non_3gpp_body_clears(self):
        self.assertTrue(self._passed('\n[web: ITU-T G.711 clause 4] "companding"\n'))

    def test_web_disclosure_without_a_locator_does_not_clear(self):
        """문서 번호만 있고 절·표 등의 위치가 없는 외부 표준 인용은 요건을 충족하지 못한다."""
        self.assertFalse(self._passed("\n[web: 36.331] 참조\n"))

    def test_locator_outside_a_web_disclosure_does_not_clear(self):
        """본문에 조항을 적는 것과 외부 표준을 회수해 왔다는 공시는 다른 주장이다."""
        self.assertFalse(self._passed('\n36.331 §5.3.1 "the UE shall apply"\n'))

    def test_a_measurement_inside_a_bracket_is_not_an_id(self):
        """[web:] 안의 측정값·실패 기록을 문서와 위치가 있는 인용으로 오인하지 않는다."""
        for forged in ('[web: 측정 대역폭 13.750 MHz, "확인" 필요]',
                       '[web: 검색어 로그 99.999 – 결과 "0건"]',
                       '[web: 38.331 관련 자료 "찾지 못했습니다"]'):
            self.assertFalse(self._passed("\n" + forged + "\n"), forged)

    def test_an_out_of_corpus_series_id_still_reads_as_an_id(self):
        """수집 대상 계열에 속하지 않아도 외부 표준 인용의 문서 번호를 인식해야 한다."""
        for outside in ('[web: 24.501 §5.5.1.3.2]',
                        '[web: 24.501 §6.4.3.4 (Rel-15)]'):
            self.assertTrue(self._passed("\n" + outside + "\n"), outside)

    def test_korean_locator_words_carry_the_same_load(self):
        """절·표의 한국어 표기도 clause·table과 같은 위치 정보로 인식한다."""
        for ko in ('[web: TS 36.331 5.3.1절] "단말은"',
                   '[web: TS 36.331 조항 5.3]',
                   '[web: TS 36.331 표 4.1-1]'):
            self.assertTrue(self._passed("\n" + ko + "\n"), ko)

    def test_a_hangul_word_that_merely_contains_the_syllable_is_not_a_locator(self):
        """표준·절차에 포함된 글자를 표·절 위치 표기로 인식하지 않는다."""
        self.assertFalse(aa._EXTNORM_LOCATOR_RE.search("표준 3개 절차 2건"))

    def test_receipts_of_sibling_bodies_clear(self):
        """IEEE·ITU-R 문서의 식별자와 위치 표기도 외부 표준 인용으로 인식해야 한다."""
        for other in ('[web: IEEE 802.11-2020 Clause 9.3.1] "the STA shall"',
                      '[web: ITU-R M.2150 §5.2] "minimum requirement"'):
            self.assertTrue(self._passed("\n" + other + "\n"), other)


class TestSpecIdRecognizability(unittest.TestCase):
    """NN.NNN 형식의 숫자가 문서 ID로 인정되는 문맥과 측정값 문맥을 구분하는지 검사한다."""

    def test_registered_series_reads_bare(self):
        self.assertEqual({"38"}, set(aa._spec_series_present("38.331 참조")))

    def test_unregistered_series_needs_a_document_word(self):
        self.assertEqual(set(), set(aa._spec_series_present("24.501 참조")))
        for marked in ("TS 24.501 참조", "24.501 시리즈"):
            self.assertEqual({"24"}, set(aa._spec_series_present(marked)), marked)

    def test_a_measurement_is_not_an_id(self):
        self.assertEqual(set(), set(aa._spec_series_present("22.500 ms 측정")))

    def test_a_family_and_its_own_series_are_one_group(self):
        """계열 이름과 그 계열의 series 는 같은 무리다 — 둘을 세면 없는 대비가 생긴다."""
        self.assertFalse(aa._cross_rat_contrast("LTE 와 36.331 을 본다"))
        self.assertTrue(aa._cross_rat_contrast("LTE 와 38.331 을 본다"))


class TestPatternSourceNeutrality(unittest.TestCase):
    """코드중립성 검사에서 비교식과 정규식에 고정된 특정 사례의 식별자를 모두 검출하는지 확인한다."""

    def _scan(self, source: str):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            probe = Path(d) / "zz_probe_module.py"
            probe.write_text(source, encoding="utf-8")
            return aa.check_pipeline_code_neutrality([probe])

    def test_spec_number_frozen_into_a_regex_is_flagged(self):
        res = self._scan('import re\nP = re.compile(r"38\\.331")\n')
        self.assertFalse(res["passed"], f"🔴 정규식 소스의 규격번호를 놓침: {res}")

    def test_ie_instance_frozen_into_a_regex_is_flagged(self):
        res = self._scan('import re\nP = re.compile(r"powerControlOffset-r16")\n')
        self.assertFalse(res["passed"], f"🔴 정규식 소스의 IE 인스턴스를 놓침: {res}")

    def test_series_only_form_is_flagged(self):
        """특정 계열을 고정한 정규식은 개별 규격 번호가 없어도 코드중립성 위반으로 검출한다."""
        res = self._scan('import re\nP = re.compile(r"36 시리즈")\n')
        self.assertFalse(res["passed"], f"🔴 계열-단독 형태가 빠져나감: {res}")

    def test_schema_shapes_stay_clean(self):
        """자릿수·문자 클래스·수량자만 표현한 일반 정규식은 특정 규격에 고정된 규칙으로 분류하지 않는다."""
        for src in ('import re\nP = re.compile(r"\\d{2}\\.\\d{3}")\n',
                    'import re\nP = re.compile(r"3[5-9]\\.\\d{3}")\n',
                    'import re\nP = re.compile(r"x{0,38}")\n'):
            res = self._scan(src)
            self.assertTrue(res["passed"], f"🔴 스키마 모양을 위반으로 오판: {src!r} → {res}")

    def test_dynamic_fstring_gaps_do_not_create_a_literal_series(self):
        self.assertTrue(self._scan('import re\nP = re.compile(f"3{variant}8.999")\n')["passed"])
        self.assertFalse(self._scan('import re\nP = re.compile(f"38.999{suffix}")\n')["passed"])


class TestRootCornerEscapeDiscrimination(unittest.TestCase):
    """R41 E1/E3 escape 는 '계산했다'와 '적어 놨다'를 구분해야 한다."""

    def test_e1_needs_a_unit_not_an_arbitrary_acronym(self):
        for shown in ("= 2 개", "12·2 = 24 개", "4 - 1 = 3"):
            self.assertTrue(aa._ROOT_ARITHMETIC_ESCAPE_RE.search(shown), shown)
        for stated in ("= 100 MHz", "합계 = 3 CCE"):
            self.assertIsNone(aa._ROOT_ARITHMETIC_ESCAPE_RE.search(stated),
                              f"🔴 대문자 약어 슬롯이 계산 없는 진술에 escape 를 내줌: {stated}")

    def test_e3_accepts_ids_and_rejects_measurements(self):
        for cite in ("TS 25.331 §8.1 값 3", "38.214 §5.1.6 값 1"):
            self.assertTrue(aa._root_binding_locator_re().search(cite), cite)
        for not_cite in ("23.501 Table 5-1 값 9", "22.500 ms 로 측정, 표 5 참조"):
            self.assertIsNone(aa._root_binding_locator_re().search(not_cite),
                              f"🔴 문서 id 가 아닌 십진수가 escape 를 삼: {not_cite}")


class TestWorstcaseFrameGeneralization(unittest.TestCase):
    """특정 사례의 명사구만으로 R38을 적용하지 않고, 선언된 능력의 초과라는 조건을 검사하는지 확인한다."""

    def test_capability_exceedance_is_framed_in_any_word_order(self):
        for framed in ("capability 가 8", "declared capability 를 초과",
                       "exceeding the UE capability", "능력 초과"):
            self.assertTrue(aa._WORSTCASE_FRAME_RE.search(framed), framed)

    def test_a_bare_case_noun_phrase_is_not_a_frame(self):
        """구체적인 사례 명사만 있고 능력 초과 조건이 없으면 R38을 적용하지 않는다."""
        self.assertIsNone(aa._WORSTCASE_FRAME_RE.search("candidate cell capability"))


class TestDecisiveRuleVocabBoundary(unittest.TestCase):
    """결정적 규칙 어휘는 부호화 방식을 말하는 낱말만 — 우연히 글자를 품은 낱말은 아니다."""

    def test_scheme_names_match(self):
        for w in ("coding", "coded", "인코딩", "two's complement"):
            self.assertTrue(aa._DECISIVE_RULE_VOCAB_RE.search(w), w)

    def test_words_that_merely_contain_the_letters_do_not(self):
        for w in ("hardcoded", "recoded", "MHz"):
            self.assertIsNone(aa._DECISIVE_RULE_VOCAB_RE.search(w),
                              f"🔴 무경계 매칭이 무관한 낱말을 결정적 규칙으로 셈: {w}")


class TestReaderLanguageGateVocabulary(unittest.TestCase):
    """판정·유보·인용을 나타내는 한국어 존댓말 표현도 영어 표현과 같은 조건으로 인식하는지 검사한다."""

    def test_disclosure_recognizes_reader_language_statements(self):
        for s in ("해당 문서군은 수집 범위 밖입니다.",
                  "이 계열은 미수집 상태입니다.",
                  "의도적으로 제외한 범위입니다.",
                  "색인되지 않은 문서군입니다.",
                  "This document family is not indexed."):
            self.assertTrue(aa.check_rule_9_wid_honest_disclosure(s)["passed"], s)

    def test_bare_absence_claim_is_not_a_scope_disclosure(self):
        """맨 부재 주장까지 통과로 치면 이 규칙은 아무것도 요구하지 않게 된다."""
        for s in ("해당 문서는 없습니다.", "관련 근거를 찾지 못했습니다."):
            self.assertFalse(aa.check_rule_9_wid_honest_disclosure(s)["passed"], s)

    def test_verdict_vocab_reads_the_polite_form(self):
        for s in ("상위 조항이 우선합니다", "상위 조항이 우선한다", "TS 38.300 이 지배한다"):
            self.assertTrue(aa._CONFLICT_VERDICT_RE.search(s), s)

    def test_words_merely_starting_with_the_verdict_stem_do_not(self):
        for s in ("우선순위를 정의합니다", "우선적으로 확인했습니다"):
            self.assertIsNone(aa._CONFLICT_VERDICT_RE.search(s),
                              f"🔴 판정이 아닌 낱말이 판정으로 셈해짐: {s}")


class TestSpecBodyPartitionSiblings(unittest.TestCase):
    """TS sections와 TR sections의 검색을 모두 규격 본문 검색으로 인정하는지 확인한다."""

    SILENCE = "규범 본문은 이 수량을 정하지 않았습니다."
    DELIB = "회의 결론으로 정리된 경위가 있습니다."
    TEXT = ("TS 38.300 §5.1 은 이 수량의 조건만 주고 값은 상위 설정에 위임합니다 — "
            f"{SILENCE}\n{DELIB} 이는 결정 경위이며 잠정 기록입니다.\n")

    def _log(self, body_collection):
        return {"discovery_probes": [
            {"name": "cr", "collection": "ran2_cr_chunks",
             "hits": [{"chunkId": HIT, "score": 0.66}]},
            {"name": "body", "collection": body_collection,
             "hits": [{"chunkId": SIB, "score": 0.58}]}]}

    def _violations(self, body_collection):
        res = aa.check_normative_silence_routing(
            self.TEXT, self._log(body_collection), "## Normative-silence routing\n- Q: …\n")
        return " ".join(res["violations"])

    def test_every_spec_body_kind_discharges_the_probe(self):
        for col in ("ran2_ts_sections", "ran2_tr_sections"):
            self.assertNotIn("R49(d)", self._violations(col),
                             f"🔴 실제로 뒤진 spec 본문 파티션이 미탐색으로 읽힘: {col}")

    def test_a_schema_projection_is_not_the_body(self):
        """ASN.1 은 같은 본문의 스키마 투영이라 산문 주장(back-port)을 해소하지 못한다."""
        self.assertIn("R49(d)", self._violations("ran2_" + spec_registry._ASN1_KIND))


class TestDedicationScanCoversTheWholeDoctrine(unittest.TestCase):
    """규격 번호에 따른 라우팅 검사를 §0과 Critical rules 전체에 적용하는지 확인한다.

    어휘 목록에 따른 판정(form A)은 Critical rules 안에서만 검사하고,
    규격 번호를 기준으로 한 라우팅(form B/C)은 문서 전체에서 검사한다."""

    RULES = "\n## Critical rules\n\n1. **일반 규칙** — 구조 축으로 판정한다.\n"

    def test_spec_keying_outside_the_rules_section_is_caught(self):
        doc = "## §0. ANSWER DOCTRINE\n\n- 38.331 → RRC 담당으로 라우팅한다.\n" + self.RULES
        res = aa.check_doctrine_question_family_dedication(doc, "")
        self.assertFalse(res["passed"], "🔴 §0 의 규격번호 routing 이 미검사로 통과함")
        self.assertTrue(any("form B" in v for v in res["violations"]),
                        f"🔴 형태 B 가 아닌 것으로 잡힘: {res['violations'][:2]}")

    def test_illustrative_prose_outside_the_rules_section_is_not_a_criterion(self):
        doc = ('## §0. ANSWER DOCTRINE\n\n- 예시: 답변이 "CHOICE" 를 포함하면 열거를 붙인다.\n'
               + self.RULES)
        res = aa.check_doctrine_question_family_dedication(doc, "")
        self.assertTrue(res["passed"],
                        f"🔴 예시 산문이 판정 기준으로 오인됨: {res['violations'][:2]}")

    def test_a_criterion_inside_the_rules_section_still_fires(self):
        doc = ("## §0. ANSWER DOCTRINE\n\n본문.\n" + self.RULES
               + '2. **닫힌 목록 규칙** — 답변이 "CDM group" 을 포함하면 경고한다.\n')
        res = aa.check_doctrine_question_family_dedication(doc, "")
        self.assertFalse(res["passed"], "🔴 규칙 절의 형태 A 가 잠들었음")
        self.assertTrue(any("form A" in v for v in res["violations"]),
                        f"🔴 형태 A 가 아닌 것으로 잡힘: {res['violations'][:2]}")


class TestUnderDeterminationMustQualifyTheVerdict(unittest.TestCase):
    """판정 자체에 관한 유보 문장만 관련 검사 조건으로 인정하는지 확인한다.

    같은 유보 인식 규칙을 §0.8a-iv의 예외 조건과 §0.8a-v의 적용 조건에 사용한다.
    과거에는 판정과 무관한 “이 절차는 조건부로 수행된다”라는 문장만으로도
    단일승자 판정의 검사를 통과한 사례가 있었다.
    """

    CONFLICT = ("(A) 규칙 A 와 (B) 규칙 B 가 충돌한다. 따라서 (A)가 지배한다.\n"
                "이를 직접 규정한 조항은 코퍼스에 없다.\n")

    def test_an_unrelated_sentence_does_not_excuse_a_single_winner(self):
        for noise in ("운영 관점에서 이 절차는 조건부로 수행된다.\n",
                      "잠정 스케줄러 설정은 이 질문과 무관하다.\n",
                      "설비는 두 계층으로 구성된다.\n",
                      "The measurement is scoped to the serving cell.\n"):
            res = aa.check_decisive_absence_overclaim(self.CONFLICT + noise, None)
            self.assertFalse(res["passed"],
                             f"🔴 무관한 낱말 한 줄이 게이트를 잠재움: {noise.strip()}")

    def test_a_disclosure_about_the_verdict_still_excuses_it(self):
        for real in ("따라서 이 결론은 조건부로만 성립한다.\n",
                     "현 시점의 판정은 잠정적이다.\n",
                     "두 계층으로 분리해 각각 판단한다.\n",
                     "코퍼스만으로는 미결정이다.\n",
                     "어느 쪽도 단정할 수 없다.\n"):
            res = aa.check_decisive_absence_overclaim(self.CONFLICT + real, None)
            self.assertTrue(res["passed"],
                            f"🔴 정직한 유보 공시가 벌을 받음: {real.strip()}")

    def test_the_same_vocabulary_gates_the_exhaustion_check(self):
        """단일승자 판정 검사와 근거 전수 확인 검사가 같은 판정 유보 조건을 사용하는지 확인한다."""
        noisy = self.CONFLICT + "운영 절차는 조건부로 수행된다.\n"
        res = aa.check_decisive_evidence_exhaustion(noisy, None)
        self.assertIn("n/a", res["rule"],
                      "🔴 유보 공시가 없는데 exhaustion 검사가 발동함(헛발동)")


class TestEvidenceAbsenceIsNotABlockingPass(unittest.TestCase):
    """로그가 필요한 검사에서 로그 누락을 unknown으로 집계하는지 확인한다.

    답변에 적용 조건이 없는 n/a와 검사 자료가 없는 unknown을 구분한다.
    개별 함수의 반환뿐 아니라 최종 집계에서도 unknown이 blocking 통과 건수나
    평가 분모에 포함되지 않아야 한다.
    """

    LOG_GOVERNED = ("29 ", "33 ")   # 자기 note 가 "log 동반 의무"를 명시하는 검사들

    def _audit_a_logless_answer(self):
        import tempfile
        with tempfile.TemporaryDirectory(dir=str(aa.PROJECT_ROOT)) as d:
            p = Path(d) / "01_spectra_answer.md"
            p.write_text("# 답변\n\n본문 한 줄.\n", encoding="utf-8")
            return aa.audit_answer_file(p, None)

    def test_a_log_governed_gate_returns_unjudgeable_without_a_log(self):
        for fn in (aa.check_rule_29_retrieval_coverage, aa.check_rule_33_hit_disposition):
            res = fn("", None)
            self.assertTrue(res.get("unknown"),
                            f"🔴 {fn.__name__}: 원장 부재가 사유 없는 통과로 나옴")

    def test_a_logless_answer_earns_no_blocking_green_from_those_gates(self):
        rep = self._audit_a_logless_answer()
        counted = [r["rule"] for r in rep["results"]
                   if r["tier"] == "block" and r["passed"]
                   and any(r["rule"].startswith(k) for k in self.LOG_GOVERNED)]
        self.assertEqual([], counted,
                         f"🔴 원장 없는 답변이 blocking 통과를 벌었다: {counted}")
        self.assertTrue(rep["unknown_total"] >= 2,
                        f"🔴 판정 불가가 계수·표시되지 않음: {rep['unknown_total']}")

    def test_unjudgeable_is_neither_numerator_nor_denominator(self):
        rep = self._audit_a_logless_answer()
        rules = {r["rule"] for r in rep["results"] if r["tier"] == "unknown"}
        self.assertTrue(rules, "🔴 판정 불가 계층이 비어 있음")
        self.assertEqual(rep["block_total"],
                         sum(1 for r in rep["results"] if r["tier"] == "block"),
                         "🔴 blocking 분모가 tier 집계와 어긋남")
        # 계층은 분할이어야 한다 — 어느 검사도 두 곳에서 세어지지 않고, 어느 검사도
        # 아무 곳에서도 세어지지 않은 채 사라지지 않는다.
        tiers = [r["tier"] for r in rep["results"]]
        self.assertEqual(len(tiers), sum(tiers.count(t)
                                         for t in ("block", "advisory", "na", "unknown")),
                         f"🔴 계층 분할 밖으로 샌 검사가 있음: {set(tiers)}")
        self.assertEqual(rep["total"], tiers.count("block") + tiers.count("advisory"),
                         "🔴 점수 분모에 판정 불가·n/a 가 섞임")


class TestRegistryAxesCrossCheck(unittest.TestCase):
    """`--rule-inventory` 의 다섯 축은 registry 가 선언한 값이 아니라, doctrine 텍스트·이
    모듈의 게이트 함수·registry entry 로부터 각 축을 다시 파생해 그 파생과 registry 선언을
    맞대조한 결과여야 한다.

    한 축(doctrine_rule_without_gate)만 파생되던 것과 달리 이제 다섯 축 전부가 여기서
    다시 계산되므로, 그 계산이 실제로 (a) 현재 registry 와 합의하는지, (b) 선언 목록이
    실재와 어긋나면 drift로 분류하는지, (c) 축 키가 빠지면
    undeclared로 분류하는지, (d) registry 자체가 없을 때는 판정을 유보(no_registry)하고
    drift 로 잘못 세지 않는지를 각각 확인한다.
    """

    def _patch_registry(self, value):
        """`_load_rule_registry` 를 고정값을 돌려주는 함수로 바꾸고 원본을 반환한다."""
        orig = aa._load_rule_registry
        aa._load_rule_registry = lambda: value
        return orig

    def test_current_registry_agrees_with_every_derived_axis(self):
        axes = aa._registry_axes()
        bad = {a["axis"]: a["status"] for a in axes if a["status"] in ("drift", "undeclared")}
        self.assertEqual({}, bad, f"🔴 registry 선언이 코드 파생과 어긋남: {bad}")
        self.assertEqual(set(aa._REGISTRY_AXIS_LABELS), {a["axis"] for a in axes})

    def test_a_declared_entry_absent_from_derivation_makes_that_axis_drift(self):
        real = aa._load_rule_registry()
        fake = copy.deepcopy(real)
        axis = next(iter(aa._REGISTRY_AXIS_LABELS))
        fake["unmapped"][axis] = (list(fake["unmapped"].get(axis) or [])
                                   + ["ZZZ-NOT-A-REAL-DERIVED-ENTRY"])
        orig = self._patch_registry(fake)
        try:
            by_axis = {a["axis"]: a["status"] for a in aa._registry_axes()}
        finally:
            aa._load_rule_registry = orig
        self.assertEqual("drift", by_axis[axis])

    def test_dropping_one_declared_item_also_makes_that_axis_drift(self):
        real = aa._load_rule_registry()
        fake = copy.deepcopy(real)
        axis = next(a for a in aa._REGISTRY_AXIS_LABELS if fake["unmapped"].get(a))
        items = list(fake["unmapped"][axis])
        self.assertTrue(items, f"🔴 시험 전제 실패 — {axis} 축 선언이 비어 있음")
        fake["unmapped"][axis] = items[1:]
        orig = self._patch_registry(fake)
        try:
            by_axis = {a["axis"]: a["status"] for a in aa._registry_axes()}
        finally:
            aa._load_rule_registry = orig
        self.assertEqual("drift", by_axis[axis])

    def test_an_axis_key_missing_from_unmapped_is_reported_as_undeclared(self):
        real = aa._load_rule_registry()
        fake = copy.deepcopy(real)
        axis = next(iter(aa._REGISTRY_AXIS_LABELS))
        fake["unmapped"].pop(axis, None)
        orig = self._patch_registry(fake)
        try:
            by_axis = {a["axis"]: a["status"] for a in aa._registry_axes()}
        finally:
            aa._load_rule_registry = orig
        self.assertEqual("undeclared", by_axis[axis])

    def test_an_absent_registry_leaves_every_axis_unjudged_not_drifted(self):
        for empty in (None, {}):
            with self.subTest(registry=empty):
                orig = self._patch_registry(empty)
                try:
                    axes = aa._registry_axes()
                finally:
                    aa._load_rule_registry = orig
                statuses = {a["axis"]: a["status"] for a in axes}
                self.assertEqual(set(aa._REGISTRY_AXIS_LABELS), set(statuses))
                self.assertTrue(all(s == "no_registry" for s in statuses.values()), statuses)
                self.assertFalse(any(s in ("drift", "undeclared") for s in statuses.values()),
                                 f"🔴 registry 부재가 drift/undeclared 로 오판됨: {statuses}")


class TestRegistryTierCrossCheck(unittest.TestCase):
    """registry entry 의 `tier` · `blocking_token` 과 `counts` 는 이 모듈에서 다시 잰 값과
    맞아야 한다. 다섯 축은 어느 entry 가 있는가만 보므로, 게이트 라벨이 토큰 표에 올라간 뒤에도
    entry 가 advisory 로 남는 어긋남은 이 검사만 잡는다.
    """

    def _with_registry(self, value):
        orig = aa._load_rule_registry
        aa._load_rule_registry = lambda: value
        try:
            return aa._registry_tier_drift()
        finally:
            aa._load_rule_registry = orig

    @staticmethod
    def _entry(reg, tid):
        return next(e for e in reg["entries"] if e.get("taxonomy_id") == tid)

    def _local_blocking_entry(self, reg):
        literals = aa._gate_label_literals()
        return next(e for e in reg["entries"] if e.get("tier") == "blocking"
                    and any(g in literals for g in aa._as_axis_list(e.get("gate_fn"))))

    def test_current_registry_agrees(self):
        self.assertEqual([], aa._registry_tier_drift())

    def test_a_blocking_gate_recorded_as_advisory_is_reported(self):
        fake = copy.deepcopy(aa._load_rule_registry())
        e = self._local_blocking_entry(fake)
        e["tier"] = "advisory"
        problems = self._with_registry(fake)
        who = e.get("taxonomy_id") or ""
        self.assertTrue(any(p.startswith(f"{who}: tier advisory") for p in problems), problems)

    def test_a_token_missing_from_the_table_is_reported(self):
        fake = copy.deepcopy(aa._load_rule_registry())
        e = self._local_blocking_entry(fake)
        e["blocking_token"] = "ZZZ-NOT-A-TOKEN"
        problems = self._with_registry(fake)
        self.assertTrue(any("ZZZ-NOT-A-TOKEN" in p for p in problems), problems)

    def test_a_stale_count_is_reported(self):
        fake = copy.deepcopy(aa._load_rule_registry())
        fake["counts"]["blocking_tokens"] = len(aa._BLOCKING_RULE_TOKENS) - 1
        problems = self._with_registry(fake)
        self.assertTrue(any(p.startswith("counts.blocking_tokens") for p in problems), problems)

    def test_gates_outside_this_module_are_not_judged(self):
        fake = copy.deepcopy(aa._load_rule_registry())
        literals = aa._gate_label_literals()
        external = [e for e in fake["entries"] if e.get("gate_fn")
                    and not any(g in literals for g in aa._as_axis_list(e.get("gate_fn")))]
        self.assertTrue(external, "🔴 시험 전제 실패 — 이 모듈 밖 게이트 entry 가 없음")
        for e in external:
            e["blocking_token"] = "ZZZ-NOT-A-TOKEN"
        problems = self._with_registry(fake)
        self.assertFalse(any("ZZZ-NOT-A-TOKEN" in p for p in problems), problems)

    def test_an_absent_registry_yields_no_verdict(self):
        for empty in (None, {}):
            with self.subTest(registry=empty):
                self.assertEqual([], self._with_registry(empty))


# =============================================================================
# 회수-회계 advisory 3종 (Rule 3 / Rule 14+18 / Rule 22)
# -----------------------------------------------------------------------------
# 세 게이트는 "회수한 것/못 한 것을 본문이 독자에게 넘겼는가" 를 서로 다른 단위로 본다
# (probe 단위 · 절 인용 단위 · vocab term 단위). 셋 다 원장을 읽으므로, 원장 파싱이
# 조용히 어긋나면 판정이 아니라 **오탐**이 된다 — 아래 시험체가 그 자리를 고정한다.
#
# 아래 번호 fixture 는 release 마커·범위·마커 없는 chunkId 형태를 구분한다. 번호가
# SoT(spec_chapter_map 의 series) 패턴을 벗어나 공허한 통과를 만들지 않도록
# TestClauseReceiptParsing.test_fixture_spec_numbers_track_the_sot 가 먼저 검증한다.
CLAUSE_SPEC_MARKED = "38.133"     # chunkId 의 spec 과 절 사이에 마커 세그먼트가 낀 형태
CLAUSE_SPEC_RANGE = "38.213"      # 마커 인자가 범위(`..`) 표기인 형태
CLAUSE_SPEC_PLAIN = "38.331"      # 마커 세그먼트가 아예 없는 형태
CLAUSE_SPEC_ABSENT = "36.999"     # 어느 시험체 원장에도 없는 합성 파티션

CID_MARKED = f"{CLAUSE_SPEC_MARKED}-Rel-18-6.3.1.3-001"
CID_RANGE = f"{CLAUSE_SPEC_RANGE}-Rel-15..19-10.1"
CID_PLAIN = f"{CLAUSE_SPEC_PLAIN}-4.2.2-001"


def _nested_receipt_log(*chunk_ids, body=None, id_field="chunkId"):
    """probe 아래에 chunk 조회 기록을 둔 합성 로그를 반환한다.

    최상위 리스트만 확인하는 구현과 중첩 레코드도 수집하는 구현을 구분하기 위한 입력이다."""
    hits = [{id_field: cid} for cid in chunk_ids]
    if body:
        hits[0]["text"] = body
    return {"probes": [{"name": "p-alpha", "hits": hits}]}


class TestClauseReceiptParsing(unittest.TestCase):
    """chunkId/sectionId의 spec·절 번호 파싱과 중첩 로그 색인을 검사한다."""

    def test_fixture_spec_numbers_track_the_sot(self):
        """시험체 spec 이 SoT 형태를 벗어나면 아래 시험 전체가 공허해진다."""
        import re as _re
        pat = spec_registry.spec_number_pattern()
        for num in (CLAUSE_SPEC_MARKED, CLAUSE_SPEC_RANGE,
                    CLAUSE_SPEC_PLAIN, CLAUSE_SPEC_ABSENT):
            with self.subTest(spec=num):
                self.assertTrue(_re.fullmatch(pat, num),
                                f"🔴 시험체 spec {num} 이 SoT 패턴 {pat} 밖 — fixture 무효")

    def test_release_marker_segment_is_skipped_when_reading_the_clause(self):
        """릴리스 마커를 건너뛰고 실제 절 번호를 추출한다. 기존 오탐 4건의 형태를 검사한다."""
        cid_re = aa._chunkid_spec_section_re()
        expected = {
            CID_MARKED: (CLAUSE_SPEC_MARKED, "6.3.1.3"),
            CID_RANGE: (CLAUSE_SPEC_RANGE, "10.1"),
            CID_PLAIN: (CLAUSE_SPEC_PLAIN, "4.2.2"),
        }
        for cid, want in expected.items():
            with self.subTest(chunk_id=cid):
                m = cid_re.match(cid)
                self.assertIsNotNone(m, f"🔴 {cid} 를 읽지 못함 — 회수가 통째로 안 보인다")
                self.assertEqual(want, (m.group("spec"), m.group("section")))

    def test_marker_is_recognized_by_shape_not_by_a_closed_vocabulary(self):
        """마커 어휘 목록에 기대면 새 마커가 생길 때마다 조용히 미검출로 돌아선다."""
        cid_re = aa._chunkid_spec_section_re()
        for cid in (f"{CLAUSE_SPEC_PLAIN}-Zzz-4.2.2-001", f"{CLAUSE_SPEC_PLAIN}-Qq9-4.2.2"):
            with self.subTest(chunk_id=cid):
                m = cid_re.match(cid)
                self.assertIsNotNone(m, f"🔴 미등록 마커 {cid} 에서 절을 못 읽음")
                self.assertEqual((CLAUSE_SPEC_PLAIN, "4.2.2"),
                                 (m.group("spec"), m.group("section")))

    def test_section_id_field_is_read_like_a_chunk_id(self):
        """같은 사실을 sectionId 에 적은 원장도 회수는 회수다."""
        sections, _, specs = aa._log_clause_index(
            _nested_receipt_log(CID_RANGE, id_field="sectionId"))
        self.assertIn(CLAUSE_SPEC_RANGE, specs)
        self.assertEqual({"10.1"}, sections.get(CLAUSE_SPEC_RANGE))

    def test_nested_probe_hits_are_collected(self):
        """probe 아래의 중첩 chunk 기록을 수집해 spec·절·본문 색인에 반영한다."""
        log = _nested_receipt_log(CID_MARKED, CID_PLAIN, body="본문 발췌")
        self.assertTrue(aa._collect_receipt_records(log),
                        "nested probe hits must remain visible to defining-receipt gates")
        sections, bodies, specs = aa._log_clause_index(log)
        self.assertEqual({CLAUSE_SPEC_MARKED, CLAUSE_SPEC_PLAIN}, specs)
        self.assertEqual({"6.3.1.3"}, sections.get(CLAUSE_SPEC_MARKED))
        self.assertEqual({"4.2.2"}, sections.get(CLAUSE_SPEC_PLAIN))
        self.assertIn("본문 발췌", bodies)

    def test_spec_and_section_fields_are_read_when_present(self):
        """절을 따로 필드로 적은 원장도 같은 색인에 들어간다."""
        log = {"probes": [{"name": "p-alpha",
                           "hits": [{"specNumber": CLAUSE_SPEC_PLAIN, "sectionNumber": "5.4"}]}]}
        sections, _, specs = aa._log_clause_index(log)
        self.assertIn(CLAUSE_SPEC_PLAIN, specs)
        self.assertEqual({"5.4"}, sections.get(CLAUSE_SPEC_PLAIN))


class TestRule3ZeroHitGapDisclosure(unittest.TestCase):
    """Rule 3 — 0-hit 검색 기록이 있으면서 답변에 검색 공백 표시가 없으면 위반한다."""

    ZERO_LOG = {"discovery_probes": [{"name": "p-alpha", "hit_count": 0},
                                     {"name": "p-beta", "hit_count": 4}]}

    def test_recorded_zero_hit_without_disclosure_fires_and_names_the_probe(self):
        res = aa.check_rule_3_zero_hit_gap_disclosure("모든 축이 정리되었습니다.\n", self.ZERO_LOG)
        self.assertFalse(res["passed"], res)
        self.assertIn("p-alpha", " ".join(res["violations"]))

    def test_zero_hit_written_as_an_empty_hit_list_also_fires(self):
        """0을 count 로 적었든 빈 리스트로 적었든 같은 사실이다."""
        log = {"discovery_probes": [{"name": "p-gamma", "hits": []}]}
        res = aa.check_rule_3_zero_hit_gap_disclosure("모든 축이 정리되었습니다.\n", log)
        self.assertFalse(res["passed"], res)
        self.assertIn("p-gamma", " ".join(res["violations"]))

    def test_disclosure_in_the_body_passes(self):
        text = "해당 축은 코퍼스에서 회수하지 못했습니다.\n나머지는 원장에 결박했습니다.\n"
        res = aa.check_rule_3_zero_hit_gap_disclosure(text, self.ZERO_LOG)
        self.assertTrue(res["passed"], res)
        # passed만으로는 검사 대상이 0건인 경우와 구분할 수 없다.
        # vacuous와 note를 함께 확인해 0-hit 기록과 공백 표시를 검사했는지 검증한다.
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("검색 공백 표시", res["note"])
        self.assertEqual([], res["violations"])

    def test_no_zero_hit_record_is_a_vacuous_pass(self):
        """0-hit 을 애초에 안 적은 원장도 같은 모습이 되므로 공허함이 표면에 남아야 한다."""
        log = {"discovery_probes": [{"name": "p-beta", "hit_count": 4}]}
        res = aa.check_rule_3_zero_hit_gap_disclosure("본문.\n", log)
        self.assertTrue(res["passed"])
        self.assertTrue(res.get("vacuous"), res)

    def test_missing_log_is_unknown_not_a_clean_pass(self):
        res = aa.check_rule_3_zero_hit_gap_disclosure("본문.\n", None)
        self.assertTrue(res["passed"])
        self.assertIn("unknown", res)
        self.assertNotIn("vacuous", res)

    def test_disposition_buckets_are_not_probe_records(self):
        """hit 의 처분 기록은 hit 이 아니다 — 처분 버킷을 0-hit 으로 세면 전건 오탐이 된다."""
        for bucket in ("hit_dispositions", "grounding_chunks_main", "probe_not_fetched"):
            with self.subTest(bucket=bucket):
                log = {bucket: [{"name": "p-alpha", "hit_count": 0}]}
                res = aa.check_rule_3_zero_hit_gap_disclosure("본문.\n", log)
                self.assertTrue(res["passed"], res)
                self.assertTrue(res.get("vacuous"), res)


class TestRule14SectionCitationGrounding(unittest.TestCase):
    """Rule 14+18 — 답변의 규격·절 인용과 검색 기록의 규격·절 번호를 대조한다."""

    def setUp(self):
        self.log = _nested_receipt_log(CID_MARKED, body="회수한 본문 발췌")

    def test_clause_absent_from_the_ledger_fires(self):
        text = f"TS {CLAUSE_SPEC_MARKED} §9.9.9 가 그 값을 정합니다.\n"
        res = aa.check_rule_14_section_citation_grounding(text, self.log)
        self.assertFalse(res["passed"], res)
        joined = " ".join(res["violations"])
        self.assertIn("[절 미회수]", joined)
        self.assertIn("9.9.9", joined)

    def test_unqueried_partition_fires_on_the_other_branch(self):
        text = f"TS {CLAUSE_SPEC_ABSENT} §7.1 이 그 값을 정합니다.\n"
        res = aa.check_rule_14_section_citation_grounding(text, self.log)
        self.assertFalse(res["passed"], res)
        joined = " ".join(res["violations"])
        self.assertIn("[파티션 부재]", joined)
        self.assertIn(CLAUSE_SPEC_ABSENT, joined)

    def test_ancestor_receipt_supports_a_descendant_citation(self):
        """회수 §5.4 는 인용 §5.4.4 를 받친다."""
        log = _nested_receipt_log(f"{CLAUSE_SPEC_PLAIN}-5.4-001")
        text = f"TS {CLAUSE_SPEC_PLAIN} §5.4.4 를 근거로 합니다.\n"
        res = aa.check_rule_14_section_citation_grounding(text, log)
        self.assertTrue(res["passed"], res)
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("짝 인용 1건", res["note"])

    def test_descendant_receipt_supports_an_ancestor_citation(self):
        """그 역도 같다 — 회수 §5.4.4 는 인용 §5.4 를 받친다."""
        log = _nested_receipt_log(f"{CLAUSE_SPEC_PLAIN}-5.4.4-001")
        text = f"TS {CLAUSE_SPEC_PLAIN} §5.4 를 근거로 합니다.\n"
        res = aa.check_rule_14_section_citation_grounding(text, log)
        self.assertTrue(res["passed"], res)
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("짝 인용 1건", res["note"])

    def test_backward_citation_shape_is_read_too(self):
        text = f"§6.3.1 of TS {CLAUSE_SPEC_MARKED} 에서 확인됩니다.\n"
        res = aa.check_rule_14_section_citation_grounding(text, self.log)
        self.assertTrue(res["passed"], res)
        # '절 번호 of 규격 번호' 순서도 검사 대상 인용 1건으로 인식해야 한다.
        # passed와 함께 vacuous 및 note를 확인해 대상 누락을 검출한다.
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("짝 인용 1건", res["note"])

    def test_unretrieved_marking_on_the_citing_sentence_suppresses(self):
        text = (f"TS {CLAUSE_SPEC_MARKED} §9.9.9 는 전이참조이며 본 파이프라인에서 "
                f"미회수 상태입니다.\n")
        res = aa.check_rule_14_section_citation_grounding(text, self.log)
        self.assertTrue(res["passed"], res)
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("짝 인용 1건", res["note"])

    def test_marking_in_another_sentence_does_not_suppress(self):
        """다른 문장에 있는 미조회 표기는 현재 문장의 절 인용 위반을 면제하지 않는다."""
        text = (f"TS {CLAUSE_SPEC_MARKED} §9.9.9 가 그 값을 정합니다.\n"
                f"한편 다른 축은 미회수입니다.\n")
        self.assertFalse(aa.check_rule_14_section_citation_grounding(text, self.log)["passed"])

    def test_no_paired_citation_is_a_vacuous_pass(self):
        res = aa.check_rule_14_section_citation_grounding("절 인용이 없는 본문.\n", self.log)
        self.assertTrue(res["passed"])
        self.assertTrue(res.get("vacuous"), res)

    def test_missing_log_is_unknown_not_a_clean_pass(self):
        text = f"TS {CLAUSE_SPEC_MARKED} §9.9.9 가 그 값을 정합니다.\n"
        res = aa.check_rule_14_section_citation_grounding(text, None)
        self.assertTrue(res["passed"])
        self.assertIn("unknown", res)
        self.assertNotIn("vacuous", res)


class TestRule22VocabGapAccounting(unittest.TestCase):
    """Rule 22 — 검색하지 못한 것으로 기록된 용어가 답변에 공백으로 표시되는지 검사한다."""

    LOG = {"vocab_gap_terms": [{"term": "alphaToken"}]}

    def test_recorded_term_never_stated_fires_and_names_it(self):
        res = aa.check_rule_22_vocab_gap_accounting("본문은 결론만 말합니다.\n", self.LOG)
        self.assertFalse(res["passed"], res)
        self.assertIn("alphaToken", " ".join(res["violations"]))

    def test_term_stated_as_a_gap_passes(self):
        text = "alphaToken 은 코퍼스에서 회수하지 못했습니다.\n"
        res = aa.check_rule_22_vocab_gap_accounting(text, self.LOG)
        self.assertTrue(res["passed"], res)
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("기록된 term 1건", res["note"])
        self.assertEqual([], res["violations"])

    def test_slash_listed_term_is_accounted_by_one_piece(self):
        log = {"vocab_gap_terms": [{"term": "alphaToken/betaToken"}]}
        text = "alphaToken 은 미회수입니다.\n"
        res = aa.check_rule_22_vocab_gap_accounting(text, log)
        self.assertTrue(res["passed"], res)
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("기록된 term 1건", res["note"])

    def test_gap_words_in_another_sentence_do_not_account(self):
        """용어와 추가 확인 필요 표기가 다른 문장에 있으면 해당 용어의 처리 기록으로 인정하지 않는다."""
        text = "alphaToken 을 함께 다룹니다.\n다른 축은 미회수입니다.\n"
        self.assertFalse(aa.check_rule_22_vocab_gap_accounting(text, self.LOG)["passed"])

    def test_freeform_only_record_is_vacuous_and_reports_the_residue(self):
        log = {"vocab_gap_terms": ["어휘를 자유서술로만 적은 항목"]}
        res = aa.check_rule_22_vocab_gap_accounting("본문.\n", log)
        self.assertTrue(res["passed"])
        self.assertTrue(res.get("vacuous"), res)
        self.assertIn("1건", res["note"])

    def test_missing_log_is_unknown_not_a_clean_pass(self):
        res = aa.check_rule_22_vocab_gap_accounting("본문.\n", None)
        self.assertTrue(res["passed"])
        self.assertIn("unknown", res)
        self.assertNotIn("vacuous", res)


class TestRule8CapabilityProbeDisclosure(unittest.TestCase):
    """Rule 8 — capability 검색 공백 표시와 원문에 없는 식별자 검출을 확인한다."""

    CAP = aa.spec_registry.capability_spec()
    DISCLOSE = "capability 축은 코퍼스에서 회수하지 못했습니다.\n"
    ITEM = "alphaCapabilityItem"   # 어휘가 아니라 형태(소문자 시작 + 대문자 전이)로 잡힌다

    def _log(self, *counts, body=None, spec=None, use_hits=False):
        target = spec or self.CAP
        probes = []
        for i, c in enumerate(counts):
            rec = {"name": f"cap-probe-{i}", "filter": {"specNumber": target}}
            if use_hits:
                rec["hits"] = [{"chunkId": f"{target}-4.2.{i}-00{j}"} for j in range(c)]
            else:
                rec["hit_count"] = c
            probes.append(rec)
        log = {"discovery_probes": probes}
        if body is not None:
            log["grounding"] = [{"specNumber": target, "text": body}]
        return log

    def test_all_zero_without_disclosure_fires_and_names_the_probe(self):
        res = aa.check_rule_8_capability_probe_disclosure("결론만 적습니다.\n", self._log(0, 0))
        self.assertFalse(res["passed"], res)
        self.assertIn("cap-probe-0", " ".join(res["violations"]))

    def test_empty_hit_list_counts_as_zero_just_like_hit_count(self):
        """hit_count=0과 hits=[]를 모두 검색 결과 0건으로 처리한다."""
        res = aa.check_rule_8_capability_probe_disclosure(
            "결론만 적습니다.\n", self._log(0, use_hits=True))
        self.assertFalse(res["passed"], res)

    def test_item_name_copied_despite_the_empty_axis_fires_even_with_disclosure(self):
        """검색 공백 표시가 있어도 원문에 없는 식별자를 쓰면 위반한다."""
        text = self.DISCLOSE + f"{self.ITEM} 이 그 값을 정합니다.\n"
        res = aa.check_rule_8_capability_probe_disclosure(text, self._log(0))
        self.assertFalse(res["passed"], res)
        joined = " ".join(res["violations"])
        self.assertIn(self.ITEM, joined)
        self.assertNotIn("공백을 명명한 문장이 0건", joined)

    def test_item_name_present_in_the_retrieved_body_does_not_fire(self):
        text = self.DISCLOSE + f"{self.ITEM} 이 그 값을 정합니다.\n"
        log = self._log(0, body=f"… {self.ITEM} … 회수한 본문 발췌")
        res = aa.check_rule_8_capability_probe_disclosure(text, log)
        self.assertTrue(res["passed"], res)
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("무근거 항목-형태 식별자 0건", res["note"])

    def test_disclosure_without_ungrounded_item_passes(self):
        res = aa.check_rule_8_capability_probe_disclosure(self.DISCLOSE, self._log(0, 0))
        self.assertTrue(res["passed"], res)
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("무근거 항목-형태 식별자 0건", res["note"])
        self.assertEqual([], res["violations"])

    def test_any_nonzero_hit_breaks_the_empty_premise(self):
        """양수 hit가 있는 검색이 하나라도 있으면 공백 표시 검사를 생략한다."""
        res = aa.check_rule_8_capability_probe_disclosure("결론만 적습니다.\n", self._log(0, 3))
        self.assertTrue(res["passed"], res)
        self.assertIn("양수 검색 결과가 있어 공백 검사를 생략함", res["note"])

    def test_probe_aimed_at_another_spec_is_a_vacuous_pass(self):
        """대상 spec 을 안 적었거나 다른 spec 을 적은 log 도 같은 모습이 되므로 공허함이 표면에 남아야 한다."""
        other = CLAUSE_SPEC_PLAIN if CLAUSE_SPEC_PLAIN != self.CAP else CLAUSE_SPEC_MARKED
        res = aa.check_rule_8_capability_probe_disclosure("본문.\n", self._log(0, spec=other))
        self.assertTrue(res["passed"])
        self.assertTrue(res.get("vacuous"), res)

    def test_missing_log_is_unknown_not_a_clean_pass(self):
        res = aa.check_rule_8_capability_probe_disclosure("본문.\n", None)
        self.assertTrue(res["passed"])
        self.assertIn("unknown", res)
        self.assertNotIn("vacuous", res)

    def test_disposition_buckets_are_not_probe_records(self):
        """hit 의 처분 기록은 probe 가 아니다 — 처분 버킷을 대상으로 세면 오탐이 된다."""
        for bucket in ("hit_dispositions", "grounding_chunks_main", "probe_not_fetched"):
            with self.subTest(bucket=bucket):
                log = {bucket: self._log(0)["discovery_probes"]}
                res = aa.check_rule_8_capability_probe_disclosure("본문.\n", log)
                self.assertTrue(res["passed"], res)
                self.assertTrue(res.get("vacuous"), res)


class TestRule28MultihopReferenceFollowup(unittest.TestCase):
    """Rule 28 — 규범적 상호참조가 지정한 규격의 후속 검색이나 공백 표시를 검사한다."""

    NORM_COVERED = f"The UE shall apply the value specified in TS {CLAUSE_SPEC_PLAIN} clause 4.2.2."
    NORM_ABSENT = f"The UE shall set the field as specified in TS {CLAUSE_SPEC_ABSENT}, clause 6.6."
    FLAT_ABSENT = f"The value is defined in TS {CLAUSE_SPEC_ABSENT}, clause 6.6."

    def _log(self, body, query=None):
        log = _nested_receipt_log(CID_PLAIN, body=body)
        if query is not None:
            log["probes"][0]["query"] = query
        return log

    def test_normative_pointer_to_an_unretrieved_spec_fires_and_names_it(self):
        res = aa.check_rule_28_multihop_reference_followup("본문.\n", self._log(self.NORM_ABSENT))
        self.assertFalse(res["passed"], res)
        joined = " ".join(res["violations"])
        self.assertIn(CLAUSE_SPEC_ABSENT, joined)
        self.assertIn("shall set the field", joined)

    def test_pointer_without_normative_modality_does_not_fire(self):
        """규범적 의무 표현이 없는 상호참조는 후속 검색 의무 대상으로 세지 않는다."""
        res = aa.check_rule_28_multihop_reference_followup(
            "본문.\n", self._log(f"{self.NORM_COVERED} {self.FLAT_ABSENT}"))
        self.assertTrue(res["passed"], res)
        self.assertFalse(res.get("vacuous"), res)

    def test_pointer_to_a_retrieved_spec_does_not_fire(self):
        res = aa.check_rule_28_multihop_reference_followup("본문.\n", self._log(self.NORM_COVERED))
        self.assertTrue(res["passed"], res)
        self.assertIn("커버리지", res["note"])

    def test_named_in_a_followup_probe_query_counts_as_chased(self):
        """본문이 확보되지 않아도 검색 질의에 대상 규격을 명시하면 후속 검색으로 인정한다."""
        res = aa.check_rule_28_multihop_reference_followup(
            "본문.\n", self._log(self.NORM_ABSENT, query=f"TS {CLAUSE_SPEC_ABSENT} field setting"))
        self.assertTrue(res["passed"], res)
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("규범문 1건", res["note"])

    def test_gap_sentence_naming_that_spec_discharges_it(self):
        text = f"TS {CLAUSE_SPEC_ABSENT} 는 회수하지 못했습니다.\n"
        res = aa.check_rule_28_multihop_reference_followup(text, self._log(self.NORM_ABSENT))
        self.assertTrue(res["passed"], res)
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("규범문 1건", res["note"])

    def test_gap_sentence_naming_a_different_spec_does_not_discharge_it(self):
        """다른 규격의 검색 공백 표시는 현재 규격의 후속 검색 의무를 충족하지 않는다."""
        text = f"TS {CLAUSE_SPEC_MARKED} 는 회수하지 못했습니다.\n"
        res = aa.check_rule_28_multihop_reference_followup(text, self._log(self.NORM_ABSENT))
        self.assertFalse(res["passed"], res)
        self.assertIn(CLAUSE_SPEC_ABSENT, " ".join(res["violations"]))

    def test_log_without_any_body_is_a_vacuous_pass(self):
        res = aa.check_rule_28_multihop_reference_followup("본문.\n", _nested_receipt_log(CID_PLAIN))
        self.assertTrue(res["passed"])
        self.assertTrue(res.get("vacuous"), res)

    def test_body_without_a_normative_sentence_is_a_vacuous_pass(self):
        res = aa.check_rule_28_multihop_reference_followup("본문.\n", self._log(self.FLAT_ABSENT))
        self.assertTrue(res["passed"])
        self.assertTrue(res.get("vacuous"), res)

    def test_missing_log_is_unknown_not_a_pass(self):
        res = aa.check_rule_28_multihop_reference_followup("본문.\n", None)
        self.assertIn("unknown", res)


class TestRule6IeVariantFamilyCompleteness(unittest.TestCase):
    """Rule 6 — 검색 기록에 있는 IE의 릴리스별 변형을 답변이 빠짐없이 언급하는지 검사한다."""

    BASE = "AlphaTokenConfig"
    R17 = "AlphaTokenConfig-r17"
    R18 = "AlphaTokenConfig-r18"

    def _log(self, *names, asn1=None):
        hits = [{"chunkId": f"c-{i}", "ieName": nm} for i, nm in enumerate(names)]
        if asn1 is not None:
            hits.append({"chunkId": "c-asn1", "asn1": asn1})
        return {"probes": [{"query": "q", "hits": hits}]}

    def test_missing_log_is_unknown_not_a_pass(self):
        res = aa.check_rule_6_ie_variant_family_completeness("본문.\n", None)
        self.assertIn("unknown", res)

    def test_log_without_ie_names_is_a_vacuous_pass(self):
        res = aa.check_rule_6_ie_variant_family_completeness(
            "본문.\n", {"probes": [{"query": "q", "hits": [{"chunkId": "c-0"}]}]})
        self.assertTrue(res["passed"])
        self.assertTrue(res.get("vacuous"), res)

    def test_single_member_family_is_a_vacuous_pass(self):
        res = aa.check_rule_6_ie_variant_family_completeness(f"{self.R17} 를 씁니다.\n",
                                                            self._log(self.R17))
        self.assertTrue(res["passed"])
        self.assertTrue(res.get("vacuous"), res)

    def test_unsuffixed_prose_form_does_not_pair_with_the_asn1_identifier(self):
        """X와 X-r17만으로는 서로 다른 릴리스 변형 두 개로 집계하지 않는다."""
        res = aa.check_rule_6_ie_variant_family_completeness(f"{self.R17} 를 씁니다.\n",
                                                            self._log(self.BASE, self.R17))
        self.assertTrue(res["passed"])
        self.assertTrue(res.get("vacuous"), res)

    def test_family_the_answer_never_names_is_a_vacuous_pass(self):
        """답변이 해당 IE 계열을 언급하지 않으면 계열 완전성 검사는 적용 대상이 없다."""
        res = aa.check_rule_6_ie_variant_family_completeness("본문에 IE 이름이 없습니다.\n",
                                                            self._log(self.R17, self.R18))
        self.assertTrue(res["passed"])
        self.assertTrue(res.get("vacuous"), res)

    def test_naming_every_sibling_passes(self):
        res = aa.check_rule_6_ie_variant_family_completeness(
            f"{self.R17} 와 {self.R18} 를 함께 봅니다.\n", self._log(self.R17, self.R18))
        self.assertTrue(res["passed"], res)
        self.assertFalse(res.get("vacuous"), res)

    def test_naming_one_sibling_and_dropping_the_other_fires_and_names_it(self):
        res = aa.check_rule_6_ie_variant_family_completeness(
            f"{self.R17} 만 씁니다.\n", self._log(self.R17, self.R18))
        self.assertFalse(res["passed"], res)
        joined = " ".join(res["violations"])
        self.assertIn(self.R18, joined)
        self.assertIn(self.BASE, joined)

    def test_korean_particle_attached_to_the_name_still_counts_as_naming(self):
        """조사가 곧바로 붙는 언어라 유니코드 경계로 막으면 정당한 명명이 뒤집힌다."""
        res = aa.check_rule_6_ie_variant_family_completeness(
            f"{self.R17}를 {self.R18}와 비교합니다.\n", self._log(self.R17, self.R18))
        self.assertTrue(res["passed"], res)
        # passed만으로는 검사 대상 누락과 구분할 수 없다.
        # vacuous와 note를 함께 확인해 조사가 붙은 IE 이름도 검사했는지 검증한다.
        self.assertFalse(res.get("vacuous"), res)
        self.assertIn("형제 전원", res["note"])

    def test_base_name_alone_does_not_count_as_naming_a_suffixed_sibling(self):
        """`X` 언급을 `X-r17` 명명으로 받으면 어느 변이인지 판정할 수 없는 글이 통과한다."""
        res = aa.check_rule_6_ie_variant_family_completeness(
            f"{self.BASE} 를 씁니다. {self.R17} 도 봅니다.\n", self._log(self.R17, self.R18))
        self.assertFalse(res["passed"], res)
        self.assertIn(self.R18, " ".join(res["violations"]))

    def test_ie_names_frozen_into_an_asn1_string_stand_on_the_left_side(self):
        """`asn1` 이 dict 로도 문자열로도 실려 있어 양쪽을 읽는다 — 문자열 쪽 회귀 방지."""
        res = aa.check_rule_6_ie_variant_family_completeness(
            f"{self.R17} 만 씁니다.\n",
            self._log(self.R17, asn1='{"ieName": "%s", "body": "..."}' % self.R18))
        self.assertFalse(res["passed"], res)
        self.assertIn(self.R18, " ".join(res["violations"]))

    def test_compound_ie_label_is_not_forced_into_a_family(self):
        """슬래시로 연결된 복합 라벨은 단일 IE 계열로 분류하지 않아 vacuous가 된다."""
        res = aa.check_rule_6_ie_variant_family_completeness(
            "본문.\n", self._log(f"{self.BASE} / {self.BASE}Ext"))
        self.assertTrue(res["passed"])
        self.assertTrue(res.get("vacuous"), res)


class TestReceiptAccountingGatesStayAdvisory(unittest.TestCase):
    """조회 기록 집계 게이트의 advisory 분류를 확인한다. 라벨 변경만으로 blocking으로 재분류되지 않아야 한다."""

    CASES = (
        (aa.check_rule_3_zero_hit_gap_disclosure,
         "본문.\n", {"discovery_probes": [{"name": "p-alpha", "hit_count": 0}]}),
        (aa.check_rule_14_section_citation_grounding,
         f"TS {CLAUSE_SPEC_MARKED} §9.9.9 가 그 값을 정합니다.\n",
         _nested_receipt_log(CID_MARKED)),
        (aa.check_rule_22_vocab_gap_accounting,
         "본문.\n", {"vocab_gap_terms": [{"term": "alphaToken"}]}),
        (aa.check_rule_8_capability_probe_disclosure,
         "본문.\n", {"discovery_probes": [
             {"name": "cap-probe-0",
              "filter": {"specNumber": aa.spec_registry.capability_spec()},
              "hit_count": 0}]}),
        (aa.check_rule_28_multihop_reference_followup,
         "본문.\n",
         _nested_receipt_log(
             CID_PLAIN,
             body=f"The UE shall set the field as specified in TS {CLAUSE_SPEC_ABSENT}, clause 6.6.")),
        (aa.check_rule_6_ie_variant_family_completeness,
         "AlphaTokenConfig-r17 만 씁니다.\n",
         {"probes": [{"query": "q", "hits": [{"chunkId": "c-0", "ieName": "AlphaTokenConfig-r17"},
                                             {"chunkId": "c-1", "ieName": "AlphaTokenConfig-r18"}]}]}),
    )

    def test_fired_labels_fall_advisory(self):
        for gate, text, log in self.CASES:
            with self.subTest(gate=gate.__name__):
                res = gate(text, log)
                self.assertFalse(res["passed"], "위반 입력을 통과로 판정해 advisory 분류를 확인할 수 없음")
                self.assertEqual("advisory", aa._tier(res["rule"]), res["rule"])

    def test_unknown_and_vacuous_labels_fall_advisory_too(self):
        for gate, text, _log in self.CASES:
            with self.subTest(gate=gate.__name__):
                self.assertEqual("advisory", aa._tier(gate(text, None)["rule"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portable", action="store_true",
                        help="배포된 합성 회귀를 실행한다(별도 보관된 개발 사고 replay 2건은 선택에서 제외)")
    args = parser.parse_args()
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for case in (TestAuditReceiptBoundaries, TestRule33TierA, TestRule33TierB, TestRule33TriState,
                 TestRule33ReaderShapes, TestHitDocumentGranularity,
                 TestRule33PortableReplay, TestRule33AccidentReplay, TestRule33DocumentedOpenLimit,
                 TestProseOnlyTriggers,
                 TestR47QuoteProvenance, TestR48UnconsumedDecisive,
                 TestRPCitationInventoryRead, TestSameSourceWebQuoteReceipt,
                 TestDischargePredicate, TestR47ScopeDefects,
                 TestBodyLessLogIsUnknownNotPassed, TestR51BodyIntegrity,
                 TestWriterRoundTrip, TestRulePostdatesArtifact,
                 TestR49NormativeSilenceRouting, TestR50AnswerHandPatch,
                 TestR52CrPartitionRouting,
                 TestConflictFrameLabelIndependence, TestCrossRatSiblingFamilies,
                 TestReleaseScopeSelfDating, TestTierCanonicalization,
                 TestDoctrineRuleWithoutGateAxis, TestCodeNeutralityCoverage,
                 TestCodeNeutralityFacadeCompatibility,
                 TestDoctrineDedicationGuard, TestPrimaryForbiddenTermAdditions,
                 TestReleaseTagShapeNotWindow,
                 TestRootCornerAnchoredOnDismissalNotProximity,
                 TestSpanTransportNormalization, TestNullChunkDeclaration,
                 TestSpanTierParityAcrossGates, TestDispositionWrapperNote,
                 TestWebDisclosureLicenseConditions, TestWebReceiptBindingIsCapabilityGated,
                 TestCitationLaunderingLicense,
                 TestCrossRatExternalNormativeReceipt, TestSpecIdRecognizability,
                 TestPatternSourceNeutrality, TestRootCornerEscapeDiscrimination,
                 TestWorstcaseFrameGeneralization, TestDecisiveRuleVocabBoundary,
                 TestReaderLanguageGateVocabulary, TestSpecBodyPartitionSiblings,
                 TestEvidenceAbsenceIsNotABlockingPass,
                 TestUnderDeterminationMustQualifyTheVerdict,
                 TestDedicationScanCoversTheWholeDoctrine,
                 TestClauseReceiptParsing, TestRule3ZeroHitGapDisclosure,
                 TestRule14SectionCitationGrounding, TestRule22VocabGapAccounting,
                 TestRule8CapabilityProbeDisclosure,
                 TestRule28MultihopReferenceFollowup,
                 TestRule6IeVariantFamilyCompleteness,
                 TestReceiptAccountingGatesStayAdvisory,
                 TestRegistryAxesCrossCheck, TestRegistryTierCrossCheck):
        if args.portable and case is TestRule33AccidentReplay:
            continue
        suite.addTests(loader.loadTestsFromTestCase(case))

    print(f"선택 회귀 {suite.countTestCases()}건 · 개발 replay 선택 제외 "
          f"{len(loader.getTestCaseNames(TestRule33AccidentReplay)) if args.portable else 0}건",
          flush=True)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
