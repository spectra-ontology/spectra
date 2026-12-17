"""CR source identity and completion contracts using tiny offline inputs."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import patch
import zipfile

spec = importlib.util.spec_from_file_location('missing_download', Path(__file__).with_name('03b_generate_missing_download_list.py'))
missing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(missing)


class MissingDownloadIdentityTests(unittest.TestCase):
    @staticmethod
    def load(filename):
        spec = importlib.util.spec_from_file_location('fixture_' + filename, Path(__file__).with_name(filename))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_full_and_missing_lists_use_approved_identity_and_reject_invalid_settings_before_retry(self):
        full = self.load('03_generate_download_list_ran.py')
        portal = 'https://portal.3gpp.org/fixture'
        ftp = 'https://www.3gpp.org/ftp/fixture.zip'
        for extract in (full.extract_ftp_url_from_portal, missing.extract_ftp_url):
            with self.subTest(extract=extract.__name__), patch.object(missing.requests, 'get') as get:
                get.return_value.text = f"window.location.href='{ftp}'"
                with patch.dict('os.environ', SPECTRA_HTTP_USER_AGENT='SPECTRA/1.0 (approved)'):
                    self.assertEqual(extract(portal), ftp)
                get.assert_called_once_with(portal, headers={'User-Agent': 'SPECTRA/1.0 (approved)'}, timeout=15)
                get.reset_mock()
                with patch.dict('os.environ', SPECTRA_HTTP_USER_AGENT='invalid'), \
                        self.assertRaisesRegex(ValueError, 'SPECTRA_HTTP_USER_AGENT'):
                    extract(portal)
                get.assert_not_called()

    def test_missing_generator_rejects_incomplete_truth_before_writing_and_retries(self):
        good = {'spec_number': '38.331', 'wg_tdoc': 'R2-000001',
                'wg_tdoc_url': 'https://example.invalid/portal'}
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            truth = root / 'data/data_raw/change-requests/portal_data_all_ran.json'
            truth.parent.mkdir(parents=True)
            prior = root / 'logs/change-requests/tsg_ran/RAN2/aria2c_input_missing_wg.txt'
            prior.parent.mkdir(parents=True)
            prior.write_text('prior complete list')
            for data in ({}, {'Rel-19': []}, {'Rel-19': [{'spec_number': '38.900'}]},
                         {'Rel-19': [good, {'spec_number': '38.900'}]}):
                truth.write_text(json.dumps(data))
                original = truth.read_bytes()
                with self.subTest(data=data), patch.object(missing, 'BASE', root), \
                        patch.object(sys, 'argv', ['03b', '--wg', 'RAN2']), \
                        patch.object(missing, 'extract_ftp_url') as resolve, \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(missing.main(), 1)
                    resolve.assert_not_called()
                self.assertEqual(truth.read_bytes(), original)
                self.assertEqual(prior.read_text(), 'prior complete list')
            truth.write_text(json.dumps({'Rel-19': [good]}))
            original = truth.read_bytes()
            for result, status in (('', 1), ('https://www.3gpp.org/ftp/fixture.zip', 0)):
                with patch.object(missing, 'BASE', root), \
                        patch.object(sys, 'argv', ['03b', '--wg', 'RAN2', '--workers', '1']), \
                        patch.object(missing, 'extract_ftp_url', return_value=result), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(missing.main(), status)
                self.assertEqual(truth.read_bytes(), original)
                self.assertEqual(prior.read_text().count('out=R2-000001.zip'), status == 0)

    def test_full_downloader_uses_its_project_root_and_preserves_failure_status(self):
        module = self.load('04_download_with_aria2c_ran.py')
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            path = root / 'logs/change-requests/tsg_ran/RAN1/aria2c_input_wg.txt'
            path.parent.mkdir(parents=True)
            path.write_text('https://example.invalid/file.zip\n  dir=data/fixture\n  out=file.zip\n')
            original = path.read_bytes()
            for error in (None, subprocess.CalledProcessError(7, 'aria2c'), FileNotFoundError('aria2c')):
                with self.subTest(error=type(error).__name__), patch.object(module, 'BASE', root), \
                        patch.object(module.subprocess, 'run', side_effect=error) as run, \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(module.download_wg_kind('RAN1', 'wg'), error is None)
                    self.assertEqual(run.call_args.kwargs['cwd'], root)
                    self.assertIn('--input-file=' + str(path), run.call_args.args[0])
                    self.assertTrue((root / 'data/fixture').is_dir())
                    self.assertEqual(path.read_bytes(), original)
            with patch.object(module.shutil, 'which', return_value=None), \
                    patch.object(module.subprocess, 'run') as run, contextlib.redirect_stdout(io.StringIO()):
                self.assertFalse(module.check_aria2c())
                run.assert_not_called()

    def test_integrity_rejects_empty_or_unresolved_truth_and_accepts_matching_scope(self):
        module = self.load('verify_pipeline_integrity.py')
        for rows in ([], [{'spec_number': '38.900'}], [{'spec_number': '38.331', 'wg_tdoc': 'R2-000001'}]):
            with self.subTest(rows=rows), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                truth = root / 'portal_data_all_ran.json'
                truth.write_text(json.dumps({'Rel-19': rows}))
                if rows and rows[0]['spec_number'] == '38.331':
                    csv_path = root / 'tsg_ran/RAN2/Rel-19/metadata/cr_list.csv'
                    csv_path.parent.mkdir(parents=True)
                    csv_path.write_text('spec_number,wg_tdoc\n38.331,R2-000001\n')
                failures = []
                with patch.object(module, 'CR_DIR', root):
                    module.check_conservation(failures)
                self.assertEqual(bool(failures), not rows or rows[0]['spec_number'] == '38.900')

    def test_missing_downloader_propagates_launch_failure_and_retries(self):
        module = self.load('04b_download_missing.py')
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            path = root / 'logs/change-requests/tsg_ran/RAN1/aria2c_input_missing_wg.txt'
            path.parent.mkdir(parents=True)
            path.write_text('https://example.invalid/file.zip\n  dir=data/fixture\n  out=file.zip\n')
            original = path.read_bytes()
            for error, status in ((FileNotFoundError('aria2c'), 'failed('),
                                  (subprocess.CalledProcessError(7, 'aria2c'), 'partial('),
                                  (None, 'ok')):
                with self.subTest(status=status), patch.object(module, 'BASE', root), \
                        patch.object(module.subprocess, 'run', side_effect=error) as run, \
                        contextlib.redirect_stdout(io.StringIO()):
                    result, count = module.download_one('RAN1', 'wg')
                    self.assertTrue(result.startswith(status))
                    self.assertEqual(count, 1)
                    self.assertEqual(run.call_args.kwargs['cwd'], root)
                    self.assertEqual(path.read_bytes(), original)

    def test_user_interrupt_stops_the_full_and_missing_download_loops(self):
        for filename, helper_name, input_name in (
                ('04_download_with_aria2c_ran.py', 'download_wg_kind', 'aria2c_input_wg.txt'),
                ('04b_download_missing.py', 'download_one', 'aria2c_input_missing_wg.txt')):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as directory:
                module = self.load(filename)
                root = Path(directory)
                source = root / 'logs/change-requests/tsg_ran/RAN1' / input_name
                source.parent.mkdir(parents=True)
                source.write_text('https://example.invalid/file.zip\n  dir=data/fixture\n  out=file.zip\n')
                original = source.read_bytes()
                interruption = KeyboardInterrupt('synthetic cancellation')
                with contextlib.ExitStack() as stack:
                    stack.enter_context(patch.object(module, 'BASE', root))
                    stack.enter_context(patch.object(sys, 'argv', [filename]))
                    stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                    if hasattr(module, 'check_aria2c'):
                        stack.enter_context(patch.object(module, 'check_aria2c', return_value=True))
                    run = stack.enter_context(patch.object(module.subprocess, 'run', side_effect=interruption))
                    helper = stack.enter_context(patch.object(module, helper_name, wraps=getattr(module, helper_name)))
                    with self.assertRaises(KeyboardInterrupt) as caught:
                        module.main()
                    self.assertIs(caught.exception, interruption)
                    helper.assert_called_once_with('RAN1', 'wg')
                    run.assert_called_once()
                self.assertEqual(source.read_bytes(), original)

    def test_a_zip_in_another_release_or_kind_does_not_satisfy_the_requested_source(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            base = root / 'data/data_raw/change-requests/tsg_ran/RAN1'
            archive = base / 'Rel-15/wg_docs/R1-123.zip'
            archive.parent.mkdir(parents=True)
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('fixture.txt', 'fixture')
            corrupt = base / 'Rel-16/wg_docs/R1-456.zip'
            corrupt.parent.mkdir(parents=True)
            corrupt.write_bytes(b'not a ZIP')
            rows = [{'kind': kind, 'release': release, 'tdoc': tdoc, 'portal_url': 'https://example.invalid'}
                    for release, kind, tdoc in [('Rel-15', 'wg', 'R1-123'), ('Rel-16', 'wg', 'R1-123'),
                                                ('Rel-15', 'tsg', 'R1-123'), ('Rel-16', 'wg', 'R1-456')]]
            with patch.object(missing, 'BASE', root), contextlib.redirect_stdout(io.StringIO()):
                result = missing.process_wg('RAN1', rows, dryrun=True)
            self.assertEqual((result['truth'], result['disk'], result['missing']), (4, 1, 3))
            self.assertFalse((root / 'logs').exists())


if __name__ == '__main__':
    unittest.main()
