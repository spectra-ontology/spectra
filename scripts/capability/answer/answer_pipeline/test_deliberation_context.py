#!/usr/bin/env python3
"""Offline tests of the builder's optional Neo4j dependency boundary.

Execute the actual build_deliberation_context function in isolation. Its module's
credentials, manifests, embedding registry, HTTP and database joins are not run.
All dependencies and returned records below are synthetic test fixtures.
"""
import ast
import importlib.util
import json
import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import urllib.error
import urllib.request


class OptionalNeo4jTests(unittest.TestCase):
    def setUp(self):
        source = Path(__file__).with_name("deliberation_context.py")
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        builder = next(node for node in tree.body
                       if isinstance(node, ast.FunctionDef)
                       and node.name == "build_deliberation_context")
        isolated = ast.fix_missing_locations(ast.Module(body=[builder], type_ignores=[]))
        self.direct = [{"direct_chunkId": "synthetic-email"}]
        self.auth = mock.Mock(return_value=("synthetic", "synthetic"))
        self.ns = {
            "json": json, "urllib": urllib,
            "_SPEC_REF": "synthetic-spec",
            "NEO4J_URI": "bolt://synthetic.invalid:0",
            "credentials": SimpleNamespace(neo4j_auth=self.auth),
            "_load_s6_params": mock.Mock(return_value={"theta_E": 0.5, "limit_cap": 2}),
            "_direct_email_probe": mock.Mock(return_value=(self.direct, {"synthetic": True})),
            "_load_manifest": mock.Mock(return_value={
                "theta_approve": 0.5, "per_channel_cap": {},
                "global_topk": 2, "easy_cap": 2,
            }),
            "_extract_d_entities": mock.Mock(return_value={
                "sections": [], "specs": [], "tdocs": [], "resolutions": [],
            }),
            "_reverse_join_hard": mock.Mock(return_value=[]),
            "_sort_hard": mock.Mock(),
            "_apply_topk_hard": mock.Mock(return_value=([], {})),
            "_fetch_hard_text": mock.Mock(return_value={}),
            "_assemble_hard": mock.Mock(return_value=([], [])),
            "_reverse_join_easy": mock.Mock(return_value=[]),
            "_sort_cap_easy": mock.Mock(return_value=([], {})),
            "_assemble_easy": mock.Mock(return_value=[]),
        }
        exec(compile(isolated, str(source), "exec"), self.ns)
        self.build = self.ns["build_deliberation_context"]

    def add_d_entity(self):
        self.ns["_extract_d_entities"].return_value["tdocs"] = ["synthetic-tdoc"]

    def assert_direct_preserved(self, result):
        self.assertIs(result["_deliberation_direct"], self.direct)
        self.assertEqual(result["_deliberation_meta"]["direct"], {"synthetic": True})
        self.ns["_direct_email_probe"].assert_called_once_with("synthetic question", 0.5, 2)

    def test_import_without_neo4j_does_not_read_credentials(self):
        source = Path(__file__).with_name("deliberation_context.py")
        spec = importlib.util.spec_from_file_location("synthetic_deliberation", source)
        module = importlib.util.module_from_spec(spec)
        common = SimpleNamespace(credentials=self.ns["credentials"])
        with mock.patch.dict(sys.modules, {"common": common, "neo4j": None}), \
                mock.patch.object(sys, "path", sys.path.copy()):
            spec.loader.exec_module(module)
            self.auth.assert_not_called()
            self.assertTrue(callable(module.build_deliberation_context))

    def test_no_d_entities_needs_no_driver(self):
        with mock.patch.dict(sys.modules, {"neo4j": None}):
            result = self.build({}, "synthetic question")
        self.assert_direct_preserved(result)
        self.assertEqual(result["_deliberation_context"], [])
        self.assertEqual(result["_deliberation_threads"], [])
        self.auth.assert_not_called()
        self.ns["_reverse_join_hard"].assert_not_called()

    def test_manifest_failure_preserves_direct_without_driver(self):
        self.ns["_load_manifest"].side_effect = FileNotFoundError("synthetic missing manifest")
        with mock.patch.dict(sys.modules, {"neo4j": None}):
            result = self.build({}, "synthetic question")
        self.assert_direct_preserved(result)
        self.assertEqual(result["_deliberation_meta"]["error"], "manifest_unavailable")
        self.assertEqual(result["_deliberation_context"]["status"], "unavailable")
        self.assertEqual(result["_deliberation_threads"]["status"], "unavailable")
        self.ns["_extract_d_entities"].assert_not_called()

    def test_invalid_manifest_degrades_and_preserves_independent_direct_channel(self):
        self.ns["_load_manifest"].side_effect = ValueError("synthetic invalid cap")
        result = self.build({}, "synthetic question")
        self.assert_direct_preserved(result)
        self.assertEqual(result["_deliberation_meta"]["error"], "manifest_unavailable")

    def test_missing_driver_degrades_only_reverse_join(self):
        self.add_d_entity()
        with mock.patch.dict(sys.modules, {"neo4j": None}):
            result = self.build({}, "synthetic question")
        self.assert_direct_preserved(result)
        self.assertEqual(result["_deliberation_meta"]["error"], "neo4j_unavailable")
        self.assertEqual(result["_deliberation_context"]["status"], "unavailable")
        self.assertEqual(result["_deliberation_threads"]["status"], "unavailable")
        self.ns["_reverse_join_hard"].assert_not_called()

    def test_missing_credentials_preserve_direct_and_skip_driver_creation(self):
        self.add_d_entity()
        self.auth.side_effect = RuntimeError("synthetic missing credentials")
        factory = mock.Mock()
        module = SimpleNamespace(GraphDatabase=SimpleNamespace(driver=factory))
        with mock.patch.dict(sys.modules, {"neo4j": module}):
            result = self.build({}, "synthetic question")
        self.auth.assert_called_once_with()
        factory.assert_not_called()
        self.assert_direct_preserved(result)
        self.assertEqual(result["_deliberation_meta"]["error"], "neo4j_unavailable")
        self.assertEqual(result["_deliberation_context"]["status"], "unavailable")
        self.assertEqual(result["_deliberation_threads"]["status"], "unavailable")

    def test_available_driver_keeps_reverse_join_and_close(self):
        self.add_d_entity()
        driver = mock.Mock()
        factory = mock.Mock(return_value=driver)
        module = SimpleNamespace(GraphDatabase=SimpleNamespace(driver=factory))
        with mock.patch.dict(sys.modules, {"neo4j": module}):
            result = self.build({}, "synthetic question")
        self.assert_direct_preserved(result)
        self.auth.assert_called_once_with()
        factory.assert_called_once_with(self.ns["NEO4J_URI"], auth=self.auth.return_value)
        self.ns["_reverse_join_hard"].assert_called_once_with(
            driver, self.ns["_extract_d_entities"].return_value, 0.5)
        self.ns["_reverse_join_easy"].assert_called_once_with(driver, [])
        driver.close.assert_called_once_with()
        self.assertEqual(result["_deliberation_context"], [])
        self.assertEqual(result["_deliberation_threads"], [])
        self.assertNotIn("error", result["_deliberation_meta"])

    def test_invalid_hard_payload_preserves_easy_and_direct(self):
        self.add_d_entity()
        self.ns["_fetch_hard_text"].side_effect = ValueError("synthetic conflicting payload")
        easy = [{"threadKey": "synthetic-thread"}]
        self.ns["_assemble_easy"].return_value = easy
        driver = mock.Mock()
        module = SimpleNamespace(GraphDatabase=SimpleNamespace(driver=lambda *a, **k: driver))
        with mock.patch.dict(sys.modules, {"neo4j": module}):
            result = self.build({}, "synthetic question")
        self.assert_direct_preserved(result)
        self.assertEqual(result["_deliberation_context"]["status"], "unavailable")
        self.assertIn("conflicting payload", result["_deliberation_context"]["reason"])
        self.assertEqual(result["_deliberation_meta"]["hard"]["error"], "invalid_context")
        self.assertIs(result["_deliberation_threads"], easy)
        driver.close.assert_called_once_with()

    def test_interrupt_closes_driver_and_retry_preserves_direct(self):
        self.add_d_entity()
        for stage in ("_reverse_join_hard", "_reverse_join_easy"):
            with self.subTest(stage=stage):
                driver = mock.Mock()
                module = SimpleNamespace(GraphDatabase=SimpleNamespace(driver=lambda *a, **k: driver))
                self.ns[stage].side_effect = KeyboardInterrupt("synthetic interruption")
                with mock.patch.dict(sys.modules, {"neo4j": module}):
                    with self.assertRaises(KeyboardInterrupt):
                        self.build({}, "synthetic question")
                    driver.close.assert_called_once_with()
                    self.ns[stage].side_effect = None
                    driver.reset_mock()
                    result = self.build({}, "synthetic question")
                self.assertIs(result["_deliberation_direct"], self.direct)
                driver.close.assert_called_once_with()


