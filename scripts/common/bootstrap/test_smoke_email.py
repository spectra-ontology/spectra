#!/usr/bin/env python3
"""Exercise bounded mail identity, transfer limits and honest coverage labels.

Spec: docs/common/process/internal_install_guide.md (bounded adoption checks).
Cycle: explicit source profile → original processors → measured phase evidence.
These fixtures make no network, model or database calls.
"""
import importlib.util
import json
from pathlib import Path
import tempfile
import types
import unittest
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('bounded_email_smoke', HERE / 'smoke_email.py')
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)


def profile():
    return {'email': {'wg': 'RAN1', 'messages': [{
        'archive_code': '2602D', 'msg_id': 'fixture.2602D',
        'detail_url': 'https://list.etsi.org/scripts/wa.exe?A2=3GPP_TSG_RAN_WG1;fixture.2602D&S=',
        'body_url': 'https://list.etsi.org/scripts/wa.exe?A3=ind2602D&L=3GPP_TSG_RAN_WG1&P=1',
        'canonical_sha256': '1' * 64}]}}


class EmailSmokeTests(unittest.TestCase):
    def test_plan_keeps_production_order_and_does_not_run_a_processor(self):
        with patch.object(smoke, 'load', side_effect=AssertionError('processor must remain idle')):
            self.assertEqual([step['id'] for step in smoke.plan(profile())], list(smoke.STEPS))

    def test_rejects_crawl_urls_foreign_list_traversal_and_unbounded_messages(self):
        changes = [
            ('detail_url', 'https://list.etsi.org/scripts/wa.exe?A0=3GPP_TSG_RAN_WG1'),
            ('detail_url', 'https://list.etsi.org.evil.invalid/scripts/wa.exe?A2=3GPP_TSG_RAN_WG1;fixture.2602D'),
            ('detail_url', 'https://list.etsi.org/scripts/wa.exe?A2=3GPP_TSG_RAN_WG2;fixture.2602D'),
            ('body_url', 'https://list.etsi.org/scripts/wa.exe?A3=ind2602D&L=3GPP_TSG_RAN_WG2'),
            ('msg_id', '../fixture.2602D'), ('canonical_sha256', 'not-a-sha'),
        ]
        for field, value in changes:
            candidate = profile()
            candidate['email']['messages'][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(smoke.Refused):
                smoke.validate_profile(candidate)
        candidate = profile()
        candidate['email']['messages'] *= 4
        with self.assertRaises(smoke.Refused):
            smoke.validate_profile(candidate)

    def test_content_pin_ignores_session_metadata_and_binds_actual_body(self):
        row = {'wg': 'RAN1', 'body_plain': 'public body\r\nnext', 'subject': 'Synthetic fixture'}
        changed = {**row, 'body_plain': 'public body\nnext', 'crawled_at': 'later',
                   'parts': [{'session': 'volatile'}]}
        self.assertEqual(smoke.semantic_digest(row), smoke.semantic_digest(changed))
        self.assertNotEqual(smoke.semantic_digest(row), smoke.semantic_digest({**changed, 'body_plain': 'changed'}))

    def test_actual_reference_guard_requires_contact_and_its_source_date(self):
        root = HERE.parents[2]
        guard = smoke.load(root, smoke.EMAIL / 'common/phase-1/email_kg_input.py',
                           'bounded_original_email_reference_guard')
        rows = smoke.load(root, smoke.EMAIL / 'common/phase-1/email_kg_rows.py',
                          'bounded_original_email_reference_rows')
        value = {'thread_key': 'synthetic-thread', 'latest_date': '2023-11-15T09:00:00+00:00',
                 'spec_anchors': ['38.211'], 'messages': [{
                     'msg_id': 'synthetic.2311C', 'sender_raw': 'Synthetic Sender <masked>',
                     'date_parsed': '2023-11-15T09:00:00+00:00'}]}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'threads.jsonl'
            path.write_text(json.dumps(value) + '\n')
            identity = lambda thread, message: thread + '#' + message
            summary = guard.validate_input(path, identity, rows.participant_key)
            guard.validate_references(summary, {'38.211'}, {'synthetic sender': ['contact-fixture']})
            with self.assertRaisesRegex(ValueError, 'Contact'):
                guard.validate_references(summary, {'38.211'}, {'other synthetic sender': ['contact-other']})
            del value['messages'][0]['date_parsed']
            path.write_text(json.dumps(value) + '\n')
            undated = guard.validate_input(path, identity, rows.participant_key)
            with self.assertRaisesRegex(ValueError, 'date_parsed'):
                guard.validate_references(undated, {'38.211'}, {'synthetic sender': ['contact-fixture']})

    def test_e0_flat_common_is_scoped_when_runner_common_package_is_already_loaded(self):
        package = types.ModuleType('common')
        package.__path__ = ['/fixture/package']
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / smoke.EMAIL / 'common/phase-0/common.py'
            path.parent.mkdir(parents=True)
            path.write_text('WG_LIST_NAMES = {"RAN1": "3GPP_TSG_RAN_WG1"}\n')
            original_path = sys.path[:]
            with patch.dict(sys.modules, {'common': package}):
                with smoke.phase0_imports(root):
                    from common import WG_LIST_NAMES
                    self.assertEqual(WG_LIST_NAMES['RAN1'], '3GPP_TSG_RAN_WG1')
                    self.assertIsNot(sys.modules['common'], package)
                self.assertIs(sys.modules['common'], package)
            self.assertEqual(sys.path, original_path)

    @patch.dict('os.environ', SPECTRA_HTTP_USER_AGENT='SPECTRA/1.0 (approved)')
    def test_transfer_checks_observed_bytes_without_trusting_content_length(self):
        class Response:
            status_code, headers, encoding = 200, {}, 'utf-8'
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                pass
            def iter_content(self, **_kwargs):
                yield b'a' * smoke.MAX_RESPONSE_BYTES
                yield b'x'
        get = unittest.mock.Mock(return_value=Response())
        with self.assertRaisesRegex(smoke.Refused, 'observed byte budget'):
            smoke.bounded_fetch(profile()['email']['messages'][0]['detail_url'], get=get)
        self.assertEqual(get.call_args.kwargs['headers'], {'User-Agent': 'SPECTRA/1.0 (approved)'})
        self.assertIs(get.call_args.kwargs['allow_redirects'], False)
        self.assertIsNot(get.call_args.kwargs.get('verify'), False)

    def test_raw_source_fence_rejects_extra_message_changed_body_and_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            rows = smoke.validate_profile(profile())
            row = rows[0]
            value = {'wg': 'RAN1', 'archive_code': row['archive_code'], 'msg_id': row['msg_id'],
                     'body_plain': 'Fixture body', 'fetch_status': 'ok'}
            row['canonical_sha256'] = smoke.semantic_digest(value)
            source = root / smoke.DATA / 'source/messages' / row['archive_code'] / (row['msg_id'] + '.json')
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps(value))
            self.assertEqual(len(smoke.raw_records(root, rows)), 1)
            extra = source.with_name('unselected.json')
            extra.write_text('{}')
            with self.assertRaisesRegex(smoke.Refused, 'exactly the selected'):
                smoke.raw_records(root, rows)
            extra.unlink()
            source.write_text(json.dumps({**value, 'body_plain': 'Changed body'}))
            with self.assertRaisesRegex(smoke.Refused, 'canonical content pin'):
                smoke.raw_records(root, rows)
            source.unlink()
            outside = root / 'outside.json'
            outside.write_text(json.dumps(value))
            source.symlink_to(outside)
            with self.assertRaisesRegex(smoke.Refused, 'unsafe email artifact'):
                smoke.raw_records(root, rows)

    def test_normalized_thread_must_preserve_selected_message_set(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            destination = root / smoke.DATA / 'threads.jsonl'
            destination.parent.mkdir(parents=True)
            destination.write_text(json.dumps({'messages': [{'msg_id': 'foreign.2602D'}]}))
            with patch.object(smoke, 'raw_records', return_value=[]), self.assertRaisesRegex(smoke.Refused, 'normalized messages'):
                smoke.normalized(root, smoke.validate_profile(profile()))

    def test_original_full_cq_failure_is_retained_as_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            script = root / 'gate.py'
            script.write_text('raise SystemExit(1)\n')
            result = smoke.cq_result(root, Path('gate.py'))
        self.assertEqual((result['status'], result['exit']), ('FAIL', 1))

    def test_health_component_keeps_full_cq_failure_and_unverified_contracts(self):
        measured = {'naive': {'Spec': {'population': 1, 'covered': 0, 'ccr': 1.0}}}
        meter = types.SimpleNamespace(measure_ccr_section=lambda: (measured, {'ts_collection': 'fixture'}))
        contract = types.SimpleNamespace(load_measurement=lambda _path: meter)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / '.git').mkdir()
            with patch.object(smoke, 'normalized', return_value=(root / 'threads.jsonl', [])), \
                 patch.object(smoke, 'vector_points', return_value=[object()]), \
                 patch.object(smoke, 'load', return_value=contract), \
                 patch.object(smoke, 'cq_result', return_value={'status': 'FAIL', 'exit': 1}):
                result = smoke.run_step('email.health', root, profile())
        self.assertEqual(result['coverage'], 'component_only')
        self.assertEqual(result['full_cq']['status'], 'FAIL')
        self.assertIn('full E4 CQ acceptance', result['unverified'])
        self.assertEqual(result['measured'], measured)

    def test_vector_scope_refuses_unselected_message_even_when_population_is_small(self):
        class Client:
            def __init__(self, **_kwargs):
                pass
            def close(self):
                pass
            def count(self, *_args, **_kwargs):
                return types.SimpleNamespace(count=1)
            def scroll(self, *_args, **_kwargs):
                return [types.SimpleNamespace(payload={'messageId': 'foreign'}, vector=[1.0])], None
        identity = types.SimpleNamespace(message_key=lambda thread, mid: thread + '#' + mid)
        fake_package = types.ModuleType('qdrant_client')
        fake_package.QdrantClient = Client
        values = [{'thread_key': 'selected', 'messages': [{'msg_id': 'fixture.2602D'}]}]
        with patch.dict('sys.modules', {'qdrant_client': fake_package}), \
             patch.object(smoke, 'load', return_value=identity), \
             self.assertRaisesRegex(smoke.Refused, 'exactly the selected normalized'):
            smoke.vector_points(Path('/fixture'), values)

    def test_vector_client_without_context_manager_closes_on_success_and_failure(self):
        identity = types.SimpleNamespace(message_key=lambda thread, mid: thread + '#' + mid)
        values = [{'thread_key': 'selected', 'messages': [{'msg_id': 'fixture'}]}]
        for fail in (False, True):
            with self.subTest(fail=fail):
                clients = []
                class Client:
                    def __init__(self, **_kwargs):
                        self.closed = False
                        clients.append(self)
                    def count(self, *_args, **_kwargs):
                        if fail:
                            raise RuntimeError('count failed')
                        return types.SimpleNamespace(count=1)
                    def scroll(self, *_args, **_kwargs):
                        return [types.SimpleNamespace(
                            payload={'messageId': 'selected#fixture', 'text': 'Synthetic input'},
                            vector=[1.0])], None
                    def close(self):
                        self.closed = True
                package = types.ModuleType('qdrant_client')
                package.QdrantClient = Client
                with patch.dict('sys.modules', {'qdrant_client': package}), \
                     patch.object(smoke, 'load', return_value=identity):
                    if fail:
                        with self.assertRaisesRegex(RuntimeError, 'count failed'):
                            smoke.vector_points(Path('/fixture'), values)
                    else:
                        self.assertEqual(len(smoke.vector_points(Path('/fixture'), values)), 1)
                self.assertTrue(clients[0].closed)

    def test_large_resolution_source_stops_before_projection_embedding_or_writes(self):
        resolution = types.SimpleNamespace(
            read_source=lambda _wg: [{}] * 1000,
            projection=unittest.mock.Mock(side_effect=AssertionError('must not tokenize whole source')),
            run=unittest.mock.Mock(side_effect=AssertionError('must not embed or write')))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / '.git').mkdir()
            with patch.object(smoke, 'normalized', return_value=(root / 'threads.jsonl', [])), \
                 patch.object(smoke, 'vector_points', return_value=[object()]), \
                 patch.object(smoke, 'load', return_value=resolution), \
                 patch.object(smoke, 'deterministic_probe', return_value={'graph_writes': 0, 'counts': {'meeting_matches': 0}}) as probe, \
                 patch.object(smoke, 'cq_result', return_value={'status': 'FAIL', 'exit': 1}):
                result = smoke.run_step('email.anchors', root, profile())
        self.assertEqual(result['coverage'], 'component_only')
        self.assertEqual(result['resolution_source_population'], 1000)
        self.assertEqual(result['embeddings_called'], 0)
        self.assertEqual(result['full_cq']['status'], 'FAIL')
        self.assertEqual(result['deterministic_identifier_probe']['counts']['meeting_matches'], 0)
        probe.assert_called_once()
        resolution.projection.assert_not_called()
        resolution.run.assert_not_called()

    def test_email_projection_budget_is_checked_before_embedding_or_database_calls(self):
        producer = types.SimpleNamespace(
            thread_anchor_fields=unittest.mock.Mock(return_value=([], [], [])),
            message_chunks=unittest.mock.Mock(return_value=[object()] * (smoke.MAX_CHUNKS + 1)),
            run=unittest.mock.Mock(side_effect=AssertionError('must not embed or write')))
        values = [{'thread_key': 'selected', 'messages': [{'msg_id': 'fixture.2602D',
                                                          'body_original_len': 1}]}]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / '.git').mkdir()
            with patch.object(smoke, 'normalized', return_value=(root / 'threads.jsonl', values)), \
                 patch.object(smoke, 'load', return_value=producer), \
                 patch.object(smoke, 'vector_points', side_effect=AssertionError('must not query database')) as stored, \
                 self.assertRaisesRegex(smoke.Refused, 'before embeddings or writes'):
                smoke.run_step('email.vectors', root, profile())
        producer.message_chunks.assert_called_once_with('selected', values[0]['messages'][0], ([], [], []))
        producer.run.assert_not_called()
        stored.assert_not_called()

    def test_email_projection_budget_accepts_the_boundary_and_compares_actual_points(self):
        producer = types.SimpleNamespace(
            thread_anchor_fields=unittest.mock.Mock(return_value=([], [], [])),
            message_chunks=unittest.mock.Mock(return_value=[object()] * smoke.MAX_CHUNKS),
            run=unittest.mock.Mock())
        values = [{'thread_key': 'selected', 'messages': [{'msg_id': 'fixture.2602D',
                                                          'body_original_len': 1}]}]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / '.git').mkdir()
            with patch.object(smoke, 'normalized', return_value=(root / 'threads.jsonl', values)), \
                 patch.object(smoke, 'load', return_value=producer), \
                 patch.object(smoke, 'vector_points', return_value=[object()] * smoke.MAX_CHUNKS):
                result = smoke.run_step('email.vectors', root, profile())
        producer.run.assert_called_once_with(estimate=False, recreate=False, resume=True)
        self.assertEqual((result['points'], result['projected_points']), (smoke.MAX_CHUNKS, smoke.MAX_CHUNKS))

    def test_resolution_population_drift_cannot_expand_the_embedding_scope(self):
        initial = [{'rid': 'AGR-fixture', 'content': 'Fixture'}]
        original = unittest.mock.Mock(side_effect=[initial, initial * 1000])
        producer = types.SimpleNamespace(read_source=original,
                                         source_digest=lambda rows: json.dumps(rows, sort_keys=True))
        with smoke.bounded_resolution_generation(producer, initial):
            self.assertEqual(producer.read_source('RAN1'), initial)
            with self.assertRaisesRegex(smoke.Refused, 'changed after bounded scope selection'):
                producer.read_source('RAN1')
        self.assertIs(producer.read_source, original)

    def test_identifier_probe_keeps_actual_missing_and_ambiguous_counts(self):
        helpers = types.SimpleNamespace(norm_meet_key=lambda value: value if value.isdecimal() else None,
                                         extract_subject_agendas=lambda _subject: {'5.1', '5.2'})
        points = [types.SimpleNamespace(payload={'meetingAnchors': ['115', '116', '117'],
                                                 'subject': 'Synthetic agenda fixture'})]
        actual = smoke.identifier_counts(helpers, {'RAN1#115': ['only-meeting'],
                                                   'RAN1#116': ['a', 'b']},
                                          {'RAN1#116'}, {('115', '5.1')}, points)
        self.assertEqual(actual['meeting_matches'], 1)
        self.assertEqual(actual['meeting_key_no_node'], 1)
        self.assertEqual(actual['ambiguous_canonical_dropped'], 1)
        self.assertEqual(actual['agenda_matches'], 1)
        self.assertEqual(actual['agenda_pair_no_node'], 1)

    def test_unknown_step_stops_before_source_or_database_import(self):
        with patch.object(smoke, 'load', side_effect=AssertionError('must not import producer')):
            with self.assertRaisesRegex(smoke.Refused, 'unknown bounded email step'):
                smoke.run_step('email.all-crawl', Path('/unused'), profile())


if __name__ == '__main__':
    unittest.main()
