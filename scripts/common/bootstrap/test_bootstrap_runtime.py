#!/usr/bin/env python3
"""test_bootstrap_runtime.py — 구축 잠금·재개·모델 계약을 임시 파일과 대역으로 검사한다.

Spec: docs/common/process/internal_deployment_readiness.md 작업 2·4
Ontology: 구축 입력·산출·모델의 내용 신원.
Cycle: 로컬 설치 검증
배경: 기존 DB·서비스·모델을 호출하지 않고 잘못된 재개를 검출한다.
사용: python3 -m unittest discover -s scripts/common/bootstrap -p test_bootstrap_runtime.py -v
LLM 호출: 없음. 네트워크·DB 접근: 없음.
"""
from __future__ import annotations

from contextlib import ExitStack, nullcontext, redirect_stderr, redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bootstrap_runtime as rt
import doctor
import run_bootstrap as runner
import stage_graph
import embedding_registry as registry


class DoctorExecutionModeTests(unittest.TestCase):
    """로컬 환경 점검과 명시적인 별도 CLI 점검의 실행 경계를 검사한다."""

    def run_doctor(self, *args, agent_fails=False):
        with ExitStack() as stack:
            mocks = {}
            for name in ('check_python', 'check_tools', 'check_gpu', 'check_disk',
                         'check_resources', 'check_ports', 'check_env', 'check_network',
                         'check_model', 'fetch_model'):
                mocks[name] = stack.enter_context(patch.object(doctor, name))
            mocks['check_python'].side_effect = lambda rep, **kw: rep.add('local', 'OK', 'fixture')

            def check_agent(rep, *, probe=False):
                rep.add('agent', 'FAIL' if agent_fails else 'OK', 'fixture agent')

            mocks['check_agent'] = stack.enter_context(patch.object(doctor, 'check_agent', side_effect=check_agent))
            stack.enter_context(patch.object(sys, 'argv', ['doctor.py', *args]))
            stack.enter_context(patch.dict(os.environ, {'SPECTRA_AGENT_RUNNER_CONFIG': 'missing-runner.json'}))
            stack.enter_context(redirect_stdout(io.StringIO()))
            return doctor.main(), mocks

    def test_neo4j_password_checked_only_for_the_database_being_started(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(doctor.credentials, "ENV_FILE") as path, \
             patch.object(doctor.credentials, "env_file_values", return_value={"NEO4J_PASSWORD": "-private-test"}):
            path.exists.return_value = True
            for value, smoke, expected in [
                ("", False, "FAIL"), ("-private-test", False, "FAIL"),
                ("valid-private-test", False, "OK"), ("-private-test", True, "OK"),
            ]:
                os.environ["NEO4J_PASSWORD"] = value
                report = doctor.Report()
                doctor.check_env(report, smoke=smoke)
                self.assertEqual(report.count(expected), 1)
                self.assertNotIn("private-test", str(report.rows))

    def test_local_environment_check_does_not_read_or_call_child_cli(self):
        code, checks = self.run_doctor('--no-network', agent_fails=True)
        self.assertEqual(code, 0)
        checks['check_agent'].assert_not_called()
        checks['check_network'].assert_not_called()
        checks['check_model'].assert_called_once()

    def test_local_model_fetch_is_independent_of_optional_cli_configuration(self):
        code, checks = self.run_doctor('--no-network', '--fetch-model', agent_fails=True)
        self.assertEqual(code, 0)
        checks['check_agent'].assert_not_called()
        checks['fetch_model'].assert_called_once_with()

    def test_install_plan_checks_model_without_fetching_or_calling_child_cli(self):
        code, checks = self.run_doctor('--no-network', '--plan', agent_fails=True)
        self.assertEqual(code, 0)
        checks['check_agent'].assert_not_called()
        checks['fetch_model'].assert_not_called()
        self.assertTrue(checks['check_model'].call_args.kwargs['plan'])

    def test_explicit_agent_check_preserves_failure_and_probe_selection(self):
        for args, probe in ((['--agent-only'], False),
                            (['--agent-only', '--probe-agent'], True),
                            (['--no-network', '--probe-agent'], True)):
            with self.subTest(args=args):
                code, checks = self.run_doctor(*args, agent_fails=True)
                self.assertEqual(code, 1)
                self.assertEqual(checks['check_agent'].call_args.kwargs, {'probe': probe})
                if '--agent-only' in args:
                    for name in ('check_python', 'check_network', 'check_model'):
                        checks[name].assert_not_called()


class CommandScopeTests(unittest.TestCase):
    def test_empty_workspace_guard_uses_selected_document_kind(self):
        spec_guard, meeting_guard, email_guard = Mock(), Mock(), Mock()
        modules = {'bounded_spec_sources': SimpleNamespace(require_empty_workspace=spec_guard),
                   'bounded_meetings': SimpleNamespace(require_empty_workspace=meeting_guard),
                   'bounded_email': SimpleNamespace(require_empty_workspace=email_guard)}
        root = Path('/fixture/project')
        for kind, chosen in (('TS', spec_guard), ('TR', spec_guard),
                             ('tdoc', meeting_guard), ('meetings', spec_guard),
                             ('CR', spec_guard), ('email', email_guard)):
            for guard in (spec_guard, meeting_guard, email_guard):
                guard.reset_mock()
            scope = {'build_mode': 'bounded', 'selection': {'data_kinds': [kind]}}
            with self.subTest(kind=kind), patch.dict(sys.modules, modules):
                runner.require_empty_bounded_workspace(root, scope)
                chosen.assert_called_once_with(root, scope)
                for guard in (spec_guard, meeting_guard, email_guard):
                    if guard is not chosen:
                        guard.assert_not_called()

    def test_plan_reports_actual_wg_processing_scope_without_accessing_inputs(self):
        graph = stage_graph.load()
        picked = [step for step in stage_graph.expand(graph)
                  if step.stage_id == 'p8.embed' and step.wg == 'RAN1']
        self.assertEqual(len(picked), 1)
        self.assertIn('RAN1', picked[0].processing_scope)
        self.assertIn('전체', picked[0].processing_scope)
        output = io.StringIO()
        with patch.object(runner, 'seeds_missing', return_value=[]), \
                patch.object(runner, 'env_missing', return_value=[]), \
                patch.object(stage_graph, 'load_scope', return_value={'wgs': ['RAN1']}), \
                patch.object(runner.cq_scope_preflight, 'audit', return_value={'missing': []}), \
                redirect_stdout(output):
            runner.plan(picked, {'steps': {}}, graph)
        self.assertIn('처리 범위:', output.getvalue())
        self.assertIn('보관 CR 청크 전체', output.getvalue())

    def test_display_preserves_external_path_with_same_root_prefix(self):
        root = Path('/fixture/project')
        with patch.object(runner, 'PROJECT_ROOT', root):
            self.assertEqual(
                runner.show([str(root / 'scripts/task.py'), '/fixture/project-other/input', '--flag']),
                'scripts/task.py /fixture/project-other/input --flag')
            self.assertEqual(runner.show('echo fixture'), 'echo fixture')

    def test_company_command_uses_recorded_threshold(self):
        step = stage_graph.Step('p1.jsonld.company', 'RAN2', 'parse', Path('company.py'), [], None)
        for value in (1, 10):
            with patch.object(stage_graph, 'load_scope', return_value={'company_min_tdocs': value}):
                self.assertEqual(runner.command(step)[-2:], ['--min-company-tdocs', str(value)])
        with patch.object(stage_graph, 'load_scope', return_value={'company_min_tdocs': True}):
            with self.assertRaises(ValueError):
                runner.command(step)


class GraphEntryGuardTests(unittest.TestCase):
    @staticmethod
    def ts_scope():
        scope = {'wgs': ['RAN1'], 'requested': {'RAN1': None}, 'full': False,
                 'company_min_tdocs': 10}
        scope.update(runner.bounded_scope.selection_from_options(
            build_mode='bounded', data_kinds=['TS'], specs=['RAN1:38.214'], releases=[18],
            wgs=scope['wgs'], requested=scope['requested']))
        return scope

    def test_saved_ts_scope_selects_thirteen_actions_without_widening(self):
        scope = self.ts_scope()
        with patch.object(sys, 'argv', ['run_bootstrap.py', '--execute']), \
                patch.object(stage_graph, 'load_scope', return_value=scope), \
                patch.object(runner, 'load_state', return_value={'steps': {}}), \
                patch.object(runner, 'execute', return_value=0) as execute:
            self.assertEqual(runner._main(), 0)
        picked = execute.call_args.args[0]
        self.assertEqual(len(picked), 13)
        self.assertEqual({step.wg for step in picked}, {'RAN1'})
        self.assertTrue(all(step.stage_id.startswith('bounded.ts.') for step in picked))
        self.assertNotIn('p5.prepare.mappings', [step.stage_id for step in picked])

    def test_missing_scope_never_enters_execution_or_reads_state(self):
        with patch.object(sys, 'argv', ['run_bootstrap.py', '--execute']), \
                patch.object(stage_graph, 'load_scope', return_value=None), \
                patch.object(runner, 'load_state') as state, \
                patch.object(runner, 'execute') as execute, redirect_stdout(io.StringIO()):
            self.assertEqual(runner._main(), 2)
        state.assert_not_called()
        execute.assert_not_called()

    def test_retry_inherits_listing_stop_before_preflight_plan_and_execution(self):
        end = 'bounded.meetings.urls'
        key = end + '@RAN1'
        requested = {'RAN1': [121, 121]}
        scope = {'wgs': ['RAN1'], 'requested': requested, 'full': False, 'company_min_tdocs': 10,
                 'meetings': {'RAN1': ['TSGR1_121']}}
        scope.update(runner.bounded_scope.selection_from_options(
            build_mode='bounded', data_kinds=['tdoc'], wgs=scope['wgs'], requested=requested))
        for mode, status in [(['--check-scope'], 'failed'), ([], 'running'), (['--execute'], 'failed')]:
            state = {'steps': {key: {'status': status, 'until': end}}}
            argv = ['run_bootstrap.py', *mode, '--retry-step', key]
            with self.subTest(mode=mode), patch.object(sys, 'argv', argv), \
                    patch.object(stage_graph, 'load_scope', return_value=scope), \
                    patch.object(runner, 'load_state', return_value=state), \
                    patch.object(runner.cq_scope_preflight, 'audit') as audit, \
                    patch.object(runner.cq_scope_preflight, 'require'), \
                    patch.object(runner, 'plan') as plan, \
                    patch.object(runner, 'execute', return_value=0) as execute, redirect_stdout(io.StringIO()):
                self.assertEqual(runner._main(), 0)
                if '--check-scope' in mode:
                    picked = audit.call_args.args[1]
                elif mode:
                    picked = execute.call_args.args[0]
                    self.assertEqual(execute.call_args.kwargs['until'], end)
                else:
                    picked = plan.call_args.args[0]
                self.assertEqual([s.stage_id for s in picked], ['bounded.meetings.preflight', end])
                argv.extend(['--until', 'bounded.meetings.download'])
                with self.assertRaisesRegex(runner.Refused, '--until bounded.meetings.urls'):
                    runner._main()

    def test_direct_retry_cannot_widen_the_wg_or_stage_range(self):
        end = 'bounded.meetings.urls'
        start = 'bounded.meetings.preflight'
        key = end + '@RAN1'
        requested = {'RAN1': [121, 121], 'RAN2': [120, 120]}
        scope = {'wgs': list(requested), 'requested': requested, 'full': False, 'company_min_tdocs': 10,
                 'meetings': {'RAN1': ['TSGR1_121'], 'RAN2': ['TSGR2_120']}}
        scope.update(runner.bounded_scope.selection_from_options(
            build_mode='bounded', data_kinds=['tdoc'], wgs=scope['wgs'], requested=requested))
        state = {'steps': {}}
        argv = ['run_bootstrap.py', '--execute', '--wg', 'RAN1', '--from', start, '--until', end]
        with patch.object(sys, 'argv', argv), patch.object(stage_graph, 'load_scope', return_value=scope), \
                patch.object(runner, 'load_state', return_value=state), \
                patch.object(runner, 'execute', return_value=0) as execute, redirect_stdout(io.StringIO()):
            self.assertEqual(runner._main(), 0)
            filters = execute.call_args.kwargs['filters']
            self.assertEqual(filters, {'wgs': ['RAN1'], 'start': start})
            state['steps'][key] = {'status': 'failed', 'until': end, 'filters': filters}
            for flags in ([], ['--from', start], ['--wg', 'RAN1']):
                argv[:] = ['run_bootstrap.py', '--execute', '--retry-step', key, *flags]
                with self.assertRaisesRegex(runner.Refused, '--wg.*--from'):
                    runner._main()
            execute.assert_called_once()
            argv.extend(['--from', start])
            self.assertEqual(runner._main(), 0)
            self.assertEqual([s.key for s in execute.call_args.args[0]], [start + '@RAN1', key])

    def test_default_plan_identifies_saved_mode_without_executing(self):
        for mode in ('bounded', 'full'):
            scope = self.ts_scope() if mode == 'bounded' else {'wgs': ['RAN1'], 'build_mode': 'full'}
            output = io.StringIO()
            with self.subTest(mode=mode), patch.object(sys, 'argv', ['run_bootstrap.py']), \
                    patch.object(stage_graph, 'load_scope', return_value=scope), \
                    patch.object(runner, 'load_state', return_value={'steps': {}}), \
                    patch.object(runner, 'plan') as plan, patch.object(runner, 'execute') as execute, \
                    redirect_stdout(output):
                self.assertEqual(runner._main(), 0)
                self.assertIn('계획 조회: 구축 작업을 실행하지 않습니다', output.getvalue())
                self.assertIn(f'scope.json · 모드 {mode}', output.getvalue())
                plan.assert_called_once()
                execute.assert_not_called()

    def test_from_selection_cannot_bypass_global_graph_validation(self):
        real = stage_graph.load()
        missing_version = deepcopy(real)
        missing_version.pop('dataflow_contract_version')
        invalid_later = deepcopy(real)
        next(s for s in invalid_later['stages'] if s['id'] == 'p9.embed')['requires'] = ['absent']
        for graph in (missing_version, invalid_later):
            with self.subTest(version=graph.get('dataflow_contract_version')), ExitStack() as stack:
                stack.enter_context(patch.object(sys, 'argv', [
                    'run_bootstrap.py', '--execute', '--wg', 'RAN1',
                    '--from', 'p6.parse', '--until', 'p6.embed']))
                stack.enter_context(patch.object(stage_graph, 'load', return_value=graph))
                select = stack.enter_context(patch.object(runner, 'select',
                    side_effect=AssertionError('selection must follow the global check')))
                execute = stack.enter_context(patch.object(runner, 'execute',
                    side_effect=AssertionError('no execution of an invalid graph')))
                state = stack.enter_context(patch.object(runner, 'load_state',
                    side_effect=AssertionError('no state access for an invalid graph')))
                with self.assertRaisesRegex(runner.Refused, '단계 선행 조건 오류'):
                    runner._main()
                select.assert_not_called()
                execute.assert_not_called()
                state.assert_not_called()

    def test_valid_global_graph_keeps_the_requested_partial_wg_execution(self):
        real = stage_graph.load()
        with patch.object(sys, 'argv', ['run_bootstrap.py', '--execute', '--wg', 'RAN1',
                                       '--from', 'p6.parse', '--until', 'p6.embed']), \
                patch.object(stage_graph, 'load', return_value=real), \
                patch.object(stage_graph, 'load_scope', return_value={'wgs': ['RAN1']}), \
                patch.object(runner, 'load_state', return_value={'steps': {}}), \
                patch.object(runner, 'execute', return_value=0) as execute:
            self.assertEqual(runner._main(), 0)
        picked = execute.call_args.args[0]
        self.assertEqual({step.wg for step in picked}, {'RAN1'})
        self.assertEqual((picked[0].stage_id, picked[-1].stage_id), ('p6.parse', 'p6.embed'))
        self.assertNotIn('gate.input_order', [step.stage_id for step in picked])


class StatusReadTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.directory = self.root / "logs/common/bootstrap"

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def test_empty_status_never_creates_files_or_probes_services(self):
        with patch.object(runner, 'PROJECT_ROOT', self.root), \
                patch.object(sys, 'argv', ['run_bootstrap.py', '--status', '--json']), ExitStack() as stack:
            for owner, name in ((runner.stage_graph, 'load'), (runner, 'bootstrap_lock'),
                                (runner, 'save_state'), (runner, 'load_state'),
                                (runner.subprocess, 'run'), (runner.socket, 'socket')):
                stack.enter_context(patch.object(owner, name, side_effect=AssertionError('read-only status')))
            output = stack.enter_context(redirect_stdout(io.StringIO()))
            self.assertEqual(runner.main(), 0)
            snapshot = json.loads(output.getvalue())
        self.assertEqual(snapshot['bootstrap_lock'], 'absent')
        self.assertEqual(snapshot['recorded_steps']['done'], 0)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_status_works_without_site_packages(self):
        code = ("import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                "import run_bootstrap as r; r.PROJECT_ROOT=Path(sys.argv[2]); "
                "sys.argv=['run_bootstrap.py','--status','--json']; sys.exit(r.main())")
        result = subprocess.run([sys.executable, '-B', '-S', '-c', code, str(HERE), str(self.root)],
                                capture_output=True, text=True, timeout=10, check=True)
        self.assertEqual(json.loads(result.stdout)['bootstrap_lock'], 'absent')
        self.assertEqual(list(self.root.iterdir()), [])

    def test_running_record_and_held_lock_have_distinct_meanings(self):
        self.write(self.directory / 'state.json', {'steps': {
            'bounded.meetings.urls@RAN1': {'status': 'running', 'until': 'bounded.meetings.urls'}}})
        self.assertEqual(runner.status_snapshot(self.root)['bootstrap_lock'], 'absent')
        with rt.bootstrap_lock(self.root):
            snapshot = runner.status_snapshot(self.root)
            self.assertEqual(snapshot['bootstrap_lock'], 'held')
            with patch.dict(os.environ):
                os.environ.pop(rt.LOCK_ENV, None)
                with self.assertRaises(rt.Refused), rt.bootstrap_lock(self.root):
                    pass
        snapshot = runner.status_snapshot(self.root)
        self.assertEqual(snapshot['bootstrap_lock'], 'available')
        self.assertEqual(snapshot['recorded_steps']['running'], 1)
        self.assertEqual(snapshot['attention_steps'][0]['until'], 'bounded.meetings.urls')
        self.assertIn('현재 실행 중이라는 뜻은 아닙니다', snapshot['next_action'])

    def test_bounded_summary_never_copies_payload_urls_errors_or_secrets(self):
        secret = 'https://{fixture_user}:{fixture_password}@example.net/secret?token={fixture_token}'
        self.write(self.directory / 'scope.json', {'wgs': ['RAN1'], 'build_mode': 'full', 'secret': secret})
        self.write(self.directory / 'state.json', {
            'steps': {f'p0.task{n}@RAN1': {'status': 'failed', 'detail': secret, 'until': secret} for n in range(30)},
            'context': {'private': secret}, 'artifacts': {secret: 'x' * 10000}})
        logs = self.root / 'logs/tsg/RAN/formal/RAN1/phase-0/urls'
        self.write(logs / 'downloads.json', {
            'scope': {'meetings': {'TSGR1_123': 3}}, 'files': {secret: {'error': secret}},
            'complete': False, 'failures': [
                {'kind': 'http_403', 'reason': 'HTTPError', 'error': secret},
                {'reason': 'HTTPError', 'error': secret}, {'kind': secret, 'reason': secret}]})
        self.write(logs / 'file-receipts' / ('0' * 64 + '.json'), {'url': secret})
        snapshot = runner.status_snapshot(self.root)
        output = io.StringIO()
        with redirect_stdout(output):
            runner.print_status(snapshot, as_json=True)
        self.assertLess(len(output.getvalue()), 6000)
        self.assertNotIn(secret, output.getvalue())
        self.assertEqual(len(snapshot['attention_steps']), 6)
        self.assertEqual(snapshot['recorded_steps']['failed'], 30)
        self.assertEqual(snapshot['downloads'][0], {
            'wg': 'RAN1', 'checkpoint_files': 1, 'total_files': 3, 'journal_records': 1,
            'complete': False, 'failure_counts': {'http_403': 1, 'http_unclassified': 1, 'other': 1}})
        self.assertFalse(snapshot['files_sha_verified_now'])

    def test_status_rejects_symlinked_state_path(self):
        self.write(self.root / 'private.json', {'steps': {'p0.secret@RAN1': {'status': 'done'}}})
        self.directory.mkdir(parents=True)
        (self.directory / 'state.json').symlink_to(self.root / 'private.json')
        snapshot = runner.status_snapshot(self.root)
        self.assertEqual(snapshot['recorded_steps']['done'], 0)
        self.assertEqual(snapshot['warnings'], ['state:unreadable'])

    def test_update_status_is_readonly_compact_and_does_not_expose_saved_exception(self):
        scope = {'build_mode': 'bounded', 'namespace': 'a' * 16,
                 'wgs': ['RAN1'], 'selection': {'data_kinds': ['tdoc']}}
        self.write(self.directory / 'scope.json', scope)
        self.write(self.directory / 'bounded' / scope['namespace'] / 'updates/state.json', {
            'completed': [{'generation': 'b' * 16}],
            'active': {'generation': 'c' * 16, 'status': 'failed', 'stage': 'vectors:TSGR1_121',
                       'error': 'fixture_secret', 'proposal': {'untrusted': 'fixture_secret'}}})
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with patch.object(runner.subprocess, 'run', side_effect=AssertionError('no services')):
            snapshot = runner.status_snapshot(self.root)
        self.assertEqual(snapshot['meeting_updates'], {
            'recorded_completed': 1,
            'active': {'generation': 'c' * 16, 'status': 'failed', 'stage': 'vectors:TSGR1_121'}})
        self.assertIn('--retry', snapshot['next_action'])
        self.assertNotIn('fixture_secret', json.dumps(snapshot))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_update_status_does_not_follow_a_namespace_path_from_untrusted_scope(self):
        self.write(self.directory / 'scope.json', {
            'build_mode': 'bounded', 'namespace': '../../elsewhere',
            'selection': {'data_kinds': ['tdoc']}})
        self.assertIsNone(runner.status_snapshot(self.root)['meeting_updates'])

    def test_current_scope_is_distinct_from_working_groups_in_saved_steps(self):
        self.write(self.directory / 'scope.json', {'wgs': ['RAN1'], 'build_mode': 'full'})
        self.write(self.directory / 'state.json', {'steps': {'p0.meetings.download@RAN2': {'status': 'failed'}}})
        snapshot = runner.status_snapshot(self.root)
        self.assertEqual(snapshot['scope']['wgs'], ['RAN1'])
        self.assertEqual(snapshot['attention_steps'][0]['key'], 'p0.meetings.download@RAN2')

    def test_individual_journal_count_can_advance_beyond_saved_aggregate(self):
        self.write(self.directory / 'scope.json', {'wgs': ['RAN1']})
        logs = self.root / 'logs/tsg/RAN/formal/RAN1/phase-0/urls'
        self.write(logs / 'downloads.json', {'files': {'saved.zip': {}}, 'total_files': 5})
        for n in range(3):
            self.write(logs / 'file-receipts' / (f'{n:064x}.json'), {})
        # Journal counting neither reads receipt contents nor claims the source
        # file was promoted after its durable journal was written.
        snapshot = runner.status_snapshot(self.root)
        self.assertEqual(snapshot['downloads'][0]['checkpoint_files'], 1)
        self.assertEqual(snapshot['downloads'][0]['journal_records'], 3)
        self.assertFalse(snapshot['downloads'][0]['complete'])

    def test_unsafe_lock_never_produces_a_resume_instruction(self):
        self.directory.mkdir(parents=True)
        (self.directory / '.lock').symlink_to(self.root / 'private-lock')
        snapshot = runner.status_snapshot(self.root)
        self.assertEqual(snapshot['bootstrap_lock'], 'unknown')
        self.assertIn('중복 실행을 피하세요', snapshot['next_action'])
        self.assertEqual(snapshot['warnings'], ['lock:unreadable'])

    def test_malformed_documents_are_reported_with_fixed_warning_labels(self):
        self.directory.mkdir(parents=True)
        (self.directory / 'state.json').write_text('private-password is not JSON')
        snapshot = runner.status_snapshot(self.root)
        self.assertEqual(snapshot['warnings'], ['state:unreadable'])
        self.assertNotIn('private-password', json.dumps(snapshot))

    def test_status_and_invalid_options_do_not_acquire_a_writer_lock(self):
        for options in (['--status', '--execute'], ['--status', '--retry-step', 'p0.test@RAN1'], ['--json']):
            with self.subTest(options=options), patch.object(runner, 'PROJECT_ROOT', self.root), \
                    patch.object(sys, 'argv', ['run_bootstrap.py', *options]), \
                    patch.object(runner, 'bootstrap_lock', side_effect=AssertionError('must not create lock')), \
                    redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                runner.main()
            self.assertEqual(error.exception.code, 2)
        self.assertEqual(list(self.root.iterdir()), [])


class FileContractTests(unittest.TestCase):
    def test_state_write_is_private_and_preserves_previous_file_on_failure(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); state = root / 'state.json'
            state.write_text('{}'); state.chmod(0o644)
            with patch.object(runner, 'LOG_DIR', root), patch.object(runner, 'STATE_FILE', state):
                runner.save_state({'steps': {}})
                self.assertEqual(state.stat().st_mode & 0o777, 0o600)
                before = state.read_bytes()
                with patch('common.atomic_io.os.replace', side_effect=OSError('fixture replacement failure')):
                    with self.assertRaises(OSError):
                        runner.save_state({'steps': {'changed': {}}})
                self.assertEqual(state.read_bytes(), before)
                self.assertEqual(list(root.iterdir()), [state])

    def test_latest_producer_and_missing_tampered_extra_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / "out"
            out.mkdir()
            path = out / "shared.txt"
            before = rt.generated_metadata(root, [out])
            path.write_text("A")
            after_a = rt.generated_metadata(root, [out])
            artifacts = rt.update_artifacts(root, {}, before, after_a)
            self.assertEqual(artifacts["out/shared.txt"], hashlib.sha256(b"A").hexdigest())
            path.write_text("B")
            after_b = rt.generated_metadata(root, [out])
            artifacts = rt.update_artifacts(root, artifacts, after_a, after_b)
            rt.validate_artifacts(root, artifacts, after_b)
            self.assertEqual(artifacts["out/shared.txt"], hashlib.sha256(b"B").hexdigest())
            path.write_text("C")
            with self.assertRaises(rt.Refused):
                rt.validate_artifacts(root, artifacts, rt.generated_metadata(root, [out]))
            path.unlink()
            with self.assertRaises(rt.Refused):
                rt.validate_artifacts(root, artifacts, rt.generated_metadata(root, [out]))
            path.write_text("B")
            (out / "extra").write_text("unexpected")
            with self.assertRaises(rt.Refused):
                rt.validate_artifacts(root, artifacts, rt.generated_metadata(root, [out]))

    def test_glob_contract_is_relative_and_requires_real_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "RAN1").mkdir()
            (root / "RAN1/part.json").write_text("{}")
            manifest = rt.contract_manifest(root, [{"path": "{WG}", "glob": "*.json"}], "RAN1")
            self.assertEqual(list(manifest), ["RAN1/part.json"])
            for spec in ({"path": "../outside"}, {"path": "RAN1", "glob": "*.absent"},
                         {"path": "RAN1", "glob": "../*"}):
                with self.assertRaises(rt.Refused):
                    rt.contract_manifest(root, [spec], "RAN1")
            (root / "RAN1/link.json").symlink_to(root / "RAN1/part.json")
            with self.assertRaises(rt.Refused):
                rt.contract_manifest(root, [{"path": "RAN1", "glob": "*.json"}], "RAN1")

    def test_code_fingerprint_ignores_credentials_and_generated_logs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts/common").mkdir(parents=True)
            (root / "scripts/common/tool.py").write_text("print('a')")
            (root / ".env").write_text("PASSWORD=private")
            (root / "logs").mkdir()
            (root / "logs/generated.json").write_text("private output")
            first = rt.code_manifest(root)
            self.assertEqual(list(first), ["scripts/common/tool.py"])
            (root / "logs/generated.json").write_text("changed")
            self.assertEqual(first, rt.code_manifest(root))
            (root / "scripts/common/tool.py").write_text("print('b')")
            self.assertNotEqual(first, rt.code_manifest(root))

    def test_contract_rejects_symlink_parent_and_generated_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            real = root / "real"
            real.mkdir()
            (real / "receipt.json").write_text("{}")
            (root / "alias").symlink_to(real, target_is_directory=True)
            # A parent alias used to be accepted and recorded as real/receipt.json,
            # silently changing the declared output's identity.
            for spec in ({"path": "alias/receipt.json"},
                         {"path": "alias", "glob": "*.json"}):
                with self.subTest(spec=spec), self.assertRaises(rt.Refused):
                    rt.contract_manifest(root, [spec], "RAN1")
            with self.assertRaises(rt.Refused):
                rt.generated_metadata(root, [root / "alias"])
            (real / "receipt.json").unlink()
            with self.assertRaises(rt.Refused):
                rt.generated_metadata(root, [root / "alias"])

    def test_generated_roots_reject_dangling_directory_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            alias = root / "alias"
            alias.symlink_to(root / "missing", target_is_directory=True)
            with self.assertRaises(rt.Refused):
                rt.generated_metadata(root, [alias])


