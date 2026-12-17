"""Release-final verification checks versions, extras and an observed population."""
import contextlib
import io
import json
import os
import ssl
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import sweep_new_specs as sweep
import verify_completeness_all as complete
import verify_release_finals as finals
import collect_release_finals as collector


class SpecVerificationTests(unittest.TestCase):
    @patch.dict(os.environ, SPECTRA_HTTP_USER_AGENT='SPECTRA/1.0 (approved)')
    def test_collection_and_both_verifiers_send_source_identity_with_verified_tls(self):
        for fetch in (collector.list_versions, complete.ftp_release_set, finals.ftp_finals):
            with self.subTest(fetch=fetch.__name__), patch('urllib.request.urlopen') as transport:
                body = b'<a href="38331-f00.zip">Rel-15</a>'
                transport.return_value.read.return_value = body
                transport.return_value.__enter__.return_value.read.return_value = body
                self.assertTrue(fetch('38.331'))
                transport.assert_called_once()
                request, = transport.call_args.args
                self.assertEqual(request.get_header('User-agent'), 'SPECTRA/1.0 (approved)')
                context = transport.call_args.kwargs['context']
                self.assertTrue(context.check_hostname)
                self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)

    def test_sweep_discovers_multiple_part_specs_before_classification(self):
        for anchor in ('<a href="/38.716-01-01/">multiple part</a>',
                       '<a>38.716-01-01</a>'):
            with self.subTest(anchor=anchor), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                master = root / 'master.csv'
                master.write_text('spec_number\n38.331\n')
                with patch.object(sweep, 'MASTER', master), \
                        patch.object(sweep, 'LOG_DIR', root / 'logs'), \
                        patch.object(sweep, 'fetch', side_effect=[b'38_series', anchor.encode()]), \
                        patch.object(sweep, 'classify', return_value=(
                            'collect', ['f00'], ['f00'])) as classify, \
                        patch('sys.argv', ['sweep', '1']), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(sweep.main(), 0)
                classify.assert_called_once_with('38.716-01-01')
                output, = (root / 'logs').glob('sweep_new_specs_*.json')
                self.assertEqual(json.loads(output.read_text())['collect'], [{
                    'spec': '38.716-01-01', 'nr_versions': ['f00'],
                    'all_versions': ['f00']}])

    def test_sweep_rejects_unobserved_series_and_recovers_on_retry(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            master = root/'master.csv'
            master.write_text('spec_number\n38.331\n')
            with patch.object(sweep, 'MASTER', master), patch.object(sweep, 'LOG_DIR', root/'logs'), \
                    patch('sys.argv', ['sweep', '1']), contextlib.redirect_stdout(io.StringIO()):
                with patch.object(sweep, 'fetch', side_effect=[b'38_series', b'<html>login</html>']):
                    self.assertEqual(sweep.main(), 1)
                with patch.object(sweep, 'fetch', side_effect=[b'38_series', b'<a href="/38.331/">38.331</a>']):
                    self.assertEqual(sweep.main(), 0)

    def test_unobserved_spec_listing_cannot_be_classified_or_pass_completeness(self):
        for response in (b'', b'<html>login required</html>', b'<html>service error</html>'):
            with self.subTest(response=response):
                with patch.object(sweep, 'fetch', return_value=response), self.assertRaises(ValueError):
                    sweep.classify('38.331')
                with patch.object(complete, 'fetch', return_value=response), self.assertRaises(ValueError):
                    complete.ftp_release_set('38.331')
                with patch.object(finals.urllib.request, 'urlopen') as fetch:
                    fetch.return_value.read.return_value = response
                    with self.assertRaises(ValueError):
                        finals.ftp_finals('38.331')

    def test_empty_archive_rejected_before_download_publication_and_local_grade(self):
        for member in (None, 'directory/'):
            with self.subTest(member=member), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                release = root/'tsg_ran/RAN1/38.331/Rel-15'
                release.mkdir(parents=True)
                target = release/'38331-f00.zip'
                archive = io.BytesIO()
                with zipfile.ZipFile(archive, 'w') as z:
                    if member:
                        z.writestr(member, b'')
                target.write_bytes(archive.getvalue())
                self.assertFalse(collector.zip_ok(target))
                self.assertFalse(finals.zip_ok(target))
                before = target.read_bytes()
                with patch.object(collector, '_fetch', return_value=archive.getvalue()), self.assertRaises(zipfile.BadZipFile):
                    collector.download('https://example.invalid/fixture.zip', target)
                self.assertEqual(target.read_bytes(), before)
                with patch.object(finals, 'SPECS_ROOT', root), \
                        patch('sys.argv', ['verify', '--wg', 'RAN1', '--cover-sample', '0', '--ftp-sample', '0']), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(finals.main(), 1)

    def test_local_release_name_guard_and_invalid_samples(self):
        for directory, filename in [('Rel-15', '38331-g00.zip'), ('Rel-15', 'wrong-f00.zip'),
                                    ('Rel-invalid', '38331-f00.zip')]:
            with self.subTest(directory=directory, filename=filename), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                release = root/'tsg_ran/RAN1/38.331'/directory
                release.mkdir(parents=True)
                with zipfile.ZipFile(release/filename, 'w') as archive:
                    archive.writestr('document.txt', 'fixture')
                with patch.object(finals, 'SPECS_ROOT', root), patch.object(finals, 'ftp_finals', return_value={15: 'f00'}), \
                        patch('sys.argv', ['verify', '--wg', 'RAN1', '--cover-sample', '1', '--ftp-sample', '1']), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(finals.main(), 1)
                with self.assertRaises(ValueError):
                    complete.disk_release_set(release.parent)
        with patch('sys.argv', ['verify', '--wg', 'RAN1', '--ftp-sample', '-1']), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            finals.main()
        self.assertEqual(exc.exception.code, 2)

    def test_complete_result_output_is_explicit_atomic_and_retryable(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            release = root/'specs/tsg_ran/RAN1/38.331/Rel-15'
            release.mkdir(parents=True)
            (release/'38331-f00.zip').write_bytes(b'identity-only fixture')
            output = root/'result.json'
            output.write_bytes(b'previous result')
            with patch.object(complete, 'SPECS_ROOT', root/'specs'), \
                    patch.object(complete, 'ftp_release_set', return_value={15: 'f00'}), \
                    contextlib.redirect_stdout(io.StringIO()):
                with patch('sys.argv', ['verify', '1']):
                    self.assertEqual(complete.main(), 0)
                self.assertEqual(output.read_bytes(), b'previous result')
                with patch('sys.argv', ['verify', '1', '--output', str(output)]):
                    for error in (OSError('fixture fsync'), KeyboardInterrupt('fixture interrupt')):
                        with patch.object(collector.os, 'fsync', side_effect=error), self.assertRaises(type(error)):
                            complete.main()
                        self.assertEqual(output.read_bytes(), b'previous result')
                        self.assertFalse(list(root.glob('.result.json.*')))
                    self.assertEqual(complete.main(), 0)
                    self.assertIn(b'"errors": []', output.read_bytes())

    def test_collecting_final_preserves_an_older_source_archive(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            spec = root / 'tsg_ran/RAN1/38.331'
            release = spec / 'Rel-15'
            release.mkdir(parents=True)
            for path in (spec / '38331-f00.zip', release / '38331-f10.zip'):
                with zipfile.ZipFile(path, 'w') as archive:
                    archive.writestr('fixture.txt', path.name)
            old = spec / '38331-f00.zip'
            before = old.read_bytes()
            with patch.object(collector, 'SPECS_ROOT', root), \
                    patch.object(collector, 'WORKSPACE', root), \
                    patch.object(collector, 'list_versions', return_value=['f00', 'f10']), \
                    patch.object(collector.time, 'sleep'), contextlib.redirect_stdout(io.StringIO()):
                self.assertTrue(collector.collect_spec('38.331')[0][7])
            self.assertEqual(old.read_bytes(), before)

    def test_collecting_duplicate_spec_stays_in_selected_workgroup_in_both_execution_paths(self):
        for workers in (1, 2):
            for explicit_spec in (False, True):
                for spec_number, selected_wg in [('38.331', 'RAN2'), ('38.716-01-01', 'RAN4')]:
                    with self.subTest(workers=workers, explicit_spec=explicit_spec, spec=spec_number), \
                            tempfile.TemporaryDirectory() as name:
                        root = Path(name)
                        filename = spec_number.replace('.', '') + '-f00.zip'
                        directories = {wg: root/'tsg_ran'/wg/spec_number
                                       for wg in ('RAN1', selected_wg)}
                        for wg, directory in directories.items():
                            directory.mkdir(parents=True)
                            with zipfile.ZipFile(directory/filename, 'w') as archive:
                                archive.writestr('fixture.txt', f'synthetic {wg} fixture')
                        outside = directories['RAN1']/filename
                        before = outside.read_bytes()
                        selected = directories[selected_wg]
                        selected_before = (selected/filename).read_bytes()
                        args = ['collect', '--wg', selected_wg, '--workers', str(workers)]
                        if explicit_spec:
                            args += ['--specs', spec_number]
                        with patch.object(collector, 'SPECS_ROOT', root), \
                                patch.object(collector, 'WORKSPACE', root), \
                                patch.object(collector, 'INDEX_CSV', root/'index.csv'), \
                                patch.object(collector, 'list_versions', return_value=['f00']) as versions, \
                                patch.object(collector, 'download', side_effect=AssertionError('unexpected download')), \
                                patch.object(collector.time, 'sleep'), \
                                patch('sys.argv', args), contextlib.redirect_stdout(io.StringIO()):
                            self.assertEqual(collector.main(), 0)
                            records = collector.load_index()
                        versions.assert_called_once_with(spec_number)
                        self.assertEqual(outside.read_bytes(), before)
                        self.assertFalse((directories['RAN1']/'Rel-15').exists())
                        self.assertFalse((selected/filename).exists())
                        self.assertEqual((selected/'Rel-15'/filename).read_bytes(), selected_before)
                        self.assertEqual(records[(spec_number, 'Rel-15')]['rel_path'],
                                         str((selected/'Rel-15'/filename).relative_to(root)))

    def test_unscoped_duplicate_spec_is_refused_before_listing_or_moving_files(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            directories = [root/'tsg_ran'/wg/'38.331' for wg in ('RAN1', 'RAN2')]
            for directory in directories:
                directory.mkdir(parents=True)
                (directory/'38331-f00.zip').write_bytes(b'synthetic retained archive')
            with patch.object(collector, 'SPECS_ROOT', root), \
                    patch.object(collector, 'list_versions') as versions:
                with self.assertRaises(ValueError):
                    collector.find_spec_dir('38.331')
                with self.assertRaises(ValueError):
                    collector.collect_spec('38.331')
                self.assertIsNone(collector.find_spec_dir('38.331', wg='RAN3'))
                self.assertEqual(collector.find_spec_dir('38.331', wg='RAN2'), directories[1])
            versions.assert_not_called()
            for directory in directories:
                self.assertEqual((directory/'38331-f00.zip').read_bytes(), b'synthetic retained archive')
                self.assertEqual([p.name for p in directory.iterdir()], ['38331-f00.zip'])

    def test_multiple_part_spec_identity_is_shared_by_collection_and_verification(self):
        spec_number = '38.716-01-01'
        filename = '38716-01-01-f00.zip'
        html = f'<a href="{filename}">synthetic version</a>'.encode()
        with patch.object(collector, '_fetch', return_value=html):
            self.assertEqual(collector.list_versions(spec_number), ['f00'])
        self.assertTrue(collector.is_release_filename(spec_number, 15, filename))
        self.assertFalse(collector.is_release_filename('38.716-01', 15, filename))
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            target = root/'tsg_ran/RAN4'/spec_number/'Rel-15'
            target.mkdir(parents=True)
            with zipfile.ZipFile(target/filename, 'w') as archive:
                archive.writestr('fixture.txt', 'synthetic multi-part fixture')
            # The WG-specific verifier must not inspect a different WG's incomplete spec.
            (root/'tsg_ran/RAN1/38.331').mkdir(parents=True)
            with patch.object(finals, 'SPECS_ROOT', root), \
                    patch.object(finals, 'ftp_finals', return_value={15: 'f00'}) as expected, \
                    patch('sys.argv', ['verify', '--wg', 'RAN4', '--cover-sample', '0', '--ftp-sample', '1']), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(finals.main(), 0)
            expected.assert_called_once_with(spec_number)
            self.assertEqual(complete.disk_release_set(target.parent), {15: filename})
            with patch.object(complete, 'SPECS_ROOT', root), \
                    patch.object(complete, 'ftp_release_set', return_value={15: 'f00'}) as expected, \
                    patch('sys.argv', ['verify', '1']), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(complete.main(), 1)
            self.assertCountEqual([call.args[0] for call in expected.call_args_list], [spec_number, '38.331'])

    def test_sweep_rejects_a_non_archive_root_response(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            master = root / 'master.csv'
            master.write_text('spec_number\n38.331\n')
            with patch.object(sweep, 'MASTER', master), \
                    patch.object(sweep, 'LOG_DIR', root / 'logs'), \
                    patch.object(sweep, 'fetch', return_value=b'<html>sign in</html>'), \
                    patch('sys.argv', ['sweep']), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(sweep.main(), 1)
            self.assertFalse((root / 'logs').exists())

    def test_release_runner_defaults_selection_and_child_failure(self):
        script = Path(__file__).with_name('run_all_release_finals.sh')
        for args, targets, child_failure in [([], ['RAN1', 'RAN2', 'RAN3', 'RAN4', 'RAN5'], ''),
                                              (['RAN4', 'RAN2'], ['RAN4', 'RAN2'], 'RAN4'),
                                              (['RAN2', 'unknown'], [], '')]:
            with self.subTest(args=args), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                runner = root / 'src/scripts/specs' / script.name
                runner.parent.mkdir(parents=True)
                runner.write_bytes(script.read_bytes())
                binaries = root / 'bin'; binaries.mkdir()
                fake_python = binaries / 'python3'
                fake_python.write_text('#!/bin/bash\nprintf "%s\\n" "$5" >> "$SPECTRA_CALLS"\n'
                                       '[ "$5" != "$SPECTRA_FAIL_WG" ]\n')
                fake_python.chmod(0o755)
                calls = root / 'calls'
                result = subprocess.run(['bash', str(runner), *args], capture_output=True, text=True,
                    env={**os.environ, 'PATH': str(binaries) + os.pathsep + os.environ['PATH'],
                         'SPECTRA_CALLS': str(calls), 'SPECTRA_FAIL_WG': child_failure}, timeout=10)
                self.assertEqual(result.returncode, 2 if not targets else 1 if child_failure else 0,
                                 result.stdout + result.stderr)
                self.assertEqual(calls.read_text().splitlines() if calls.exists() else [], targets)
                if not targets:
                    self.assertFalse((root / 'logs').exists())

    def test_partitioned_spec_retains_hyphens_in_version_filename(self):
        with patch.object(sweep,'fetch',return_value=b'<a href="38101-1-f00.zip">v</a>'):
            self.assertEqual(sweep.classify('38.101-1')[0],'collect')

    def test_empty_population_fails(self):
        with tempfile.TemporaryDirectory() as name, patch.object(complete,'SPECS_ROOT',Path(name)), \
                patch('sys.argv',['verify']), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(complete.main(),1)

    def test_extra_release_and_wrong_version_are_reported(self):
        with tempfile.TemporaryDirectory() as name:
            spec = Path(name)/'38.331'
            for release, version in [(15,'f00'),(16,'g00')]:
                target = spec/f'Rel-{release}'
                target.mkdir(parents=True)
                (target/f'38331-{version}.zip').write_bytes(b'fixture')
            with patch.object(complete,'ftp_release_set',return_value={15:'f10'}):
                result = complete.check(spec)
            self.assertEqual(result['extra_rel'],[16])
            self.assertEqual(len(result['ver_mismatch']),1)

    def test_ftp_failure_cannot_pass_sampled_verification(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            target = root/'tsg_ran/RAN1/38.331/Rel-15'
            target.mkdir(parents=True)
            with zipfile.ZipFile(target/'38331-f00.zip','w') as archive:
                archive.writestr('fixture.txt','fixture')
            with patch.object(finals,'SPECS_ROOT',root), patch.object(finals,'ftp_finals',side_effect=OSError('offline')), \
                    patch('sys.argv',['verify','--wg','RAN1','--cover-sample','0','--ftp-sample','1']), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(finals.main(),1)


    def test_all_release_consumers_share_case_and_attachment_selection(self):
        html = b'<a href="38331-F0A.zip">a</a><a href="38331-f09.zip">b</a>' \
               b'<a href="38331-q00.zip">c</a><a href="38331-s00.zip">d</a>' \
               b'<a href="38331-SDL.zip">attachment</a><a href="38331-e99.zip">old</a>'
        versions = ['F0A', 'f09', 'q00', 's00', 'SDL', 'e99']
        expected = {15: 'F0A', 26: 'q00', 28: 's00'}
        self.assertEqual(collector.release_finals(versions), expected)
        with patch.object(complete, 'fetch', return_value=html):
            self.assertEqual(complete.ftp_release_set('38.331'), expected)
        with patch.object(finals.urllib.request, 'urlopen') as urlopen:
            urlopen.return_value.read.return_value = html
            self.assertEqual(finals.ftp_finals('38.331'), expected)
        with patch.object(sweep, 'fetch', return_value=html):
            kind, nr, all_versions = sweep.classify('38.331')
            self.assertEqual(kind, 'collect')
            self.assertEqual(nr, ['f09', 'f0a', 'q00', 's00'])
            self.assertNotIn('sdl', all_versions)

    def test_new_release_only_is_collectable_and_attachment_only_is_excluded(self):
        for version, expected in [('q00', 'collect'), ('s00', 'collect'), ('SDL', 'pre_nr')]:
            with self.subTest(version=version), patch.object(
                    sweep, 'fetch', return_value=f'<a href="38331-{version}.zip">v</a>'.encode()):
                self.assertEqual(sweep.classify('38.331')[0], expected)

    def test_valid_version_grammar_keeps_future_release_and_rejects_nonversions(self):
        for version in ('f00', 'F0A', 'q00', 's00', 'z99'):
            with self.subTest(version=version):
                self.assertTrue(collector.is_nr_version(version))
        for version in ('e99', 'SDL', 'sdl', '', 'f000', 'f-0', 'ſ00', 'İ00', None):
            with self.subTest(version=version):
                self.assertFalse(collector.is_nr_version(version))

    def test_complete_collection_preserves_loose_sdl_attachment(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            spec = root / 'tsg_ran/RAN1/38.331'
            release = spec / 'Rel-15'
            release.mkdir(parents=True)
            with zipfile.ZipFile(release / '38331-f00.zip', 'w') as archive:
                archive.writestr('fixture.txt', 'fixture')
            attachment = spec / '38331-SDL.zip'
            attachment.write_bytes(b'original SDL attachment')
            with patch.object(collector, 'SPECS_ROOT', root), \
                    patch.object(collector, 'WORKSPACE', root), \
                    patch.object(collector, 'list_versions', return_value=['f00', 'SDL']), \
                    patch.object(collector, 'download', side_effect=AssertionError('unexpected download')), \
                    patch.object(collector.time, 'sleep'), contextlib.redirect_stdout(io.StringIO()):
                rows = collector.collect_spec('38.331')
            self.assertEqual(len(rows), 1)
            self.assertTrue(rows[0][7])
            self.assertEqual(attachment.read_bytes(), b'original SDL attachment')
            with patch.object(finals, 'SPECS_ROOT', root), \
                    patch.object(finals, 'ftp_finals', return_value={15: 'f00'}), \
                    patch('sys.argv', ['verify', '--wg', 'RAN1', '--cover-sample', '0', '--ftp-sample', '1']), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(finals.main(), 0)
            self.assertEqual(attachment.read_bytes(), b'original SDL attachment')



if __name__ == '__main__':
    unittest.main()
