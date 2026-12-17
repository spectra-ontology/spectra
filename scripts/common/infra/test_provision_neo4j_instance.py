#!/usr/bin/env python3
"""Neo4j 이미지 수신·볼륨 준비의 실패 분류와 자격증명 보호를 검사한다.

실제 Docker·네트워크·모델을 사용하지 않는다. Docker 응답을 대체하고,
chown 표식 검사는 파일 소유권을 바꾸지 않는 셸 함수로 실행한다.
실행: python3 -B -m unittest discover -s scripts/common/infra -p 'test_*.py'
"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = next(p for p in Path(__file__).resolve().parents if (p / '.git').exists())


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    with patch.object(sys, 'path', [str(path.parent), *sys.path]):
        spec.loader.exec_module(module)
    return module


class Neo4jVolumePreparationTests(unittest.TestCase):
    """Docker 응답을 대체하여 볼륨 준비 단계별 실패와 진단 보존을 검사한다."""

    def setUp(self):
        self.module = load_module('spectra_volume_preparation_test',
                                  ROOT / 'scripts/common/infra/provision_neo4j_instance.py')
        self.plan = self.module.build_plan('RAN1', 1)

    @staticmethod
    def result(code=0, stderr='', stdout=''):
        return subprocess.CompletedProcess([], code, stdout, stderr)

    def test_pull_failure_preserves_registry_error_before_help(self):
        error = 'failed to resolve reference: x509: certificate signed by unknown authority\n\nRun docker run --help for more information'

        def fake(*args, **kwargs):
            if args[:2] == ('image', 'inspect'):
                return self.result(1, 'Error response from daemon: No such image: ' + self.plan['image'])
            if args[0] in {'pull', 'run'}:
                return self.result(125, error)
            self.fail(f'unexpected Docker command: {args}')

        with patch.object(self.module, 'volume_exists', return_value=True), \
             patch.object(self.module, 'docker', side_effect=fake) as docker:
            with self.assertRaises(self.module.Refused) as caught:
                self.module.prepare_volumes(self.plan)
        message = str(caught.exception)
        self.assertIn('이미지 수신 명령 실패', message)
        self.assertIn('x509: certificate signed by unknown authority', message)
        self.assertIn('Run docker run --help', message)
        self.assertNotIn('소유권 변경 명령 실패', message)
        self.assertFalse(any(call.args[0] == 'run' for call in docker.call_args_list))

    def test_image_lookup_permission_failure_does_not_pull_or_change_volumes(self):
        for error in ('permission denied on docker socket', '', 'Error: No such image: other-image',
                      'Error: No such image: ' + self.plan['image'] + '\npermission denied on docker socket'):
            with self.subTest(error=error), \
                 patch.object(self.module, 'docker', return_value=self.result(1, error)) as docker, \
                 patch.object(self.module, 'volume_exists') as volumes:
                with self.assertRaisesRegex(self.module.Refused, '로컬 이미지 확인 실패'):
                    self.module.prepare_volumes(self.plan)
            self.assertEqual([call.args[:2] for call in docker.call_args_list], [('image', 'inspect')])
            volumes.assert_not_called()

    def test_container_failure_does_not_claim_chown_failure(self):
        for code in (125, 126, 127, 137, 1):
            with self.subTest(code=code), \
                 patch.object(self.module, 'volume_exists', return_value=True), \
                 patch.object(self.module, 'docker', side_effect=[self.result(), self.result(code, 'container start failed')]):
                with self.assertRaisesRegex(self.module.Refused, '컨테이너 실행 실패') as caught:
                    self.module.prepare_volumes(self.plan)
                self.assertNotIn('소유권 변경 명령 실패', str(caught.exception))

    def test_chown_failure_requires_container_marker(self):
        error = "chown: /data: Operation not permitted\nSPECTRA_VOLUME_CHOWN_FAILED\n"
        with patch.object(self.module, 'volume_exists', return_value=True), \
             patch.object(self.module, 'docker', side_effect=[self.result(), self.result(1, error)]) as docker:
            with self.assertRaisesRegex(self.module.Refused, '소유권 변경 명령 실패') as caught:
                self.module.prepare_volumes(self.plan)
        self.assertIn('Operation not permitted', str(caught.exception))
        self.assertNotIn('SPECTRA_VOLUME_CHOWN_FAILED', str(caught.exception))
        command = docker.call_args.args[-1]
        self.assertIn('SPECTRA_VOLUME_CHOWN_FAILED', command)
        self.assertIn('exit "$status"', command)

    def test_cached_image_runs_only_declared_volumes_with_existing_identity(self):
        with patch.object(self.module, 'volume_exists', return_value=True), \
             patch.object(self.module, 'docker', return_value=self.result()) as docker:
            self.module.prepare_volumes(self.plan)
        self.assertEqual([call.args[0] for call in docker.call_args_list], ['image', 'run'])
        args = docker.call_args.args
        self.assertIn('--pull=never', args)
        self.assertEqual([args[i + 1] for i, arg in enumerate(args) if arg == '-v'],
                         [self.plan['data_volume'] + ':/data', self.plan['logs_volume'] + ':/logs'])
        self.assertIn('chown -R ' + self.plan['run_as'] + ' /data /logs', args[-1])

    def test_shell_marks_failed_fake_chown_and_preserves_its_exit_status(self):
        with patch.object(self.module, 'volume_exists', return_value=True), \
             patch.object(self.module, 'docker', return_value=self.result()) as docker:
            self.module.prepare_volumes(self.plan)
        command = docker.call_args.args[-1]
        for status in (0, 7):
            with self.subTest(status=status):
                # A shell function replaces chown; no volume or filesystem ownership is changed.
                fake = f'chown() {{ printf "fake chown diagnostic\\n" >&2; return {status}; }}; '
                result = subprocess.run(['sh', '-c', fake + command], capture_output=True, text=True)
                self.assertEqual(result.returncode, status)
                self.assertEqual('SPECTRA_VOLUME_CHOWN_FAILED' in result.stderr.splitlines(), status != 0)
                self.assertIn('fake chown diagnostic', result.stderr)

    def test_missing_image_pulls_pinned_reference_before_creating_volumes(self):
        missing = self.result(1, 'Error: No such image: ' + self.plan['image'])
        with patch.object(self.module, 'volume_exists', return_value=False), \
             patch.object(self.module, 'docker', side_effect=[missing, self.result(), self.result(), self.result(), self.result()]) as docker:
            self.module.prepare_volumes(self.plan)
        calls = [call.args for call in docker.call_args_list]
        self.assertEqual([args[0] for args in calls], ['image', 'pull', 'volume', 'volume', 'run'])
        self.assertEqual(calls[1], ('pull', self.plan['image']))
        self.assertEqual(calls[2:4], [('volume', 'create', self.plan['data_volume']),
                                     ('volume', 'create', self.plan['logs_volume'])])

    def test_volume_create_failure_stops_before_run(self):
        with patch.object(self.module, 'volume_exists', return_value=False), \
             patch.object(self.module, 'docker', side_effect=[self.result(), self.result(1, 'disk full')]) as docker:
            with self.assertRaisesRegex(self.module.Refused, '볼륨 생성 실패') as caught:
                self.module.prepare_volumes(self.plan)
        self.assertIn('disk full', str(caught.exception))
        self.assertEqual([call.args[0] for call in docker.call_args_list], ['image', 'volume'])

    def test_long_stderr_is_bounded_with_both_ends_and_empty_stderr_is_explicit(self):
        for error in ('first registry diagnostic\n' + 'x' * 10000 + '\nlast diagnostic', ''):
            with self.subTest(empty=not error), \
                 patch.object(self.module, 'volume_exists', return_value=True), \
                 patch.object(self.module, 'docker', side_effect=[self.result(), self.result(125, error)]):
                with self.assertRaises(self.module.Refused) as caught:
                    self.module.prepare_volumes(self.plan)
                message = str(caught.exception)
                self.assertLess(len(message), 4400)
                self.assertLessEqual(len(self.module._docker_failure_detail(self.result(1, error))), 4096)
                if error:
                    self.assertIn('first registry diagnostic', message)
                    self.assertIn('last diagnostic', message)
                    self.assertIn('중간 생략', message)
                else:
                    self.assertIn('사유 없음', message)

    def test_registry_detail_redacts_url_userinfo_and_known_credentials(self):
        error = ('failed to resolve reference via https://{userinfo}@{host}:8443/v2/: '
                 'x509: certificate signed by unknown authority; '
                 'synthetic-volume-password; neo4j/synthetic-volume-password\nRun docker run --help'
                 ).format(userinfo='proxy-user:proxy@secret', host='proxy.invalid')
        stdout = ('stdout registry diagnostic https://{userinfo}@{host}/v2/ '
                  'synthetic-volume-password').format(userinfo='other-user:other@secret', host='stdout.invalid')
        with patch.dict(os.environ, {'NEO4J_PASSWORD': 'synthetic-volume-password',
                                     'NEO4J_AUTH': 'neo4j/synthetic-volume-password'}), \
             patch.object(self.module, 'volume_exists', return_value=True), \
             patch.object(self.module, 'docker', side_effect=[self.result(), self.result(125, error, stdout)]):
            with self.assertRaises(self.module.Refused) as caught:
                self.module.prepare_volumes(self.plan)
        message = str(caught.exception)
        for private in ('proxy-user', 'proxy@secret', 'other-user', 'other@secret', 'synthetic-volume-password'):
            self.assertNotIn(private, message)
        self.assertIn('https://<redacted>@proxy.invalid:8443/v2/', message)
        self.assertIn('stdout registry diagnostic https://<redacted>@stdout.invalid/v2/', message)
        self.assertIn('x509: certificate signed by unknown authority', message)
        self.assertIn('Run docker run --help', message)

    def test_signed_url_query_credentials_are_masked_without_losing_error_or_public_fields(self):
        url = ('https://registry.invalid/v2/blobs/data?token=synthetic-token'
               '&X-Amz-Signature=synthetic-signature&X-Amz-Credential=synthetic-credential'
               '&X-Amz-Security-Token=synthetic-session&digest=sha256%3A123&expires=1234')
        detail = self.module._docker_failure_detail(self.result(1, 'Get "' + url + '": connection reset by peer'))
        for private in ('synthetic-token', 'synthetic-signature', 'synthetic-credential', 'synthetic-session'):
            self.assertNotIn(private, detail)
        for public in ('registry.invalid/v2/blobs/data', 'digest=sha256%3A123', 'expires=1234', 'connection reset by peer'):
            self.assertIn(public, detail)

    def test_encoded_query_names_and_oauth_fragment_are_redacted(self):
        for key in ('%74oken', '%2574oken', 'ACCESS_TOKEN', 'client-secret', 'X-Goog-Signature',
                    'AWSAccessKeyId', 'verify', '%ZZtoken', '%FF'):
            with self.subTest(key=key):
                url = 'https://registry.invalid/blob?' + key + '=synthetic-private&part=3#access_token=synthetic-fragment'
                detail = self.module._docker_failure_detail(self.result(1, stdout='Get "' + url + '": TLS handshake timeout'))
                self.assertNotIn('synthetic-private', detail)
                self.assertNotIn('synthetic-fragment', detail)
                self.assertIn('part=3', detail)
                self.assertIn('TLS handshake timeout', detail)

    def test_literal_secret_overlapping_scheme_cannot_expose_url_userinfo(self):
        with patch.dict(os.environ, {'NEO4J_PASSWORD': 'https://', 'NEO4J_AUTH': 'neo4j/https://'}):
            detail = self.module._docker_failure_detail(self.result(
                1, 'Get https://{userinfo}@{host}/v2/: TLS handshake timeout'.format(
                    userinfo='synthetic-user:synthetic-proxy-password', host='proxy.invalid')))
        self.assertNotIn('synthetic-user', detail)
        self.assertNotIn('synthetic-proxy-password', detail)
        self.assertIn('proxy.invalid/v2/', detail)
        self.assertIn('TLS handshake timeout', detail)

    def test_malformed_diagnostic_urls_fail_closed(self):
        for authority in ('[broken?token=synthetic-token',
                          'registry.invalid:badport/blob?token=synthetic-token', ''):
            url = 'https://{userinfo}@{authority}'.format(
                userinfo='synthetic-user:synthetic-secret', authority=authority)
            with self.subTest(url=url):
                detail = self.module._docker_failure_detail(self.result(1, 'Get "' + url + '": registry failure'))
                self.assertNotIn('synthetic-', detail)
                self.assertIn('<redacted-url>', detail)
                self.assertIn('registry failure', detail)

    def test_query_secrets_are_redacted_in_both_streams_before_truncation(self):
        secret = 'synthetic-private-' + 'x' * 9000
        stderr = 'TLS handshake timeout https://registry.invalid/blob?token=' + secret
        stdout = 'last registry https://registry.invalid/blob?sig=synthetic-last&part=2'
        detail = self.module._docker_failure_detail(self.result(1, stderr, stdout))
        self.assertNotIn('synthetic-', detail)
        self.assertLessEqual(len(detail), 4096)
        self.assertIn('TLS handshake timeout', detail)
        self.assertIn('part=2', detail)

    def test_transient_pull_retries_once_then_can_continue(self):
        missing = self.result(1, 'Error: No such image: ' + self.plan['image'])
        for error in ('net/http: TLS handshake timeout', 'read: connection reset by peer'):
            with self.subTest(error=error), \
                 patch.object(self.module, 'volume_exists', return_value=True), \
                 patch.object(self.module, 'time') as clock, \
                 patch.object(self.module, 'print', create=True) as notice, \
                 patch.object(self.module, 'docker', side_effect=[missing, self.result(1, error), self.result(), self.result()]) as docker:
                self.module.prepare_volumes(self.plan)
            self.assertEqual([call.args[0] for call in docker.call_args_list], ['image', 'pull', 'pull', 'run'])
            self.assertEqual([call.args for call in docker.call_args_list if call.args[0] == 'pull'],
                             [('pull', self.plan['image'])] * 2)
            clock.sleep.assert_called_once_with(2)
            notice.assert_called_once()
            self.assertIn('최대 2회', notice.call_args.args[0])

    def test_permanent_stdout_blocks_retry_when_stderr_looks_transient(self):
        missing = self.result(1, 'Error: No such image: ' + self.plan['image'])
        for stdout in ('HTTP status code 401', 'HTTP status code 403', 'x509: certificate error',
                       'unauthorized: authentication required', 'authorization denied',
                       'invalid username or password'):
            failed = self.result(1, 'TLS handshake timeout', stdout)
            with self.subTest(stdout=stdout), \
                 patch.object(self.module, 'docker', side_effect=[missing, failed]) as docker, \
                 patch.object(self.module, 'time') as clock, \
                 patch.object(self.module, 'volume_exists') as volumes:
                with self.assertRaisesRegex(self.module.Refused, '시도=1/2'):
                    self.module.prepare_volumes(self.plan)
            self.assertEqual([call.args[0] for call in docker.call_args_list], ['image', 'pull'])
            clock.sleep.assert_not_called()
            volumes.assert_not_called()
        # A successful command never needs retry even if its diagnostic mentions a timeout.
        self.assertFalse(self.module._transient_pull_failure(self.result(0, 'TLS handshake timeout')))

    def test_stdout_fallback_redacts_credentials_before_truncation(self):
        secret = 'synthetic-' + 'boundary-secret'
        stdout = ('https://{userinfo}@{host}/v2/\n'.format(
                      userinfo='encoded%40user:encoded%3Asecret', host='proxy.invalid')
                  + 'x' * 2020 + secret + 'y' * 8000 + secret + '\nlast diagnostic')
        with patch.dict(os.environ, {'NEO4J_PASSWORD': secret, 'NEO4J_AUTH': 'neo4j/' + secret}):
            detail = self.module._docker_failure_detail(self.result(1, stdout=stdout))
        self.assertLessEqual(len(detail), 4096)
        for private in (secret, 'encoded%40user', 'encoded%3Asecret'):
            self.assertNotIn(private, detail)
        self.assertIn('https://<redacted>@proxy.invalid/v2/', detail)
        self.assertIn('last diagnostic', detail)

    def test_transient_pull_stops_after_two_attempts_before_volume_changes(self):
        missing = self.result(1, 'Error: No such image: ' + self.plan['image'])
        failed = self.result(1, 'net/http: TLS handshake timeout')
        with patch.object(self.module, 'volume_exists') as volumes, \
             patch.object(self.module, 'time') as clock, \
             patch.object(self.module, 'print', create=True), \
             patch.object(self.module, 'docker', side_effect=[missing, failed, failed]) as docker:
            with self.assertRaisesRegex(self.module.Refused, '시도=2/2') as caught:
                self.module.prepare_volumes(self.plan)
        self.assertIn('TLS handshake timeout', str(caught.exception))
        self.assertEqual([call.args[0] for call in docker.call_args_list], ['image', 'pull', 'pull'])
        clock.sleep.assert_called_once_with(2)
        volumes.assert_not_called()

    def test_auth_certificate_and_unknown_pull_failures_are_not_retried(self):
        missing = self.result(1, 'Error: No such image: ' + self.plan['image'])
        for error in ('x509: certificate signed by unknown authority', 'unauthorized: authentication required',
                      'denied: requested access to the resource is denied', 'unclassified failure', '',
                      'TLS handshake timeout\nx509: certificate error',
                      'connection reset by peer\nHTTP status code 403'):
            with self.subTest(error=error), \
                 patch.object(self.module, 'volume_exists') as volumes, \
                 patch.object(self.module, 'time') as clock, \
                 patch.object(self.module, 'docker', side_effect=[missing, self.result(1, error)]) as docker:
                with self.assertRaisesRegex(self.module.Refused, '시도=1/2'):
                    self.module.prepare_volumes(self.plan)
            self.assertEqual([call.args[0] for call in docker.call_args_list], ['image', 'pull'])
            clock.sleep.assert_not_called()
            volumes.assert_not_called()

    def test_container_creation_failure_redacts_credentials_and_keeps_both_streams(self):
        password = '<synthetic-create-password>'
        stderr = ('Get https://{userinfo}@{host}/v2/?token=synthetic-token: '
                  'TLS handshake timeout\n' + password + '\nRun docker run --help').format(
                      userinfo='proxy-user:proxy-secret', host='proxy.invalid')
        with patch.object(self.module, 'docker', return_value=self.result(125, stderr, 'container diagnostic')):
            with self.assertRaises(self.module.Refused) as caught:
                self.module.create(self.plan, password)
        message = str(caught.exception)
        for private in (password, 'proxy-user', 'proxy-secret', 'synthetic-token'):
            self.assertNotIn(private, message)
        for public in ('proxy.invalid/v2/', 'TLS handshake timeout', 'container diagnostic'):
            self.assertIn(public, message)

    def test_readiness_timeout_redacts_credentials_before_reporting_last_attempt(self):
        password = '<synthetic-ready-password>'
        stderr = ('failed via https://{userinfo}@{host}/?token=synthetic-token\n'
                  + password + '\nRun docker exec --help').format(
                      userinfo='user:private', host='proxy.invalid')
        with patch.object(self.module, 'docker', return_value=self.result(1, stderr)), \
             patch.object(self.module.time, 'monotonic', side_effect=[0, 0, 2, 2]), \
             patch.object(self.module.time, 'sleep'):
            with self.assertRaises(self.module.Refused) as caught:
                self.module.wait_ready(self.plan, password, timeout_s=1)
        message = str(caught.exception)
        for private in (password, 'user:private', 'synthetic-token'):
            self.assertNotIn(private, message)
        self.assertIn('failed via', message)
        self.assertIn('proxy.invalid/', message)

    def test_readiness_exec_receives_the_remaining_monotonic_budget(self):
        with patch.object(self.module.time, 'monotonic', side_effect=[10, 10.25]), \
             patch.object(self.module, 'docker', return_value=self.result()) as docker:
            self.module.wait_ready(self.plan, 'synthetic-password', timeout_s=1)
        self.assertEqual(docker.call_args.args[:2], ('exec', self.plan['container']))
        self.assertEqual(docker.call_args.kwargs['timeout'], 0.75)

    def test_hung_readiness_exec_is_bounded_and_timeout_output_is_redacted(self):
        password = '<synthetic-readiness-password>'
        timeout = subprocess.TimeoutExpired(['docker', 'exec'], 2,
            output='https://{userinfo}@{host}/?token=synthetic-token'.format(
                userinfo='user:synthetic-private', host='proxy.invalid').encode(),
            stderr=(password + '\ncypher-shell did not respond').encode())
        with patch.object(self.module.time, 'monotonic', side_effect=[0, 0]), \
             patch.object(self.module.time, 'sleep') as sleep, \
             patch.object(self.module, 'docker', side_effect=timeout) as docker:
            with self.assertRaises(self.module.Refused) as caught:
                self.module.wait_ready(self.plan, password, timeout_s=2)
        self.assertEqual(docker.call_count, 1)
        self.assertEqual(docker.call_args.kwargs['timeout'], 2)
        sleep.assert_not_called()
        message = str(caught.exception)
        for private in (password, 'synthetic-private', 'synthetic-token', 'user:'):
            self.assertNotIn(private, message)
        self.assertIn('시간 초과', message)
        self.assertIn('proxy.invalid/', message)
        self.assertIn('cypher-shell did not respond', message)

    def test_retry_sleep_never_exceeds_the_remaining_readiness_budget(self):
        now = [0.0]
        def execute(*args, **kwargs):
            now[0] += 0.4
            return self.result(1, 'not ready')
        def sleep(seconds):
            now[0] += seconds
        with patch.object(self.module.time, 'monotonic', side_effect=lambda: now[0]), \
             patch.object(self.module.time, 'sleep', side_effect=sleep) as sleeping, \
             patch.object(self.module, 'docker', side_effect=execute) as docker:
            with self.assertRaises(self.module.Refused):
                self.module.wait_ready(self.plan, 'synthetic-password', timeout_s=1)
        self.assertEqual(docker.call_count, 1)
        sleeping.assert_called_once_with(0.6)
        self.assertEqual(now[0], 1)

    def test_readiness_retry_reduces_the_next_exec_budget_and_can_succeed(self):
        now = [0.0]
        results = iter([self.result(1, 'not ready'), self.result()])
        def execute(*args, **kwargs):
            now[0] += 0.4
            return next(results)
        def sleep(seconds):
            now[0] += seconds
        with patch.object(self.module.time, 'monotonic', side_effect=lambda: now[0]), \
             patch.object(self.module.time, 'sleep', side_effect=sleep), \
             patch.object(self.module, 'docker', side_effect=execute) as docker:
            self.module.wait_ready(self.plan, 'synthetic-password', timeout_s=5)
        self.assertEqual([call.kwargs['timeout'] for call in docker.call_args_list], [5, 1.6])

    def test_docker_wrapper_forwards_only_explicit_timeout_to_subprocess(self):
        with patch.object(self.module.subprocess, 'run', return_value=self.result()) as run:
            self.module.docker('pull', self.plan['image'])
            self.module.docker('exec', self.plan['container'], timeout=0.75)
        self.assertEqual([call.kwargs['timeout'] for call in run.call_args_list], [None, 0.75])

class Neo4jAdditionalImportTests(unittest.TestCase):
    """동일 WG의 선행 phase도 실제 마운트와 APOC 접근 증거를 요구한다."""

    def setUp(self):
        self.module = load_module('spectra_additional_import_test',
                                  ROOT / 'scripts/common/infra/provision_neo4j_instance.py')
        temporary = tempfile.TemporaryDirectory(prefix='spectra-import-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        root_patch = patch.object(self.module.axis, 'PROJECT_ROOT', self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        self.plan = self.module.build_plan('RAN1', 3, [1])

    @staticmethod
    def result(code=0, stderr='', stdout=''):
        return subprocess.CompletedProcess([], code, stdout, stderr)

    def populate(self):
        for mount in self.module.import_mounts(self.plan):
            directory = mount['mount_source']
            directory.mkdir(parents=True)
            (directory / 'specs.jsonld').write_text('{"@graph": []}')

    def inspection(self, *, exclude_additional=False, writable_additional=False):
        mounts = [{'Type': 'volume', 'Destination': target, 'Name': self.plan[key]}
                  for key, target in [('data_volume', '/data'), ('logs_volume', '/logs')]]
        for mount in self.module.import_mounts(self.plan):
            if exclude_additional and mount['phase'] == 1:
                continue
            mounts.append({'Type': 'bind', 'Destination': mount['mount_target'],
                           'Source': str(mount['mount_source']),
                           'RW': writable_additional and mount['phase'] == 1})
        ports = {container: [{'HostIp': self.plan['host_bind'], 'HostPort': str(self.plan[key])}]
                 for container, key in [('7687/tcp', 'bolt'), ('7474/tcp', 'http')]}
        return self.result(stdout='|'.join(['running', self.plan['run_as'], self.plan['image'],
                                          json.dumps(ports), json.dumps(mounts)]))

    def test_default_plan_retains_single_mount_and_additions_use_same_wg_registry(self):
        old = self.module.build_plan('RAN1', 3)
        self.assertNotIn('additional_mounts', old)
        self.assertEqual(self.module.import_mounts(old), [old])
        self.assertEqual({key: value for key, value in self.plan.items() if key != 'additional_mounts'}, old)
        for wg in ('RAN1', 'RAN2', 'RAN3', 'RAN4', 'RAN5', 'TSG_RAN'):
            with self.subTest(wg=wg):
                plan = self.module.build_plan(wg, 3, [1])
                extra = plan['additional_mounts'][0]
                self.assertEqual(extra['mount_source'], self.module.axis.import_mount_source(wg, 1))
                self.assertEqual(extra['mount_target'], self.module.axis.import_mount_target(wg, 1))
                self.assertEqual(extra['import_url'], self.module.axis.import_url(wg, 1))

    def test_same_phase_aliases_deduplicate_and_invalid_phase_refuses(self):
        plan = self.module.build_plan('RAN1', 3, [3, 'phase-3', 1, 'phase-1', 1])
        self.assertEqual([mount['phase'] for mount in self.module.import_mounts(plan)], [3, 1])
        for bad in ('../phase-1', 'phase-1/RAN2', '', -1, True):
            with self.subTest(phase=bad), self.assertRaises(self.module.axis.TreeGrammarError):
                self.module.build_plan('RAN1', 3, [bad])

    def test_missing_empty_or_file_additional_source_fails_preflight(self):
        main = self.plan['mount_source']
        main.mkdir(parents=True)
        (main / 'specs.jsonld').write_text('{}')
        extra = self.plan['additional_mounts'][0]['mount_source']
        with patch.object(self.module, 'container_state', return_value=None), \
             patch.object(self.module, 'port_is_listening', return_value=False), \
             patch.object(self.module, 'docker') as docker:
            self.assertIn('마운트 원본이 없다', '\n'.join(self.module.preflight(self.plan)))
            extra.mkdir(parents=True)
            self.assertIn('마운트 원본이 비어 있다', '\n'.join(self.module.preflight(self.plan)))
            extra.rmdir()
            extra.write_text('{}')
            self.assertIn('마운트 원본이 디렉토리가 아니다', '\n'.join(self.module.preflight(self.plan)))
            extra.unlink()
            extra.mkdir()
            (extra / 'releases.jsonld').write_text('{}')
            self.assertEqual(self.module.preflight(self.plan), [])
        docker.assert_not_called()

    def test_create_passes_all_import_mounts_readonly_and_keeps_credentials_in_environment(self):
        with patch.object(self.module, 'docker', return_value=self.result()) as docker:
            self.module.create(self.plan, 'synthetic-import-password')
        args = docker.call_args.args
        volumes = [args[index + 1] for index, arg in enumerate(args) if arg == '-v']
        self.assertEqual(volumes[2:], [f"{row['mount_source']}:{row['mount_target']}:ro"
                                      for row in self.module.import_mounts(self.plan)])
        self.assertNotIn('synthetic-import-password', ' '.join(args))
        self.assertEqual(docker.call_args.kwargs['env']['NEO4J_AUTH'], 'neo4j/synthetic-import-password')
        self.assertIn('NEO4J_server_directories_import=' + self.plan['import_root'], args)

    def test_verify_inspects_every_mount_and_apoc_reads_every_phase(self):
        self.populate()
        with patch.object(self.module, 'docker', side_effect=[self.inspection(), self.result(), self.result()]) as docker:
            self.assertEqual(self.module.verify(self.plan), [])
        reads = [call.kwargs['input'] for call in docker.call_args_list if 'input' in call.kwargs]
        self.assertEqual(len(reads), 2)
        for row, query in zip(self.module.import_mounts(self.plan), reads):
            self.assertIn(self.module.axis.import_url('RAN1', row['phase'], 'specs.jsonld'), query)

    def test_missing_or_writable_additional_bind_is_never_verified(self):
        for settings, message in [({'exclude_additional': True}, '바인드가 선언과 다르다'),
                                  ({'writable_additional': True}, '바인드가 읽기 전용이 아니다')]:
            with self.subTest(settings=settings), \
                 patch.object(self.module, 'docker', return_value=self.inspection(**settings)), \
                 patch.object(self.module, 'verify_import_url', return_value=[]):
                errors = self.module.verify(self.plan)
            self.assertEqual(len(errors), 1)
            self.assertIn(message, errors[0])
            self.assertIn(self.plan['additional_mounts'][0]['mount_target'], errors[0])

    def test_additional_apoc_failure_and_empty_source_are_reported(self):
        self.populate()
        with patch.object(self.module, 'docker', side_effect=[self.result(), self.result(1, 'file unavailable')]):
            errors = self.module.verify_import_url(self.plan)
        self.assertEqual(len(errors), 1)
        self.assertIn('phase-1/RAN1/specs.jsonld', errors[0])
        self.assertIn('file unavailable', errors[0])
        (self.plan['additional_mounts'][0]['mount_source'] / 'specs.jsonld').unlink()
        with patch.object(self.module, 'docker', return_value=self.result()) as docker:
            errors = self.module.verify_import_url(self.plan)
        self.assertEqual(docker.call_count, 1)
        self.assertEqual(len(errors), 1)
        self.assertIn('마운트 원본에 읽어 볼 파일이 없다', errors[0])

    def test_apoc_failure_redacts_url_credentials_and_preserves_cause(self):
        self.populate()
        stderr = ('failed via https://{userinfo}@{host}/?token=synthetic-token\n'
                  'Run docker exec --help').format(userinfo='user:private', host='proxy.invalid')
        with patch.object(self.module, 'docker', side_effect=[self.result(1, stderr), self.result()]):
            errors = self.module.verify_import_url(self.plan)
        self.assertEqual(len(errors), 1)
        for private in ('user:private', 'synthetic-token'):
            self.assertNotIn(private, errors[0])
        self.assertIn('failed via', errors[0])
        self.assertIn('proxy.invalid/', errors[0])

    def test_option_like_initial_password_is_refused_in_plan_and_execution(self):
        for extra in ([], ["--dry-run"]):
            argv = ["provision", "--wg", "RAN1", "--phase", "3", *extra]
            with self.subTest(extra=extra), patch.object(sys, "argv", argv), \
                 patch.object(self.module, "preflight", return_value=[]), \
                 patch.dict(os.environ, NEO4J_PASSWORD="-fixture-only"), \
                 patch.object(self.module, "docker") as docker, \
                 patch.object(self.module, "print", create=True) as output, \
                 patch.object(self.module, "prepare_volumes") as prepare:
                self.assertEqual(self.module.main(), 1)
            prepare.assert_not_called()
            docker.assert_not_called()
            self.assertIn("NEO4J_PASSWORD", str(output.call_args_list))
            self.assertNotIn("fixture-only", str(output.call_args_list))

    def test_cli_repeated_additional_phase_is_part_of_the_plan_without_starting_docker(self):
        argv = ['provision', '--wg', 'RAN1', '--phase', '3', '--additional-phase', '1',
                '--additional-phase', 'phase-2', '--dry-run']
        with patch.object(sys, 'argv', argv), \
             patch.object(self.module, 'build_plan', wraps=self.module.build_plan) as build, \
             patch.object(self.module, 'preflight', return_value=[]), \
             patch.object(self.module, 'print', create=True), \
             patch.object(self.module, 'docker') as docker:
            self.assertEqual(self.module.main(), 0)
        build.assert_called_once_with('RAN1', 3, [1, 'phase-2'])
        docker.assert_not_called()


class Neo4jClientCypherTests(unittest.TestCase):
    """독립 메일은 파일 마운트 없이 실제 Cypher 접속과 DB 신원을 검사한다."""

    def setUp(self):
        self.module = load_module('spectra_client_cypher_test',
                                  ROOT / 'scripts/common/infra/provision_neo4j_instance.py')
        self.plan = self.module.build_plan('RAN1', None, without_import=True)

    @staticmethod
    def result(code=0, stderr='', stdout=''):
        return subprocess.CompletedProcess([], code, stdout, stderr)

    def inspection(self, *, user=None, image=None, host=None, extra_bind=False,
                   extra_volume=False, wrong_volume=False):
        mounts = [{'Type': 'volume', 'Destination': target, 'Name': self.plan[key]}
                  for key, target in [('data_volume', '/data'), ('logs_volume', '/logs')]]
        if wrong_volume:
            mounts[0]['Name'] = 'foreign-data'
        if extra_bind:
            mounts.append({'Type': 'bind', 'Source': '/foreign/input',
                           'Destination': '/import', 'RW': False})
        if extra_volume:
            mounts.append({'Type': 'volume', 'Name': 'foreign-input', 'Destination': '/import'})
        ports = {container: [{'HostIp': host or self.plan['host_bind'],
                              'HostPort': str(self.plan[key])}]
                 for container, key in [('7687/tcp', 'bolt'), ('7474/tcp', 'http')]}
        return self.result(stdout='|'.join(['running', user or self.plan['run_as'],
                                          image or self.plan['image'],
                                          json.dumps(ports), json.dumps(mounts)]))

    def config(self, *, imported='false', exported='false'):
        return self.result(stdout=json.dumps(['NEO4J_apoc_import_file_enabled=' + imported,
                                              'NEO4J_apoc_export_file_enabled=' + exported]))

    def test_explicit_mode_keeps_registered_identity_without_formal_input(self):
        for wg in ('RAN1', 'RAN2', 'RAN3', 'RAN4', 'RAN5'):
            with self.subTest(wg=wg):
                plan = self.module.build_plan(wg, None, without_import=True)
                registered = self.module.axis.neo4j_instance(wg)
                self.assertEqual(plan['container'], registered['container'])
                self.assertEqual(plan['bolt'], registered['bolt'])
                self.assertEqual(plan['data_volume'], registered['data_volume'])
                self.assertEqual(plan['run_as'], f'{os.getuid()}:{os.getgid()}')
                self.assertEqual(self.module.import_mounts(plan), [])
                self.assertNotIn('mount_source', plan)
                self.assertNotIn('import_url', plan)

    def test_input_mode_must_be_explicit_and_cannot_mix_phase_mounts(self):
        for phase, additions, flag in [(None, (), False), (1, (), True),
                                        (None, (1,), True)]:
            with self.subTest(phase=phase, additions=additions), self.assertRaises(self.module.Refused):
                self.module.build_plan('RAN1', phase, additions, without_import=flag)
        for bad in ({**self.plan, 'phase': 1}, {**self.plan, 'additional_mounts': [{'phase': 1}]}):
            with self.assertRaises(self.module.Refused):
                self.module.import_mounts(bad)

    def test_preflight_keeps_container_and_port_conflict_guards(self):
        with patch.object(self.module, 'container_state', return_value=None), \
             patch.object(self.module, 'port_is_listening', return_value=False):
            self.assertEqual(self.module.preflight(self.plan), [])
        with patch.object(self.module, 'container_state', return_value='running'), \
             patch.object(self.module, 'port_is_listening', return_value=True):
            errors = self.module.preflight(self.plan)
        self.assertEqual(len(errors), 3)
        self.assertIn(self.plan['container'], errors[0])

    def test_create_has_only_registered_volumes_and_disables_file_import_export(self):
        with patch.object(self.module, 'docker', return_value=self.result()) as docker:
            self.module.create(self.plan, 'synthetic-mail-password')
        args = docker.call_args.args
        mounts = [args[i + 1] for i, value in enumerate(args) if value == '-v']
        self.assertEqual(mounts, [self.plan['data_volume'] + ':/data', self.plan['logs_volume'] + ':/logs'])
        environment = [args[i + 1] for i, value in enumerate(args) if value == '-e']
        self.assertEqual(environment.count('NEO4J_apoc_import_file_enabled=false'), 1)
        self.assertEqual(environment.count('NEO4J_apoc_export_file_enabled=false'), 1)
        self.assertNotIn('NEO4J_apoc_import_file_enabled=true', environment)
        self.assertFalse(any(value.startswith('NEO4J_server_directories_import=') for value in environment))
        self.assertNotIn('synthetic-mail-password', ' '.join(args))
        self.assertEqual(docker.call_args.kwargs['env']['NEO4J_AUTH'], 'neo4j/synthetic-mail-password')

    def test_verify_executes_real_bolt_probe_without_apoc_file_probe(self):
        with patch.object(self.module, 'docker', side_effect=[self.inspection(), self.config(), self.result()]) as docker, \
             patch.object(self.module, 'verify_import_url') as apoc:
            self.assertEqual(self.module.verify(self.plan), [])
        apoc.assert_not_called()
        self.assertIn('RETURN 1', docker.call_args.args[-1])
        self.assertIn(self.plan['container'], docker.call_args.args)

    def test_verify_rejects_foreign_bind_identity_ports_and_volumes(self):
        for options, detail in [({'extra_bind': True}, '호스트 입력 마운트'),
                                 ({'extra_volume': True}, '볼륨 두 개'),
                                 ({'user': '7474:7474'}, '실행 사용자'),
                                 ({'image': 'foreign-image'}, '이미지'),
                                 ({'host': '0.0.0.0'}, '매핑'),
                                 ({'wrong_volume': True}, '볼륨')]:
            with self.subTest(options=options), \
                 patch.object(self.module, 'docker', side_effect=[self.inspection(**options), self.config(), self.result()]):
                self.assertIn(detail, '\n'.join(self.module.verify(self.plan)))

    def test_verify_rejects_file_access_reenabled_or_unreadable_configuration(self):
        for configured in (self.config(imported='true'), self.config(exported='true'),
                           self.result(1), self.result(stdout='{}')):
            with self.subTest(configured=configured), \
                 patch.object(self.module, 'docker', side_effect=[self.inspection(), configured, self.result()]):
                self.assertIn('APOC 파일', '\n'.join(self.module.verify(self.plan)))

    def test_unavailable_bolt_is_failure_and_diagnostics_redact_url_credentials(self):
        error = self.result(1, 'cannot connect https://{credentials}@{host}/?token=synthetic-token'.format(
            credentials='synthetic-user:synthetic-secret', host='db.invalid'))
        with patch.object(self.module, 'docker', side_effect=[self.inspection(), self.config(), error]):
            errors = self.module.verify(self.plan)
        self.assertEqual(len(errors), 1)
        self.assertIn('Bolt 질의 실패', errors[0])
        self.assertIn('db.invalid', errors[0])
        for private in ('synthetic-user', 'synthetic-secret', 'synthetic-token'):
            self.assertNotIn(private, errors[0])

    def test_cli_has_explicit_mutually_exclusive_mode_without_starting_docker(self):
        with patch.object(sys, 'argv', ['provision', '--wg', 'RAN1', '--without-import', '--dry-run']), \
             patch.object(self.module, 'preflight', return_value=[]), \
             patch.object(self.module, 'print', create=True), \
             patch.object(self.module, 'docker') as docker:
            self.assertEqual(self.module.main(), 0)
        docker.assert_not_called()
        for arguments in (['--phase', '1', '--without-import'], []):
            with self.subTest(arguments=arguments), \
                 patch.object(sys, 'argv', ['provision', '--wg', 'RAN1', *arguments]), \
                 patch.object(sys, 'stderr'), self.assertRaises(SystemExit) as caught:
                self.module.main()
            self.assertEqual(caught.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