class LockTests(unittest.TestCase):
    def test_bounded_cli_requires_real_runner_lock_and_running_scope(self):
        import bounded_scope as bounded

        for module_name, prefix, kind, number in (
                ('bounded_ts', 'bounded.ts.', 'TS', '38.214'),
                ('bounded_tr', 'bounded.tr.', 'TR', '38.843'),
                ('bounded_meetings', 'bounded.meetings.', 'tdoc', None)):
            with self.subTest(module=module_name), tempfile.TemporaryDirectory() as name, \
                    patch.dict(os.environ, {}, clear=False):
                os.environ.pop(rt.LOCK_ENV, None)
                root = Path(name)
                scope = {'build_mode': 'bounded', 'full': False, 'wgs': ['RAN1'],
                         'requested': {'RAN1': None}, 'company_min_tdocs': 10,
                         'meetings': {}, 'written': {}}
                if kind == 'tdoc':
                    scope.update({'selection': {'data_kinds': ['tdoc'], 'specs': {},
                                                'releases': [], 'mail': None},
                                  'meetings': {'RAN1': ['TSGR1_115']},
                                  'meeting_filters': {'RAN1': {'include': ['TSGR1_115']}}})
                    seed = root / stage_graph.seed_store({'file': 'meeting_list.txt'}, 'RAN1').relative_to(
                        stage_graph.PROJECT_ROOT)
                    listing = stage_graph.axis.tree_path('corpus', wg='RAN1', doc_type='meetings',
                                                         slot='source', root=root) / 'meeting_list.txt'
                    for path in (seed, listing):
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text('TSGR1_115\n', encoding='utf-8')
                    scope['written'] = {listing.relative_to(root).as_posix(): rt.file_hash(listing)}
                    scope['namespace'] = bounded.selection_digest(scope)[:16]
                    work = bounded.work_dir(root, scope, 'RAN1')
                else:
                    scope.update(bounded.selection_from_options(build_mode='bounded',
                        documents=[f'RAN1:{kind}:{number}:18'], wgs=['RAN1'], requested=scope['requested']))
                    work = bounded.material_work_dir(root, scope, 'RAN1', kind)
                state_path = root / 'logs/common/bootstrap/state.json'
                state_path.parent.mkdir(parents=True, exist_ok=True)
                state = {'context': {'scope': scope}, 'steps': {prefix + 'preflight@RAN1': {'status': 'running'}}}
                state_path.write_text(json.dumps(state), encoding='utf-8')
                state_bytes = state_path.read_bytes()
                (state_path.parent / 'scope.json').write_text(json.dumps(scope), encoding='utf-8')
                script = root / 'bounded-cli.py'
                script.write_text(
                    'import importlib, sys\nfrom pathlib import Path\n'
                    f'sys.path.insert(0, {str(HERE)!r})\n'
                    f'backend = importlib.import_module({module_name!r})\n'
                    'backend.ROOT = Path(sys.argv.pop(1))\n'
                    'raise SystemExit(backend.main())\n', encoding='utf-8')
                step = stage_graph.Step(prefix + 'preflight', 'RAN1', 'gate', script,
                                        [str(root), '--wg', 'RAN1', '--action', 'preflight'], None)
                command = runner.command(step)
                receipt = work / 'receipts/preflight.json'

                # A stale running state alone must never authorize a direct CLI write.
                direct = subprocess.run(command, capture_output=True, text=True, timeout=15)
                self.assertEqual(direct.returncode, 2, direct.stdout + direct.stderr)
                self.assertIn('상속한 구축 잠금', direct.stderr)
                self.assertFalse(receipt.exists())
                self.assertEqual(state_path.read_bytes(), state_bytes)

                with rt.bootstrap_lock(root) as fd:
                    foreign = root / 'foreign.lock'
                    with foreign.open('w') as stream:
                        wrong_env = {**os.environ, rt.LOCK_ENV: str(stream.fileno())}
                        wrong = subprocess.run(command, env=wrong_env, pass_fds=(stream.fileno(),),
                                               capture_output=True, text=True, timeout=15)
                    self.assertEqual(wrong.returncode, 2, wrong.stdout + wrong.stderr)
                    self.assertIn('상속된 구축 잠금', wrong.stderr)
                    self.assertFalse(receipt.exists())

                    # Exercise production run_step's actual FD inheritance and the real CLI.
                    with patch.object(runner, 'PROJECT_ROOT', root), \
                            patch.object(runner, 'STEP_LOG_DIR', root / 'logs/common/bootstrap/steps'), \
                            patch.object(runner, 'child_env', side_effect=lambda: dict(os.environ)), \
                            patch.object(runner, 'resource_monitor', return_value=None), \
                            redirect_stdout(io.StringIO()):
                        self.assertEqual(runner.run_step(step)[0], 0)
                        self.assertEqual(rt.require_inherited_lock(root), fd)
                        saved = json.loads(receipt.read_text())
                        self.assertEqual((saved['scope_digest'], saved['wg'], saved['action']),
                                         (bounded.selection_digest(scope), 'RAN1', 'preflight'))

                        # Possessing the lock still requires the matching running step.
                        receipt_bytes = receipt.read_bytes()
                        state['steps'][prefix + 'preflight@RAN1']['status'] = 'done'
                        state_path.write_text(json.dumps(state), encoding='utf-8')
                        self.assertEqual(runner.run_step(step)[0], 2)
                        self.assertEqual(receipt.read_bytes(), receipt_bytes)

    def test_competitor_refused_and_inherited_child_can_enter(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=False):
            root = Path(directory)
            os.environ.pop(rt.LOCK_ENV, None)
            script = ("import sys; from pathlib import Path; "
                      f"sys.path.insert(0, {str(HERE)!r}); "
                      "from bootstrap_runtime import bootstrap_lock,Refused; "
                      "root=Path(sys.argv[1]); "
                      "\ntry:\n with bootstrap_lock(root): print('entered')\n"
                      "except Refused: sys.exit(2)\n")
            with rt.bootstrap_lock(root) as fd:
                inherited = subprocess.run(["bash", "-c", 'exec "$@"', "bootstrap-child",
                                            sys.executable, "-B", "-c", script, str(root)],
                                           pass_fds=(fd,), capture_output=True, text=True, timeout=10)
                self.assertEqual(inherited.returncode, 0, inherited.stderr)
                independent_env = dict(os.environ)
                independent_env.pop(rt.LOCK_ENV)
                competitor = subprocess.run([sys.executable, "-B", "-c", script, str(root)],
                                            env=independent_env, capture_output=True, timeout=10)
                self.assertEqual(competitor.returncode, 2)
            free = subprocess.run([sys.executable, "-B", "-c", script, str(root)],
                                  capture_output=True, timeout=10)
            self.assertEqual(free.returncode, 0)
            self.assertEqual(rt.lock_path(root).stat().st_mode & 0o777, 0o600)

    def test_symlink_lock_paths_refuse_without_creating_or_changing_external_files(self):
        for boundary in ('logs', 'common', 'bootstrap', 'leaf', 'dangling_parent', 'dangling_leaf', 'internal_leaf'):
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as name, \
                    patch.dict(os.environ, {}, clear=False):
                os.environ.pop(rt.LOCK_ENV, None)
                outer = Path(name)
                root = outer / 'repo'
                root.mkdir()
                external = outer / 'original'
                external.mkdir()
                (external / 'sentinel.txt').write_bytes(b'preserve original bytes')
                lock = rt.lock_path(root)
                if boundary in ('leaf', 'dangling_leaf', 'internal_leaf'):
                    lock.parent.mkdir(parents=True)
                    destination = (outer / 'missing.lock' if boundary == 'dangling_leaf'
                                   else root / 'original.lock' if boundary == 'internal_leaf'
                                   else external / 'original.lock')
                    if boundary != 'dangling_leaf':
                        destination.write_bytes(b'preserve lock bytes')
                    lock.symlink_to(destination)
                else:
                    alias = {'logs': root / 'logs', 'common': root / 'logs/common',
                             'bootstrap': lock.parent, 'dangling_parent': lock.parent}[boundary]
                    alias.parent.mkdir(parents=True, exist_ok=True)
                    alias.symlink_to(outer / 'missing' if boundary == 'dangling_parent' else external,
                                     target_is_directory=True)
                before = {p.relative_to(outer).as_posix(): p.read_bytes() for p in outer.rglob('*')
                          if p.is_file() and not p.is_symlink()}
                with self.assertRaises(rt.Refused):
                    with rt.bootstrap_lock(root):
                        self.fail('unsafe lock entered')
                after = {p.relative_to(outer).as_posix(): p.read_bytes() for p in outer.rglob('*')
                         if p.is_file() and not p.is_symlink()}
                self.assertEqual(after, before)
                self.assertFalse((outer / 'missing').exists())
                self.assertFalse((outer / 'missing.lock').exists())

    def test_inherited_fd_cannot_bypass_symlink_path_rejection(self):
        with tempfile.TemporaryDirectory() as name, patch.dict(os.environ, {}, clear=False):
            os.environ.pop(rt.LOCK_ENV, None)
            root = Path(name)
            with rt.bootstrap_lock(root) as fd:
                lock = rt.lock_path(root)
                original = lock.with_name('original.lock')
                lock.rename(original)
                lock.symlink_to(original)
                before = original.read_bytes()
                self.assertEqual(os.fstat(fd).st_ino, lock.stat().st_ino)
                with self.assertRaises(rt.Refused):
                    with rt.bootstrap_lock(root):
                        self.fail('inherited symlink lock entered')
                self.assertEqual(original.read_bytes(), before)


