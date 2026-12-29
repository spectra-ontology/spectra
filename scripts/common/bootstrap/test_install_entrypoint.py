#!/usr/bin/env python3
"""test_install_entrypoint.py — 실제 설치 셸의 준비·실패·실행 경계를 검증한다.

Spec: docs/common/process/internal_install_guide.md 설치와 중단·재개.
Ontology: 기존 구축·CQ·자격증명 계약을 유지한다.
Cycle: 새 환경 → 계획 → 실행/실패 → 재호출.
배경: 패키지·모델·DB 작업은 가짜 자식으로 대체하고 실제 셸과 잠금·.env 코드를 실행한다.
사용: python3 -B -m unittest discover -s scripts/common/bootstrap -p test_install_entrypoint.py -v
LLM 호출: 없음. 네트워크·패키지 설치·DB·Docker 호출 없음.
"""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[3]
PYTHON_SHIM = r'''import json, os, sys
from pathlib import Path
args = sys.argv[1:]
while args and args[0] == '-B':
    args = args[1:]
def emit(event):
    with open(os.environ['INSTALL_FIXTURE_TRACE'], 'a') as stream:
        stream.write(json.dumps({'event': event, 'argv': args,
            'path_first': os.environ.get('PATH', '').split(os.pathsep)[0],
            'virtual_env': os.environ.get('VIRTUAL_ENV'),
            'install_profile': os.environ.get('SPECTRA_INSTALL_PROFILE'),
            'cuda_visible_devices': os.environ.get('CUDA_VISIBLE_DEVICES')}) + '\n')
def simulate_allocation(event):
    if os.environ.get('INSTALL_FIXTURE_ALLOCATE_AT') == event:
        import time
        Path(os.environ['INSTALL_FIXTURE_ALLOCATION']).write_bytes(b'x' * 20000)
        emit(event + '-allocation')
        time.sleep(4)
        Path(os.environ['INSTALL_FIXTURE_ALLOCATION_COMPLETE']).write_text('unmonitored child completed\n')
if args[:2] == ['-m', 'venv']:
    target = Path(args[2]) / 'bin'
    target.mkdir(parents=True)
    source = Path(__file__).read_bytes()
    for name in ['python', 'python3']:
        binary = target / name
        binary.write_bytes(source)
        binary.chmod(0o700)
    (Path(args[2]) / 'pyvenv.cfg').write_text('home = fixture\n')
    emit('venv')
    simulate_allocation('venv')
elif args[:2] == ['-m', 'pip']:
    emit('pip')
    simulate_allocation('pip')
elif args and Path(args[0]).name == 'resource_preflight.py' and os.environ.get('INSTALL_FIXTURE_ALLOCATION'):
    import runpy
    from types import SimpleNamespace
    sys.path.insert(0, str(Path(args[0]).parent))
    import resource_budget
    allocation = Path(os.environ['INSTALL_FIXTURE_ALLOCATION'])
    def observed_usage(path):
        allocated = allocation.stat().st_size if allocation.exists() else 0
        return SimpleNamespace(total=2000000, used=1000000 + allocated, free=1000000 - allocated)
    resource_budget.shutil.disk_usage = observed_usage
    sys.argv = args
    runpy.run_path(args[0], run_name='__main__')
elif args and Path(args[0]).name == 'python_profiles.py':
    import runpy
    from collections import namedtuple
    simulated_version = (3, 11, 0) if os.environ.get('INSTALL_FIXTURE_CPU_INCOMPATIBLE') else (3, 10, 12)
    sys.version_info = namedtuple('VersionInfo', 'major minor micro releaselevel serial')(*simulated_version, 'final', 0)
    sys.argv = args
    runpy.run_path(args[0], run_name='__main__')
elif args and args[0] == '-':
    code = sys.stdin.read()
    if os.environ.get('INSTALL_FIXTURE_DOCKER_PRIMARY'):
        import grp, pwd
        from types import SimpleNamespace
        account_gid = pwd.getpwuid(os.getuid()).pw_gid
        os.getgid = lambda: account_gid + 100000
        grp.getgrgid = lambda gid: SimpleNamespace(gr_name='docker')
    if '.venv' in Path(__file__).parts and os.environ.get('INSTALL_FIXTURE_BAD_VENV'):
        sys.version_info = (3, 9, 0)
    if len(args) > 1 and Path(args[1]).name == '.env':
        if os.environ.get('INSTALL_FIXTURE_NOFOLLOW_CHMOD_UNSUPPORTED'):
            original_chmod = os.chmod
            def chmod_without_nofollow(path, mode, *, dir_fd=None, follow_symlinks=True):
                if not follow_symlinks:
                    raise NotImplementedError('fixture: nofollow chmod unsupported')
                return original_chmod(path, mode, dir_fd=dir_fd,
                                      follow_symlinks=follow_symlinks)
            os.chmod = chmod_without_nofollow
        if os.environ.get('INSTALL_FIXTURE_ENV_FCHMOD_ERROR'):
            def refuse_fchmod(fd, mode):
                raise OSError('fixture: .env permission change failed')
            os.fchmod = refuse_fchmod
    sys.argv = args
    exec(compile(code, '<installer-stdin>', 'exec'))
else:
    os.execv(sys.executable, [sys.executable, '-B', *args])
'''
CHILD = r'''import json, os, sys
from pathlib import Path
name, args = Path(__file__).name, sys.argv[1:]
if name == 'doctor.py':
    event = ('agent-probe' if '--probe-agent' in args else 'agent-settings') if '--agent-only' in args else ('model' if '--fetch-model' in args else 'doctor')
elif name == 'run_smoke.py':
    event = 'release-source-check' if '--check-source' in args else 'smoke'
elif name == 'run_bootstrap.py':
    event = 'scope-check' if '--check-scope' in args else 'runner'
else:
    event = {'prepare_scope.py': 'scope', 'install_python_packages.py': 'packages'}[name]
writer_lock_valid = None
if event in {'packages', 'model'}:
    from bootstrap_runtime import inherited_lock_fd
    writer_lock_valid = inherited_lock_fd(Path(__file__).resolve().parents[3]) is not None
with open(os.environ['INSTALL_FIXTURE_TRACE'], 'a') as stream:
    stream.write(json.dumps({'event': event, 'argv': args,
        'path_first': os.environ.get('PATH', '').split(os.pathsep)[0],
        'virtual_env': os.environ.get('VIRTUAL_ENV'),
        'install_profile': os.environ.get('SPECTRA_INSTALL_PROFILE'),
        'minimum_free_bytes': os.environ.get('SPECTRA_MIN_FREE_BYTES'),
        'maximum_new_bytes': os.environ.get('SPECTRA_MAX_NEW_BYTES'),
        'minimum_available_bytes': os.environ.get('SPECTRA_MIN_AVAILABLE_MEMORY_BYTES'),
        'writer_lock_valid': writer_lock_valid,
        'disk_baselines': json.loads(os.environ.get('SPECTRA_DISK_BUDGET_BASELINE', '{}')),
        'cuda_visible_devices': os.environ.get('CUDA_VISIBLE_DEVICES'),
        'agent_runner_config': os.environ.get('SPECTRA_AGENT_RUNNER_CONFIG')}) + '\n')
if name == 'prepare_scope.py' and '--scope' in args:
    requested = {args[index + 1]: None for index, arg in enumerate(args) if arg == '--scope'}
    scope_file = Path(__file__).resolve().parents[3] / 'logs/common/bootstrap/scope.json'
    scope_file.parent.mkdir(parents=True, exist_ok=True)
    scope_file.write_text(json.dumps({'requested': requested, 'wgs': list(requested),
                                     'full': False, 'meetings': {}, 'written': {}}))
if os.environ.get('INSTALL_FIXTURE_ALLOCATE_AT') == event:
    import time
    Path(os.environ['INSTALL_FIXTURE_ALLOCATION']).write_bytes(b'x' * 20000)
    with open(os.environ['INSTALL_FIXTURE_TRACE'], 'a') as stream:
        stream.write(json.dumps({'event': event + '-allocation'}) + '\n')
    time.sleep(4)
    Path(os.environ['INSTALL_FIXTURE_ALLOCATION_COMPLETE']).write_text('unmonitored child completed\n')
sys.exit(7 if os.environ.get('INSTALL_FIXTURE_FAIL') == event else 0)
'''
DOCKER = r'''import json, os, sys
if sys.argv[1:3] == ['context', 'inspect']:
    print('fixture-unresolved-local-root')
    sys.exit(0)
with open(os.environ['INSTALL_FIXTURE_TRACE'], 'a') as stream:
    stream.write(json.dumps({'event': 'docker-access', 'argv': sys.argv[1:]}) + '\n')
error = os.environ.get('INSTALL_FIXTURE_DOCKER_ERROR')
if error:
    print(error, file=sys.stderr)
    sys.exit(1)
print('fixture-daemon')
'''
PREVIEW = r'''import json, sys
print(json.dumps({'state': 'fixture_preview', 'argv': sys.argv[1:]}))
'''


class InstallEntryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='spectra-install-fixture-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'source with spaces'
        self.here = self.root / 'scripts/common/bootstrap'
        self.here.mkdir(parents=True)
        (self.root / '.git').mkdir()
        for name in ['install.sh', 'bootstrap_runtime.py', 'python_profiles.py', 'resource_preflight.py', 'resource_budget.py', 'process_stream.py', 'requirements.txt']:
            shutil.copyfile(HERE / name, self.here / name)
        common = self.root / 'scripts/common/common'
        common.mkdir()
        for name in ['axis.py', 'credentials.py', 'atomic_io.py']:
            shutil.copyfile(ROOT / 'scripts/common/common' / name, common / name)
        (self.root / '.env.example').write_text('NEO4J_PASSWORD=\n')
        self.shim = self.root / 'python-fixture'
        self.shim.write_text('#!' + sys.executable + '\n' + PYTHON_SHIM)
        self.shim.chmod(0o700)
        binary = self.root / 'bin'; binary.mkdir()
        docker = binary / 'docker'
        docker.write_text('#!' + sys.executable + '\n' + DOCKER)
        docker.chmod(0o700)
        for name in ['doctor.py', 'prepare_scope.py', 'install_python_packages.py', 'run_bootstrap.py', 'run_smoke.py']:
            (self.here / name).write_text(CHILD)
        (self.here / 'preview_install.py').write_text(PREVIEW)
        self.trace = self.root / 'events.jsonl'
        self.env = {key: value for key, value in os.environ.items()
                    if key not in ['SPECTRA_BOOTSTRAP_LOCK_FD', 'NEO4J_PASSWORD',
                                   'SPECTRA_AGENT_RUNNER_CONFIG', 'VIRTUAL_ENV',
                                   'INSTALL_FIXTURE_FAIL', 'INSTALL_FIXTURE_BAD_VENV',
                                   'INSTALL_FIXTURE_DOCKER_PRIMARY', 'INSTALL_FIXTURE_DOCKER_ERROR',
                                   'INSTALL_FIXTURE_NOFOLLOW_CHMOD_UNSUPPORTED',
                                   'INSTALL_FIXTURE_ENV_FCHMOD_ERROR',
                                   'INSTALL_FIXTURE_ALLOCATE_AT', 'INSTALL_FIXTURE_ALLOCATION',
                                   'INSTALL_FIXTURE_ALLOCATION_COMPLETE']}
        self.env.pop('SPECTRA_INSTALL_PROFILE', None)
        self.env.pop('SPECTRA_RELEASE_MANIFEST_SHA256', None)
        self.env.pop('SPECTRA_WHEEL_DOWNLOAD_MODE', None)
        self.env.pop('SPECTRA_PYTHON_DOWNLOAD_MODE', None)
        self.env.pop('INSTALL_FIXTURE_CPU_INCOMPATIBLE', None)
        self.env.update(PYTHON=str(self.shim), ALLOW_UNTESTED_PYTHON='1',
                        PYTHONDONTWRITEBYTECODE='1', INSTALL_FIXTURE_TRACE=str(self.trace),
                        PATH=str(binary) + os.pathsep + self.env.get('PATH', ''))

    def run_install(self, *args):
        return subprocess.run(['bash', str(self.here / 'install.sh'), *args],
                              cwd=self.root.parent, env=self.env,
                              capture_output=True, text=True, timeout=30)

    def events(self):
        return [json.loads(line) for line in self.trace.read_text().splitlines()] if self.trace.exists() else []

    def use_real_release_check(self, *files):
        shutil.copyfile(HERE / 'run_smoke.py', self.here / 'run_smoke.py')
        rows = []
        for path in files:
            content = path.read_bytes()
            rows.append({'path': path.relative_to(self.root).as_posix(), 'bytes': len(content),
                         'sha256': hashlib.sha256(content).hexdigest()})
        manifest = self.root / 'internal_release_manifest.json'
        manifest.write_text(json.dumps({'files': rows, 'generated_files': []}))

    def use_real_preview(self):
        """Exercise the shell's pre-install guard with real readonly scope code."""
        for name in ['preview_install.py', 'prepare_scope.py', 'bounded_scope.py', 'stage_graph.py']:
            shutil.copyfile(HERE / name, self.here / name)
        shutil.copyfile(ROOT / 'scripts/common/common/company_scope.py',
                        self.root / 'scripts/common/common/company_scope.py')
        seeds = self.here / 'seeds'
        seeds.mkdir()
        (seeds / 'meeting_list_ran1.txt').write_text('TSGR1_110\nTSGR1_111\n')
        (seeds / 'wg_spec_mapping_ran.json').write_text(json.dumps({'RAN1': {'TS': ['38.214']}}))

    def test_help_and_invalid_option_do_not_prepare_environment_or_lock(self):
        for args, expected in [(('--help',), 0), (('--not-an-option',), 2)]:
            with self.subTest(args=args):
                self.assertEqual(self.run_install(*args).returncode, expected)
                self.assertFalse((self.root / 'logs').exists())
                self.assertFalse((self.here / '.venv').exists())
                self.assertFalse((self.root / '.env').exists())
                self.assertEqual(self.events(), [])

    def test_preview_forwards_profile_and_bounded_scope_before_environment_or_lock(self):
        args = ['--profile', 'cpu', '--scope', 'RAN1', '--build-mode', 'bounded',
                '--data-kind', 'TS', '--spec', 'RAN1:38.214', '--release', '18']
        result = self.run_install('--preview', *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['argv'], args)
        self.assertEqual(self.events(), [])
        self.assertFalse((self.root / 'logs').exists())
        self.assertFalse((self.here / '.venv-cpu').exists())
        self.assertFalse((self.root / '.env').exists())

    def test_invalid_wheel_transfer_mode_stops_before_interpreter_and_preparation(self):
        self.env['PYTHON'] = str(self.root / 'interpreter-must-not-run')
        for mode in ('', 'parallel', 'FULL'):
            with self.subTest(mode=mode):
                self.env['SPECTRA_WHEEL_DOWNLOAD_MODE'] = mode
                result = self.run_install('--smoke')
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('SPECTRA_WHEEL_DOWNLOAD_MODE', result.stderr)
                self.assertFalse((self.root / 'logs').exists())
                self.assertFalse((self.here / '.venv').exists())
                self.assertFalse((self.root / '.env').exists())
                self.assertEqual(self.events(), [])

    def test_plan_and_preview_cannot_be_combined(self):
        result = self.run_install('--preview', '--plan', '--smoke')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.events(), [])

    def test_until_invalid_or_conflicting_options_stop_before_interpreter_lock_and_preparation(self):
        self.env['PYTHON'] = str(self.root / 'interpreter-must-not-run')
        endpoint = 'bounded.meetings.urls'
        for args in [('--until',), ('--until', ''), ('--until', ' '),
                     ('--until', '--plan'), ('--until', 'bounded.meetings.urls;exit'),
                     ('--until', endpoint, '--until', endpoint),
                     ('--until', endpoint, '--smoke'),
                     ('--preview', '--until', endpoint)]:
            with self.subTest(args=args):
                result = self.run_install(*args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('--until', result.stderr)
                self.assertFalse((self.root / 'logs').exists())
                self.assertFalse((self.here / '.venv').exists())
                self.assertFalse((self.here / '.venv-cpu').exists())
                self.assertFalse((self.root / '.env').exists())
                self.assertEqual(self.events(), [])

    def test_until_runs_model_preparation_with_the_same_profile_and_resource_limits(self):
        self.env['INSTALL_FIXTURE_ALLOCATION'] = str(self.root / 'until-budget-observation')
        endpoint = 'bounded.meetings.urls'
        args = ['--profile', 'cpu', '--build-mode', 'bounded', '--data-kind', 'tdoc',
                '--scope', 'RAN1:120-121', '--min-free-gb', '0.000001',
                '--max-new-gb', '0.01', '--min-memory-gb', '0.000002']
        result = self.run_install(*args, '--until', endpoint)
        self.assertEqual(result.returncode, 0, result.stderr)
        events = self.events()
        names = [event['event'] for event in events]
        self.assertLess(names.index('packages'), names.index('model'))
        self.assertLess(names.index('scope-check'), names.index('model'))
        self.assertLess(names.index('model'), names.index('runner'))
        self.assertEqual(next(event['argv'] for event in events if event['event'] == 'scope-check'),
                         ['--check-scope', '--until', endpoint])
        self.assertEqual(events[-1]['argv'], ['--execute', '--until', endpoint])
        self.assertNotIn('--until', next(event['argv'] for event in events if event['event'] == 'scope'))
        for event in events:
            if event['event'] in {'model', 'scope-check', 'runner'}:
                self.assertEqual(event['install_profile'], 'cpu')
                self.assertEqual(event['virtual_env'], str(self.here / '.venv-cpu'))
                self.assertEqual(event['minimum_free_bytes'], '1000')
                self.assertEqual(event['maximum_new_bytes'], '10000000')
                self.assertEqual(event['minimum_available_bytes'], '2000')
        self.trace.unlink()
        continued = self.run_install(*args)
        self.assertEqual(continued.returncode, 0, continued.stderr)
        self.assertEqual(self.events()[-1]['argv'], ['--execute'])
        self.assertEqual(self.events()[-1]['install_profile'], 'cpu')
        self.assertEqual(self.events()[-1]['maximum_new_bytes'], '10000000')

    def test_until_plan_forwards_the_endpoint_without_fetching_a_model_or_running_work(self):
        endpoint = 'bounded.meetings.urls'
        result = self.run_install('--profile', 'cpu', '--build-mode', 'bounded',
                                  '--data-kind', 'tdoc', '--scope', 'RAN1:120-121',
                                  '--until', endpoint, '--plan')
        self.assertEqual(result.returncode, 0, result.stderr)
        events = self.events()
        self.assertNotIn('model', [event['event'] for event in events])
        self.assertEqual(events[-1]['event'], 'runner')
        self.assertEqual(events[-1]['argv'], ['--until', endpoint])

    def test_fresh_scope_omission_stops_before_interpreter_lock_or_preparation(self):
        self.env['PYTHON'] = str(self.root / 'interpreter-must-not-run')
        for args in [(), ('--plan',), ('--agent', 'codex'), ('--meeting', 'RAN1:TSGR1_115')]:
            with self.subTest(args=args):
                result = self.run_install(*args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('--scope RAN1', result.stderr)
                self.assertIn('--smoke', result.stderr)
                self.assertFalse((self.root / 'logs').exists())
                self.assertFalse((self.here / '.venv').exists())
                self.assertFalse((self.root / '.env').exists())
                self.assertEqual(self.events(), [])

    def test_real_preview_rejects_implicit_full_before_plan_or_execution_preparation(self):
        self.use_real_preview()
        before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        for mode in [('--preview',), ('--plan',), ()]:
            for selection in [('--scope', 'RAN1'), ('--scope', 'RAN1:110'),
                              ('--scope', 'RAN1', '--meeting', 'RAN1:TSGR1_110')]:
                with self.subTest(mode=mode, selection=selection):
                    result = self.run_install(*mode, '--profile', 'cpu', *selection)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn('--build-mode bounded', result.stderr)
                    self.assertIn('--build-mode full', result.stderr)
                    self.assertEqual(self.events(), [])
                    self.assertFalse((self.root / 'logs').exists())
                    self.assertFalse((self.here / '.venv-cpu').exists())
                    self.assertFalse((self.root / '.env').exists())
        self.assertEqual({path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}, before)

    def test_personal_pc_starts_with_cpu_and_prompts_for_the_meeting_list(self):
        self.use_real_preview()
        args = ['--target', 'pc', '--preview', '--build-mode', 'bounded', '--scope', 'RAN1',
                '--data-kind', 'tdoc', '--meeting', 'RAN1:TSGR1_110']
        for profile, extra in [('cpu', []), ('gpu', ['--profile', 'gpu'])]:
            result = self.run_install(*args, *extra)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual((report['target'], report['profile']), ('pc', profile))
            self.assertEqual(report['selection']['counts']['meeting_folders'], 1)
            self.assertIn('--until bounded.meetings.urls', report['next'])
            self.assertIn('수신량은 미측정', report['next'])
            self.assertIsNone(report['estimate']['peak_memory_bytes'])
        self.assertFalse((self.root / 'logs').exists())

    def test_server_needs_an_explicit_device_and_positive_allocations_before_setup(self):
        for extra in (['--target', 'desktop'], ['--target', 'pc', '--target', 'server'],
                      ['--target', 'server', '--max-new-gb', '20', '--min-memory-gb', '2'],
                      ['--target', 'server', '--profile', 'cpu'],
                      ['--target', 'server', '--profile', 'cpu', '--max-new-gb', '0', '--min-memory-gb', '2'],
                      ['--target', 'server', '--profile', 'gpu', '--max-new-gb', '20', '--min-memory-gb', '0']):
            with self.subTest(extra=extra):
                result = self.run_install('--smoke', '--preview', *extra)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('--target', result.stderr)
        self.assertEqual(self.events(), [])
        self.assertFalse((self.root / 'logs').exists())

    def test_server_preview_uses_allocated_device_and_enforces_available_ram(self):
        self.use_real_preview()
        for memory, code in [('0.1', 0), ('9000000000', 2)]:
            result = self.run_install('--target', 'server', '--profile', 'gpu', '--max-new-gb', '20',
                                      '--min-memory-gb', memory, '--preview', '--build-mode', 'bounded',
                                      '--scope', 'RAN1', '--data-kind', 'TS', '--spec', 'RAN1:38.214',
                                      '--release', '18')
            self.assertEqual(result.returncode, code, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual((report['target'], report['profile']), ('server', 'gpu'))
            self.assertEqual(report['policy']['maximum_new_bytes'], 20_000_000_000)
            self.assertEqual(report['selection']['counts']['spec_release_pairs'], 1)
            self.assertEqual((report['writes'], report['network']), (0, 0))
        self.assertFalse((self.root / 'logs').exists())

    def test_server_checks_docker_before_work_packages(self):
        self.env['INSTALL_FIXTURE_DOCKER_ERROR'] = 'permission denied while connecting to docker.sock'
        result = self.run_install('--target', 'server', '--profile', 'cpu', '--max-new-gb', '20',
                                  '--min-memory-gb', '2', '--build-mode', 'bounded', '--scope', 'RAN1',
                                  '--data-kind', 'TS', '--spec', 'RAN1:38.214', '--release', '18')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('id -nG', result.stderr)
        self.assertFalse((self.here / '.venv-cpu').exists())

    def test_real_bounded_preview_reports_only_declared_counts_without_preparation(self):
        self.use_real_preview()
        result = self.run_install('--preview', '--profile', 'cpu', '--build-mode', 'bounded',
                                  '--scope', 'RAN1', '--data-kind', 'TS', '--spec', 'RAN1:38.214',
                                  '--release', '18')
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual((report['writes'], report['network'], report['execute']), (0, 0, False))
        self.assertEqual(report['selection']['counts'], {'working_groups': 1, 'meeting_folders': 0,
                                                       'specifications': 1, 'spec_release_pairs': 1})
        self.assertTrue(all(report['estimate'][key] is None for key in
                            ('source_file_count', 'source_download_bytes', 'total_peak_bytes', 'processing_seconds')))
        self.assertEqual(self.events(), [])
        self.assertFalse((self.root / 'logs').exists())
        self.assertFalse((self.here / '.venv-cpu').exists())
        self.assertFalse((self.root / '.env').exists())

    def test_real_preview_preserves_legacy_failed_download_and_refuses_range_changes(self):
        self.use_real_preview()
        scope_file = self.root / 'logs/common/bootstrap/scope.json'
        scope_file.parent.mkdir(parents=True)
        scope_file.write_text(json.dumps({'requested': {'RAN1': None}, 'wgs': ['RAN1'],
            'meetings': {'RAN1': ['TSGR1_110', 'TSGR1_111']}, 'full': False, 'written': {}}))
        state = scope_file.with_name('state.json')
        state.write_text(json.dumps({'context': {'started': True},
            'steps': {'p0.meetings.download@RAN1': {'status': 'failed', 'completed_files': 67993}}}))
        before = {path: path.read_bytes() for path in (scope_file, state)}
        result = self.run_install('--preview', '--profile', 'cpu')
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['selection']['mode'], 'full')
        self.assertTrue(report['selection']['work_started'])
        self.assertIn('run_bootstrap.py --status', report['next'])
        self.assertNotIn('build_mode', report['selection'])
        for args in [('--scope', 'RAN1:110'), ('--scope', 'RAN1', '--build-mode', 'full')]:
            with self.subTest(args=args):
                result = self.run_install('--preview', '--profile', 'cpu', *args)
                self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertEqual(self.events(), [])

    def test_docker_primary_group_stops_before_lock_packages_or_agent(self):
        self.env['INSTALL_FIXTURE_DOCKER_PRIMARY'] = '1'
        for args in [('--smoke',), ('--smoke', '--plan')]:
            with self.subTest(args=args):
                result = self.run_install(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('docker가 주 그룹', result.stderr)
                self.assertFalse((self.root / 'logs').exists())
                self.assertFalse((self.here / '.venv').exists())
                self.assertFalse((self.root / '.env').exists())
                self.assertEqual([event['event'] for event in self.events()], ['release-source-check'])
                self.trace.unlink()

    def test_smoke_without_scope_reaches_only_the_smoke_runner(self):
        for args, expected in [(('--smoke', '--plan'), []),
                               (('--smoke', '--allow-cpu'), ['--execute', '--allow-cpu'])]:
            with self.subTest(args=args):
                if self.trace.exists():
                    self.trace.unlink()
                result = self.run_install(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.events()[-1]['event'], 'smoke')
                self.assertEqual(self.events()[-1]['argv'], expected)
                self.assertNotIn('scope', [event['event'] for event in self.events()])
                self.assertFalse((self.root / 'logs/common/bootstrap/scope.json').exists())
                events = [event['event'] for event in self.events()]
                self.assertEqual(events[:2], ['release-source-check', 'release-source-check'])
                self.assertLess(events.index('release-source-check'), events.index('packages'))
                self.assertNotIn('agent-probe', events)
                self.assertNotIn('agent-settings', events)
                if '--plan' in args:
                    self.assertNotIn('docker-access', events)
                else:
                    self.assertEqual(events.count('docker-access'), 1)
                    self.assertLess(events.index('docker-access'), events.index('packages'))

    def test_smoke_refuses_modified_release_before_environment_setup(self):
        profile = self.here / 'python_profiles.py'
        self.use_real_release_check(profile)
        self.env['SPECTRA_RELEASE_MANIFEST_SHA256'] = '0' * 64
        profile.write_text('raise SystemExit("unverified profile ran")\n')
        (self.here / 'preview_install.py').write_text('raise SystemExit("too early")\n')

        for flags in ((), ('--plan',), ('--preview',)):
            with self.subTest(flags=flags):
                result = self.run_install('--smoke', '--profile', 'cpu', *flags)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('source release SHA or path mismatch: scripts/common/bootstrap/python_profiles.py',
                              result.stderr)
                self.assertIn(f'확인한 저장소: {self.root}', result.stderr)
                self.assertIn('배포본을 새 폴더에 받은 뒤', result.stderr)
                self.assertIn('설치 안내 3.3절', result.stderr)
                self.assertEqual(result.stdout, '')
                self.assertNotIn('unverified profile ran', result.stderr)
                self.assertEqual(self.events(), [])
                self.assertFalse((self.root / 'logs').exists())
                self.assertFalse((self.here / '.venv-cpu').exists())
                self.assertFalse((self.root / '.env').exists())

    def test_smoke_preview_checks_release_without_an_announcement_hash(self):
        self.use_real_release_check(self.here / 'python_profiles.py', self.here / 'preview_install.py')
        for previous_setting in (None, '', '0' * 64, 'stale'):
            with self.subTest(previous_setting=previous_setting):
                if previous_setting is not None:
                    self.env['SPECTRA_RELEASE_MANIFEST_SHA256'] = previous_setting
                result = self.run_install('--smoke', '--profile', 'cpu', '--preview')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout),
                                 {'state': 'fixture_preview', 'argv': ['--profile', 'cpu', '--smoke']})
                self.assertEqual(self.events(), [])
                self.assertFalse((self.root / 'logs').exists())
                self.assertFalse((self.here / '.venv-cpu').exists())
                self.assertFalse((self.root / '.env').exists())

    def test_smoke_docker_permission_failure_precedes_agent_packages_and_credentials(self):
        self.env['INSTALL_FIXTURE_DOCKER_ERROR'] = 'permission denied while connecting to docker.sock'
        result = self.run_install('--smoke', '--allow-cpu')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('id -nG', result.stderr)
        self.assertIn('WSL 재로그인', result.stderr)
        self.assertEqual([event['event'] for event in self.events()],
                         ['release-source-check', 'release-source-check', 'docker-access'])
        self.assertFalse((self.here / '.venv').exists())
        self.assertFalse((self.root / '.env').exists())

    def test_smoke_preserves_existing_work_scope_and_state(self):
        directory = self.root / 'logs/common/bootstrap'
        directory.mkdir(parents=True)
        saved = {'scope.json': b'{"build_mode":"bounded","private":"saved-work"}\n',
                 'state.json': b'{"steps":{"saved-work":{"status":"done"}}}\n'}
        for name, data in saved.items():
            (directory / name).write_bytes(data)
        (self.root / '.env').write_text('NEO4J_PASSWORD=fixture-password\n'
                                        'SPECTRA_AGENT_RUNNER_CONFIG=private-company-runner.json\n')
        for mode in (('--plan',), ()):
            with self.subTest(mode=mode):
                self.trace.unlink(missing_ok=True)
                result = self.run_install('--smoke', '--profile', 'cpu', '--agent', 'claude', *mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIsNone(self.events()[-1]['agent_runner_config'])
                self.assertNotIn('private-company-runner', result.stdout + result.stderr)
                self.assertNotIn('scope', [event['event'] for event in self.events()])
                for name, data in saved.items():
                    self.assertEqual((directory / name).read_bytes(), data)

    def test_plan_prints_scope_preserving_install_command_and_hides_configuration(self):
        shim = self.root / 'python with spaces'
        shutil.copyfile(self.shim, shim)
        shim.chmod(0o700)
        self.env['PYTHON'] = str(shim)
        self.env['SPECTRA_AGENT_RUNNER_CONFIG'] = 'private-company-runner.json'
        self.env['SPECTRA_AGENT_MODEL'] = 'private-company-model'
        self.env['SPECTRA_PYTHON_DOWNLOAD_MODE'] = 'bounded'
        self.env['SPECTRA_WHEEL_DOWNLOAD_MODE'] = 'full'
        args = ['--plan', '--target', 'server', '--profile', 'cpu', '--scope', 'RAN1', '--build-mode', 'bounded',
                '--data-kind', 'TS', '--spec', 'RAN1:38.214', '--release', '18',
                '--agent', 'codex', '--min-free-gb', '5', '--max-new-gb', '20', '--min-memory-gb', '2.5',
                '--until', 'bounded.ts.cq']
        result = self.run_install(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        line = next(line for line in result.stdout.splitlines() if line.startswith('다음 설치 명령: '))
        command = shlex.split(line.removeprefix('다음 설치 명령: '))
        self.assertEqual(command[:5], ['SPECTRA_PYTHON_DOWNLOAD_MODE=bounded', 'SPECTRA_WHEEL_DOWNLOAD_MODE=full',
                                      f'PYTHON={shim}', 'bash', str(self.here / 'install.sh')])
        self.assertEqual(command[5:], args[1:])
        self.assertTrue(Path(command[4]).is_file(), 'the displayed script must exist outside the repository cwd')
        self.assertIn('일회성 환경변수도 다시 적용', result.stdout)
        self.assertIn('실제 구축은 아직 실행하지 않았습니다', result.stdout)
        self.assertNotIn('private-company', result.stdout + result.stderr)
        self.assertNotIn('agent-probe', [event['event'] for event in self.events()])

    def test_smoke_plan_next_command_preserves_selected_profile(self):
        self.env['SPECTRA_RELEASE_MANIFEST_SHA256'] = 'b' * 64
        result = self.run_install('--smoke', '--plan')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('가상환경·패키지·.env 준비는 앞 단계에서 수행했습니다.', result.stdout)
        line = next(line for line in result.stdout.splitlines() if line.startswith('다음 설치 명령: '))
        command = shlex.split(line.removeprefix('다음 설치 명령: '))
        self.assertEqual(command, [f'PYTHON={self.shim}', 'bash', str(self.here / 'install.sh'),
                                   '--smoke', '--profile', 'gpu'])

    def test_cold_start_execute_checks_scope_before_model_and_build_without_child_cli(self):
        result = self.run_install('--build-mode', 'full', '--scope', 'RAN1', '--agent', 'codex')
        self.assertEqual(result.returncode, 0, result.stderr)
        events = [x['event'] for x in self.events()]
        self.assertNotIn('agent-probe', events)
        self.assertNotIn('agent-settings', events)
        self.assertLess(events.index('scope'), events.index('scope-check'))
        self.assertLess(events.index('scope-check'), events.index('model'))
        self.assertLess(events.index('model'), events.index('runner'))
        self.assertIn('--execute', self.events()[-1]['argv'])
        self.assertEqual((self.root / '.env').stat().st_mode & 0o777, 0o600)
        password = (self.root / '.env').read_text().split('=', 1)[1].strip()
        self.assertTrue(password)
        self.assertNotIn(password, result.stdout + result.stderr)

    def test_agent_selection_preserves_explicit_environment_and_env_file_precedence(self):
        cases = [
            # A new installation uses the current conversation without a child runner.
            ('fresh', None, None, None, None),
            ('env-file', None, None, 'config/company-json.json', 'config/company-json.json'),
            ('environment', None, 'config/session-json.json', 'config/company-json.json', 'config/session-json.json'),
            ('explicit-codex', 'codex', 'config/session-json.json', 'config/company-json.json',
             str(self.here / 'config/approved_agent_codex_json.json')),
            ('explicit-claude', 'claude', 'config/session-json.json', 'config/company-json.json',
             str(self.here / 'config/approved_agent_claude_json.json')),
        ]
        for name, agent, session_config, stored_config, expected in cases:
            with self.subTest(name=name):
                self.trace.unlink(missing_ok=True)
                self.env.pop('SPECTRA_AGENT_RUNNER_CONFIG', None)
                if session_config is not None:
                    self.env['SPECTRA_AGENT_RUNNER_CONFIG'] = session_config
                env_file = self.root / '.env'
                if stored_config is None:
                    env_file.unlink(missing_ok=True)
                else:
                    env_file.write_text('NEO4J_PASSWORD=fixture-password\n'
                                        f'SPECTRA_AGENT_RUNNER_CONFIG={stored_config}\n')
                # A failing optional child probe must never be invoked for local setup.
                self.env['INSTALL_FIXTURE_FAIL'] = 'agent-probe'
                args = ['--build-mode', 'full', '--scope', 'RAN1']
                if agent is not None:
                    args += ['--agent', agent]
                result = self.run_install(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn('agent-probe', [event['event'] for event in self.events()])
                self.assertNotIn('agent-settings', [event['event'] for event in self.events()])
                self.assertEqual(self.events()[-1]['agent_runner_config'], expected)
                if stored_config is not None:
                    self.assertIn(f'SPECTRA_AGENT_RUNNER_CONFIG={stored_config}\n', env_file.read_text())

    def test_plan_prepares_but_does_not_fetch_model_probe_agent_or_execute(self):
        self.env['INSTALL_FIXTURE_FAIL'] = 'doctor'
        result = self.run_install('--plan', '--build-mode', 'full', '--scope', 'RAN1')
        self.assertEqual(result.returncode, 0, result.stderr)
        events = [x['event'] for x in self.events()]
        self.assertIn('packages', events)
        self.assertNotIn('agent-settings', events)
        self.assertIn('doctor', events)
        self.assertEqual(self.events()[events.index('doctor')]['argv'], ['--plan'])
        self.assertNotIn('agent-probe', events)
        self.assertNotIn('model', events)
        self.assertNotIn('scope-check', events)
        self.assertNotIn('--execute', self.events()[-1]['argv'])

    def test_python_children_share_the_prepared_venv(self):
        result = self.run_install('--plan', '--build-mode', 'full', '--scope', 'RAN1')
        self.assertEqual(result.returncode, 0, result.stderr)
        for event in self.events():
            if event['event'] in ['pip', 'packages', 'scope', 'doctor', 'runner']:
                self.assertEqual(event['path_first'], str(self.here / '.venv/bin'))
                self.assertEqual(event['virtual_env'], str(self.here / '.venv'))

    def test_unavailable_optional_child_cli_does_not_block_local_setup(self):
        self.env['INSTALL_FIXTURE_FAIL'] = 'agent-probe'
        self.env['SPECTRA_AGENT_RUNNER_CONFIG'] = 'missing-company-runner.json'
        result = self.run_install('--build-mode', 'full', '--scope', 'RAN1')
        self.assertEqual(result.returncode, 0, result.stderr)
        events = [x['event'] for x in self.events()]
        self.assertNotIn('agent-probe', events)
        self.assertNotIn('agent-settings', events)
        self.assertIn('model', events)
        self.assertEqual(events[-1], 'runner')
        self.assertTrue((self.root / '.env').exists())

    def test_each_bounded_document_selection_uses_local_setup_without_child_cli(self):
        selections = [
            ['--data-kind', 'TS', '--spec', 'RAN1:38.214', '--release', '18'],
            ['--data-kind', 'TR', '--spec', 'RAN1:38.901', '--release', '18'],
            ['--document', 'RAN1:TS:38.214:18', '--document', 'RAN1:TR:38.901:18'],
            ['--data-kind', 'tdoc', '--meeting', 'RAN1:TSGR1_104b-e'],
            ['--data-kind', 'meetings', '--meeting', 'RAN1:TSGR1_104b-e'],
            ['--cr-pack', 'RAN1:18:https://www.3gpp.org/ftp/tsg_ran/TSG_RAN/TSGR_102/Docs/RP-233707.zip'],
            ['--data-kind', 'email', '--mail-message', 'RAN1:2311C:88b80529.2311C'],
        ]
        self.env['INSTALL_FIXTURE_FAIL'] = 'agent-probe'
        for selection in selections:
            with self.subTest(selection=selection):
                self.trace.unlink(missing_ok=True)
                args = ['--profile', 'cpu', '--agent', 'claude', '--scope', 'RAN1',
                        '--build-mode', 'bounded', *selection]
                result = self.run_install(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                events = [x['event'] for x in self.events()]
                self.assertNotIn('agent-probe', events)
                self.assertNotIn('agent-settings', events)
                self.assertEqual(events[-1], 'runner')
                scope = next(x for x in self.events() if x['event'] == 'scope')
                self.assertEqual(scope['argv'], args[4:])

    def test_package_failure_stops_before_credentials_scope_or_model(self):
        self.env['INSTALL_FIXTURE_FAIL'] = 'packages'
        self.assertNotEqual(self.run_install('--build-mode', 'full', '--scope', 'RAN1').returncode, 0)
        self.assertFalse((self.root / '.env').exists())
        self.assertNotIn('scope', [x['event'] for x in self.events()])

    def assert_initial_allocation_stops(self, stage):
        allocation = self.root / 'retained-partial-allocation'
        complete = self.root / 'unmonitored-child-finished'
        self.env.update(INSTALL_FIXTURE_ALLOCATE_AT=stage,
                        INSTALL_FIXTURE_ALLOCATION=str(allocation),
                        INSTALL_FIXTURE_ALLOCATION_COMPLETE=str(complete),
                        SPECTRA_MAX_NEW_BYTES='10000', SPECTRA_MIN_FREE_BYTES='0',
                        SPECTRA_MIN_AVAILABLE_MEMORY_BYTES='0',
                        SPECTRA_DISK_BUDGET_BASELINE='{}')
        plan_args = [] if stage == 'model' else ['--plan']
        result = self.run_install('--profile', 'cpu', *plan_args, '--build-mode', 'full', '--scope', 'RAN1')
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('disk_budget_blocked', result.stdout + result.stderr)
        self.assertEqual(allocation.read_bytes(), b'x' * 20000)
        self.assertFalse(complete.exists(), 'resource stop must terminate the allocating child')
        events = [row['event'] for row in self.events()]
        self.assertIn(stage + '-allocation', events)
        self.assertNotIn('runner', events)
        if stage in {'packages', 'model'}:
            observed = next(row for row in self.events() if row['event'] == stage)
            checkpoint = json.loads((self.root / 'logs/common/bootstrap/resource-budget-cpu-work.json').read_text())
            self.assertTrue(observed['writer_lock_valid'])
            self.assertEqual(observed['disk_baselines'], checkpoint['baselines'])
        else:
            self.assertNotIn('packages', events)
        if stage != 'model':
            self.assertNotIn('scope', events)
            self.assertFalse((self.root / '.env').exists())

    def test_venv_creation_stops_at_runtime_budget_before_packages_or_credentials(self):
        self.assert_initial_allocation_stops('venv')

    def test_pip_upgrade_stops_at_runtime_budget_before_packages_or_credentials(self):
        self.assert_initial_allocation_stops('pip')

    def test_package_install_stops_at_runtime_budget_with_valid_writer_lock(self):
        self.assert_initial_allocation_stops('packages')

    def test_work_model_fetch_stops_at_runtime_budget_with_valid_writer_lock(self):
        self.assert_initial_allocation_stops('model')

    def test_missing_cq_anchor_stops_before_model_or_build(self):
        self.env['INSTALL_FIXTURE_FAIL'] = 'scope-check'
        self.assertNotEqual(self.run_install('--build-mode', 'full', '--scope', 'RAN1:110-120').returncode, 0)
        self.assertNotIn('model', [x['event'] for x in self.events()])
        self.assertNotIn('runner', [x['event'] for x in self.events()])

    def test_model_failure_does_not_run_build(self):
        self.env['INSTALL_FIXTURE_FAIL'] = 'model'
        self.assertNotEqual(self.run_install('--build-mode', 'full', '--scope', 'RAN1').returncode, 0)
        self.assertNotIn('runner', [x['event'] for x in self.events()])

    def test_existing_wrong_python_venv_is_rejected_before_pip(self):
        self.assertEqual(self.run_install('--plan', '--build-mode', 'full', '--scope', 'RAN1').returncode, 0)
        self.trace.unlink()
        self.env['INSTALL_FIXTURE_BAD_VENV'] = '1'
        self.assertNotEqual(self.run_install('--plan').returncode, 0)
        self.assertEqual([x['event'] for x in self.events()], [])

    def test_retry_and_multiple_scope_arguments_are_forwarded_exactly(self):
        result = self.run_install('--build-mode', 'full', '--scope', 'RAN1', '--scope', 'RAN2',
                                  '--retry-step', 'p0.meetings.download@RAN1')
        self.assertEqual(result.returncode, 0, result.stderr)
        scope = next(x for x in self.events() if x['event'] == 'scope')
        self.assertEqual(scope['argv'], ['--build-mode', 'full', '--scope', 'RAN1', '--scope', 'RAN2'])
        preflight = next(x for x in self.events() if x['event'] == 'scope-check')
        self.assertEqual(preflight['argv'], ['--check-scope', '--retry-step', 'p0.meetings.download@RAN1'])
        self.assertEqual(self.events()[-1]['argv'], ['--execute', '--retry-step', 'p0.meetings.download@RAN1'])

    def test_restart_preserves_password_and_reuses_environment(self):
        self.assertEqual(self.run_install('--plan', '--build-mode', 'full', '--scope', 'RAN1').returncode, 0)
        before = (self.root / '.env').read_bytes()
        self.trace.unlink()
        self.assertEqual(self.run_install('--plan').returncode, 0)
        self.assertEqual(before, (self.root / '.env').read_bytes())
        self.assertNotIn('venv', [x['event'] for x in self.events()])

    def test_env_permissions_work_without_path_nofollow_chmod_support(self):
        self.env['INSTALL_FIXTURE_NOFOLLOW_CHMOD_UNSUPPORTED'] = '1'
        result = self.run_install('--plan', '--build-mode', 'full', '--scope', 'RAN1')
        self.assertEqual(result.returncode, 0, result.stderr)
        env_file = self.root / '.env'
        self.assertEqual(env_file.stat().st_mode & 0o777, 0o600)
        before = env_file.read_bytes()
        password = before.decode().split('=', 1)[1].strip()
        self.assertTrue(len(password) == 48 and all(c in "0123456789abcdef" for c in password))
        self.assertNotIn(password, result.stdout + result.stderr)

        env_file.chmod(0o644)
        result = self.run_install('--plan')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(env_file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(env_file.read_bytes(), before)
        self.assertNotIn(password, result.stdout + result.stderr)

    def test_env_permission_failure_preserves_existing_content_and_stops(self):
        self.env['INSTALL_FIXTURE_ENV_FCHMOD_ERROR'] = '1'
        env_file = self.root / '.env'
        before = b'NEO4J_PASSWORD=fixture-retained-password\n'
        env_file.write_bytes(before)
        env_file.chmod(0o640)
        result = self.run_install('--plan', '--build-mode', 'full', '--scope', 'RAN1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('fixture: .env permission change failed', result.stderr)
        self.assertEqual(env_file.read_bytes(), before)
        self.assertEqual(env_file.stat().st_mode & 0o777, 0o640)
        self.assertNotIn('fixture-retained-password', result.stdout + result.stderr)
        self.assertNotIn('scope', [event['event'] for event in self.events()])

    def test_env_non_regular_file_is_refused_without_waiting(self):
        env_file = self.root / '.env'
        for kind in ['directory', 'fifo']:
            with self.subTest(kind=kind):
                if kind == 'directory':
                    env_file.mkdir()
                else:
                    os.mkfifo(env_file, 0o600)
                try:
                    result = self.run_install('--plan', '--build-mode', 'full', '--scope', 'RAN1')
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('.env가 일반 파일이어야 한다', result.stderr)
                    self.assertNotIn('Traceback', result.stderr)
                    self.assertNotIn('scope', [event['event'] for event in self.events()])
                finally:
                    if kind == 'directory':
                        env_file.rmdir()
                    else:
                        env_file.unlink()

    def test_exact_meeting_flags_reach_scope_preparation_without_shell_splitting(self):
        args = ['--build-mode', 'full', '--scope', 'RAN1', '--meeting', 'RAN1:TSGR1_115',
                '--exclude-meeting', 'RAN1:TSGR1_115bis', '--min-company-tdocs', '1']
        result = self.run_install('--plan', *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(next(x['argv'] for x in self.events() if x['event'] == 'scope'), args)

    def test_smoke_rejects_folder_conditions_before_any_preparation(self):
        result = self.run_install('--smoke', '--meeting', 'RAN1:TSGR1_115')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.events(), [])
        self.assertFalse((self.root / 'logs').exists())

    def test_cpu_profile_prepares_a_separate_venv_and_propagates_the_device(self):
        gpu = self.here / '.venv'
        gpu.mkdir()
        retained = gpu / 'retained-user-file'; retained.write_bytes(b'preserved GPU environment\n')
        result = self.run_install('--profile', 'cpu', '--smoke')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(retained.read_bytes(), b'preserved GPU environment\n')
        cpu = self.here / '.venv-cpu'
        packages = next(event for event in self.events() if event['event'] == 'packages')
        self.assertEqual(packages['virtual_env'], str(cpu))
        self.assertEqual(packages['path_first'], str(cpu / 'bin'))
        self.assertEqual(packages['install_profile'], 'cpu')
        self.assertEqual(packages['cuda_visible_devices'], '')
        self.assertIn('--profile', packages['argv'])
        self.assertEqual(self.events()[-1]['argv'], ['--execute', '--allow-cpu'])

    def test_cpu_profile_is_reused_when_it_is_the_only_existing_environment(self):
        self.assertEqual(self.run_install('--profile', 'cpu', '--smoke', '--plan').returncode, 0)
        self.trace.unlink()
        result = self.run_install('--smoke', '--plan')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('venv', [event['event'] for event in self.events()])
        self.assertEqual(next(event for event in self.events() if event['event'] == 'packages')['install_profile'], 'cpu')

    def test_two_existing_profiles_require_an_explicit_choice_before_preparation(self):
        for name in ('.venv', '.venv-cpu'):
            (self.here / name).mkdir()
        result = self.run_install('--smoke', '--plan')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--profile_cpu_or_gpu', result.stderr)
        self.assertEqual([event['event'] for event in self.events()], ['release-source-check'])
        self.assertFalse((self.root / 'logs').exists())

    def test_cpu_profile_rejects_an_unsupported_interpreter_before_packages(self):
        self.env['INSTALL_FIXTURE_CPU_INCOMPATIBLE'] = '1'
        result = self.run_install('--profile', 'cpu', '--smoke', '--plan')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('cpython_3.10_linux_x86_64', result.stderr)
        self.assertEqual([event['event'] for event in self.events()], ['release-source-check', 'release-source-check'])
        self.assertFalse((self.here / '.venv-cpu').exists())

    def test_invalid_or_smoke_company_threshold_is_refused_before_preparation(self):
        for args in [('--scope', 'RAN1', '--min-company-tdocs', '0'),
                     ('--smoke', '--min-company-tdocs', '1')]:
            with self.subTest(args=args):
                self.assertEqual(self.run_install(*args).returncode, 2)
                self.assertEqual(self.events(), [])
                self.assertFalse((self.root / 'logs').exists())

    def test_env_symlink_never_changes_the_target(self):
        target = self.root / 'retained-config'
        target.write_text('retained\n')
        target.chmod(0o640)
        (self.root / '.env').symlink_to(target)
        self.assertNotEqual(self.run_install('--build-mode', 'full', '--scope', 'RAN1').returncode, 0)
        self.assertEqual(target.read_text(), 'retained\n')
        self.assertEqual(target.stat().st_mode & 0o777, 0o640)
        self.assertNotIn('scope', [x['event'] for x in self.events()])


if __name__ == '__main__':
    unittest.main()
