#!/usr/bin/env python3
"""Verify bounded smoke source identity and refusal before any database writes.

Spec: docs/common/process/internal_install_guide.md (bounded smoke installation).
Cycle: source-only release → explicit official input → private work identity.
"""
import ast
import hashlib
import importlib.util
import io
import json
import os
import select
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import MagicMock, patch
import zipfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('bounded_smoke', HERE/'run_smoke.py')
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)
from bootstrap.process_stream import stop_process_group
from common import credentials


class SmokeTests(unittest.TestCase):
    @staticmethod
    def adapter_receipt(identity, **measurement):
        return dict(measurement or {'measured': {'count': 1}}, evidence_schema=1, smoke_step=identity)

    @staticmethod
    def docker_container(name, root, password):
        compose = root / smoke.QDRANT_COMPOSE_FILE
        return {
            'Id': name + '-fixture-id', 'Image': name + '-fixture-image-id',
            'Config': {'Image': name + ':fixture', 'Env': ['NEO4J_AUTH=neo4j/' + password], 'Labels': {
                'com.docker.compose.project': 'qdrant', 'com.docker.compose.service': 'qdrant',
                'com.docker.compose.project.working_dir': str(compose.parent),
                'com.docker.compose.project.config_files': str(compose),
            }},
            'Mounts': [{'Type': 'volume', 'Name': name + '-fixture-volume', 'Destination': '/data'},
                       {'Type': 'bind', 'Source': str(root), 'Destination': '/import'}],
        }

    def isolate_resources(self, stack, *, mock_listing=True):
        # These fixtures assert stage order and child environments. Resource guards
        # have their own synthetic tests; avoid daemon inspection and real checkpoints.
        import resource_preflight
        stack.enter_context(patch.object(resource_preflight, 'preflight', return_value={'environment': {}}))
        stack.enter_context(patch.object(resource_preflight, 'runtime_monitor', return_value=lambda: None))
        if mock_listing:
            stack.enter_context(patch.object(smoke, 'probe_meeting_listing', return_value=None))
            stack.enter_context(patch.dict(os.environ, {'SPECTRA_HTTP_USER_AGENT': 'SPECTRA/1.0'}))

    def test_execute_applies_cooling_only_when_cuda_is_available(self):
        for available, allow_cpu, expected_rest in [(False, True, '0'),
                                                     (True, False, '0.5'),
                                                     (True, True, '0.5')]:
            with self.subTest(cuda=available, allow_cpu=allow_cpu), \
                    tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
                self.isolate_resources(stack)
                cuda = MagicMock(return_value=available)
                modules = {'doctor': types.SimpleNamespace(
                    Report=lambda: types.SimpleNamespace(count=lambda _kind: 0),
                    check_model=lambda _report: None),
                    'torch': types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=cuda))}
                child_rest = []
                def source_copy(_source, *, copy_to):
                    copy_to.mkdir()
                    return {'files': 0}
                def first_child(_argv, **kwargs):
                    password = kwargs['env']['NEO4J_PASSWORD']
                    self.assertTrue(len(password) == 48 and all(c in "0123456789abcdef" for c in password))
                    child_rest.append(kwargs['env']['SPECTRA_GPU_REST'])
                    return types.SimpleNamespace(wait=lambda **_kwargs: 0, returncode=1)
                stack.enter_context(patch.dict(sys.modules, modules))
                stack.enter_context(patch.dict(os.environ, {'SPECTRA_GPU_REST': '9.75'}))
                stack.enter_context(patch.object(smoke, 'check_namespace', return_value={
                    'neo4j_uri': 'bolt://fixture.invalid:7687', 'daemon_id': 'fixture-daemon'}))
                stack.enter_context(patch.object(smoke, 'check_release_source', side_effect=source_copy))
                stack.enter_context(patch.object(smoke, 'download', return_value={'sha256': 'fixture'}))
                stack.enter_context(patch.object(smoke.subprocess, 'Popen', side_effect=first_child))
                args = types.SimpleNamespace(work_dir=Path(temporary) / 'run', allow_cpu=allow_cpu)
                with self.assertRaisesRegex(smoke.Refused, 'smoke step failed: p3.parse'):
                    smoke.execute(args, smoke.manifest(smoke.DEFAULT_MANIFEST))
                self.assertEqual(child_rest, [expected_rest])
                receipt = json.loads((args.work_dir / 'result.json').read_text())
                self.assertEqual(receipt['CUDA'], available)
                self.assertNotIn('next_action', receipt)
                self.assertEqual(os.environ['SPECTRA_GPU_REST'], '9.75')
                cuda.assert_called_once_with()

    def test_success_saves_the_first_question_handoff_after_integration(self):
        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            work = Path(temporary) / 'smoke'
            self.isolate_resources(stack)
            def source_copy(_source, *, copy_to=None):
                if copy_to is not None:
                    copy_to.mkdir()
                return {'files': 0}
            doctor = types.SimpleNamespace(Report=lambda: types.SimpleNamespace(count=lambda _: 0),
                                           check_model=lambda _: None)
            torch = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False))
            stack.enter_context(patch.dict(sys.modules, {'doctor': doctor, 'torch': torch}))
            stack.enter_context(patch.dict(os.environ, {'SPECTRA_INSTALL_TARGET': 'pc'}))
            stack.enter_context(patch.object(sys, 'argv', ['run_smoke.py', '--execute', '--allow-cpu',
                                                           '--work-dir', str(work)]))
            stack.enter_context(patch.object(smoke.signal, 'signal'))
            stack.enter_context(patch.object(smoke, 'check_namespace', return_value={
                'neo4j_uri': 'bolt://fixture.invalid:7687', 'daemon_id': 'fixture'}))
            stack.enter_context(patch.object(smoke, 'check_release_source', side_effect=source_copy))
            stack.enter_context(patch.object(smoke, 'download', return_value={'sha256': 'fixture'}))
            steps = smoke.execution_steps(smoke.manifest(smoke.DEFAULT_MANIFEST))
            receipts = iter(self.completed_receipts(steps))
            def child(_argv, **kwargs):
                row = next(receipts)
                if 'evidence' in row:
                    kwargs['stdout'].write(json.dumps(row['evidence']).encode())
                return types.SimpleNamespace(wait=lambda **kw: 0, returncode=0)
            stack.enter_context(patch.object(smoke.subprocess, 'Popen', side_effect=child))
            stack.enter_context(patch.object(smoke, 'inspect_created_service', return_value={}))
            stack.enter_context(patch.dict(sys.modules, {
                'requests': types.SimpleNamespace(get=lambda *a, **kw: types.SimpleNamespace(status_code=200))}))
            stack.enter_context(patch.object(smoke, 'prepare_feature_scope', return_value={}))
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(smoke.main(), 0, stderr.getvalue())
            receipt = json.loads((work / 'result.json').read_text())
            self.assertEqual(json.loads(stdout.getvalue().splitlines()[-1]), receipt)
            self.assertEqual(receipt['status'], 'PASS')
            self.assertEqual(receipt['phase_coverage']['integration']['status'], 'PASS')
            self.assertEqual(receipt['next_action']['target'], 'pc')
            self.assertFalse(receipt['full_bootstrap_executed'])
            for language in ('ko', 'en'):
                self.assertIn(receipt['next_action'][language], stderr.getvalue())
                self.assertIn('--build-mode bounded', receipt['next_action'][language])

    def test_execute_refuses_cpu_without_permission_before_creating_work(self):
        modules = {'doctor': types.SimpleNamespace(
            Report=lambda: types.SimpleNamespace(count=lambda _kind: 0),
            check_model=lambda _report: None),
            'torch': types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False))}
        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack, patch.dict(sys.modules, modules), \
                patch.object(smoke, 'check_namespace', return_value={}), \
                patch.object(smoke, 'check_release_source') as clone, \
                patch.object(smoke.subprocess, 'Popen') as child:
            self.isolate_resources(stack)
            args = types.SimpleNamespace(work_dir=Path(temporary) / 'run', allow_cpu=False)
            with self.assertRaisesRegex(smoke.Refused, 'CUDA unavailable'):
                smoke.execute(args, smoke.manifest(smoke.DEFAULT_MANIFEST))
            self.assertFalse(args.work_dir.exists())
            clone.assert_not_called()
            child.assert_not_called()

    def test_meeting_proxy_rejection_stops_smoke_before_model_or_download(self):
        import requests
        import resource_preflight

        folder = 'https://www.3gpp.org/ftp/tsg_ran/WG1_RL1/TSGR1_115/'
        label = 'SPECTRA/1.0 (approved-test)'
        response = requests.Response()
        response.status_code = 407
        response.url = folder
        response.headers.update({'Proxy-Authenticate': 'Negotiate private-fixture',
                                 'Server': 'private-fixture-server'})
        calls = []
        preflight = MagicMock(return_value={'environment': {}})

        def get(session, url, **kwargs):
            preflight.assert_called_once()
            calls.append((url, kwargs, session.headers['User-Agent']))
            return response

        data = smoke.manifest(smoke.DEFAULT_MANIFEST)
        modules = {'doctor': types.SimpleNamespace(check_model=MagicMock(), fetch_model=MagicMock())}
        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            self.isolate_resources(stack, mock_listing=False)
            stack.enter_context(patch.dict(sys.modules, modules))
            stack.enter_context(patch.dict(os.environ, {'SPECTRA_HTTP_USER_AGENT': label}))
            stack.enter_context(patch.object(resource_preflight, 'preflight', preflight))
            stack.enter_context(patch.object(requests.Session, 'get', get))
            stack.enter_context(patch.object(smoke, 'check_namespace', return_value={}))
            clone = stack.enter_context(patch.object(smoke, 'check_release_source'))
            download = stack.enter_context(patch.object(smoke, 'download'))
            child = stack.enter_context(patch.object(smoke.subprocess, 'Popen'))
            args = types.SimpleNamespace(work_dir=Path(temporary) / 'run', allow_cpu=True)
            with self.assertRaisesRegex(smoke.Refused, 'HTTP 407.*Proxy-Authenticate 있음') as raised:
                smoke.execute(args, data)
            self.assertNotIn('private-fixture', str(raised.exception))
            self.assertEqual(calls, [(folder, {'timeout': 30}, label)])
            self.assertFalse(args.work_dir.exists())
            for operation in (clone, download, child, modules['doctor'].check_model,
                              modules['doctor'].fetch_model):
                operation.assert_not_called()

    def test_sample_order_collects_exact_inputs_before_formal_and_updates_last(self):
        modules = {
            'smoke_formal.py': [{'id': 'formal.parse'}],
            'smoke_email.py': [{'id': 'email.source'}],
            'smoke_updates.py': [{'id': 'updates.collect', 'before_formal': True},
                                 {'id': 'updates.verify'}],
        }
        def module(path, _name):
            return types.SimpleNamespace(plan=lambda _data: modules[path.name])
        with patch.object(smoke, 'load_module', side_effect=module):
            steps = smoke.sample_steps({key: {} for key in smoke.SAMPLE_MODULES})
        self.assertEqual([s['id'] for s in steps],
                         ['updates.collect', 'formal.parse', 'email.source', 'updates.verify', 'formal.integration'])
        self.assertEqual(steps[1]['argv'][-2:], ['--_step', 'formal.parse'])
        self.assertIn('updates.verify', steps[-1]['after'])

    def test_default_phase_plan_declares_all_phases_and_integration_after_updates(self):
        data = smoke.manifest(smoke.DEFAULT_MANIFEST)
        steps = smoke.execution_steps(data)
        coverage = smoke.phase_coverage(data, steps)
        for name in [f'Phase-{number}' for number in range(1, 12)] + [f'Email-E{number}' for number in range(6)]:
            self.assertEqual(coverage[name]['status'], 'PLANNED', name)
            self.assertTrue(coverage[name]['selected'], name)
            self.assertTrue(coverage[name]['steps'], name)
            self.assertTrue(coverage[name]['evidence_steps'], name)
        self.assertIn('formal.p8.search', coverage['Phase-8']['evidence_steps'])
        self.assertIn('formal.p9.releases.check', coverage['Phase-9']['evidence_steps'])
        self.assertIn('updates.p10.evidence', coverage['Phase-10']['evidence_steps'])
        self.assertIn('updates.p11.ts.evidence', coverage['Phase-11']['evidence_steps'])
        self.assertEqual(steps[-1][0], 'formal.integration')
        self.assertLess([name for name, _ in steps].index('updates.p11.ts.evidence'), len(steps) - 1)
        self.assertEqual(coverage['Email-E4']['scope'], 'component_only')

    def test_optional_profile_exposes_unselected_phases(self):
        steps = smoke.execution_steps({})
        coverage = smoke.phase_coverage({}, steps)
        self.assertEqual(coverage['Phase-3']['status'], 'PLANNED')
        for name in ('Phase-2', 'Phase-8', 'Phase-9', 'Phase-10', 'Phase-11', 'Email-E0', 'Email-E5'):
            self.assertEqual(coverage[name], {'selected': False, 'scope': 'not_selected',
                             'status': 'NOT_SELECTED', 'steps': [], 'evidence_steps': []})
        self.assertNotIn('integration', coverage)

    def test_adapter_evidence_requires_version_identity_and_measured_body(self):
        good = self.adapter_receipt('formal.p8.search', collection='ran1_cr_chunks', points=1)
        self.assertEqual(smoke.read_step_evidence('formal.p8.search', 'parser output\n' + json.dumps(good)), good)
        invalid = ['', 'not JSON', '{}', '[]', json.dumps({'evidence_schema': 1, 'smoke_step': 'formal.p8.search'}),
                   json.dumps(dict(good, evidence_schema=True)), json.dumps(dict(good, smoke_step='formal.p9.search')),
                   json.dumps(self.adapter_receipt('formal.p8.search', coverage='representative', full_cq={'status': 'PASS'}))]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(smoke.Refused):
                smoke.read_step_evidence('formal.p8.search', value)

    def completed_receipts(self, steps):
        result = []
        for name, argv in steps:
            row = {'id': name, 'exit': 0}
            identity = smoke.evidence_identity(argv)
            if identity:
                row['evidence'] = self.adapter_receipt(identity)
                if identity == 'formal.integration':
                    row['evidence'].update(checks={'nodes': {'Spec': 1}, 'relationships': {'IN_RELEASE_OF': 1},
                                                  'representative_paths': ['actual parsed path']},
                                           sources=[{'path': 'parsed.json', 'sha256': 'fixture'}])
            result.append(row)
        return result

    def test_completion_refuses_missing_phase_evidence_failed_stage_and_reordered_steps(self):
        data = smoke.manifest(smoke.DEFAULT_MANIFEST)
        steps = smoke.execution_steps(data)
        good = self.completed_receipts(steps)
        self.assertTrue(all(row['status'] == 'PASS' for row in smoke.require_complete_coverage(data, steps, good).values()))
        cases = ('missing_phase', 'missing_evidence', 'failed_stage', 'reordered', 'duplicate')
        for case in cases:
            rows = json.loads(json.dumps(good))
            if case == 'missing_phase':
                rows = [row for row in rows if row['id'] != 'formal.p8.search']
                self.assertEqual(smoke.phase_coverage(data, steps, rows)['Phase-8']['status'], 'PENDING')
            elif case == 'missing_evidence':
                next(row for row in rows if row['id'] == 'formal.p9.search').pop('evidence')
                self.assertEqual(smoke.phase_coverage(data, steps, rows)['Phase-9']['status'], 'FAIL')
            elif case == 'failed_stage':
                next(row for row in rows if row['id'] == 'formal.p8.vectors')['exit'] = 1
                self.assertEqual(smoke.phase_coverage(data, steps, rows)['Phase-8']['status'], 'FAIL')
            elif case == 'reordered':
                rows[-1], rows[-2] = rows[-2], rows[-1]
            else:
                rows.append(dict(rows[-1]))
            with self.subTest(case=case), self.assertRaises(smoke.Refused):
                smoke.require_complete_coverage(data, steps, rows)
        incomplete_plan = [step for step in steps if step[0] != 'formal.p8.search']
        with self.assertRaisesRegex(smoke.Refused, 'missing a required step: Phase-8'):
            smoke.phase_coverage(data, incomplete_plan)

    def test_component_coverage_preserves_full_cq_failure_separately(self):
        data = smoke.manifest(smoke.DEFAULT_MANIFEST)
        steps = smoke.execution_steps(data)
        rows = self.completed_receipts(steps)
        evidence = next(row for row in rows if row['id'] == 'email.anchors')['evidence']
        evidence.update(coverage='component_only', full_cq={'status': 'FAIL', 'exit': 1})
        coverage = smoke.require_complete_coverage(data, steps, rows)
        self.assertEqual(coverage['Email-E3']['scope'], 'component_only')
        self.assertEqual(coverage['Email-E3']['status'], 'PASS')
        self.assertEqual(evidence['full_cq']['status'], 'FAIL')

    def test_internal_main_versions_the_actual_adapter_measurement(self):
        output = io.StringIO()
        measured = {'coverage': 'component_only', 'measured': {'covered': 0}, 'full_cq': {'status': 'FAIL'}}
        with patch.object(smoke.sys, 'argv', ['run_smoke.py', '--_step', 'email.health']), \
                patch.object(smoke, 'local_step', return_value=measured), redirect_stdout(output):
            self.assertEqual(smoke.main(), 0)
        value = smoke.read_step_evidence('email.health', output.getvalue())
        self.assertEqual(value['measured'], {'covered': 0})
        self.assertEqual(value['full_cq']['status'], 'FAIL')

    def test_execute_stops_before_the_next_stage_when_adapter_evidence_is_missing(self):
        commands = []
        def source_copy(_source, *, copy_to):
            copy_to.mkdir()
            return {'files': 0}
        def step(argv, **_kwargs):
            commands.append(argv)
            return types.SimpleNamespace(wait=lambda **_kwargs: 0, returncode=0)
        modules = {'doctor': types.SimpleNamespace(Report=lambda: types.SimpleNamespace(count=lambda _kind: 0),
                                                   check_model=lambda _report: None),
                   'torch': types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False))}
        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            self.isolate_resources(stack)
            stack.enter_context(patch.dict(sys.modules, modules))
            stack.enter_context(patch.object(smoke, 'check_namespace', return_value={
                'neo4j_uri': 'bolt://fixture.invalid:7687', 'daemon_id': 'fixture-daemon'}))
            stack.enter_context(patch.object(smoke, 'check_release_source', side_effect=source_copy))
            stack.enter_context(patch.object(smoke, 'download', return_value={'sha256': 'fixture'}))
            stack.enter_context(patch.object(smoke.subprocess, 'Popen', side_effect=step))
            args = types.SimpleNamespace(work_dir=Path(temporary) / 'run', allow_cpu=True)
            with self.assertRaisesRegex(smoke.Refused, 'measured evidence identity.*reference-jsonld'):
                smoke.execute(args, smoke.manifest(smoke.DEFAULT_MANIFEST))
            result = json.loads((args.work_dir / 'result.json').read_text())
        self.assertEqual(result['status'], 'FAIL')
        self.assertEqual(result['phase_coverage']['Phase-1']['status'], 'FAIL')
        self.assertEqual(result['steps'][-1]['id'], 'reference-jsonld')
        self.assertIn('evidence_error', result['steps'][-1])
        self.assertEqual(len(commands), 4)

    def test_sample_plan_rejects_wrong_family_and_duplicate_identity(self):
        for values in ([{'id': 'updates.outside'}],
                       [{'id': 'formal.parse'}, {'id': 'formal.parse'}]):
            with self.subTest(values=values), patch.object(smoke, 'load_module',
                    return_value=types.SimpleNamespace(plan=lambda _data: values)):
                with self.assertRaisesRegex(smoke.Refused, 'step identity'):
                    smoke.sample_steps({'formal_samples': {}})

    def test_work_profile_tampering_is_rejected_before_sample_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root/'data/corpus/tsg/RAN/formal/TS/RAN1/source/38.211/Rel-19/38211-j50.zip'
            raw.parent.mkdir(parents=True); raw.write_bytes(b'actual source fixture')
            checksum = smoke.sha(raw)
            profile = root/'.smoke-profile.json'; profile.write_text('{}')
            marker = {'source_root': str(root.resolve()), 'official_sha256': checksum,
                      'daemon_id': 'fixture', 'profile_sha256': smoke.sha(profile)}
            (root/'.smoke-work.json').write_text(json.dumps(marker))
            profile.write_text('{"changed": true}')
            with patch.object(smoke, 'manifest', return_value={'inputs': [{'sha256': checksum}]}), \
                    patch.object(smoke.subprocess, 'check_output', return_value=b'fixture'):
                with self.assertRaisesRegex(smoke.Refused, 'sample profile changed'):
                    smoke.work_identity(root)

    def test_shacl_failure_stops_before_any_infrastructure_or_load_step(self):
        commands = []

        def source_copy(_source, *, copy_to):
            copy_to.mkdir()
            return {'files': 0}

        def step(argv, **_kwargs):
            commands.append(argv)
            failed = 'scripts/common/bootstrap/validate_formal_shacl.py' in argv
            if '--_step' in argv:
                identity = argv[argv.index('--_step') + 1]
                _kwargs['stdout'].write((json.dumps(self.adapter_receipt(identity)) + '\n').encode())
            return types.SimpleNamespace(wait=lambda **_kwargs: 0, returncode=1 if failed else 0)

        modules = {'doctor': types.SimpleNamespace(
                       Report=lambda: types.SimpleNamespace(count=lambda _kind: 0),
                       check_model=lambda _report: None),
                   'torch': types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False))}
        namespace = {'neo4j_uri': 'bolt://fixture.invalid:7687', 'daemon_id': 'fixture-daemon'}
        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            self.isolate_resources(stack)
            stack.enter_context(patch.dict(sys.modules, modules))
            stack.enter_context(patch.object(smoke, 'check_namespace', return_value=namespace))
            stack.enter_context(patch.object(smoke, 'check_release_source', side_effect=source_copy))
            stack.enter_context(patch.object(smoke, 'download', return_value={'sha256': 'fixture-sha'}))
            stack.enter_context(patch.object(smoke.subprocess, 'Popen', side_effect=step))
            args = types.SimpleNamespace(work_dir=Path(temporary) / 'run', allow_cpu=True)
            with self.assertRaisesRegex(smoke.Refused, 'smoke step failed: p3.shacl'):
                smoke.execute(args, smoke.manifest(smoke.DEFAULT_MANIFEST))
            result = json.loads((args.work_dir / 'result.json').read_text())
        self.assertEqual(result['status'], 'FAIL')
        self.assertEqual([row['id'] for row in result['steps']],
                         ['p3.parse', 'p3.jsonld', 'p3.jsonld.validate', 'reference-jsonld', 'p3.shacl'])
        self.assertEqual(result['steps'][-1]['exit'], 1)
        self.assertEqual(commands[-1][2:],
                         ['scripts/common/bootstrap/validate_formal_shacl.py', '--wg', 'RAN1', '--phase', '3'])
        self.assertEqual(len(commands), 5)

    def test_actual_phase1_generators_publish_reference_jsonld_and_phase3_links_it(self):
        import validate_formal_shacl as gate
        from rdflib import Graph
        generator = smoke.load_module(smoke.ROOT / 'scripts/tsg/RAN/formal/RAN1/phase-1/jsonld/02_reference_classes.py',
                                      'test_smoke_real_references')
        ts_generator = smoke.load_module(smoke.ROOT / 'scripts/tsg/RAN/formal/RAN1/phase-3/ts-parser/generate_ts_jsonld.py',
                                         'test_smoke_real_ts_generator')
        preparer = smoke.load_module(smoke.ROOT / 'scripts/common/bootstrap/prepare_inputs.py',
                                     'test_smoke_real_title_preparer')
        shapes = Graph().parse(smoke.ROOT / 'ontology/schema/tdoc-ontology-shapes.ttl')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            parsed = root / 'ontology/output/tsg/RAN/formal/parsed_ts/RAN1/ts_38.211_Rel-19.json'
            parsed.parent.mkdir(parents=True)
            ts = {'spec_number': '38.211', 'release': 'Rel-19', 'specVersion': '19.5.0', 'sections': []}
            parsed.write_text(json.dumps(ts))
            source = root / 'data/corpus/tsg/RAN/formal/TS/RAN1/source/38.211/Rel-19/38211-j50.docx'
            source.parent.mkdir(parents=True)
            cover_lines = ['3GPP TS 38.211 V19.5.0', 'Technical Specification Group Radio Access Network;',
                           'Synthetic fixture title', '(Release 19)']
            paragraphs = ''.join('<w:p><w:r><w:t>' + line + '</w:t></w:r></w:p>' for line in cover_lines)
            with zipfile.ZipFile(source, 'w') as archive:
                archive.writestr('word/document.xml',
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    '<w:body>' + paragraphs + '</w:body></w:document>')
            titles = root / 'ontology/input/spec_titles.json'
            self.assertFalse(titles.exists())
            def module(path, _name):
                return preparer if path.name == 'prepare_inputs.py' else generator
            with patch.object(smoke, 'load_module', side_effect=module), patch.object(generator, 'SPEC_TITLES_FILE', titles):
                result = smoke.generate_reference_jsonld(root)
            self.assertEqual(json.loads(titles.read_text())['specs'], {'38.211': 'Synthetic fixture title'})
            self.assertEqual(result['title_source']['sha256'], smoke.sha(source))
            self.assertIn('no meeting-list parsing', result['input_adapter'])
            directory = root / 'ontology/output/tsg/RAN/formal/instances/phase-1/RAN1'
            documents = [json.loads((directory / name).read_text()) for name in result['artifacts']]
            variant = gate.canonical_document(ts_generator.generate_spec_extensions([ts]))
            checked = gate.validate_hub_contract([*documents, variant], shapes)
            self.assertEqual(checked['variants'], 1)
            self.assertEqual(checked['spec_nodes'], 2)
            with self.assertRaisesRegex(ValueError, 'SHACL hub contract'):
                gate.validate_hub_contract([documents[1], variant], shapes)

    def test_smoke_reuses_production_reference_loader_without_manual_cypher(self):
        from common import credentials
        path = smoke.ROOT / 'scripts/tsg/RAN/formal/RAN1/phase-1/neo4j/01_load_kg.py'
        with patch.object(credentials, 'neo4j_auth', return_value=('neo4j', 'fixture-only')), patch('dotenv.load_dotenv'):
            loader = smoke.load_module(path, 'test_smoke_real_reference_loader')
        with patch.object(loader, 'run_query') as run:
            loader.load_spec_release_references(object())
        self.assertEqual(run.call_count, 2)
        queries = [call.args[1] for call in run.call_args_list]
        self.assertIn('releases.jsonld', queries[0])
        self.assertIn('specs.jsonld', queries[1])
        self.assertIn("item['@id']", queries[0])
        self.assertIn("item['tdoc:specNumber']", queries[1])
        tree = ast.parse(Path(smoke.__file__).read_text())
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'local_step')
        strings = [n.value for n in ast.walk(function) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        self.assertFalse(any('MERGE' in value for value in strings))
        self.assertIn('load_spec_release_references', {n.attr for n in ast.walk(function) if isinstance(n, ast.Attribute)})

    def test_reference_loader_omission_or_missing_relation_refuses_graph_contract(self):
        names = ('variants', 'hubs', 'releases', 'valid_hubs', 'valid_releases')
        good = dict.fromkeys(names, 1)
        session = MagicMock()
        session.run.return_value.single.return_value = good
        self.assertEqual(smoke.check_loaded_hub(session)['actual_graph_hub_contract'], good)
        for name in names:
            session.run.return_value.single.return_value = {**good, name: 0}
            with self.subTest(missing=name), self.assertRaisesRegex(smoke.Refused, 'actual Phase-1 references'):
                smoke.check_loaded_hub(session)

    def test_generator_failure_stops_before_infrastructure(self):
        commands = []
        def source_copy(_source, *, copy_to):
            copy_to.mkdir(); return {'files': 0}
        def step(argv, **_kwargs):
            commands.append(argv)
            failed = 'reference-jsonld' in argv
            return types.SimpleNamespace(wait=lambda **_kwargs: 0, returncode=1 if failed else 0)
        modules = {'doctor': types.SimpleNamespace(Report=lambda: types.SimpleNamespace(count=lambda _kind: 0),
                                                   check_model=lambda _report: None),
                   'torch': types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False))}
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            self.isolate_resources(stack)
            stack.enter_context(patch.dict(sys.modules, modules))
            stack.enter_context(patch.object(smoke, 'check_namespace', return_value={'neo4j_uri': 'bolt://fixture:7687', 'daemon_id': 'fixture-daemon'}))
            stack.enter_context(patch.object(smoke, 'check_release_source', side_effect=source_copy))
            stack.enter_context(patch.object(smoke, 'download', return_value={'sha256': 'fixture'}))
            stack.enter_context(patch.object(smoke.subprocess, 'Popen', side_effect=step))
            args = types.SimpleNamespace(work_dir=Path(directory) / 'run', allow_cpu=True)
            with self.assertRaisesRegex(smoke.Refused, 'smoke step failed: reference-jsonld'):
                smoke.execute(args, smoke.manifest(smoke.DEFAULT_MANIFEST))
        self.assertEqual(commands[-1][-1], 'reference-jsonld')
        self.assertFalse(any('scripts/common/infra/provision_neo4j_instance.py' in command for command in commands))

    def test_smoke_relevance_uses_original_prefix_evaluator_and_verified_section_labels(self):
        path = smoke.ROOT / 'scripts/tsg/RAN/formal/RAN1/phase-7/validation/01_validate_search.py'
        node = next(n for n in ast.parse(path.read_text()).body
                    if isinstance(n, ast.FunctionDef) and n.name == 'evaluate_cq')
        env = {}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), env)
        evaluate = env['evaluate_cq']
        hit = {'sectionId': '38.211-4.4.4.4', 'score': .5, 'evidence_kind': 'body'}
        report = smoke.check_search_relevance(evaluate, [hit])
        self.assertEqual(report['evaluation']['recall'], .5)
        self.assertEqual(report['evaluation']['status'], 'PASS')
        self.assertIn('19.05.00_60/ts_138211v190500p.pdf', report['label_source'])
        with self.assertRaisesRegex(smoke.Refused, 'search relevance failed'):
            smoke.check_search_relevance(evaluate, [{**hit, 'sectionId': '38.211-4.4.40'}])
        for invalid in ([], [{**hit, 'evidence_kind': 'reference_only'}],
                        [{'sectionId': hit['sectionId'], 'score': .5}]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(smoke.Refused, 'body evidence'):
                smoke.check_search_relevance(evaluate, invalid)
        # A relevant result outside the declared top five cannot satisfy this gate.
        wrong = {**hit, 'sectionId': '38.211-9.1'}
        with self.assertRaisesRegex(smoke.Refused, 'search relevance failed'):
            smoke.check_search_relevance(evaluate, [wrong] * 5 + [hit])

    def test_search_graph_lookup_uses_the_registered_smoke_endpoint(self):
        credentials = types.SimpleNamespace(neo4j_auth=MagicMock(return_value=('neo4j', 'fixture-only')))
        hit = {'specNumber': '38.211', 'sectionId': '38.211-4.4.4',
               'text_preview': 'Synthetic body evidence', 'evidence_kind': 'body'}
        client = MagicMock()
        client.search.return_value = [hit]
        search = types.SimpleNamespace(Config=lambda: object(), SearchClient=lambda _config: client,
                                       evaluate_cq=MagicMock())
        graph = MagicMock()
        driver = graph.driver.return_value.__enter__.return_value
        session = driver.session.return_value.__enter__.return_value
        session.run.return_value.single.return_value = {'n': 1}
        registered_uri = 'bolt://127.0.0.1:17687'
        registry = types.SimpleNamespace(bolt_uri=MagicMock(return_value=registered_uri))
        modules = {'axis': registry, 'neo4j': types.SimpleNamespace(GraphDatabase=graph),
                   'common.credentials': credentials}
        with patch.dict(sys.modules, modules), \
                patch.object(smoke, 'work_identity'), \
                patch.object(smoke, 'load_module', return_value=search), \
                patch.object(smoke, 'check_search_relevance', return_value={'fixture': True}), \
                patch.object(credentials, 'neo4j_auth', return_value=('neo4j', 'fixture-only')):
            result = smoke.local_step('search', smoke.ROOT)
        registry.bolt_uri.assert_called_once_with('RAN1', host='127.0.0.1')
        graph.driver.assert_called_once_with(registered_uri, auth=('neo4j', 'fixture-only'))
        self.assertEqual(result['actual_KG_section_ids'], ['38.211-Rel-19-4.4.4'])
        client.qdrant.close.assert_called_once_with()

    def test_work_directory_aliases_cannot_enter_the_original_data_or_ontology(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / 'logs').mkdir()
            (root / 'data').mkdir()
            (root / 'ontology').mkdir()
            sentinel = root / 'data/original'; sentinel.write_bytes(b'original fixture bytes')
            (root / 'data-alias').symlink_to(root / 'data', target_is_directory=True)
            for work in (root / 'logs/../data/new', root / 'data-alias/new',
                         root / 'logs/../ontology/new'):
                with self.subTest(work=work), patch.object(smoke, 'ROOT', root), \
                        patch.object(sys, 'argv', ['run_smoke.py', '--execute', '--work-dir', str(work)]), \
                        patch.object(smoke, 'check_release_source'), \
                        patch.object(smoke, 'execute') as execute, redirect_stderr(io.StringIO()):
                    self.assertEqual(smoke.main(), 2)
                    execute.assert_not_called()
                self.assertFalse(work.exists())
                self.assertEqual(sentinel.read_bytes(), b'original fixture bytes')

    @unittest.skipUnless(os.name == 'posix', 'POSIX process group contract')
    def test_interrupted_group_stops_descendant_after_direct_child_exits(self):
        child = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('ready', flush=True); time.sleep(60)"
        parent = ("import subprocess,sys,time; "
                  f"p=subprocess.Popen([sys.executable,'-B','-c',{child!r}],stdout=subprocess.PIPE,text=True); "
                  "p.stdout.readline(); print(p.pid,flush=True); time.sleep(60)")
        process = subprocess.Popen([sys.executable, '-B', '-c', parent],
                                   stdout=subprocess.PIPE, text=True, start_new_session=True)
        try:
            self.assertTrue(select.select([process.stdout], [], [], 10)[0], 'fixture did not start')
            descendant = int(process.stdout.readline())
            stop_process_group(process, grace_seconds=.1)
            self.assertIsNotNone(process.returncode)
            state = Path(f'/proc/{descendant}/stat')
            # A killed descendant can briefly remain a zombie until its new
            # parent reaps it; it must no longer be an executing process.
            deadline = time.monotonic() + 5
            while state.exists():
                try:
                    stopped = state.read_text().split(') ', 1)[1].startswith('Z ')
                except FileNotFoundError:
                    break
                if stopped:
                    break
                self.assertLess(time.monotonic(), deadline, 'descendant survived group cleanup')
                time.sleep(.01)
        finally:
            stop_process_group(process, grace_seconds=.1)
            process.stdout.close()

    def test_receipt_is_private_atomic_and_cleans_failed_temporary_file(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); output = root / 'result.json'
            output.write_text('{}'); output.chmod(0o644)
            smoke.save(output, {'status': 'complete'})
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            before = output.read_bytes()
            with patch('common.atomic_io.os.replace', side_effect=OSError('fixture replacement failure')):
                with self.assertRaises(OSError):
                    smoke.save(output, {'status': 'changed'})
            self.assertEqual(output.read_bytes(), before)
            self.assertEqual(list(root.iterdir()), [output])

    def test_clone_writes_the_exact_bytes_it_verified_before_source_edit(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); source = root / 'release'; source.mkdir()
            original = source / 'nested/code.py'; original.parent.mkdir()
            payload = b'print(1)\n'; original.write_bytes(payload)
            row = {'path': 'nested/code.py', 'bytes': len(payload),
                   'sha256': hashlib.sha256(payload).hexdigest()}
            document = source / 'internal_release_manifest.json'
            manifest_bytes = json.dumps({'files': [row], 'generated_files': []}).encode()
            document.write_bytes(manifest_bytes)
            target = root / 'copy'; mkdir = Path.mkdir

            def mkdir_then_edit(path, *args, **kwargs):
                result = mkdir(path, *args, **kwargs)
                if path == target / 'nested':
                    original.write_bytes(b'changed after verification\n')
                    document.write_bytes(b'{}')
                return result

            with patch.object(Path, 'mkdir', new=mkdir_then_edit):
                result = smoke.check_release_source(source, copy_to=target)
            self.assertEqual((target / row['path']).read_bytes(), payload)
            self.assertEqual((target / document.name).read_bytes(), manifest_bytes)
            self.assertEqual(result['manifest_sha256'], hashlib.sha256(manifest_bytes).hexdigest())

    def test_source_check_runs_without_git_or_verified_runtime_imports(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            checker = root / 'scripts/common/bootstrap/run_smoke.py'
            checker.parent.mkdir(parents=True)
            checker.write_bytes((HERE / checker.name).read_bytes())
            dependency = 'scripts/common/common/atomic_io.py'
            payload = b'# released dependency\n'
            row = {'path': dependency, 'bytes': len(payload),
                   'sha256': hashlib.sha256(payload).hexdigest()}
            (root / 'internal_release_manifest.json').write_text(
                json.dumps({'files': [row], 'generated_files': []}))
            command = [sys.executable, '-B', str(checker)]
            for flags in ('--check-source', '--execute'):
                with self.subTest(flags=flags):
                    result = subprocess.run(command + [flags], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(f'source release SHA or path mismatch: {dependency}', result.stderr)
                    self.assertIn('파일 경로 불일치', result.stderr)
                    self.assertIn(f'확인한 저장소: {root}', result.stderr)
                    self.assertFalse((root / 'logs').exists())
            path = root / dependency
            path.parent.mkdir(parents=True)
            path.write_bytes(payload)
            result = subprocess.run(command + ['--check-source'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['source_root'], str(root))

    def test_source_check_distinguishes_checkout_bytes_and_detects_crlf(self):
        payload = b'original\n'
        row = {'path': 'module.py', 'bytes': len(payload),
               'sha256': hashlib.sha256(payload).hexdigest()}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'internal_release_manifest.json').write_text(json.dumps({'files': [row], 'generated_files': []}))
            file = root / row['path']
            for altered, diagnosis in [
                (b'original\r\n', '줄바꿈 불일치(CRLF)'),
                (b'other\n', '파일 크기 불일치. 배포본 9바이트, 현재 6바이트'),
                (b'modified\n', '파일 내용 SHA-256 불일치'),
            ]:
                with self.subTest(diagnosis=diagnosis):
                    file.write_bytes(altered)
                    with self.assertRaises(smoke.ReleaseSourceMismatch) as error:
                        smoke.check_release_source(root)
                    self.assertIn(row['path'], str(error.exception))
                    self.assertIn(diagnosis, str(error.exception))
                    self.assertEqual(file.read_bytes(), altered)
            file.write_bytes(payload)
            self.assertEqual(smoke.check_release_source(root)['files'], 1)

    def test_source_copy_records_manifest_hash_without_requiring_an_announcement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'release'
            source.mkdir()
            payload = b'verified\n'
            row = {'path': 'code.py', 'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()}
            (source / row['path']).write_bytes(payload)
            document = source / 'internal_release_manifest.json'
            document.write_text(json.dumps({'files': [row], 'generated_files': []}))
            expected = smoke.sha(document)
            with patch.dict(os.environ, {'SPECTRA_RELEASE_MANIFEST_SHA256': '0' * 64}):
                receipt = smoke.check_release_source(source, copy_to=root / 'copy')
            self.assertEqual(receipt['manifest_sha256'], expected)
            self.assertEqual((root / 'copy' / row['path']).read_bytes(), payload)

    def test_plan_does_not_import_dependencies_or_touch_docker(self):
        p = subprocess.run([sys.executable, '-B', str(HERE/'run_smoke.py')], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        value = json.loads(p.stdout)
        self.assertEqual((value['writes'], value['network'], value['execute']), (0, 0, False))
        self.assertEqual(len(value['profile']['inputs']), 1)
        self.assertEqual(value['phase_coverage']['Phase-11']['status'], 'PLANNED')
        self.assertEqual(value['sample_steps'][-1]['id'], 'formal.integration')

    def test_docker_preflight_reports_access_failures_before_resource_inspection(self):
        cases = [
            (types.SimpleNamespace(returncode=1, stderr='permission denied connecting to docker.sock'), 'id -nG'),
            (types.SimpleNamespace(returncode=1, stderr='Cannot connect to the Docker daemon'), 'daemon 기동'),
            (types.SimpleNamespace(returncode=0, stdout=' \n'), 'daemon ID'),
            (FileNotFoundError('fixture docker missing'), 'docker 명령이 없다'),
            (subprocess.TimeoutExpired('docker', 15), '15초'),
            (PermissionError('fixture CLI execution denied'), 'CLI 실행 권한'),
        ]
        for result, message in cases:
            kwargs = {'side_effect': result} if isinstance(result, Exception) else {'return_value': result}
            with self.subTest(message=message), patch.object(smoke.subprocess, 'run', **kwargs) as run:
                with self.assertRaisesRegex(smoke.Refused, message):
                    smoke.check_namespace()
                self.assertEqual(run.call_count, 1)
                self.assertEqual(run.call_args.args[0], ['docker', 'info', '--format', '{{.ID}}'])
                self.assertEqual(run.call_args.kwargs['timeout'], 15)

    def test_manifest_scope_and_pins_cannot_be_replaced(self):
        data = json.loads(smoke.DEFAULT_MANIFEST.read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'manifest.json'
            for key, value in [('wg', 'RAN2'), ('bytes', 0), ('url', 'https://example.org/source.zip')]:
                altered = json.loads(json.dumps(data)); altered['inputs'][0][key] = value
                path.write_text(json.dumps(altered))
                with self.assertRaises(smoke.Refused):
                    smoke.manifest(path)

    def test_internal_entry_refuses_original_repository_before_import_or_query(self):
        with patch.object(smoke.subprocess, 'check_output') as docker:
            with self.assertRaisesRegex(smoke.Refused, 'work identity'):
                smoke.local_step('reference-identities', smoke.ROOT)
            docker.assert_not_called()

    def test_created_service_requires_evidence_from_this_run_and_daemon(self):
        root = Path('/fixture/smoke/source')
        password = credentials.generate_neo4j_password()
        inspection = types.SimpleNamespace(returncode=0, stdout=json.dumps([
            self.docker_container('fixture', root, password)]).encode())
        def read_docker(argv, **_kwargs):
            return (types.SimpleNamespace(returncode=0, stdout='fixture-daemon\n')
                    if argv[:2] == ['docker', 'info'] else inspection)

        with patch.object(smoke.subprocess, 'run', side_effect=read_docker) as docker:
            for step in ('infra.neo4j', 'infra.qdrant'):
                with self.subTest(step=step), self.assertRaisesRegex(smoke.Refused, 'could not establish'):
                    smoke.inspect_created_service(step, Path('/fixture/other/source'),
                                                  'fixture-daemon', 'synthetic-new-run-password')
            docker.reset_mock()
            with self.assertRaisesRegex(smoke.Refused, 'daemon identity changed'):
                smoke.inspect_created_service('infra.qdrant', root, 'other-daemon', password)
            docker.assert_called_once_with(['docker', 'info', '--format', '{{.ID}}'],
                                           capture_output=True, text=True, timeout=15)

    def test_execute_records_container_before_next_step_and_after_later_provisioning_failure(self):
        from common import axis

        neo4j = axis.neo4j_instance('RAN1')['container']
        created = {}

        def source_copy(_source, *, copy_to):
            copy_to.mkdir()
            return {'files': 0}

        def start_step(argv, *, cwd, env, stdout, **_kwargs):
            password = env['NEO4J_PASSWORD']
            if 'scripts/common/infra/provision_neo4j_instance.py' in argv:
                created[neo4j] = self.docker_container(neo4j, cwd, password)
            if '--_step' in argv:
                identity = argv[argv.index('--_step') + 1]
                stdout.write((json.dumps(self.adapter_receipt(identity)) + '\n').encode())
                if identity == 'graph-ready':
                    result = json.loads((cwd.parent / 'result.json').read_text())
                    self.assertEqual([row['name'] for row in result['created_services']], [neo4j])
            failed = argv[:2] == ['docker', 'compose']
            if failed:
                created['qdrant'] = self.docker_container('qdrant', cwd, password)
            return types.SimpleNamespace(wait=lambda **_kwargs: 0, returncode=int(failed))

        def inspect(argv, **_kwargs):
            if argv[:2] == ['docker', 'info']:
                return types.SimpleNamespace(returncode=0, stdout='fixture-daemon\n')
            self.assertEqual(argv[:3], ['docker', 'container', 'inspect'])
            return types.SimpleNamespace(returncode=0, stdout=json.dumps([created[argv[-1]]]).encode())

        modules = {'doctor': types.SimpleNamespace(
                       Report=lambda: types.SimpleNamespace(count=lambda _kind: 0),
                       check_model=lambda _report: None),
                   'torch': types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False))}
        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            self.isolate_resources(stack)
            stack.enter_context(patch.dict(sys.modules, modules))
            stack.enter_context(patch.object(smoke, 'check_namespace', return_value={
                'neo4j_uri': 'bolt://fixture.invalid:7687', 'daemon_id': 'fixture-daemon'}))
            stack.enter_context(patch.object(smoke, 'check_release_source', side_effect=source_copy))
            stack.enter_context(patch.object(smoke, 'download', return_value={'sha256': 'fixture-sha'}))
            stack.enter_context(patch.object(smoke.subprocess, 'run', side_effect=inspect))
            stack.enter_context(patch.object(smoke.subprocess, 'Popen', side_effect=start_step))
            stack.enter_context(patch.object(credentials, 'generate_neo4j_password', return_value='synthetic-run-password'))
            args = types.SimpleNamespace(work_dir=Path(temporary) / 'run', allow_cpu=True)
            with self.assertRaisesRegex(smoke.Refused, 'original smoke step failed: infra.qdrant'):
                smoke.execute(args, smoke.manifest(smoke.DEFAULT_MANIFEST))
            receipt = (args.work_dir / 'result.json').read_text()
        self.assertNotIn('synthetic-run-password', receipt)
        self.assertEqual(json.loads(receipt)['status'], 'FAIL')
        self.assertEqual(json.loads(receipt)['created_services'], [
            {'name': name, 'container_id': name + '-fixture-id', 'image_id': name + '-fixture-image-id',
             'image': name + ':fixture', 'volumes': [{'name': name + '-fixture-volume', 'destination': '/data'}]}
            for name in (neo4j, 'qdrant')])

    def test_compose_project_matches_checked_volume_despite_inherited_override(self):
        from common import axis

        inspected = []
        compose_calls = []
        neo4j = axis.neo4j_instance('RAN1')['container']
        created = {}

        def inspect_absent(argv, **_kwargs):
            inspected.append(argv)
            if argv[:2] == ['docker', 'info']:
                return types.SimpleNamespace(returncode=0, stdout='fixture-daemon\n')
            if argv == ['docker', 'container', 'inspect', neo4j] and neo4j in created:
                return types.SimpleNamespace(returncode=0, stdout=json.dumps([created[neo4j]]).encode())
            return types.SimpleNamespace(returncode=1, stderr=b'No such object')

        def source_copy(_source, *, copy_to):
            copy_to.mkdir()
            return {'files': 0}

        def start_step(argv, **kwargs):
            if 'scripts/common/infra/provision_neo4j_instance.py' in argv:
                created[neo4j] = self.docker_container(neo4j, kwargs['cwd'], kwargs['env']['NEO4J_PASSWORD'])
            if argv[:2] == ['docker', 'compose']:
                compose_calls.append((argv, kwargs['env']))
                raise smoke.Refused('fixture stops before compose can access Docker')
            if '--_step' in argv:
                identity = argv[argv.index('--_step') + 1]
                kwargs['stdout'].write((json.dumps(self.adapter_receipt(identity)) + '\n').encode())
            return types.SimpleNamespace(wait=lambda **_kwargs: 0, returncode=0)

        modules = {'doctor': types.SimpleNamespace(
                       Report=lambda: types.SimpleNamespace(count=lambda _kind: 0),
                       check_model=lambda _report: None),
                   'torch': types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False))}
        inherited = {'COMPOSE_PROJECT_NAME': 'existing-project',
                     'NEO4J_URI': 'bolt://other-db.invalid:19001',
                     'NEO4J_BOLT': 'bolt://different-db.invalid:19002',
                     'NEO4J_PORT_BASE': '19003'}
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            from common import source_http

            self.isolate_resources(stack)
            stack.enter_context(patch.dict(os.environ, inherited))
            os.environ.pop(source_http.SOURCE_USER_AGENT_ENV, None)
            source_label = 'SPECTRA/1.0 (approved-test)'
            stack.enter_context(patch.object(source_http, 'env_file_values',
                                             return_value={source_http.SOURCE_USER_AGENT_ENV: source_label}))
            stack.enter_context(patch.dict(sys.modules, modules))
            stack.enter_context(patch.object(smoke.subprocess, 'run', side_effect=inspect_absent))
            stack.enter_context(patch.object(smoke.subprocess, 'check_output', return_value=b'fixture-daemon\n'))
            stack.enter_context(patch.object(smoke.subprocess, 'Popen', side_effect=start_step))
            sockets = stack.enter_context(patch.object(smoke.socket, 'socket'))
            sockets.return_value.__enter__.return_value.connect_ex.return_value = 1
            stack.enter_context(patch.object(smoke, 'check_release_source', side_effect=source_copy))
            stack.enter_context(patch.object(smoke, 'download', return_value={'sha256': 'fixture-sha'}))
            args = types.SimpleNamespace(work_dir=Path(tmp) / 'run', allow_cpu=True)
            data = smoke.manifest(smoke.DEFAULT_MANIFEST)
            with self.assertRaisesRegex(smoke.Refused, 'fixture stops before compose'):
                smoke.execute(args, data)
            from common import axis, credentials
            fixture_env = credentials.env_file_values(args.work_dir / 'source/.env')
            self.assertEqual(fixture_env['NEO4J_URI'], axis.bolt_uri('RAN1'))
            self.assertEqual(fixture_env['NEO4J_USER'], 'neo4j')
            self.assertTrue(fixture_env['NEO4J_PASSWORD'])
            self.assertEqual((args.work_dir / 'source/.env').stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads((args.work_dir / 'result.json').read_text())['namespace']['daemon_id'],
                             'fixture-daemon')
            namespace = json.loads((args.work_dir / 'result.json').read_text())['namespace']
            self.assertEqual(namespace['neo4j_uri'], fixture_env['NEO4J_URI'])
            child_env = compose_calls[0][1]
            self.assertEqual(child_env['NEO4J_URI'], fixture_env['NEO4J_URI'])
            self.assertEqual(child_env[source_http.SOURCE_USER_AGENT_ENV], source_label)
            self.assertNotIn(source_http.SOURCE_USER_AGENT_ENV, os.environ)
            self.assertNotIn(source_http.SOURCE_USER_AGENT_ENV, fixture_env)
            self.assertNotIn('NEO4J_BOLT', child_env)
            self.assertNotIn('NEO4J_PORT_BASE', child_env)
            self.assertEqual({key: os.environ[key] for key in inherited}, inherited)

        self.assertEqual(len(compose_calls), 1)
        self.assertEqual(sum(argv[:2] == ['docker', 'info'] for argv in inspected), 2)
        argv, env = compose_calls[0]
        self.assertEqual(env['COMPOSE_PROJECT_NAME'], 'existing-project')
        project = argv[argv.index('--project-name') + 1]
        self.assertEqual(project, 'qdrant')
        self.assertIn(['docker', 'volume', 'inspect', project + '_qdrant-data'], inspected)
        self.assertNotIn(['docker', 'volume', 'inspect', 'existing-project_qdrant-data'], inspected)

    def test_internal_entry_refuses_other_root_or_daemon(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root/'.smoke-work.json'
            value = {'source_root': str(root), 'official_sha256': smoke.manifest(smoke.DEFAULT_MANIFEST)['inputs'][0]['sha256'], 'daemon_id': 'own-daemon'}
            marker.write_text(json.dumps(dict(value, source_root='/different-source')))
            with patch.object(smoke.subprocess, 'check_output') as docker:
                with self.assertRaisesRegex(smoke.Refused, 'work/source identity'):
                    smoke.work_identity(root)
                docker.assert_not_called()
            marker.write_text(json.dumps(value))
            with patch.object(smoke.subprocess, 'check_output', return_value=b'other-daemon\n'):
                with self.assertRaisesRegex(smoke.Refused, 'daemon identity'):
                    smoke.work_identity(root)

    def test_clone_only_release_payloads_and_reject_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root/'release'; source.mkdir()
            (source/'code.py').write_text('print(1)\n'); (source/'data').mkdir(); (source/'data'/'host-db').write_text('private')
            row = {'path': 'code.py', 'bytes': 9, 'sha256': smoke.sha(source/'code.py')}
            metadata = {'files': [row], 'generated_files': []}
            (source/'internal_release_manifest.json').write_text(json.dumps(metadata))
            subprocess.run(['git', '-c', 'init.templateDir=', 'init', '--quiet', str(root)], check=True)
            result = smoke.check_release_source(source, copy_to=root/'copy')
            self.assertEqual(result['files'], 1)
            self.assertFalse((root/'copy'/'data').exists())
            self.assertTrue((root/'copy'/'.git').is_dir())
            copied_root = subprocess.check_output(
                ['git', '-C', str(root/'copy'), 'rev-parse', '--show-toplevel'], text=True).strip()
            self.assertEqual(Path(copied_root).resolve(), (root/'copy').resolve())
            self.assertEqual(subprocess.check_output(
                ['git', '-C', str(root/'copy'), 'remote'], text=True).strip(), '')
            self.assertNotEqual(subprocess.run(
                ['git', '-C', str(root/'copy'), 'rev-parse', '--verify', 'HEAD'],
                capture_output=True).returncode, 0)
            self.assertEqual(list((root/'copy'/'.git'/'hooks').glob('*')), [])
            (source/'code.py').write_text('print(2)\n')
            with self.assertRaisesRegex(smoke.Refused, 'SHA or path mismatch'):
                smoke.check_release_source(source, copy_to=root/'drift')

    def test_clone_refuses_escape_symlink_or_corpus_declaration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root/'release'; source.mkdir()
            outside = root/'outside'; outside.write_bytes(b'x')
            (source/'link').symlink_to(outside)
            for relative in ['../outside', '/outside', 'data/private', 'link']:
                metadata = {'files': [{'path': relative, 'bytes': 1, 'sha256': hashlib.sha256(b'x').hexdigest()}], 'generated_files': []}
                (source/'internal_release_manifest.json').write_text(json.dumps(metadata))
                with self.assertRaises(smoke.Refused):
                    smoke.check_release_source(source, copy_to=root/('copy'+str(len(list(root.iterdir())))))

    def download_fixture(self, final_url=None, wrong_hash=False):
        docx_bytes = io.BytesIO()
        with zipfile.ZipFile(docx_bytes, 'w') as z:
            z.writestr('word/document.xml', '<w:document/>')
        outer = io.BytesIO()
        with zipfile.ZipFile(outer, 'w') as z:
            z.writestr('38211-j50.docx', docx_bytes.getvalue())
        payload = outer.getvalue()
        row = {'url': 'https://www.3gpp.org/fixture.zip', 'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest(), 'docx_member': '38211-j50.docx'}
        if wrong_hash:
            row['sha256'] = '0'*64
        class Response:
            status_code = 200
            url = final_url or row['url']
            headers = {'Content-Length': str(len(payload))}
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def iter_content(self, chunk_size): return iter([payload])
        return row, Response()

    def test_official_download_crc_and_actual_docx_sha(self):
        row, response = self.download_fixture()
        # A proxy can change the wire length without changing the decoded ZIP.
        response.headers = {'Content-Encoding': 'gzip', 'Content-Length': '100'}
        with tempfile.TemporaryDirectory() as tmp, patch('requests.get', return_value=response):
            result = smoke.download(row, Path(tmp))
            self.assertEqual(result['sha256'], row['sha256'])
            self.assertEqual(result['bytes'], row['bytes'])
            self.assertGreater(result['docx_bytes'], 0)
            self.assertTrue((Path(tmp)/result['docx_path']).is_file())

    def test_redirect_and_hash_mismatch_never_extract_docx(self):
        for final_url, wrong_hash in [('https://other.example/file.zip', False), (None, True)]:
            row, response = self.download_fixture(final_url, wrong_hash)
            with tempfile.TemporaryDirectory() as tmp, patch('requests.get', return_value=response) as get:
                with self.assertRaisesRegex(smoke.Refused, '공식 TS ZIP 다운로드 실패'):
                    smoke.download(row, Path(tmp))
                self.assertEqual([path for path in Path(tmp).rglob('*') if path.is_file()], [])
                get.assert_called_once()

    def readiness_fixture(self, value=1):
        class Transient(RuntimeError): pass
        class AuthenticationFailure(RuntimeError): pass
        driver = MagicMock()
        driver.__enter__.return_value = driver
        driver.session.return_value.__enter__.return_value.run.return_value.single.return_value = {'ready': value}
        factory = MagicMock(return_value=driver)
        modules = {'neo4j': types.SimpleNamespace(GraphDatabase=types.SimpleNamespace(driver=factory), Query=lambda text, **kwargs: text),
                   'neo4j.exceptions': types.SimpleNamespace(ServiceUnavailable=Transient, SessionExpired=Transient)}
        return factory, driver, modules, Transient, AuthenticationFailure

    def test_external_readiness_retries_only_transient_then_reads_one(self):
        factory, driver, modules, transient, _ = self.readiness_fixture()
        factory.side_effect = [transient('initial reset'), driver]
        with patch.dict(sys.modules, modules), patch.object(smoke.time, 'sleep'):
            self.assertEqual(smoke.wait_graph_ready(('dummy', 'fixture'), 'bolt://fixture')['attempts'], 2)
        driver.verify_connectivity.assert_called_once()
        query = driver.session.return_value.__enter__.return_value.run.call_args.args[0]
        self.assertEqual(query, 'RETURN 1 AS ready')

    def test_external_readiness_rejects_persistent_failure_with_deadline(self):
        factory, _, modules, transient, _ = self.readiness_fixture()
        factory.side_effect = transient('still unavailable')
        with patch.dict(sys.modules, modules), patch.object(smoke.time, 'monotonic', side_effect=[0, 181]):
            with self.assertRaisesRegex(smoke.Refused, 'finite deadline'):
                smoke.wait_graph_ready(('dummy', 'fixture'), 'bolt://fixture')

    def test_external_readiness_does_not_retry_auth_or_incorrect_result(self):
        factory, _, modules, _, auth = self.readiness_fixture()
        factory.side_effect = auth('credential rejected')
        with patch.dict(sys.modules, modules):
            with self.assertRaises(auth):
                smoke.wait_graph_ready(('dummy', 'fixture'), 'bolt://fixture')
        self.assertEqual(factory.call_count, 1)
        _, _, modules, _, _ = self.readiness_fixture(value=True)
        with patch.dict(sys.modules, modules):
            with self.assertRaisesRegex(smoke.Refused, 'unexpected value'):
                smoke.wait_graph_ready(('dummy', 'fixture'), 'bolt://fixture')


if __name__ == '__main__':
    unittest.main()