class ModelTests(unittest.TestCase):
    def test_missing_pinned_snapshot_warns_only_in_install_plan(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(doctor, "hf_cache_dir", return_value=Path(directory)):
            for plan, expected in ((True, "WARN"), (False, "FAIL")):
                with self.subTest(plan=plan):
                    report = doctor.Report()
                    doctor.check_model(report, plan=plan)
                    self.assertEqual([row["status"] for row in report.rows], [expected])

    def test_hf_blob_sha1_and_lfs_sha256_are_content_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            data = b'{"dimension":1024}\n'
            path.write_bytes(data)
            sha = hashlib.sha256(data).hexdigest()
            blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
            self.assertEqual(doctor.file_content_hash(path, sha), sha)
            self.assertEqual(doctor.file_content_hash(path, blob), blob)
            self.assertNotEqual(blob, hashlib.sha1(data).hexdigest())
            path.write_bytes(data.replace(b"1024", b"2048"))
            self.assertNotEqual(doctor.file_content_hash(path, sha), sha)
            self.assertNotEqual(doctor.file_content_hash(path, blob), blob)
            with self.assertRaises(ValueError):
                doctor.file_content_hash(path, "z" * 40)

    def test_pinned_snapshot_is_required_and_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            repo = cache / "models--BAAI--bge-m3"
            snapshot = repo / "snapshots" / doctor.BGE_M3_REVISION
            snapshot.mkdir(parents=True)
            (snapshot / "weight.bin").write_bytes(b"weight")
            (snapshot / "config.json").write_bytes(b"{}")
            hashes = {"weight.bin": hashlib.sha256(b"weight").hexdigest(),
                      "config.json": hashlib.sha1(b"blob 2\0{}").hexdigest()}
            with patch.object(doctor, "hf_cache_dir", return_value=cache), patch.object(doctor, "BGE_M3_FILES", hashes):
                report = doctor.Report()
                doctor.check_model(report)
                self.assertEqual(report.count("OK"), 1)  # refs/main is deliberately absent.
                (snapshot / "config.json").write_bytes(b"[]")
                report = doctor.Report()
                doctor.check_model(report, plan=True)
                self.assertEqual(report.count("FAIL"), 1)
                (snapshot / "config.json").unlink()
                report = doctor.Report()
                doctor.check_model(report)
                self.assertEqual(report.count("FAIL"), 1)
                (snapshot / "config.json").write_bytes(b"{}")
                (snapshot / "model.safetensors").write_bytes(b"alternate")
                report = doctor.Report()
                doctor.check_model(report)
                self.assertEqual(report.count("FAIL"), 1)

    def test_download_and_both_loaders_use_same_revision(self):
        download = Mock(return_value={"revision": doctor.BGE_M3_REVISION,
                                     "files": list(doctor.BGE_M3_FILES), "total_bytes": 1})
        tokenizer = Mock()
        model = SimpleNamespace(get_sentence_embedding_dimension=lambda: registry.ENCODERS["bge-m3"].dim,
                                max_seq_length=registry.ENCODERS["bge-m3"].max_tokens)
        sentence_transformer = Mock(return_value=model)
        enc = registry.ENCODERS["bge-m3"]
        with patch.dict(sys.modules, {
            "download_pinned_model": SimpleNamespace(download_model=download),
            "transformers": SimpleNamespace(AutoTokenizer=SimpleNamespace(from_pretrained=tokenizer)),
            "sentence_transformers": SimpleNamespace(SentenceTransformer=sentence_transformer),
        }), patch.dict(registry._TOKENIZER_CACHE, {}, clear=True), patch.dict(registry._LOCAL_CACHE, {}, clear=True), \
                patch.object(registry, "local_snapshot_path", return_value="/fixture/pinned-snapshot") as snapshot:
            doctor.fetch_model()
            registry.load_local_tokenizer(enc)
            registry.load_local_encoder(enc, device="cpu")
        download.assert_called_once_with(transport="auto")
        self.assertEqual(snapshot.call_args_list, [unittest.mock.call(enc), unittest.mock.call(enc)])
        tokenizer.assert_called_once_with("/fixture/pinned-snapshot", revision=doctor.BGE_M3_REVISION,
                                          local_files_only=True, trust_remote_code=False)
        sentence_transformer.assert_called_once_with("/fixture/pinned-snapshot", revision=doctor.BGE_M3_REVISION,
                                                     device="cpu", local_files_only=True, trust_remote_code=False)
        self.assertEqual(model.max_seq_length, enc.max_tokens)


class CheckpointTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "WSL/Linux process-group contract")
    def test_output_failure_and_interrupt_reap_loader_and_its_children(self):
        original_popen = subprocess.Popen
        cases = (BrokenPipeError, KeyboardInterrupt, signal.SIGTERM, signal.SIGHUP)
        for failure in cases:
            expected = failure if isinstance(failure, type) else KeyboardInterrupt
            with self.subTest(failure=str(failure)), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                script = root / "child.py"
                script.write_text(
                    "import subprocess, sys, time\n"
                    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
                    "print(child.pid, flush=True)\n"
                    "time.sleep(120)\n")
                processes, child_pids = [], []
                def launch(*args, **kwargs):
                    process = original_popen(*args, **kwargs)
                    processes.append(process)
                    return process
                def fail_output(line):
                    child_pids.append(int(line.strip()))
                    if isinstance(failure, type):
                        raise failure("fixture output interrupted")
                    os.kill(os.getpid(), failure)
                output = Mock()
                output.write.side_effect = fail_output
                step = runner.stage_graph.Step("probe", "RAN1", "gate", script, [], None)
                signals_before = {sig: signal.getsignal(sig) for sig in
                                  (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)}
                with patch.object(runner, "PROJECT_ROOT", root), \
                     patch.object(runner, "STEP_LOG_DIR", root / "steps"), \
                     patch.object(runner, "child_env", return_value=dict(os.environ)), \
                     patch.object(runner.subprocess, "Popen", side_effect=launch), \
                     patch("sys.stdout", output):
                    with self.assertRaises(expected):
                        runner.run_step(step)
                for sig, handler in signals_before.items():
                    self.assertEqual(signal.getsignal(sig), handler)
                self.assertIsNotNone(processes[0].returncode)
                self.assertEqual(len(child_pids), 1)
                state = Path(f"/proc/{child_pids[0]}/stat")
                # A reparented zombie has exited; its final reap belongs to the system's init.
                if state.exists():
                    self.assertEqual(state.read_text().split(")", 1)[1].split()[0], "Z")

    def test_child_progress_reaches_both_logs_before_exit(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            output = stack.enter_context(patch.object(sys, "stdout"))
            stack.enter_context(patch.object(runner, "PROJECT_ROOT", root))
            stack.enter_context(patch.object(runner, "STEP_LOG_DIR", root / "steps"))
            stack.enter_context(patch.object(runner, "command", return_value=["fixture"]))
            stack.enter_context(patch.object(runner, "child_env", return_value={"NEO4J_PASSWORD": "fixture-only"}))

            def stream(cmd, record, **options):
                self.assertEqual(options["env"]["PYTHONUNBUFFERED"], "1")
                record("batch 1 fixture-only\n")
                line = output.write.call_args.args[0]
                output.flush.assert_called()
                self.assertNotIn("fixture-only", line)
                self.assertIn("batch 1", line)
                self.assertTrue((root / "steps/sample.log").read_text().endswith(line))
                return 0

            stack.enter_context(patch.object(runner, "stream_command", side_effect=stream))
            self.assertEqual(runner.run_step(SimpleNamespace(key="sample"))[0], 0)

    def test_qdrant_stage_uses_checked_project_despite_inherited_override(self):
        step = next(s for s in stage_graph.expand(stage_graph.load()) if s.stage_id == "infra.qdrant")
        compose = (runner.PROJECT_ROOT / "scripts/common/infra/qdrant/docker-compose.yml").read_bytes()
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            copied = root / "scripts/common/infra/qdrant/docker-compose.yml"
            copied.parent.mkdir(parents=True)
            copied.write_bytes(compose)
            stack.enter_context(patch.dict(os.environ, {"COMPOSE_PROJECT_NAME": "existing-project"}, clear=True))
            stack.enter_context(patch.object(runner, "PROJECT_ROOT", root))
            stack.enter_context(patch.object(runner, "STEP_LOG_DIR", root / "step_logs"))
            stack.enter_context(patch.object(runner.stage_graph, "load_scope", return_value={"wgs": ["RAN1"]}))
            stack.enter_context(patch.object(runner.credentials, "env_file_values", return_value={}))
            stack.enter_context(patch.object(runner.shutil, "which", return_value="fixture-docker"))
            inspected = stack.enter_context(patch.object(runner, "docker_object", return_value=None))
            launched = stack.enter_context(patch.object(runner, "stream_command", return_value=0))
            resources = runner.resource_checkpoint()
            self.assertEqual(runner.run_step(step)[0], 0)

        argv = shlex.split(launched.call_args.args[0])
        self.assertEqual(argv[:2], ["docker", "compose"])
        self.assertEqual(launched.call_args.kwargs["env"]["COMPOSE_PROJECT_NAME"], "existing-project")
        project = argv[argv.index("--project-name") + 1]
        self.assertEqual(project, "qdrant")
        volume = project + "_qdrant-data"
        self.assertIn(volume, resources["volumes"])
        inspected.assert_any_call("volume", volume)
        self.assertNotIn("existing-project_qdrant-data", resources["volumes"])

    def test_generated_roots_are_selected_partitions_and_specific_common_paths(self):
        roots = runner.generated_roots({"wgs": ["RAN1"]}, {"stages": [
            {"at": {"phase": 1}}, {"at": {"phase": 3, "track": "email"}}]})
        relative = [p.relative_to(runner.PROJECT_ROOT).as_posix() for p in roots]
        self.assertIn("data/corpus/tsg/RAN/email/RAN1", relative)
        self.assertIn("logs/common/bootstrap/inputs", relative)
        self.assertIn("logs/common/bootstrap/email-e3-contracts/RAN1", relative)
        self.assertIn("logs/common/bootstrap/email-e4-contracts/RAN1", relative)
        self.assertFalse(any("RAN2" in p or "publication" in p for p in relative))
        self.assertNotIn("logs", relative)
        self.assertNotIn("logs/common/bootstrap", relative)
        self.assertNotIn("logs/common/bootstrap/steps", relative)

    def test_fresh_email_contract_environment_is_fixed_without_process_mutation(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runner, "PROJECT_ROOT", Path(directory)), patch.object(
                runner.credentials, "env_file_values", return_value={}), patch.dict(os.environ, {}, clear=True):
            actual = runner.child_env()
            for root_env, root in ((runner.EMAIL_E3_ROOT_ENV, runner.EMAIL_E3_ROOT),
                                   (runner.EMAIL_E4_ROOT_ENV, runner.EMAIL_E4_ROOT)):
                self.assertEqual(actual[root_env], root.as_posix())
                self.assertNotIn(root_env, os.environ)
                self.assertFalse((Path(directory) / root).exists())
                with patch.dict(os.environ, {root_env: "docs/old-contract"}):
                    with self.assertRaises(rt.Refused): runner.child_env()
                with patch.object(runner.credentials, "env_file_values", return_value={root_env: "other/root"}):
                    with self.assertRaises(rt.Refused): runner.child_env()
                with patch.dict(os.environ, {root_env: str(Path(directory) / root)}):
                    self.assertEqual(runner.child_env()[root_env], root.as_posix())

    def test_neo4j_reads_store_labels_and_counts_in_read_transaction(self):
        queries = []
        def query(text):
            queries.append(text)
            if text.startswith("CALL db.info"):
                return SimpleNamespace(single=lambda: {"id": "store-1", "creationDate": "created"})
            if text.startswith("CALL db.labels"):
                return [{"label": "Spec"}]
            count = 2 if "[r]" in text else 3
            return SimpleNamespace(single=lambda: {"count": count})
        session = Mock()
        session.execute_read.side_effect = lambda fn: fn(SimpleNamespace(run=query))
        driver = Mock()
        driver.session.return_value = nullcontext(session)
        create_driver = Mock(return_value=nullcontext(driver))
        with patch.dict(sys.modules, {"neo4j": SimpleNamespace(GraphDatabase=SimpleNamespace(driver=create_driver))}), \
             patch.object(runner.credentials, "neo4j_auth", return_value=("fixture", "fixture")):
            result = runner.neo4j_checkpoint("RAN1")
        self.assertEqual(result, {"id": "store-1", "created": "created", "nodes": 3,
                                  "relationships": 2, "labels": {"Spec": 3}})
        driver.session.assert_called_once_with(database="neo4j", default_access_mode="READ")
        self.assertTrue(all("CREATE " not in q and "SET " not in q for q in queries))

    def test_qdrant_reads_config_payload_schema_and_exact_counts(self):
        client = Mock()
        client.get_collections.return_value = SimpleNamespace(collections=[SimpleNamespace(name="fixture")])
        client.get_collection.return_value = SimpleNamespace(
            config=SimpleNamespace(model_dump=lambda **_: {"dimension": 1024}), payload_schema={})
        client.count.return_value = SimpleNamespace(count=7)
        with patch.dict(sys.modules, {"qdrant_client": SimpleNamespace(QdrantClient=Mock(return_value=client))}):
            self.assertEqual(runner.qdrant_checkpoint(), {
                "fixture": {"config": {"dimension": 1024}, "payload_schema": {}, "count": 7}})
        client.count.assert_called_once_with("fixture", exact=True)
        client.close.assert_called_once()


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.out = self.root / "out"
        self.out.mkdir()
        self.path = self.out / "shared.txt"
        self.steps = [stage_graph.Step(name, "RAN1", "parse", self.root / f"{name}.py", [], None,
                                      outputs=[{"path": "out/shared.txt"}]) for name in ("a", "b")]
        self.context = {"code": {}, "scope": {"wgs": ["RAN1"]}, "seeds": {}, "model": {"revision": "pinned"}}
        self.resources = {"containers": {}, "volumes": {}, "neo4j": {}, "qdrant": None}
        self.state = {"steps": {}}
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        patches = [patch.object(runner, "PROJECT_ROOT", self.root),
                   patch.object(runner, "LOG_DIR", self.root / "logs"),
                   patch.object(runner, "STATE_FILE", self.root / "logs/state.json"),
                   patch.object(runner, "STEP_LOG_DIR", self.root / "logs/steps"),
                   patch.object(runner, "execution_context", side_effect=lambda: deepcopy(self.context)),
                   patch.object(runner, "resource_checkpoint", side_effect=lambda: deepcopy(self.resources)),
                   patch.object(runner, "existing_data", return_value=[]),
                   patch.object(runner, "generated_roots", return_value=[self.out]),
                   patch.object(runner, "code_manifest", return_value={}),
                   patch.object(runner.stage_graph, "load_scope", side_effect=lambda: self.context["scope"]),
                   patch.object(runner.stage_graph, "load", return_value={"stages": []}),
                   patch.object(runner.stage_graph, "expand", side_effect=lambda _: self.steps),
                   patch.object(runner, "env_missing", return_value=[])]
        for item in patches:
            self.stack.enter_context(item)
        self.stack.enter_context(redirect_stdout(io.StringIO()))

    def run_steps(self, steps=None, retry=None, failure=False, until=None, filters=None):
        def perform(step, *, resource_environment=None):
            self.path.write_text(step.stage_id + (" partial" if failure else ""))
            return (1 if failure else 0), 0.1
        with patch.object(runner, "run_step", side_effect=perform) as run:
            result = runner.execute(steps or self.steps, self.state, False, retry, until=until, filters=filters)
        return result, run.call_count

    def test_adjacent_stages_update_same_output_then_skip_on_healthy_resume(self):
        self.assertEqual(self.run_steps(), (0, 2))
        self.assertEqual(self.path.read_text(), "b")
        self.assertEqual(self.run_steps(), (0, 0))
        self.assertEqual(self.state["steps"]["a@RAN1"]["receipt"]["outputs"]["out/shared.txt"],
                         hashlib.sha256(b"a").hexdigest())
        self.assertEqual(self.state["artifacts"]["out/shared.txt"], hashlib.sha256(b"b").hexdigest())
        self.assertEqual(runner.STATE_FILE.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(runner.STATE_FILE.read_text())["schema"], runner.STATE_SCHEMA)

    def test_artifact_tamper_or_removal_refuses_before_any_stage(self):
        self.run_steps()
        self.path.write_text("tampered")
        with self.assertRaises(rt.Refused), patch.object(runner, "run_step") as run:
            runner.execute(self.steps, self.state, False)
        run.assert_not_called()
        self.path.unlink()
        with self.assertRaises(rt.Refused):
            runner.execute(self.steps, self.state, False)

    def test_changed_input_code_scope_model_and_db_refuse(self):
        self.run_steps()
        original = deepcopy(self.context)
        for area in ("code", "scope", "seeds", "model"):
            with self.subTest(area=area):
                self.context[area] = {"changed": True}
                with self.assertRaises(rt.Refused), patch.object(runner, "run_step") as run:
                    runner.execute(self.steps, self.state, False)
                run.assert_not_called()
                self.context = deepcopy(original)
        self.resources["qdrant"] = {"collection": {"count": 1}}
        with self.assertRaises(rt.Refused):
            runner.execute(self.steps, self.state, False)

    def test_legacy_state_never_becomes_fresh_run(self):
        self.state = {"steps": {"a@RAN1": {"status": "done"}}}
        with self.assertRaises(rt.Refused), patch.object(runner, "existing_data") as existing:
            runner.execute(self.steps, self.state, False)
        existing.assert_not_called()

    def test_failed_stage_requires_explicit_retry_with_matching_checkpoint(self):
        self.assertEqual(self.run_steps([self.steps[0]], failure=True), (1, 1))
        with self.assertRaises(rt.Refused):
            self.run_steps([self.steps[0]])
        self.assertEqual(self.run_steps([self.steps[0]], retry={"a@RAN1"}), (0, 1))
        self.assertEqual(self.path.read_text(), "a")

    def test_stop_survives_failure_then_allows_explicit_continuation(self):
        key = 'a@RAN1'
        filters = {'start': 'a'}
        self.assertEqual(self.run_steps(self.steps[:1], failure=True, until='a', filters=filters), (1, 1))
        self.state = runner.load_state()
        self.assertEqual(self.state['steps'][key]['filters'], filters)
        for explicit in (None, 'a'):
            self.assertEqual(runner.retry_until(self.state, [key], explicit, filters=filters), 'a')
        self.assertEqual(self.run_steps(self.steps[:1], retry={key}, until='a', filters=filters), (0, 1))
        self.assertNotIn('until', runner.load_state()['steps'][key])
        self.assertNotIn('filters', runner.load_state()['steps'][key])
        self.assertEqual(self.run_steps(), (0, 1))
        self.assertEqual(self.path.read_text(), 'b')

    def test_mandatory_declared_output_missing_is_failed_not_done(self):
        with patch.object(runner, "run_step", return_value=(0, 0)):
            with self.assertRaises(rt.Refused):
                runner.execute([self.steps[0]], self.state, False)
        self.assertEqual(self.state["steps"]["a@RAN1"]["status"], "failed")

    def test_child_secret_is_redacted_in_terminal_and_file(self):
        script = self.root / "echo.py"
        script.write_text("import os; print(os.environ['NEO4J_PASSWORD'])")
        step = stage_graph.Step("echo", "RAN1", "gate", script, [], None)
        terminal = io.StringIO()
        with patch.object(runner, "STEP_LOG_DIR", self.root / "step_logs"), \
             patch.object(runner, "child_env", return_value={**os.environ, "NEO4J_PASSWORD": "fixture-private-password"}), \
             redirect_stdout(terminal):
            self.assertEqual(runner.run_step(step)[0], 0)
        log = (self.root / "step_logs" / f"{step.key}.log").read_text()
        self.assertNotIn("fixture-private-password", terminal.getvalue() + log)
        self.assertIn("<redacted>", log)

    def test_public_tokenizer_setting_preserves_json_false_in_terminal_and_file(self):
        script = self.root / "echo_json.py"
        script.write_text(
            "import json\nprint(json.dumps({'retrieval_relevance_evaluation': False, "
            "'full_corpus_CQ_executed': False}))\n")
        step = stage_graph.Step("json", "RAN1", "gate", script, [], None)
        terminal = io.StringIO()
        with patch.object(runner, "STEP_LOG_DIR", self.root / "step_logs"), \
             patch.object(runner, "child_env", return_value={"TOKENIZERS_PARALLELISM": "false"}), \
             patch.object(runner, "resource_monitor", return_value=None), redirect_stdout(terminal):
            self.assertEqual(runner.run_step(step)[0], 0)
        log = (self.root / "step_logs" / f"{step.key}.log").read_text()
        expected = {"retrieval_relevance_evaluation": False, "full_corpus_CQ_executed": False}
        for output in (terminal.getvalue(), log):
            rows = [line for line in output.splitlines() if line.startswith("{")]
            self.assertEqual(len(rows), 1)
            self.assertEqual(json.loads(rows[0]), expected)
            self.assertNotIn("<redacted>", output)

    def test_real_false_secret_is_redacted_despite_public_tokenizer_setting(self):
        script = self.root / "echo_credential.py"
        script.write_text("import os; print('Credential: ' + os.environ['NEO4J_PASSWORD'])")
        step = stage_graph.Step("credential", "RAN1", "gate", script, [], None)
        terminal = io.StringIO()
        env = {"TOKENIZERS_PARALLELISM": "false", "NEO4J_PASSWORD": "false"}
        with patch.object(runner, "STEP_LOG_DIR", self.root / "step_logs"), \
             patch.object(runner, "child_env", return_value=env), \
             patch.object(runner, "resource_monitor", return_value=None), redirect_stdout(terminal):
            self.assertEqual(runner.run_step(step)[0], 0)
        log = (self.root / "step_logs" / f"{step.key}.log").read_text()
        for output in (terminal.getvalue(), log):
            self.assertIn("Credential: <redacted>", output)
            self.assertNotIn("Credential: false", output)

    def test_only_exact_public_tokenizer_key_is_excluded_from_secret_candidates(self):
        self.assertEqual(runner.secret_values({"TOKENIZERS_PARALLELISM": "false"}), [])
        for key in ("NEO4J_PASSWORD", "ACCESS_TOKEN", "SERVICE_SECRET", "SERVICE_API_KEY",
                    "MY_TOKENIZERS_PARALLELISM", "TOKENIZERS_PARALLELISM_EXTRA"):
            with self.subTest(key=key):
                self.assertIn("false", runner.secret_values({"TOKENIZERS_PARALLELISM": "false", key: "false"}))

    def test_child_proxy_url_and_decoded_password_are_redacted(self):
        script = self.root / "echo_proxy.py"
        script.write_text(
            "import os\nfrom urllib.parse import unquote, urlsplit\n"
            "value = os.environ['https_proxy']\n"
            "print('Proxy failed: ' + value)\n"
            "print('Credential: ' + unquote(urlsplit(value).password))\n")
        step = stage_graph.Step("proxy", "RAN1", "gate", script, [], None)
        terminal = io.StringIO()
        proxy = "http://fixture-user:fixture%40proxy-secret@example.net:8080"
        with patch.object(runner, "STEP_LOG_DIR", self.root / "step_logs"), \
             patch.object(runner, "child_env", return_value={"https_proxy": proxy}), \
             redirect_stdout(terminal):
            self.assertEqual(runner.run_step(step)[0], 0)
        log = (self.root / "step_logs" / f"{step.key}.log").read_text()
        for output in (terminal.getvalue(), log):
            self.assertNotIn("fixture-user", output)
            self.assertNotIn("fixture%40proxy-secret", output)
            self.assertNotIn("fixture@proxy-secret", output)
            self.assertIn("<redacted>@example.net:8080", output)
            self.assertIn("Credential: <redacted>", output)


class PublishedPortTests(unittest.TestCase):
    def ports(self, bindings):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "compose.yml"
            path.write_text("services:\n  qdrant:\n    ports:\n" + bindings)
            with patch.object(doctor, "QDRANT_COMPOSE", path):
                return doctor.qdrant_ports()

    def test_current_loopback_bindings_are_checked(self):
        self.assertEqual(doctor.qdrant_ports(), [6333, 6334])

    def test_short_and_long_syntax_include_published_port(self):
        self.assertEqual(self.ports('      - "127.0.0.1:16333:6333"\n'
                                    '      - "[::1]:16334:6334/tcp"\n'
                                    '      - target: 6333\n        published: "16335"\n'),
                         [16333, 16334, 16335])

    def test_unpublished_or_invalid_host_ports_fail_closed(self):
        for binding in ('      - "6333"\n', '      - "0:6333"\n',
                        '      - "70000:6333"\n', '      - target: 6333\n'):
            with self.subTest(binding=binding), self.assertRaises(ValueError):
                self.ports(binding)

    def test_invalid_yaml_is_an_explicit_preflight_failure(self):
        with self.assertRaises(ValueError):
            self.ports('      - [malformed\n')


class DiskSpaceTests(unittest.TestCase):
    def report_for(self, scope, *, smoke=False, free=100e9, docker_free=None, missing_docker=False):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            docker = root / "unavailable" if missing_docker else None
            if docker_free is not None:
                docker = root / "docker"
                docker.mkdir()
                stack.enter_context(patch.object(doctor, "os", SimpleNamespace(
                    stat=lambda path: SimpleNamespace(st_dev=2 if path == docker else 1))))
            stack.enter_context(patch.dict(os.environ, {}, clear=True))
            stack.enter_context(patch.object(doctor, "PROJECT_ROOT", root))
            stack.enter_context(patch.object(doctor, "docker_root", return_value=docker))
            stack.enter_context(patch.object(stage_graph, "load_scope", return_value=scope))
            def usage(path):
                return SimpleNamespace(free=docker_free if path == docker else free)
            stack.enter_context(patch.object(doctor.shutil, "disk_usage", side_effect=usage))
            report = doctor.Report()
            doctor.check_disk(report, smoke=smoke)
            return report

    def test_non_full_scopes_only_show_observed_disk_space_and_budget_guidance(self):
        for scope, smoke, label in (
            (None, False, "범위 미선택"),
            ({"full": False, "build_mode": "bounded"}, False, "부분 범위"),
            ({"full": False, "build_mode": "full", "wgs": ["RAN1"]}, False, "부분 범위"),
            ({"full": True}, True, "대표 입력 소량 검증"),
        ):
            for docker_free in (None, 1000e9):
                with self.subTest(scope=scope, smoke=smoke, docker_free=docker_free):
                    rows = self.report_for(scope, smoke=smoke, free=1e9, docker_free=docker_free).rows
                    self.assertEqual(len(rows), 1 if docker_free is None else 2)
                    for row, available in zip(rows, (1, 1000)):
                        self.assertEqual(row["status"], "WARN")
                        detail = row["detail"]
                        self.assertIn(f"가용 디스크 {available} GB", detail)
                        self.assertIn(label, detail)
                        self.assertIn("최대 사용량은 미측정", detail)
                        self.assertIn("예산", detail)
                        self.assertIn("RAM", detail)
                        self.assertNotRegex(detail, r"전체 구축|전체 WG|\b(539|469|70) GB")

    def test_explicit_full_scope_still_fails_when_storage_is_insufficient(self):
        self.assertEqual(self.report_for({"full": True}, free=539e9 - 1).count("FAIL"), 1)
        self.assertEqual(self.report_for({"full": True}, free=539e9).count("OK"), 1)

    def test_full_scope_checks_each_filesystem_against_its_historical_disk_usage(self):
        rows = self.report_for({"full": True}, free=469e9, docker_free=69e9).rows
        self.assertEqual([row["status"] for row in rows], ["OK", "FAIL"])
        for row, baseline in zip(rows, (469, 70)):
            self.assertIn(f"사전 점검 기준 {baseline} GB", row["detail"])
            self.assertIn("과거", row["detail"])
            self.assertIn("최대 사용량은 미측정", row["detail"])
            self.assertIn("RAM", row["detail"])

    def test_inaccessible_docker_storage_only_adds_a_disk_baseline_for_full_scope(self):
        partial = self.report_for({"full": False}, missing_docker=True)
        self.assertEqual(partial.count("FAIL"), 0)
        self.assertIn("별도로 확인", partial.rows[0]["detail"])
        self.assertNotRegex(str(partial.rows), r"더한다|\b(539|469|70) GB")
        full = self.report_for({"full": True}, missing_docker=True)
        self.assertEqual(full.count("FAIL"), 1)
        self.assertIn("사전 점검 기준 539 GB", full.rows[-1]["detail"])

    def test_smoke_storage_check_overrides_a_saved_full_scope(self):
        for scope in (None, {"full": True}, {"full": False}):
            with self.subTest(scope=scope):
                report = self.report_for(scope, smoke=True)
                self.assertEqual(report.count("WARN"), 1)
                self.assertEqual(report.count("FAIL"), 0)
                self.assertIn("대표 입력 소량 검증", report.rows[0]["detail"])
                self.assertNotIn("539", report.rows[0]["detail"])

    def test_malformed_scope_cannot_be_used_as_a_reduced_scope(self):
        for scope in ({}, {"full": "false"}, {"full": 0}, []):
            with self.subTest(scope=scope), self.assertRaisesRegex(ValueError, "full"):
                self.report_for(scope)

    def test_smoke_cli_selects_the_smoke_disk_profile(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(sys, "argv", ["doctor.py", "--no-network", "--smoke"]))
            for name in ("check_python", "check_tools", "check_gpu", "check_ports", "check_env", "check_model"):
                stack.enter_context(patch.object(doctor, name))
            stack.enter_context(patch.object(doctor, "check_agent", side_effect=
                lambda rep, **kw: rep.add("agent", "OK", "fixture")))
            disk = stack.enter_context(patch.object(doctor, "check_disk"))
            stack.enter_context(redirect_stdout(io.StringIO()))
            self.assertEqual(doctor.main(), 0)
            self.assertEqual(disk.call_args.kwargs, {"smoke": True})

    def test_repository_and_docker_same_path_include_both_storage_requirements(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = doctor.Report()
            with patch.object(doctor, "PROJECT_ROOT", root), \
                 patch.object(doctor, "docker_root", return_value=root), \
                 patch.object(doctor, "scope_is_full", return_value=True), \
                 patch.object(doctor.shutil, "disk_usage", return_value=SimpleNamespace(free=100e9)):
                doctor.check_disk(report)
            self.assertEqual(report.count("FAIL"), 1)
            self.assertIn(f"사전 점검 기준 {sum(doctor.FOOTPRINT_GB.values())} GB", report.rows[0]["detail"])


if __name__ == "__main__":
    unittest.main()