class InjectionContractTests(unittest.TestCase):
    def setUp(self):
        source = Path(__file__).with_name("deliberation_context.py")
        tree = ast.parse(source.read_text(), filename=str(source))
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
        self.ns = {"json": json, "math": math, "SEM_CHANNELS": ("tdoc", "resolution", "section"),
                   "urllib": urllib, "Path": Path, "sys": sys, "__file__": str(source),
                   "QDRANT": "http://synthetic.invalid", "EMAIL_COLL": "synthetic_email",
                   "_HARD_FIELDS": ["chunkId", "text"],
                   "_TIER_RANK": {"semi-official": 0, "informal": 1}}
        exec(compile(ast.fix_missing_locations(ast.Module(body=functions, type_ignores=[])), str(source), "exec"), self.ns)

    def manifest(self):
        return {"hard": {"theta_approve": {"tdoc": 0.5, "resolution": None, "section": 0.5},
                         "per_channel_topk_p99": {"tdoc": 2, "resolution": None, "section": 2},
                         "global_topk_p99": 3}, "easy": {"per_spec_cap": None}}

    def load_manifest(self, data):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "manifest.json"
            path.write_text(json.dumps(data))
            self.ns["_MANIFEST"] = path
            return self.ns["_load_manifest"]()

    def test_empty_channel_threshold_and_caps_remain_empty(self):
        result = self.load_manifest(self.manifest())
        self.assertIsNone(result["theta_approve"]["resolution"])
        self.assertEqual(result["per_channel_cap"]["resolution"], 0)
        self.assertEqual(result["easy_cap"], 0)

    def test_invalid_threshold_or_cap_is_rejected_before_queries(self):
        for bad in (True, "0.5", float("nan"), float("inf"), 10 ** 400):
            with self.subTest(threshold=bad):
                data = self.manifest()
                data["hard"]["theta_approve"]["section"] = bad
                with self.assertRaises(ValueError):
                    self.load_manifest(data)
        for bad in (True, -1, 1.5, "2"):
            with self.subTest(cap=bad):
                data = self.manifest()
                data["hard"]["global_topk_p99"] = bad
                with self.assertRaises(ValueError):
                    self.load_manifest(data)

    def test_section_join_keeps_split_spec_identity_and_skips_empty_channel(self):
        driver = mock.MagicMock()
        session = driver.session.return_value.__enter__.return_value
        candidates = [("38.521", "38.521-5.1"), ("38.521-1", "38.521-1-5.1")]
        def run(query, **params):
            wanted = params["pairs"][0][0]
            exact = "sp.specNumber=p[0]" in query and "[:BELONGS_TO_SPEC]" in query
            rows = [{"chunkId": spec, "d_entity": section, "relevance": 0.8} for spec, section in candidates
                    if (spec == wanted if exact else section.startswith(wanted + "-"))]
            return SimpleNamespace(data=lambda: rows)
        session.run.side_effect = run
        entities = {"sections": [("38.521", "5.1")], "tdocs": [], "resolutions": ["unused"]}
        rows = self.ns["_reverse_join_hard"](driver, entities, {"section": 0.5, "tdoc": None, "resolution": None})
        self.assertEqual([row["chunkId"] for row in rows], ["38.521"])
        self.assertEqual(session.run.call_count, 1)

    def test_direct_probe_accepts_only_finite_scores_passing_the_recorded_threshold(self):
        points = [{"score": value, "payload": {"chunkId": str(index), "text": "synthetic email"}}
                  for index, value in enumerate((float("nan"), float("inf"), True, "0.9", None, 0.4, 0.8))]
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({"result": {"points": points}}).encode()
        probe = SimpleNamespace(load_env=lambda: None, embed=lambda *a: [1.0],
                                local_encoder_for=lambda *a: SimpleNamespace(model="synthetic"))
        with mock.patch.dict(sys.modules, {"board_semantic_probe": probe}), mock.patch.object(urllib.request, "urlopen", return_value=response):
            records, meta = self.ns["_direct_email_probe"]("synthetic question", 0.5, 8)
        self.assertEqual([record["score"] for record in records], [0.8])
        self.assertEqual(meta["injected"], 1)

    def response(self, value):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(value).encode()
        return response

    def point(self, cid, text="synthetic email", **extra):
        return {"payload": {"chunkId": cid, "text": text}, **extra}

    def test_hard_scroll_reads_all_pages_and_deduplicates_request_ids(self):
        pages = [self.response({"result": {"points": [self.point("A")], "next_page_offset": 0}}),
                 self.response({"result": {"points": [self.point("A"), self.point("B")]}})]
        with mock.patch.object(urllib.request, "urlopen", side_effect=pages) as request:
            result = self.ns["_fetch_hard_text"](["A", "A", "B"])
        self.assertEqual(set(result), {"A", "B"})
        bodies = [json.loads(call.args[0].data) for call in request.call_args_list]
        self.assertEqual(bodies[0]["limit"], 2)
        self.assertEqual(len(bodies[0]["filter"]["should"]), 2)
        self.assertNotIn("offset", bodies[0])
        self.assertEqual(bodies[1]["offset"], 0)

    def test_hard_scroll_rejects_conflicts_malformed_pages_and_offset_cycles(self):
        invalid = [[], {"result": {}}, {"result": {"points": [None]}},
                   {"result": {"points": [self.point("unexpected")]}},
                   {"result": {"points": [self.point("A"), self.point("A", "conflict")]}},
                   {"result": {"points": [self.point("A", None)]}}]
        for page in invalid:
            with self.subTest(page=page), mock.patch.object(urllib.request, "urlopen", return_value=self.response(page)):
                with self.assertRaises(ValueError):
                    self.ns["_fetch_hard_text"](["A"])
        page = {"result": {"points": [self.point("A")], "next_page_offset": "same"}}
        with mock.patch.object(urllib.request, "urlopen", return_value=self.response(page)) as request:
            with self.assertRaisesRegex(ValueError, "repeated"):
                self.ns["_fetch_hard_text"](["A"])
        self.assertEqual(request.call_count, 2)

    def test_hard_assembly_preserves_raw_text_and_reports_missing_chunks(self):
        row = {"chunkId": "A", "source_tier": "informal", "relevance": 0.8}
        text = "  synthetic source\n unchanged  "
        payload = {"chunkId": "A", "text": text}
        records, missing = self.ns["_assemble_hard"]([row, {**row, "chunkId": "B"}], {"A": payload})
        self.assertEqual(records[0]["text"], text)
        self.assertEqual(records[0]["citation"], "deliberation=A")
        self.assertEqual(records[0]["source_tier"], "informal")
        self.assertEqual(missing, ["B"])

    def test_hard_assembly_rejects_empty_text_bad_ids_and_unsupported_tiers(self):
        row = {"chunkId": "A", "source_tier": "semi-official"}
        for text in (None, "", "  ", [], 3):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.ns["_assemble_hard"]([row], {"A": {"chunkId": "A", "text": text}})
        with self.assertRaises(ValueError):
            self.ns["_assemble_hard"]([row], {"A": {"chunkId": "B", "text": "synthetic"}})
        for cid in (None, "", " ", 1, True):
            with self.subTest(cid=cid), self.assertRaises(ValueError):
                self.ns["_fetch_hard_text"]([cid])
            with self.subTest(anchor_cid=cid), self.assertRaises(ValueError):
                self.ns["_assemble_hard"]([{**row, "chunkId": cid}], {})
        for tier in (None, "official", "unknown", []):
            with self.subTest(tier=tier), self.assertRaises(ValueError):
                self.ns["_assemble_hard"]([{**row, "source_tier": tier}], {"A": {"chunkId": "A", "text": "synthetic"}})
            with self.subTest(easy_tier=tier), self.assertRaises(ValueError):
                self.ns["_assemble_easy"]([{"source_tier": tier}])

    def test_direct_probe_degrades_for_empty_payload_or_conflicting_identity(self):
        probe = SimpleNamespace(load_env=lambda: None, embed=lambda *a: [1.0],
                                local_encoder_for=lambda *a: SimpleNamespace(model="synthetic"))
        pages = [[], {"result": {"points": None}},
                 {"result": {"points": [self.point("A", None, score=0.8)]}},
                 {"result": {"points": [self.point(" ", score=0.8)]}},
                 {"result": {"points": [self.point("A", score=0.8), self.point("A", "conflict", score=0.9)]}}]
        for page in pages:
            with self.subTest(page=page), mock.patch.dict(sys.modules, {"board_semantic_probe": probe}), mock.patch.object(urllib.request, "urlopen", return_value=self.response(page)):
                records, meta = self.ns["_direct_email_probe"]("synthetic question", 0.5, 8)
            self.assertEqual(records, [])
            self.assertEqual(meta["status"], "unavailable")

    def test_direct_probe_initialization_errors_degrade_before_http(self):
        for failing_stage in ("load_env", "local_encoder_for", "embed"):
            probe = SimpleNamespace(load_env=mock.Mock(), embed=mock.Mock(return_value=[1.0]),
                                    local_encoder_for=mock.Mock(return_value=SimpleNamespace(model="synthetic")))
            getattr(probe, failing_stage).side_effect = RuntimeError("synthetic initialization failure")
            with self.subTest(stage=failing_stage), mock.patch.dict(sys.modules, {"board_semantic_probe": probe}), mock.patch.object(urllib.request, "urlopen") as request:
                records, meta = self.ns["_direct_email_probe"]("synthetic question", 0.5, 8)
            self.assertEqual(records, [])
            self.assertEqual(meta["status"], "unavailable")
            self.assertIn("synthetic initialization failure", meta["reason"])
            request.assert_not_called()

    def test_direct_probe_deduplicates_identical_payload_and_keeps_best_score(self):
        probe = SimpleNamespace(load_env=lambda: None, embed=lambda *a: [1.0],
                                local_encoder_for=lambda *a: SimpleNamespace(model="synthetic"))
        page = {"result": {"points": [self.point("A", score=0.8), self.point("A", score=0.9)]}}
        with mock.patch.dict(sys.modules, {"board_semantic_probe": probe}), mock.patch.object(urllib.request, "urlopen", return_value=self.response(page)):
            records, meta = self.ns["_direct_email_probe"]("synthetic question", 0.5, 8)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["score"], 0.9)
        self.assertEqual(meta["injected"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
