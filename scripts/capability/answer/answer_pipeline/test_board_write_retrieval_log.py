#!/usr/bin/env python3
"""Offline retrieval provenance, explicit answer seals and receipt-reference tests.

The writer is imported without running its CLI. Driver search/run_probes functions
are isolated from their actual AST. CLI round trips exercise the real offline
audit readers. Encoders and HTTP are mocked.
No corpus, case, credential, model or scientific result is used.
"""
from __future__ import annotations

import ast
import contextlib
import importlib.util
import inspect
import io
import hashlib
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("spectra_writer_offline_test", HERE / "board_write_retrieval_log.py")
writer = importlib.util.module_from_spec(spec)
with mock.patch.dict(sys.modules, {"audit_answer": None, "board_semantic_probe": None}), \
        mock.patch("urllib.request.urlopen", side_effect=AssertionError("offline test")) as load_network:
    spec.loader.exec_module(writer)
load_network.assert_not_called()


class InfrastructureProvenanceTests(unittest.TestCase):
    """실제 provenance 생성기를 통해 모델·접속 설정의 출처를 검사한다."""

    def setUp(self):
        from common import credentials
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.network = self.stack.enter_context(mock.patch(
            "urllib.request.urlopen", side_effect=AssertionError("offline test")))
        self.stack.enter_context(mock.patch.dict(os.environ, {"SPECTRA_EMBEDDING_CONFIG": ""}))
        self.env_file = self.stack.enter_context(mock.patch.object(
            credentials, "env_file_values", return_value={}))
        # 레지스트리를 읽을 때도 실제 작업 소스의 .env·모델·DB를 사용하지 않는다.
        from common import embedding_registry
        self.registry = embedding_registry
        self.stack.enter_context(mock.patch.dict(embedding_registry._LOCAL_CACHE, {}, clear=True))
        self.model_loader = self.stack.enter_context(mock.patch.object(
            embedding_registry, "load_local_encoder", side_effect=AssertionError("metadata must not load weights")))
        self.driver = types.SimpleNamespace(QDRANT="http://localhost:6333")
        self.stack.enter_context(mock.patch.object(writer, "_sibling_module", return_value=self.driver))
        self.stack.enter_context(mock.patch.object(writer, "_ruleset_fingerprint", return_value={}))
        self.stack.enter_context(mock.patch.object(writer, "_git_state", return_value={}))

    def tearDown(self):
        self.network.assert_not_called()
        self.model_loader.assert_not_called()
        self.assertEqual(self.registry._LOCAL_CACHE, {})

    def test_registered_model_is_recorded_by_real_provenance_builder(self):
        enc = self.registry.encoder_for("ran1_ts_sections")
        prov = writer.build_provenance([], probes=[{"collection": "ran1_ts_sections"}])
        self.assertEqual(prov["infra"]["embedding_model"], enc.model)
        self.assertEqual(prov["infra"]["embedding_models"], [enc.model])
        profile = prov["infra"]["embedding_profiles"]["ran1_ts_sections"][0]
        self.assertEqual(profile["revision"], enc.revision)
        self.assertIn("current_collection_registry", profile["source"])

    def test_recorded_model_is_preserved_when_current_registry_differs(self):
        lookup = self.stack.enter_context(mock.patch.object(
            self.registry, "require_local", side_effect=AssertionError("do not reinterpret recorded run")))
        recorded = {"encoder_key": "fixture", "model": "fixture/recorded-model", "revision": "b" * 40}
        prov = writer.build_provenance([], probes=[{"collection": "fixture_chunks", "embedding": recorded}])
        self.assertEqual(prov["infra"]["embedding_model"], recorded["model"])
        self.assertEqual(prov["infra"]["embedding_profiles"]["fixture_chunks"],
                         [{**recorded, "source": "probe_result"}])
        lookup.assert_not_called()

    def test_multiple_models_remain_separate_without_a_false_single_model(self):
        probes = [{"collection": "fixture_chunks", "embedding": {
            "encoder_key": name, "model": "fixture/" + name, "revision": "c" * 40}}
            for name in ("first", "second")]
        infra = writer.build_provenance([], probes=probes)["infra"]
        self.assertIsNone(infra["embedding_model"])
        self.assertEqual(infra["embedding_models"], ["fixture/first", "fixture/second"])
        self.assertEqual(len(infra["embedding_profiles"]["fixture_chunks"]), 2)

    def test_absent_or_unregistered_probes_do_not_invent_a_model(self):
        for probes in ([], [{"collection": "unregistered_fixture"}]):
            with self.subTest(probes=probes):
                infra = writer.build_provenance([], probes=probes)["infra"]
                self.assertIsNone(infra["embedding_model"])
                self.assertEqual(infra["embedding_models"], [])
                self.assertIn("no resolvable", infra["embedding_note"])

    def test_work_source_uri_is_used_when_guide_clears_exported_endpoints(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.env_file.return_value = {"NEO4J_URI": "bolt://db.invalid:7691"}
            infra = writer.build_provenance([])["infra"]
        self.assertEqual(infra["neo4j"], "bolt://db.invalid:7691")
        self.assertEqual(infra["neo4j_source"], "work_source/.env:NEO4J_URI")
        self.env_file.assert_called_with(writer.PROJECT_ROOT / ".env")

    def test_environment_overrides_file_and_does_not_copy_authentication_fields(self):
        uri = "bolt://{}@db.invalid:7692?token=fixture#fragment".format("fixture:fixture")
        with mock.patch.dict(os.environ, {"NEO4J_BOLT": uri}, clear=True):
            self.env_file.return_value = {"NEO4J_URI": "bolt://file.invalid:7693"}
            infra = writer.build_provenance([])["infra"]
        self.assertEqual(infra["neo4j"], "bolt://db.invalid:7692")
        self.assertEqual(infra["neo4j_source"], "environment:NEO4J_BOLT")
        self.env_file.assert_not_called()
        self.assertNotIn("fixture:fixture", json.dumps(infra))

    def test_no_endpoint_is_inferred_from_a_probe_collection(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            infra = writer.build_provenance([], probes=[{"collection": "ran2_ts_sections"}])["infra"]
        self.assertIsNone(infra["neo4j"])
        self.assertIn("not inferred", infra["neo4j_source"])

    def test_writer_cli_passes_probe_results_to_actual_provenance_builder(self):
        with tempfile.TemporaryDirectory(prefix="spectra-provenance-") as temporary:
            root = Path(temporary)
            chunks, results, log = (root / name for name in ("chunks.json", "probes.json", "retrieval_log.json"))
            chunks.write_text(json.dumps([{"collection": "ran1_ts_sections", "chunkId": "fixture", "text": "fixture"}]))
            enc = self.registry.encoder_for("ran1_ts_sections")
            results.write_text(json.dumps([{"name": "fixture", "collection": "ran1_ts_sections", "hits": [],
                                           "embedding": {"encoder_key": enc.key, "model": enc.model,
                                                         "revision": enc.revision}}]))
            with mock.patch.object(sys, "argv", ["writer", "--chunks", str(chunks), "--probe-results", str(results),
                                                 "--log", str(log)]), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(writer.main(), 0)
            document = json.loads(log.read_text())
            self.assertEqual(document["provenance"]["infra"]["embedding_model"],
                             self.registry.encoder_for("ran1_ts_sections").model)
            # 본문만 추가하는 실행도 이전 probe의 실제 모델 기록을 유지한다.
            lookup = self.stack.enter_context(mock.patch.object(
                self.registry, "require_local", side_effect=AssertionError("preserve recorded profile")))
            with mock.patch.object(sys, "argv", ["writer", "--chunks", str(chunks), "--log", str(log)]), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(writer.main(), 0)
            updated = json.loads(log.read_text())
            self.assertEqual(updated["probes"], document["probes"])
            self.assertEqual(updated["provenance"]["infra"]["embedding_model"], enc.model)
            lookup.assert_not_called()


class ProbeParameterTests(unittest.TestCase):
    def setUp(self):
        from common.payload_text import first_text_field
        from common.search_evidence import candidate_limit, select_body_evidence
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.network = self.stack.enter_context(mock.patch(
            "urllib.request.urlopen", side_effect=AssertionError("offline test")))
        self.sibling = self.stack.enter_context(mock.patch.object(
            writer, "_sibling_module", side_effect=AssertionError("no sibling imports")))
        source = (HERE / "board_semantic_probe.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                     and n.name in {"search", "run_probes"}]
        self.assertEqual({n.name for n in functions}, {"search", "run_probes"})
        self.qpost = mock.Mock(return_value={"result": {"points": []}})
        self.driver = {
            "sys": sys, "qpost": self.qpost,
            "first_text_field": first_text_field,
            "candidate_limit": candidate_limit, "select_body_evidence": select_body_evidence,
            "local_encoder_for": mock.Mock(return_value=types.SimpleNamespace(
                key="synthetic", model="synthetic", revision="a" * 40)),
            "embed": mock.Mock(return_value=[0.1]),
        }
        exec(compile(ast.Module(body=functions, type_ignores=[]), "isolated_driver", "exec"), self.driver)
        self.params = inspect.signature(self.driver["search"]).parameters
        self.stack.enter_context(mock.patch.object(writer, "_driver_search_params", return_value=self.params))

    def tearDown(self):
        self.network.assert_not_called()
        self.sibling.assert_not_called()

    def resolve(self, rec, names=None, params=None):
        return writer.resolve_search_param(rec, names or writer.PROBE_LIMIT_ARGS,
                                           self.params if params is None else params)

    def test_supported_explicit_top_is_recorded(self):
        value, source = self.resolve({"top": 3})
        self.assertEqual(value, 3)
        self.assertIn("probe spec `top`", source)

    def test_supported_default_comes_from_driver_signature(self):
        value, source = self.resolve({})
        self.assertEqual(value, self.params["top"].default)
        self.assertIn("search(top=)", source)

    def test_unsupported_threshold_is_not_recorded_as_used(self):
        value, source = self.resolve({"score_threshold": 0.9}, writer.PROBE_THRESHOLD_ARGS)
        self.assertIsNone(value)
        self.assertIn("인자를 갖지 않음", source)

    def test_ignored_limit_alias_does_not_override_top_default(self):
        value, source = self.resolve({"limit": 3})
        self.assertEqual(value, self.params["top"].default)
        self.assertIn("search(top=)", source)

    def test_explicit_null_top_remains_explicit(self):
        value, source = self.resolve({"top": None})
        self.assertIsNone(value)
        self.assertIn("probe spec `top`", source)

    def test_unknown_driver_signature_cannot_confirm_explicit_input(self):
        value, source = writer.resolve_search_param({"top": 3}, writer.PROBE_LIMIT_ARGS, None)
        self.assertIsNone(value)
        self.assertIn("시그니처 미해결", source)

    def test_required_parameter_without_input_is_unknown(self):
        params = {"top": inspect.Parameter("top", inspect.Parameter.POSITIONAL_OR_KEYWORD)}
        value, source = self.resolve({}, params=params)
        self.assertIsNone(value)
        self.assertIn("기본값", source)

    def test_unmatched_result_keeps_default_caveat_and_input_unchanged(self):
        result = {"name": "synthetic", "hits": [], "other": "keep"}
        rows, unmatched = writer.build_probe_records([result], [])
        self.assertEqual(unmatched, ["synthetic"])
        self.assertEqual(result, {"name": "synthetic", "hits": [], "other": "keep"})
        self.assertEqual(rows[0]["other"], "keep")
        self.assertEqual(rows[0]["limit"], self.params["top"].default)
        self.assertIn("호출별 지정값 확인 불가", rows[0]["search_params_source"]["limit"])
        self.assertIsNone(rows[0]["score_threshold"])

    def test_recorded_parameters_match_actual_driver_request(self):
        for overrides in [{"top": 3}, {"limit": 2, "score_threshold": 0.9}]:
            with self.subTest(overrides=overrides):
                self.qpost.reset_mock()
                probe = {"name": "synthetic", "collection": "synthetic_chunks",
                         "query": "synthetic query", **overrides}
                with contextlib.redirect_stderr(io.StringIO()):
                    results = self.driver["run_probes"]([probe])
                rows, unmatched = writer.build_probe_records(results, [probe])
                self.assertEqual(unmatched, [])
                request = self.qpost.call_args.args[1]
                self.assertEqual(request["limit"], self.driver["candidate_limit"](rows[0]["limit"]))
                self.assertNotIn("score_threshold", request)
                self.assertIsNone(rows[0]["score_threshold"])
                self.assertEqual(rows[0]["embedding"], {
                    "encoder_key": "synthetic", "model": "synthetic", "revision": "a" * 40})

    def test_invalid_top_fails_before_loading_an_encoder_or_sending_http(self):
        for top in (None, True, 0, -1, 513, 1.5):
            with self.subTest(top=top), self.assertRaisesRegex(ValueError, 'top must be an integer'):
                self.driver['run_probes']([{'name': 'invalid', 'collection': 'ran1_ts_sections',
                                           'query': 'synthetic', 'top': top}])
        self.driver['local_encoder_for'].assert_not_called()
        self.driver['embed'].assert_not_called()
        self.qpost.assert_not_called()

    def test_duplicate_probe_names_are_rejected_before_search_and_when_logging_old_results(self):
        specs = [{"name": "same", "collection": "synthetic_chunks", "query": "same", "top": top}
                 for top in (2, 9)]
        with self.assertRaisesRegex(ValueError, "중복.*same"):
            self.driver["run_probes"](specs)
        self.driver["local_encoder_for"].assert_not_called()
        self.driver["embed"].assert_not_called()
        self.qpost.assert_not_called()
        with contextlib.redirect_stderr(io.StringIO()):
            results = [self.driver["run_probes"]([spec])[0] for spec in specs]
        for requests, responses in ((specs, results), (specs, results[:1]), (specs[:1], results)):
            with self.subTest(requests=requests, responses=responses), \
                    self.assertRaisesRegex(ValueError, "중복.*same"):
                writer.build_probe_records(responses, requests)

    def test_distinct_probe_names_bind_reordered_results_with_multiple_hits(self):
        specs = [{"name": f"p{top}", "collection": "synthetic_chunks", "query": "same", "top": top}
                 for top in (2, 9)]
        self.qpost.return_value = {"result": {"points": [
            {"id": i, "score": .8, "payload": {"text": "body"}} for i in range(3)]}}
        with contextlib.redirect_stderr(io.StringIO()):
            results = self.driver["run_probes"](specs)
        rows, unmatched = writer.build_probe_records(results[::-1], specs)
        self.assertEqual(unmatched, [])
        self.assertEqual([(row["limit"], len(row["hits"])) for row in rows], [(9, 3), (2, 2)])

    def test_tr_latest_and_pinned_search_use_tr_document_identity_for_every_wg(self):
        for wg in (1, 2, 3, 4, 5):
            for release in (None, 'Rel-16'):
                with self.subTest(wg=wg, release=release):
                    self.qpost.return_value = {'result': {'points': [{
                        'id': 17, 'score': .8, 'payload': {'trNumber': '38.901',
                         'text': 'A channel model describes propagation.',
                         'specReleases': ['Rel-16'], 'releaseAware': release is not None}}]}}
                    probe = {'name': 'tr', 'collection': f'ran{wg}_tr_sections',
                             'query': 'channel models', 'spec_filter': '38.901',
                             'release_filter': release}
                    with contextlib.redirect_stderr(io.StringIO()):
                        rows = self.driver['run_probes']([probe])
                    query = self.qpost.call_args.args[1]
                    self.assertIn({'key': 'trNumber', 'match': {'value': '38.901'}},
                                  query['filter']['must'])
                    self.assertEqual(rows[0]['filter'], {'trNumber': '38.901'})
                    self.assertEqual(rows[0]['hits'][0]['spec'], '38.901')
                    if release is None:
                        self.assertEqual(query['filter']['must_not'], [
                            {'key': 'releaseAware', 'match': {'value': True}}])
                        self.assertEqual(rows[0]['release_policy'], 'latest_body')
                    else:
                        self.assertNotIn('must_not', query['filter'])
                        self.assertIn({'key': 'specReleases', 'match': {'value': release}},
                                      query['filter']['must'])
                        self.assertEqual(rows[0]['release_policy'], 'pinned:Rel-16')

    def test_reference_only_hit_is_preserved_on_explicit_request_and_recorded(self):
        stub = 'Example input processing is described in clause 7.4.3.'
        points = [{'id': i, 'score': .9, 'payload': {'text': stub, 'chunkId': f'ref-{i}'}}
                  for i in range(5)]
        points.append({'id': 9, 'score': .8, 'payload': {
            'text': 'A resource block contains twelve subcarriers.', 'chunkId': 'body'}})
        self.qpost.return_value = {'result': {'points': points}}
        probe = {'name': 'stub', 'collection': 'ran1_ts_sections', 'query': 'resource blocks', 'top': 5}
        with contextlib.redirect_stderr(io.StringIO()):
            normal = self.driver['run_probes']([probe])[0]
            explicit = self.driver['run_probes']([{**probe, 'include_references': True}])[0]
        self.assertEqual(normal['hits'][0]['chunkId'], 'body')
        self.assertEqual(normal['hits'][0]['score'], .8)
        self.assertEqual(normal['retrieval_policy'], {'candidate_limit': 40, 'include_references': False})
        self.assertEqual(explicit['hits'][0]['text_head'], stub)
        self.assertEqual(explicit['hits'][0]['reference_targets'], ['7.4.3'])
        self.assertEqual(explicit['hits'][0]['evidence_kind'], 'reference_only')

    def test_empty_results_produce_no_records(self):
        self.assertEqual(writer.build_probe_records([], [{"name": "synthetic", "top": 3}]), ([], []))

    def test_ts_default_excludes_historical_bodies_and_preserves_provenance(self):
        self.qpost.return_value = {'result': {'points': [{
            'id': 17, 'score': 0.5, 'payload': {
                'chunkId': 'synthetic', 'specReleases': ['Rel-19'],
                'isLatest': True, 'releaseAware': False, 'text': 'synthetic'}}]}}
        result = self.driver['search']('ran2_ts_sections', [0.1], spec_filter='38.331')
        query = self.qpost.call_args.args[1]
        self.assertEqual(query['filter']['must_not'], [
            {'key': 'releaseAware', 'match': {'value': True}}])
        self.assertEqual(query['filter']['must'], [
            {'key': 'specNumber', 'match': {'value': '38.331'}}])
        self.assertEqual(result[0]['pointId'], 17)
        self.assertEqual(result[0]['specReleases'], ['Rel-19'])

    def test_reference_excerpt_preserves_its_source_role(self):
        self.qpost.return_value = {'result': {'points': [{
            'id': 18, 'score': 0.5, 'payload': {
                'text': 'See TS 38.331', 'sourceUnitKind': 'reference_excerpt',
                'asn1': {'ieKind': 'SOURCE_REFERENCE'},
                'referenceTargetSpec': '38.331'}}]}}
        hit = self.driver['search']('ran5_ie_descriptions', [0.1])[0]
        self.assertEqual(hit['sourceUnitKind'], 'reference_excerpt')
        self.assertEqual(hit['ieKind'], 'SOURCE_REFERENCE')
        self.assertEqual(hit['referenceTargetSpec'], '38.331')

    def test_pinned_release_is_sent_and_recorded_without_latest_exclusion(self):
        probe = {'name': 'historical', 'collection': 'ran2_ts_sections',
                 'query': 'synthetic', 'release_filter': 'Rel-16', 'spec_filter': '38.331'}
        with contextlib.redirect_stderr(io.StringIO()):
            result = self.driver['run_probes']([probe])
        query = self.qpost.call_args.args[1]
        self.assertIn({'key': 'specReleases', 'match': {'value': 'Rel-16'}},
                      query['filter']['must'])
        self.assertNotIn('must_not', query['filter'])
        self.assertEqual(result[0]['release_policy'], 'pinned:Rel-16')
        self.assertEqual(result[0]['release_filter'], 'Rel-16')

    def test_invalid_or_unsupported_release_fails_before_http(self):
        for collection, release in [('ran2_ts_sections', '19'),
                                    ('ran2_ts_sections', ''),
                                    ('ran2_email_chunks', 'Rel-16'),
                                    ('ran2_ts_sections_p12', 'Rel-16')]:
            with self.subTest(collection=collection, release=release):
                self.qpost.reset_mock()
                with self.assertRaises(ValueError):
                    self.driver['search'](collection, [0.1], release_filter=release)
                self.qpost.assert_not_called()


class AuditInputTests(unittest.TestCase):
    """Writer CLI와 감사 리더 사이의 봉인·조회 이력 계약을 확인한다."""

    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.log = self.root / "retrieval_log.json"
        self.answer = self.root / writer.PRIMARY_ANSWER_NAME
        self.answer.write_bytes(b"draft\r\n")
        self.chunks = self.save("chunks", [{"chunkId": "source-1", "text": "source body"}])
        self.probes = self.save("probes", [{"name": "p1", "hits": [{"chunkId": "other-1"}]}])
        self.sweep = {"spec": "38.999", "sections_enumerated": 3, "candidates_read": ["5.1"]}
        self.hits = [{"chunkId": "other-1", "reason": "본문 회수 실패", "read_chars": 0}]
        self.membership = {
            "tool": "corpus_membership.py", "collections": ["fixture"],
            "results": [{"spec": "38.998", "verdict": "OUT", "collections_searched": 1,
                         "qdrant_hits": [], "disk_dirs": [], "method": "fixture"}]}
        self.stack.enter_context(mock.patch("urllib.request.urlopen", side_effect=AssertionError("no HTTP")))
        self.stack.enter_context(mock.patch.dict(writer._MODULE_CACHE, {"board_semantic_probe": None}))
        self.stack.enter_context(mock.patch.object(writer, "_git_state", return_value={}))
        self.stack.enter_context(mock.patch.object(writer, "_infra", return_value={}))
        self.audit = writer._sibling_module("audit_answer")
        self.assertIsNotNone(self.audit)

    def save(self, name, value):
        path = self.root / (name + ".json")
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        return path

    def read(self):
        return json.loads(self.log.read_text(encoding="utf-8"))

    def snapshot(self):
        return {path.name: path.read_bytes() for path in self.root.iterdir()}

    def run_cli(self, *args):
        argv = ["writer", "--log", str(self.log), *map(str, args)]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()) as stdout, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(writer.main(), 0)
        if "--dry-run" in args:
            return json.loads(stdout.getvalue())

    def assert_rejected(self, *args):
        before = self.snapshot()
        with self.assertRaises(SystemExit):
            self.run_cli(*args)
        self.assertEqual(self.snapshot(), before)

    def test_draft_is_unsealed_even_with_explicit_path_and_web_checks(self):
        receipts = self.save("web", [])
        with mock.patch.object(writer, "build_answer_binding", side_effect=AssertionError("implicit seal")):
            for extra in ((), ("--answer", self.answer, "--web-receipts", receipts)):
                with self.subTest(extra=extra):
                    plan = self.run_cli("--chunks", self.chunks, *extra, "--dry-run")
                    self.assertIsNone(plan["answer_sha256"])
                    self.run_cli("--chunks", self.chunks, *extra)
                    self.assertFalse(set(writer.ANSWER_BINDING_KEYS) & self.read()["provenance"].keys())
                    self.assertTrue(self.audit.check_answer_hand_patch(self.answer, self.read())["unknown"])
                    self.answer.write_bytes(b"revised draft\r\n")

    def test_only_seal_binds_raw_bytes_and_chunk_refresh_keeps_original_binding(self):
        self.run_cli("--chunks", self.chunks)
        self.run_cli("--seal-answer")
        prior = self.read()["provenance"]
        self.assertEqual(prior["answer_sha256"], hashlib.sha256(self.answer.read_bytes()).hexdigest())
        self.assertEqual(prior["answer_ref"], self.answer.name)
        self.assertTrue(prior["answer_sealed_at"])
        self.assertTrue(self.audit.check_answer_hand_patch(self.answer, self.read())["passed"])
        for present in (True, False):
            if not present:
                self.answer.unlink()
            with self.subTest(present=present), \
                    mock.patch.object(writer, "build_answer_binding", side_effect=AssertionError("implicit seal")):
                self.run_cli("--chunks", self.chunks)
                for key in writer.ANSWER_BINDING_KEYS:
                    self.assertEqual(self.read()["provenance"][key], prior[key])

    def test_refresh_uses_the_sealed_sibling_even_when_default_answer_exists(self):
        custom = self.root / "other_answer.md"
        custom.write_bytes(b"final")
        self.run_cli("--chunks", self.chunks)
        self.run_cli("--seal-answer", "--answer", custom)
        prior = self.read()["provenance"]
        update = ("--toc-sweep", self.save("sweep", self.sweep))
        self.run_cli(*update)
        self.run_cli("--chunks", self.chunks)
        self.assertEqual(self.read()["provenance"]["answer_sha256"], prior["answer_sha256"])
        self.assertEqual(self.run_cli("--seal-answer", "--dry-run")["answer_ref"], custom.name)
        custom.write_bytes(b"changed")
        self.assert_rejected(*update)
        custom.unlink()
        self.answer.write_bytes(b"final")
        self.assert_rejected("--seal-answer")
        custom.symlink_to(self.answer)
        self.assert_rejected("--seal-answer")
        self.assertIsNone(writer.resolve_answer_path(
            self.log, None, {**prior, "answer_ref": f"../{self.root.name}/{self.answer.name}"})[0])

    def test_probe_replacement_rechecks_current_event_and_keeps_history(self):
        self.run_cli("--chunks", self.chunks, "--probe-results", self.probes)
        self.run_cli("--seal-answer")
        self.answer.write_bytes(b"second")
        event = {"reason": "retry", "reprobed": ["p1"],
                 "answer_sha256_after": hashlib.sha256(self.answer.read_bytes()).hexdigest()}
        self.run_cli("--regenerations", self.save("events", event))
        p2 = [{"name": "p2", "hits": []}]
        replace = ("--chunks", self.chunks, "--probe-results", self.save("p2", p2))
        self.assert_rejected(*replace)
        # 첫 봉인 전에도 현재 재생성 이력에 필요한 probe를 남긴다.
        original = self.read()
        self.save("retrieval_log", {**original, "provenance": {}})
        self.assert_rejected(*replace)
        # 기존 파일의 probe가 다른 경로로 바뀐 경우도 봉인 전에 재검사한다.
        self.save("retrieval_log", {**original, "probes": p2})
        self.assert_rejected("--seal-answer")
        self.answer.write_bytes(b"third")
        next_event = {**event, "reprobed": ["p2"],
                      "answer_sha256_after": hashlib.sha256(self.answer.read_bytes()).hexdigest()}
        self.run_cli(*replace, "--regenerations", self.save("events", next_event))
        self.run_cli("--seal-answer")
        self.assertEqual(self.read()["regenerations"], [event, next_event])

    def test_first_seal_and_refresh_require_the_latest_regeneration(self):
        self.run_cli("--chunks", self.chunks, "--probe-results", self.probes)
        first = {"reason": "retry", "reprobed": ["p1"],
                 "answer_sha256_after": hashlib.sha256(self.answer.read_bytes()).hexdigest()}
        self.run_cli("--regenerations", self.save("events", first))
        self.answer.write_bytes(b"second")
        second = {**first, "answer_sha256_after": hashlib.sha256(self.answer.read_bytes()).hexdigest()}
        self.run_cli("--regenerations", self.save("events", second))
        sweep = self.save("sweep", self.sweep)
        for changed in (b"unexpected", b"draft\r\n"):
            with self.subTest(answer=changed):
                self.answer.write_bytes(changed)
                self.assert_rejected("--seal-answer", "--dry-run")
                self.assert_rejected("--seal-answer")
                self.assert_rejected("--chunks", self.chunks)
                self.assert_rejected("--toc-sweep", sweep)
                self.assertTrue(self.audit.check_answer_hand_patch(self.answer, self.read())["unknown"])
        self.answer.write_bytes(b"second")
        self.run_cli("--seal-answer")
        self.assertEqual(self.read()["provenance"]["answer_sha256"], second["answer_sha256_after"])
        self.answer.write_bytes(b"draft\r\n")
        self.assert_rejected("--seal-answer")
        self.assertFalse(self.audit.check_answer_hand_patch(self.answer, self.read())["passed"])
        self.run_cli("--regenerations", self.save("events", first))
        self.run_cli("--seal-answer")
        self.assertEqual(self.read()["regenerations"], [first, second, first])

    def test_first_seal_checks_reprobed_names_on_the_latest_event_only(self):
        self.run_cli("--chunks", self.chunks, "--probe-results", self.probes)
        original = self.read()
        event = {"reason": "retry", "reprobed": ["p1"],
                 "answer_sha256_after": hashlib.sha256(self.answer.read_bytes()).hexdigest()}
        for changed in ({"reprobed": ["p2"]}, {"reprobed": []}, {"reason": " "}):
            with self.subTest(changed=changed):
                self.save("retrieval_log", {**original, "regenerations": [event, {**event, **changed}]})
                self.assert_rejected("--seal-answer")
        self.save("retrieval_log", {**original, "regenerations": [{**event, "reprobed": ["p2"]}, event]})
        self.run_cli("--seal-answer")
        self.assertTrue(self.audit.check_answer_hand_patch(self.answer, self.read())["passed"])

    def test_duplicate_probe_specs_leave_log_and_body_untouched(self):
        self.run_cli("--chunks", self.chunks)
        specs = self.save("specs", [{"name": "p1", "top": top} for top in (2, 9)])
        self.assert_rejected("--chunks", self.chunks, "--probes", specs, "--probe-results", self.probes)

    def test_new_regenerations_supersede_legacy_records_and_retries_are_idempotent(self):
        self.run_cli("--chunks", self.chunks, "--probe-results", self.probes)
        log = self.read()
        old = {"reason": "retry", "reprobed": ["p1"],
               "answer_sha256": hashlib.sha256(self.answer.read_bytes()).hexdigest()}
        log["provenance"]["regeneration_records"] = [old]
        self.save("retrieval_log", log)
        self.answer.write_bytes(b"new")
        self.assert_rejected("--seal-answer")
        digest = hashlib.sha256(self.answer.read_bytes()).hexdigest()
        events = [{"reason": reason, "reprobed": ["p1"], "answer_sha256_after": digest}
                  for reason in ("first check", "second check")]
        for _ in range(2):
            self.run_cli("--regenerations", self.save("events", events))
        self.assertEqual(self.read()["regenerations"], events)
        self.run_cli("--seal-answer")
        self.answer.write_bytes(b"draft\r\n")
        self.assert_rejected("--seal-answer")
        self.assertFalse(self.audit.check_answer_hand_patch(self.answer, self.read())["passed"])

    def test_existing_seal_remains_valid_with_unrelated_older_regeneration(self):
        self.run_cli("--chunks", self.chunks, "--probe-results", self.probes)
        self.run_cli("--seal-answer")
        original = self.read()
        prior = {"reason": "retry", "reprobed": ["older"], "answer_sha256_after": "a" * 64}
        self.save("retrieval_log", {**original, "regenerations": [prior]})
        self.run_cli("--chunks", self.chunks)
        self.run_cli("--seal-answer")
        self.assertEqual(self.read()["provenance"]["answer_sha256"], original["provenance"]["answer_sha256"])
        self.assertTrue(self.audit.check_answer_hand_patch(self.answer, self.read())["passed"])

    def test_regeneration_requires_actual_hash_reason_and_logged_probe_before_reseal(self):
        self.run_cli("--chunks", self.chunks, "--probe-results", self.probes)
        self.run_cli("--seal-answer")
        before = self.read()["provenance"]
        self.answer.write_bytes(b"regenerated\r\n")
        self.assert_rejected("--chunks", self.chunks)
        self.assert_rejected("--seal-answer")
        self.assertFalse(self.audit.check_answer_hand_patch(self.answer, self.read())["passed"])
        event = {"reason": "probe 재실행", "reprobed": ["p1"],
                 "answer_sha256_after": hashlib.sha256(self.answer.read_bytes()).hexdigest()}
        for wrong in ({"reason": " "}, {"reprobed": []}, {"reprobed": ["unrecorded"]},
                      {"answer_sha256_after": "a" * 64}, {"answer_sha256": "b" * 64}):
            with self.subTest(wrong=wrong):
                self.assert_rejected("--regenerations", self.save("events", [{**event, **wrong}]))
        events = self.save("events", {"regenerations": [event]})
        self.run_cli("--regenerations", events)
        self.assertEqual(self.read()["provenance"], before)
        self.run_cli("--regenerations", events)
        self.assertEqual(self.read()["regenerations"], [event])
        self.run_cli("--seal-answer")
        self.assertEqual(self.read()["provenance"]["answer_sha256"], event["answer_sha256_after"])
        self.answer.write_bytes(b"next generation\n")
        second = {**event, "answer_sha256_after": hashlib.sha256(self.answer.read_bytes()).hexdigest()}
        self.run_cli("--chunks", self.chunks, "--regenerations", self.save("events", second))
        self.assertEqual(self.read()["regenerations"], [event, second])
        self.assertEqual(self.read()["provenance"]["answer_sha256"], event["answer_sha256_after"])
        self.run_cli("--seal-answer")
        self.assertEqual(self.read()["provenance"]["answer_sha256"], second["answer_sha256_after"])

    def test_real_audit_consumes_inputs_and_metadata_only_update_preserves_body_and_provenance(self):
        self.run_cli("--chunks", self.chunks, "--probe-results", self.probes,
                     "--toc-sweep", self.save("sweep", [self.sweep]),
                     "--hit-dispositions", self.save("hits", {"hit_dispositions": self.hits}),
                     "--corpus-membership-receipts", self.save("membership", self.membership))
        document = self.read()
        self.assertTrue(self.audit.check_rule_30_clause_absence_toc_sweep(
            "TS 38.999 has no explicit clause for the operation.", document)["passed"])
        self.assertEqual(self.audit._collect_hit_dispositions(document), ({"other-1"}, set()))
        self.assertTrue(self.audit.check_rule_33_hit_disposition("", document)["passed"])
        self.assertEqual(document["corpus_membership_receipts"], self.membership)
        self.assertEqual(self.audit._membership_verdicts(document["corpus_membership_receipts"]),
                         {"38.998": "OUT"})
        # 열람 진술이 없는 사유만 기록하면 실제 rank-1 검사가 이를 거부해야 한다.
        reasons = {"other-1": "열람 대상 제외"}
        path = self.save("hits", reasons)
        before = self.snapshot()
        plan = self.run_cli("--hit-dispositions", path, "--dry-run")
        self.assertEqual(plan["audit_inputs"], ["hit_dispositions"])
        self.assertEqual(self.snapshot(), before)
        self.run_cli("--hit-dispositions", path)
        self.assertEqual(self.read(), {**document, "hit_dispositions": reasons})
        self.assertEqual(self.snapshot().keys(), before.keys())
        self.assertFalse(self.audit.check_rule_33_hit_disposition("", self.read())["passed"])

    def test_audit_inputs_cannot_supply_other_rules_evidence(self):
        self.run_cli("--chunks", self.chunks, "--probe-results", self.probes)
        hidden = {"toc_sweep": self.sweep}
        event = {"reason": "retry", "reprobed": ["p1"],
                 "answer_sha256_after": hashlib.sha256(self.answer.read_bytes()).hexdigest()}
        hit = {"collection": "fixture", "field": "specNumber", "sample_chunkId": "other-1"}
        result = {**self.membership["results"][0], "verdict": "IN", "qdrant_hits": [hit]}
        for option, payload in (
                ("--toc-sweep", {**self.sweep, "hits": [{"chunkId": "other-1", "text": "foo"}]}),
                ("--hit-dispositions", [{**self.hits[0], **hidden}]),
                ("--hit-dispositions", {"note": hidden, "records": self.hits}),
                ("--regenerations", {**event, **hidden}),
                ("--corpus-membership-receipts", [{**result, "method": hidden}]),
                ("--corpus-membership-receipts", [{**result, "qdrant_hits": [{**hit, **hidden}]}])):
            with self.subTest(option=option, payload=payload):
                self.assert_rejected(option, self.save("bad", payload))
        self.run_cli("--corpus-membership-receipts", self.save("membership", [result]))
        self.assertEqual(self.read()["corpus_membership_receipts"]["results"], [result])
        self.assertFalse(self.audit.check_rule_33_hit_disposition("", self.read())["passed"])

    def test_invalid_inputs_reject_entire_batch_before_writing_any_file(self):
        self.run_cli("--chunks", self.chunks)
        valid = self.save("valid", self.hits)
        sweep = self.save("sweep", self.sweep)
        for option, payload in (
                ("--toc-sweep", [{**self.sweep, "sections_enumerated": True}]),
                ("--toc-sweep", {**self.sweep, "candidates_read": []}),
                ("--toc-sweep", {"provenance": {"answer_sha256": "a" * 64}}),
                ("--hit-dispositions", [{"chunkId": "x"}]),
                ("--hit-dispositions", {"reason": "missing ID"}),
                ("--hit-dispositions", {"x": {"chunkId": "y", "reason": "different ID"}}),
                ("--hit-dispositions", [{**self.hits[0], "read_chars": -1}]),
                ("--corpus-membership-receipts", []),
                ("--corpus-membership-receipts", [{"spec": "38.998", "verdict": "maybe"}]),
                ("--corpus-membership-receipts", {**self.membership, "collections": []})):
            with self.subTest(option=option, payload=payload):
                other = ("--toc-sweep", sweep) if option == "--hit-dispositions" else ("--hit-dispositions", valid)
                self.assert_rejected("--chunks", self.chunks, *other, option, self.save("bad", payload))
        for malformed in ('{"id": 1, "id": 2}', '[NaN]', '[1e400]', '{'):
            path = self.root / "bad.json"
            path.write_text(malformed, encoding="utf-8")
            self.assert_rejected("--hit-dispositions", valid, "--toc-sweep", path)

    def test_metadata_only_requires_existing_log_and_separate_operation(self):
        args = ("--toc-sweep", self.save("sweep", self.sweep))
        self.assert_rejected(*args)
        self.run_cli("--chunks", self.chunks)
        self.assert_rejected(*args, "--seal-answer")
        self.assert_rejected(*args, "--reference-receipt", "/history", self.chunks, "")
        self.assert_rejected(*args, *args)
        self.assert_rejected("--toc-sweep", self.log)
        self.assert_rejected("--chunks", self.chunks, "--seal-answer")

    def test_metadata_publication_failure_keeps_original_seal_and_sidecar(self):
        self.run_cli("--chunks", self.chunks)
        self.run_cli("--seal-answer")
        hits = self.save("hits", {"note": "fixture", "records": self.hits})
        before = self.snapshot()
        with mock.patch.object(writer.os, "replace", side_effect=OSError("replace failed")), \
                self.assertRaisesRegex(OSError, "replace failed"):
            self.run_cli("--hit-dispositions", hits)
        self.assertEqual(self.snapshot(), before)
        self.run_cli("--hit-dispositions", hits)
        self.assertEqual(self.audit._collect_hit_dispositions(self.read()), ({"other-1"}, set()))
        self.assertEqual(self.read()["provenance"], json.loads(before[self.log.name])["provenance"])


class ReceiptReferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.log = self.root / "retrieval_log.json"
        self.receipt = self.root / "receipt.json"
        self.payload = {"stage/a": {"~state": [{"name": "check", "exit_code": 1}]}}
        self.document = {"provenance": {"answer_sha256": "a" * 64},
                         "before": [self.payload], "after": self.payload["stage/a"]["~state"]}
        self.write(self.receipt, self.payload)
        self.write(self.log, self.document)
        self.before = self.log.read_bytes()
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(writer, "PROJECT_ROOT", self.root))
        self.stack.enter_context(mock.patch.object(writer, "_sibling_module",
                                                  side_effect=AssertionError("no model/audit import")))
        self.stack.enter_context(mock.patch.object(writer.subprocess, "run",
                                                  side_effect=AssertionError("no subprocess")))

    @staticmethod
    def write(path, value):
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def run_cli(self, selections, *extra):
        argv = ["writer", "--log", str(self.log), *extra]
        for selection in selections:
            argv.extend(["--reference-receipt", *map(str, selection)])
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            return writer.main()

    def test_actual_cli_references_existing_failure_and_roundtrips_all_values(self):
        raw = self.receipt.read_bytes()
        self.assertEqual(self.run_cli([
            ("/before/0", self.receipt, ""),
            ("/after", self.receipt, "/stage~1a/~0state")]), 0)
        stored = json.loads(self.log.read_text())
        ref = stored["before"][0]["execution_receipt_reference"]
        self.assertEqual(ref, {"path": "receipt.json", "bytes": len(raw),
                               "sha256": hashlib.sha256(raw).hexdigest(), "json_pointer": ""})
        restored = json.loads(self.log.read_text())
        restored["before"][0] = json.loads((self.root / ref["path"]).read_text())
        restored["after"] = restored["before"][0]["stage/a"]["~state"]
        self.assertEqual((json.dumps(restored, ensure_ascii=False, indent=2) + "\n").encode(), self.before)
        self.assertEqual(self.receipt.read_bytes(), raw)
        self.assertEqual(stored["provenance"], self.document["provenance"])
        self.assertEqual(set(self.root.iterdir()), {self.log, self.receipt})

    def test_dry_run_creates_no_files_and_preserves_all_bytes(self):
        self.assertEqual(self.run_cli([("/before/0", self.receipt, "")], "--dry-run"), 0)
        self.assertEqual(self.log.read_bytes(), self.before)
        self.assertEqual(set(self.root.iterdir()), {self.log, self.receipt})

    def test_failed_batch_does_not_partially_write(self):
        with self.assertRaises(SystemExit) as caught:
            self.run_cli([("/before/0", self.receipt, ""), ("/after", self.receipt, "")])
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(self.log.read_bytes(), self.before)
        self.assertEqual(set(self.root.iterdir()), {self.log, self.receipt})

    def test_active_inputs_invalid_pointers_and_overlapping_targets_are_rejected(self):
        selections = [
            [("/provenance", self.receipt, "")], [("", self.receipt, "")],
            [("/before/00", self.receipt, "")], [("/before/-", self.receipt, "")],
            [("/before/0", self.receipt, "/stage~2a")],
            [("/before/0", self.receipt, "stage/a")],
            [("/before/0", self.receipt, ""), ("/before/0", self.receipt, "")],
            [("/before/0", self.receipt, ""), ("/before/0/stage~1a", self.receipt, "/stage~1a")],
        ]
        for selection in selections:
            with self.subTest(selection=selection), self.assertRaises(SystemExit) as caught:
                self.run_cli(selection)
            self.assertEqual(caught.exception.code, 2)
            self.assertEqual(self.log.read_bytes(), self.before)

    def test_json_type_malformed_and_nonfinite_sources_fail_closed(self):
        for raw in (b'{"same":1,"same":1}', b'{"value":NaN}', b'{"value":1e400}',
                    b'null', b'[]', b'{', b'\xff'):
            self.receipt.write_bytes(raw)
            with self.subTest(raw=raw), self.assertRaises(SystemExit) as caught:
                self.run_cli([("/before/0", self.receipt, "")])
            self.assertEqual(caught.exception.code, 2)
            self.assertEqual(self.log.read_bytes(), self.before)
        self.write(self.log, {"history": True})
        before = self.log.read_bytes()
        self.write(self.receipt, 1)
        with self.assertRaises(SystemExit):
            self.run_cli([("/history", self.receipt, "")])
        self.assertEqual(self.log.read_bytes(), before)

    def test_symlink_hardlink_self_and_outside_sources_are_rejected(self):
        import os
        link = self.root / "link.json"
        link.symlink_to(self.receipt)
        alias = self.root / "alias.json"
        os.link(self.log, alias)
        with tempfile.TemporaryDirectory() as outside:
            external = Path(outside) / "receipt.json"
            self.write(external, self.payload)
            for source in (link, alias, self.log, external):
                with self.subTest(source=source), self.assertRaises(SystemExit):
                    self.run_cli([("/before/0", source, "")])
                self.assertEqual(self.log.read_bytes(), self.before)

    def test_concurrent_receipt_change_aborts_atomic_replacement_without_residue(self):
        original = writer.os.chmod
        def change_source(*args, **kwargs):
            original(*args, **kwargs)
            self.write(self.receipt, {"changed": True})
        with mock.patch.object(writer.os, "chmod", side_effect=change_source), self.assertRaises(SystemExit):
            self.run_cli([("/before/0", self.receipt, "")])
        self.assertEqual(self.log.read_bytes(), self.before)
        self.assertEqual(set(self.root.iterdir()), {self.log, self.receipt})

    def test_source_change_between_two_selections_rejects_stale_reference(self):
        actual_read = Path.read_bytes
        reads = []
        def change_on_second_read(path):
            if path.resolve() == self.receipt:
                reads.append(path)
                if len(reads) == 2:
                    self.write(self.receipt, {**self.payload, "extra": 0})
            return actual_read(path)
        with mock.patch.object(Path, "read_bytes", change_on_second_read), self.assertRaises(SystemExit):
            self.run_cli([("/before/0", self.receipt, ""),
                          ("/after", self.receipt, "/stage~1a/~0state")])
        self.assertEqual(self.log.read_bytes(), self.before)
        self.assertEqual(set(self.root.iterdir()), {self.log, self.receipt})

    def test_every_protected_input_remains_inline(self):
        for key in ("schema_version", "provenance", "full_chunk_reads", "grounding_fullbody",
                    "probes", "web_verification", "web_verification_declared", "independent_reviews",
                    "human_full_body_consumption", "regenerations", "regeneration", "regenerated",
                    "regeneration_records", "v3_catalog_enum", "_deliberation_context", "new_audit_input"):
            self.write(self.log, {key: self.payload})
            before = self.log.read_bytes()
            with self.subTest(key=key), self.assertRaises(SystemExit):
                self.run_cli([("/" + key, self.receipt, "")])
            self.assertEqual(self.log.read_bytes(), before)

    def test_reference_mode_refuses_simultaneous_answer_sealing(self):
        with self.assertRaises(SystemExit) as caught:
            self.run_cli([("/before/0", self.receipt, "")], "--seal-answer")
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(self.log.read_bytes(), self.before)

    def test_failed_atomic_replace_preserves_original_and_removes_temporary(self):
        with mock.patch.object(writer.os, "replace", side_effect=OSError("synthetic failure")), \
                self.assertRaises(SystemExit):
            self.run_cli([("/before/0", self.receipt, "")])
        self.assertEqual(self.log.read_bytes(), self.before)
        self.assertEqual(set(self.root.iterdir()), {self.log, self.receipt})

    def test_reference_fsync_failure_preserves_original_and_allows_retry(self):
        for error in (OSError, KeyboardInterrupt):
            with self.subTest(error=error.__name__), \
                    mock.patch.object(writer.os, "fsync", side_effect=error("synthetic fsync failure")), \
                    self.assertRaises(SystemExit if error is OSError else error) as caught:
                self.run_cli([("/before/0", self.receipt, "")])
            if error is OSError:
                self.assertEqual(caught.exception.code, 2)
            self.assertEqual(self.log.read_bytes(), self.before)
            self.assertEqual(set(self.root.iterdir()), {self.log, self.receipt})
        self.assertEqual(self.run_cli([("/before/0", self.receipt, "")]), 0)


class BodyPublicationTests(unittest.TestCase):
    """운영 main의 실패 시 기존 JSON과 본문 해시가 보존되는지 검사한다."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="spectra-body-publication-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.log = self.root / "retrieval_log.json"
        self.old_sidecar = self.root / "retrieval_log_bodies.jsonl"
        self.old_sidecar.write_bytes(b"previous source evidence\n")
        self.document = {"schema_version": 2, "full_chunk_reads": {
            "bodies_ref": self.old_sidecar.name,
            "bodies_sha256": hashlib.sha256(self.old_sidecar.read_bytes()).hexdigest()}}
        self.log.write_text(json.dumps(self.document) + "\n")
        self.log.chmod(0o640)
        self.chunks = self.root / "chunks.json"
        self.chunks.write_text(json.dumps([
            {"chunkId": "fixture", "collection": "fixture_chunks", "text": "새 본문\n"}]))
        self.before = self.snapshot()
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(writer, "_reader_contract", return_value=(2, "_bodies.jsonl")))
        self.stack.enter_context(mock.patch.object(writer, "_sibling_module",
                                                   side_effect=AssertionError("no sibling import")))
        self.stack.enter_context(mock.patch.object(writer, "build_provenance", return_value={"fixture": True}))
        self.stack.enter_context(mock.patch.object(writer, "build_answer_binding", return_value={
            "answer_sha256": None, "answer_ref": None, "answer_binding_note": "fixture"}))
        self.stack.enter_context(mock.patch("urllib.request.urlopen", side_effect=AssertionError("no HTTP")))

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.root.iterdir() if p.is_file()}

    def run_cli(self, *extra):
        with mock.patch.object(sys, "argv", ["writer", "--log", str(self.log),
                                             "--chunks", str(self.chunks), *extra]), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return writer.main()

    def test_success_preserves_previous_generation_and_publishes_matching_body_hash(self):
        self.assertEqual(self.run_cli(), 0)
        document = json.loads(self.log.read_text())
        block = document["full_chunk_reads"]
        sidecar = self.root / block["bodies_ref"]
        self.assertNotEqual(sidecar, self.old_sidecar)
        self.assertTrue(sidecar.name.endswith("_bodies.jsonl"))
        self.assertEqual(hashlib.sha256(sidecar.read_bytes()).hexdigest(), block["bodies_sha256"])
        self.assertEqual(json.loads(sidecar.read_text())["verbatim"], "새 본문\n")
        self.assertEqual(self.old_sidecar.read_bytes(), self.before[self.old_sidecar.name])
        self.assertEqual(self.log.stat().st_mode & 0o777, 0o640)

    def test_metadata_and_serialization_fail_before_any_body_write(self):
        for failure in (OSError("metadata failure"), {"bad": object()}, {"bad": float("nan")}):
            with self.subTest(failure=type(failure).__name__):
                replacement = ({"side_effect": failure} if isinstance(failure, Exception)
                               else {"return_value": failure})
                with mock.patch.object(writer, "build_provenance", **replacement), \
                        self.assertRaises((OSError, TypeError, ValueError)):
                    self.run_cli()
                self.assertEqual(self.snapshot(), self.before)

    def test_sidecar_and_log_fsync_failure_leave_original_pair_and_no_temporary(self):
        from common import atomic_io
        for which in (1, 2):
            calls = []
            def fsync(fd):
                calls.append(fd)
                if len(calls) == which:
                    raise OSError("synthetic disk failure")
            with self.subTest(stage=which), mock.patch.object(atomic_io.os, "fsync", side_effect=fsync), \
                    self.assertRaises(OSError):
                self.run_cli()
            self.assertEqual(self.snapshot(), self.before)

    def test_failed_log_replace_preserves_pair_and_cleans_only_new_body(self):
        original = writer.os.replace
        def replace(source, target):
            if Path(target) == self.log:
                raise OSError("synthetic log replacement failure")
            return original(source, target)
        with mock.patch.object(writer.os, "replace", side_effect=replace), self.assertRaises(OSError):
            self.run_cli()
        self.assertEqual(self.snapshot(), self.before)

    def test_post_replace_errors_preserve_published_pair_and_allow_retry(self):
        original = writer.os.replace
        for stage in ("sidecar", "log"):
            for error in (OSError, KeyboardInterrupt):
                before = self.snapshot()
                fired = []
                def replace(source, target):
                    result = original(source, target)
                    matches = ((stage == "log" and Path(target) == self.log)
                               or (stage == "sidecar" and str(target).endswith("_bodies.jsonl")))
                    if matches and not fired:
                        fired.append(True)
                        raise error("synthetic error after successful replacement")
                    return result
                with self.subTest(stage=stage, error=error.__name__), \
                        mock.patch.object(writer.os, "replace", side_effect=replace), \
                        self.assertRaises(error):
                    self.run_cli()
                self.assertEqual(fired, [True])
                if stage == "sidecar":
                    self.assertEqual(self.snapshot(), before)
                document = json.loads(self.log.read_text())
                block = document["full_chunk_reads"]
                body = self.root / block["bodies_ref"]
                self.assertTrue(body.is_file())
                self.assertEqual(hashlib.sha256(body.read_bytes()).hexdigest(), block["bodies_sha256"])
                self.assertFalse(list(self.root.glob(".*.tmp")))
                self.assertEqual(self.run_cli(), 0)
                block = json.loads(self.log.read_text())["full_chunk_reads"]
                self.assertEqual(hashlib.sha256((self.root / block["bodies_ref"]).read_bytes()).hexdigest(),
                                 block["bodies_sha256"])

    def test_unreadable_commit_state_preserves_body_for_recovery(self):
        original = writer.write_text_atomic
        for state_error in (OSError("unreadable log"), ValueError("invalid log")):
            previous = json.loads(self.log.read_text())
            def write(path, payload):
                original(path, payload)
                if Path(path) == self.log:
                    raise OSError("synthetic error after publication")
            with self.subTest(state_error=type(state_error).__name__), \
                    mock.patch.object(writer, "write_text_atomic", side_effect=write), \
                    mock.patch.object(writer, "_load_existing", side_effect=[previous, state_error]), \
                    self.assertRaises(OSError):
                self.run_cli()
            block = json.loads(self.log.read_text())["full_chunk_reads"]
            self.assertEqual(hashlib.sha256((self.root / block["bodies_ref"]).read_bytes()).hexdigest(),
                             block["bodies_sha256"])
            self.assertEqual(self.run_cli(), 0)

    def test_dry_run_writes_nothing(self):
        self.assertEqual(self.run_cli("--dry-run"), 0)
        self.assertEqual(self.snapshot(), self.before)

    def test_structured_or_numeric_observation_cannot_replace_a_real_body(self):
        observations = [
            {"chunkId": "fixture", "text": {str(i): i for i in range(30)}},
            {"chunkId": "fixture", "text": "real body"},
            {"chunkId": "fixture", "text": 42},
            {"chunkId": "fixture", "text": ["metadata"] * 30},
        ]
        self.chunks.write_text(json.dumps(observations))
        best = writer.load_chunks([self.chunks])
        self.assertEqual(best["fixture"]["text"], "real body")

    def test_collection_collision_rejects_before_write_and_allows_corrected_retry(self):
        observations = [
            {"chunkId": "fixture", "collection": "one", "text": "body"},
            {"chunkId": "fixture", "collection": "two", "text": "longer body"},
        ]
        self.chunks.write_text(json.dumps(observations))
        before = self.snapshot()
        with self.assertRaisesRegex(SystemExit, "different collections"):
            self.run_cli()
        self.assertEqual(self.snapshot(), before)
        observations[1]["collection"] = "one"
        self.chunks.write_text(json.dumps(observations))
        self.assertEqual(self.run_cli(), 0)
        block = json.loads(self.log.read_text())["full_chunk_reads"]
        self.assertEqual((block["n_records"], block["n_bodies"]), (1, 1))
        self.assertEqual(json.loads((self.root / block["bodies_ref"]).read_text())["verbatim"], "longer body")


class GitProvenanceTests(unittest.TestCase):
    def test_failed_git_status_is_unknown_and_healthy_retry_is_measured(self):
        outcomes = [OSError("missing executable"), writer.subprocess.TimeoutExpired("git", 20),
                    types.SimpleNamespace(stdout="", returncode=128)]
        for outcome in outcomes:
            replacement = {"side_effect": outcome} if isinstance(outcome, Exception) else {"return_value": outcome}
            with self.subTest(outcome=type(outcome).__name__), \
                    mock.patch.object(writer.subprocess, "run", **replacement):
                self.assertEqual(writer._git_state(), {"commit": None, "dirty": None})
        for status in ("", " M fixture.py\n"):
            with mock.patch.object(writer.subprocess, "run", side_effect=[
                    types.SimpleNamespace(stdout="abc123\n", returncode=0),
                    types.SimpleNamespace(stdout=status, returncode=0)]):
                self.assertEqual(writer._git_state(), {"commit": "abc123", "dirty": bool(status)})


if __name__ == "__main__":
    unittest.main(verbosity=2)
