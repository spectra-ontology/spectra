"""test_collector_contracts.py — Offline listing, identity, and extraction boundaries.

사용: python3 -B src/scripts/audit/test_collector_contracts.py (수집 프로젝트 루트).
"""
import ast
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

BASE = Path(__file__).parent.parent


def functions(path, names, env):
    tree = ast.parse(path.read_text())
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), env)
    return env


class CollectorContractTests(unittest.TestCase):
    def test_message_index_wrappers_share_validation_without_git_metadata(self):
        import sys
        project = next(p for p in BASE.parents
                       if (p / 'scripts/common/common/email_message_index.py').is_file())
        common = SimpleNamespace(
            source_headers=dict, WG_LIST_NAMES={'RAN1': '3GPP_TSG_RAN_WG1'},
            data_raw_path=Mock(), log_path=Mock(), source_path=Mock(),
            parse_archive_code=Mock(), positive_int=Mock(), load_archive_records=Mock(),
            archive_code_year_month=Mock(), write_atomic=Mock())
        directories = (
            Path('scripts/common/corpus-collection/src/scripts/emails'),
            Path('scripts/tsg/RAN/email/common/phase-0'))
        html = ('<table id="3GPP_TSG_RAN_WG1-a1-table"><tr>'
                '<td><a href="/scripts/wa.exe?A2=3GPP_TSG_RAN_WG1;example">Topic</a></td>'
                '<td>Sender</td><td>Date</td></tr></table>')
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            helper = root / 'scripts/common/common/email_message_index.py'
            helper.parent.mkdir(parents=True)
            helper.write_bytes((project / helper.relative_to(root)).read_bytes())
            for relative in directories:
                target = root / relative / '02_crawl_messages.py'
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((project / relative / target.name).read_bytes())
                with self.subTest(path=str(relative)), \
                        patch.dict(sys.modules, {'common': common}), \
                        patch.object(sys, 'path', list(sys.path)):
                    spec = importlib.util.spec_from_file_location('fixture_index_wrapper', target)
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    rows = module.parse_messages(html, 'RAN1', '2601A',
                                                 'https://list.etsi.org/scripts/wa.exe?A1=2601A')
                    self.assertEqual([row['msg_id'] for row in rows], ['example'])
                    with self.assertRaises(ValueError):
                        module.parse_messages('<html>Login required</html>', 'RAN1', '2601A',
                                              'https://list.etsi.org/')

    def test_weekly_cron_stops_before_downstream_work_after_collection_failure(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            script = root / 'src/scripts/cron/weekly_portal_recrawl.sh'
            script.parent.mkdir(parents=True)
            script.write_bytes((BASE / 'cron/weekly_portal_recrawl.sh').read_bytes())
            portal = root / 'data/data_raw/change-requests/portal_data_all_ran.json'
            portal.parent.mkdir(parents=True)
            portal.write_text('{"Rel-18": []}')
            before = portal.read_bytes()
            fake = root / 'bin/python3'
            fake.parent.mkdir()
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$WS/calls"\nexit 7\n')
            fake.chmod(0o755)
            result = subprocess.run(['bash', str(script)], text=True, capture_output=True,
                                    env={**os.environ, 'PATH': str(fake.parent) + os.pathsep + os.environ['PATH']},
                                    timeout=15)
            self.assertNotEqual(result.returncode, 0)
            calls = (root / 'calls').read_text().splitlines()
            self.assertEqual(calls, ['-B -u src/scripts/change-requests/01_crawl_portal_ran.py'])
            self.assertEqual(portal.read_bytes(), before)
            self.assertIn('FAIL', (root / 'logs/cron/changes_summary.txt').read_text())
            backups = list((root / 'logs/cron/runs').glob('*/portal_ran_before.json'))
            self.assertEqual([p.read_bytes() for p in backups], [before])

    @patch.dict(os.environ, SPECTRA_HTTP_USER_AGENT='SPECTRA/1.0 (approved)')
    def test_slashless_directory_is_traversed_and_failed_listing_raises(self):
        path = BASE/'meetings/ran_common.py'
        spec = importlib.util.spec_from_file_location('fixture_ran_common', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        html = '<table><tr><td><img src="/ftp/geticon.axd?file="/></td><td><a href="History">History</a></td><td></td></tr></table>'
        pages = [html, '<a href="document.zip">document.zip</a>']
        with tempfile.TemporaryDirectory() as name, patch.object(module, 'fetch_directory_listing', side_effect=pages), \
                patch.object(module.time, 'sleep'), contextlib.redirect_stdout(io.StringIO()):
            rows = module.collect_files_recursively('https://www.3gpp.org/ftp/example/', name)
            self.assertEqual(rows[0]['filename'], 'document.zip')
            self.assertEqual(Path(rows[0]['dir']).name, 'History')
        with patch.object(module.requests, 'get', return_value=SimpleNamespace(status_code=403)) as get:
            with self.assertRaisesRegex(RuntimeError, 'HTTP 403'):
                module.fetch_directory_listing('https://www.3gpp.org/ftp/example/')
            self.assertEqual(get.call_args.kwargs['headers'], {'User-Agent': 'SPECTRA/1.0 (approved)'})

    def test_missing_meeting_analysis_rejects_partial_input_and_checks_stored_bytes(self):
        import zipfile
        for wg in ('RAN4', 'RAN5'):
            with self.subTest(wg=wg), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                path = BASE/'meetings/ran_common.py'
                spec = importlib.util.spec_from_file_location('missing_fixture', path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                base = root/f'data/data_raw/meetings/tsg_ran/{wg}/meeting/Docs'
                base.mkdir(parents=True)
                inventory, output = root/'urls.txt', root/'retry.txt'
                # WG 진입점이 사용하는 공통 분석 함수를 명시적 경로로 검증한다.
                def analyze():
                    return module.analyze_missing_meeting_files(
                        wg, inventory, root, base.parent.parent, output)
                def row(filename):
                    return f'https://www.3gpp.org/ftp/fixture/{filename}\n  dir={base}\n  out={filename}\n'
                valid = row('valid.zip') + row('empty.zip') + row('broken.zip') + row('directory.zip')
                with zipfile.ZipFile(base/'valid.zip', 'w') as archive:
                    archive.writestr('fixture.txt', 'complete')
                (base/'empty.zip').touch()
                (base/'broken.zip').write_bytes(b'partial zip')
                (base/'directory.zip').mkdir()
                inventory.write_text(valid)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(analyze(), 0)
                expected = output.read_bytes()
                self.assertNotIn(b'out=valid.zip', expected)
                for filename in ('empty.zip', 'broken.zip', 'directory.zip'):
                    self.assertIn(('out='+filename).encode(), expected)
                for bad in ('', valid+'incomplete URL\n', row('valid.zip')+row('valid.zip'),
                            row('../escape.zip'), row('safe.zip').replace('www.3gpp.org', 'invalid.example')):
                    inventory.write_text(bad)
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(analyze(), 1)
                    self.assertEqual(output.read_bytes(), expected)
                inventory.unlink()
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(analyze(), 1)
                self.assertEqual(output.read_bytes(), expected)
                inventory.write_text(row('valid.zip'))
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(analyze(), 0)
                self.assertEqual(output.read_bytes(), b'')

    @patch.dict(os.environ, SPECTRA_HTTP_USER_AGENT='SPECTRA/1.0 (approved)')
    def test_etsi_scope_includes_early_and_split_archives_and_rejects_empty_page(self):
        helper_spec = importlib.util.spec_from_file_location('fixture_email_common', BASE/'emails/common.py')
        helper = importlib.util.module_from_spec(helper_spec)
        helper_spec.loader.exec_module(helper)
        with patch.dict('sys.modules', {'common': helper}):
            spec = importlib.util.spec_from_file_location('fixture_verifier', BASE/'emails/verify_emails_etsi.py')
            verifier = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(verifier)
        self.assertTrue(verifier.is_nr_archive('1603A_2'))
        self.assertFalse(verifier.is_nr_archive('1602A'))
        session = Mock()
        session.get.return_value = SimpleNamespace(status_code=200, text='<html>login page</html>')
        codes, status, note, url = verifier.fetch_etsi_archives('RAN1', session)
        self.assertIsNone(codes)
        self.assertEqual(note, 'no_archives_found')
        headers = session.get.call_args.kwargs['headers']
        self.assertEqual(headers['User-Agent'], 'SPECTRA/1.0 (approved)')
        self.assertIn('text/html', headers['Accept'])
        self.assertEqual(headers['Accept-Language'], 'en-US,en;q=0.9')

    def _retry_module(self):
        path = BASE / 'extract/retry_failed.py'
        spec = importlib.util.spec_from_file_location('fixture_retry_failed', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _retry_fixture(self, root, state):
        archive = root / 'source.zip'
        archive.write_bytes(b'archive fixture')
        dest = root / 'output'
        if state != 'absent':
            dest.mkdir()
        if state == 'populated':
            (dest / 'complete.docx').write_bytes(b'original document')
            (dest / 'unrelated.txt').write_bytes(b'preserve this')
        return archive, dest

    def _snapshot(self, path):
        return (path.exists(), {str(p.relative_to(path)): p.read_bytes()
                for p in path.rglob('*') if p.is_file()})

    def _fake_7z(self, mode):
        def run(command, **kwargs):
            output = Path(next(value[2:] for value in command if value.startswith('-o')))
            if mode != 'empty':
                output.mkdir(parents=True, exist_ok=True)
                (output / 'complete.docx').write_bytes(b'new document')
                (output / 'nested').mkdir()
                (output / 'nested/member.txt').write_bytes(b'new member')
            if mode == 'timeout':
                raise subprocess.TimeoutExpired(command, kwargs['timeout'])
            if mode == 'oserror':
                raise OSError('fixture extraction I/O failure')
            return SimpleNamespace(returncode=1 if mode == 'failure' else 0,
                                   stderr='fixture extraction failure')
        return run

    def test_retry_failure_cleans_partial_output_and_preserves_destination(self):
        module = self._retry_module()
        for state in ('absent', 'empty', 'populated'):
            for mode in ('failure', 'timeout', 'oserror', 'empty'):
                with self.subTest(state=state, mode=mode), tempfile.TemporaryDirectory() as name:
                    root = Path(name)
                    archive, dest = self._retry_fixture(root, state)
                    before = self._snapshot(dest)
                    with patch.object(module.subprocess, 'run', side_effect=self._fake_7z(mode)):
                        self.assertFalse(module.extract_with_7z(archive, dest))
                    self.assertEqual(self._snapshot(dest), before)
                    self.assertEqual({p.name for p in root.iterdir()},
                                     {'source.zip'} | ({'output'} if state != 'absent' else set()))

    def test_retry_success_publishes_complete_tree_and_preserves_unrelated_files(self):
        module = self._retry_module()
        for state in ('absent', 'empty', 'populated'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                archive, dest = self._retry_fixture(root, state)
                with patch.object(module.subprocess, 'run', side_effect=self._fake_7z('success')):
                    self.assertTrue(module.extract_with_7z(archive, dest))
                self.assertEqual((dest / 'complete.docx').read_bytes(), b'new document')
                self.assertEqual((dest / 'nested/member.txt').read_bytes(), b'new member')
                if state == 'populated':
                    self.assertEqual((dest / 'unrelated.txt').read_bytes(), b'preserve this')
                self.assertEqual({p.name for p in root.iterdir()}, {'source.zip', 'output'})

    def test_retry_merge_failure_preserves_original_destination(self):
        module = self._retry_module()
        for state in ('absent', 'empty', 'populated'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                archive, dest = self._retry_fixture(root, state)
                before = self._snapshot(dest)
                with patch.object(module.subprocess, 'run', side_effect=self._fake_7z('success')), \
                        patch.object(module.shutil, 'copytree', side_effect=OSError('merge fixture')):
                    self.assertFalse(module.extract_with_7z(archive, dest))
                self.assertEqual(self._snapshot(dest), before)
                self.assertEqual({p.name for p in root.iterdir()},
                                 {'source.zip'} | ({'output'} if state != 'absent' else set()))

    def test_retry_publish_failure_restores_existing_destination(self):
        module = self._retry_module()
        replace = module.os.replace
        for state in ('absent', 'empty', 'populated'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                archive, dest = self._retry_fixture(root, state)
                before = self._snapshot(dest)
                def fail_publish(source, target):
                    if Path(source).name == 'merged':
                        raise OSError('publish fixture')
                    return replace(source, target)
                with patch.object(module.subprocess, 'run', side_effect=self._fake_7z('success')), \
                        patch.object(module.os, 'replace', side_effect=fail_publish):
                    self.assertFalse(module.extract_with_7z(archive, dest))
                self.assertEqual(self._snapshot(dest), before)
                self.assertEqual({p.name for p in root.iterdir()},
                                 {'source.zip'} | ({'output'} if state != 'absent' else set()))

    def test_retry_failed_rollback_retains_original_bytes_for_recovery(self):
        module = self._retry_module()
        replace = module.os.replace
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            archive, dest = self._retry_fixture(root, 'populated')
            before = self._snapshot(dest)
            def fail_publish_and_restore(source, target):
                if Path(source).name in {'merged', 'previous'}:
                    raise OSError('publish and restore fixture')
                return replace(source, target)
            with patch.object(module.subprocess, 'run', side_effect=self._fake_7z('success')), \
                    patch.object(module.os, 'replace', side_effect=fail_publish_and_restore), \
                    self.assertLogs(level='ERROR') as logs:
                self.assertFalse(module.extract_with_7z(archive, dest))
            retained = list(root.glob('.output.retry-*/previous'))
            self.assertEqual(len(retained), 1)
            self.assertEqual(self._snapshot(retained[0]), before)
            self.assertTrue(any(str(retained[0]) in line for line in logs.output))

    def test_retry_does_not_follow_existing_merge_symlinks(self):
        module = self._retry_module()
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            archive, dest = self._retry_fixture(root, 'populated')
            outside = root / 'outside'
            outside.mkdir()
            (outside / 'member.txt').write_bytes(b'outside original')
            (dest / 'nested').symlink_to(outside, target_is_directory=True)
            before = (dest / 'complete.docx').read_bytes()
            with patch.object(module.subprocess, 'run', side_effect=self._fake_7z('success')):
                self.assertFalse(module.extract_with_7z(archive, dest))
            self.assertTrue((dest / 'nested').is_symlink())
            self.assertEqual((dest / 'complete.docx').read_bytes(), before)
            self.assertEqual((outside / 'member.txt').read_bytes(), b'outside original')
            self.assertFalse(list(root.glob('.output.retry-*')))


    def _report_cleaner(self):
        path = BASE / 'meetings/clean_report_dirs.py'
        spec = importlib.util.spec_from_file_location('fixture_report_cleaner', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_report_conflicting_revision_preserves_all_drafts_in_every_order(self):
        import itertools
        module = self._report_cleaner()
        drafts = ['draft_2026-01-01_r9.docx', 'draft_2026-01-02_r1.docx',
                  'draft_2026-01-03_r2.docx']
        for order in itertools.permutations(drafts):
            with self.subTest(order=order):
                keep, delete, deferred = module.plan_dir(list(order), True)
                self.assertEqual(keep, set(drafts))
                self.assertEqual(delete, [])
                self.assertEqual(set(deferred), set(drafts))

    def test_report_tied_or_undated_candidates_are_retained(self):
        module = self._report_cleaner()
        for drafts in (['draft_a.docx', 'draft_b.docx'],
                       ['draft_a_2026-01-03_r2.docx', 'draft_b_2026-01-03_r2.docx']):
            for order in (drafts, list(reversed(drafts))):
                with self.subTest(order=order):
                    keep, delete, deferred = module.plan_dir(order, True)
                    self.assertEqual(keep, set(drafts))
                    self.assertEqual(delete, [])
                    self.assertEqual(set(deferred), set(drafts))

    def test_report_unambiguous_and_final_cleanup_contracts_are_preserved(self):
        module = self._report_cleaner()
        old, current = 'draft_2026-01-01_r1.docx', 'draft_2026-01-02_r2.docx'
        keep, delete, deferred = module.plan_dir([old, current], True)
        self.assertEqual((keep, delete, deferred), ({current}, [old], []))
        files = [old, current, 'approved_minutes.docx', 'chairmans_notes.docx',
                 'participant_list.xlsx']
        keep, delete, deferred = module.plan_dir(files, False)
        self.assertEqual(keep, {'approved_minutes.docx', 'participant_list.xlsx'})
        self.assertEqual(set(delete), {old, current, 'chairmans_notes.docx'})
        self.assertEqual(deferred, [])
        self.assertEqual(module.plan_dir(['chairmans_notes.docx'], True),
                         ({'chairmans_notes.docx'}, [], []))


    def test_report_deferred_only_cli_reports_conflict_and_creates_no_delete_log(self):
        import sys
        module = self._report_cleaner()
        for apply in (False, True):
            with self.subTest(apply=apply), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                meetings = root / 'meetings'
                report = meetings / 'meeting' / 'Report'
                report.mkdir(parents=True)
                for filename in ('draft_a.docx', 'draft_b.docx'):
                    (report / filename).write_bytes(filename.encode())
                before = self._snapshot(report)
                output = io.StringIO()
                argv = ['clean_report_dirs.py'] + (['--apply'] if apply else [])
                with patch.object(module, 'MEETINGS', meetings), \
                        patch.object(module, 'LOGDIR', root / 'audit'), \
                        patch.object(sys, 'argv', argv), contextlib.redirect_stdout(output):
                    module.main()
                self.assertIn('DEFER(충돌)', output.getvalue())
                self.assertIn('삭제: 0, 보류(충돌): 2', output.getvalue())
                self.assertEqual(self._snapshot(report), before)
                self.assertFalse((root / 'audit').exists())

    def test_email_payload_identity_must_match_filename(self):
        with tempfile.TemporaryDirectory() as name:
            base = Path(name)
            root = base/'data/data_raw/emails/tsg_ran/RAN1'
            (root/'messages').mkdir(parents=True)
            (root/'message_index.jsonl').write_text(json.dumps({'msg_id':'expected'})+'\n')
            (root/'messages/expected.json').write_text(json.dumps({'msg_id':'different'}))
            env = functions(BASE/'audit/audit_all_files.py', {'audit_email'},
                    dict(json=json,Path=Path,BASE=base,TSG_OF={'RAN1':'tsg_ran'}))
            self.assertEqual(env['audit_email']('RAN1')['msg_files_invalid'],1)

    def _quote_stripper(self, root):
        class SerialPool:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def map(self, function, values):
                return map(function, values)

        common = SimpleNamespace(
            WG_LIST_NAMES={'RAN1': 'RAN1', 'RAN2': 'RAN2'},
            data_raw_path=lambda kind, wg: root / 'raw' / wg,
            data_processed_path=lambda kind, wg: root / 'processed' / wg,
            log_path=lambda kind, wg: root / 'logs' / wg,
            write_atomic=lambda path, content: path.write_text(content, encoding='utf-8'))
        path = BASE / 'emails/06_strip_quotes.py'
        spec = importlib.util.spec_from_file_location('fixture_quote_stripper', path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict('sys.modules', {'common': common}):
            spec.loader.exec_module(module)
        module.ProcessPoolExecutor = SerialPool
        return module

    def test_quote_stripping_cli_propagates_parse_and_missing_input_failures(self):
        import sys
        for mode in ('valid', 'malformed', 'missing', 'malformed_dry_run'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                module = self._quote_stripper(root)
                raw = root / 'raw/RAN1/messages'
                payload = json.dumps({'body_plain': 'A technical proposal.',
                                      'fetch_status': 'ok'}).encode()
                if mode != 'missing':
                    raw.mkdir(parents=True)
                    (raw / 'message.json').write_bytes(
                        payload if mode == 'valid' else b'{malformed')
                before = self._snapshot(raw)
                argv = ['06_strip_quotes.py', '--wg', 'RAN1']
                if mode == 'malformed_dry_run':
                    argv.append('--dry-run')
                with patch.object(sys, 'argv', argv), \
                        contextlib.redirect_stdout(io.StringIO()):
                    status = module.main()
                self.assertEqual(status or 0, 0 if mode == 'valid' else 1)
                self.assertEqual(self._snapshot(raw), before)
                output = root / 'processed/RAN1/messages/message.json'
                if mode == 'valid':
                    data = json.loads(output.read_text())
                    self.assertEqual(data['body_original'], 'A technical proposal.')
                    self.assertEqual(data['body_plain'], 'A technical proposal.')
                else:
                    self.assertFalse(output.exists())
                if mode == 'malformed':
                    stats = json.loads((root / 'logs/RAN1/06_strip_quotes.json').read_text())
                    self.assertEqual(stats['error'], 1)
                if mode in ('missing', 'malformed_dry_run'):
                    self.assertFalse((root / 'logs').exists())

    def test_quote_stripping_keeps_failure_when_later_wg_succeeds(self):
        import sys
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            module = self._quote_stripper(root)
            for wg, payload in (('RAN1', '{malformed'),
                                ('RAN2', json.dumps({'body_plain': 'An original proposal.',
                                                    'fetch_status': 'ok'}))):
                raw = root / 'raw' / wg / 'messages'
                raw.mkdir(parents=True)
                (raw / 'message.json').write_text(payload)
            with patch.object(sys, 'argv', ['06_strip_quotes.py', '--wg', 'RAN1,RAN2']), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(module.main(), 1)
            output = root / 'processed/RAN2/messages/message.json'
            self.assertEqual(json.loads(output.read_text())['body_original'],
                             'An original proposal.')
            self.assertEqual((root / 'raw/RAN1/messages/message.json').read_text(),
                             '{malformed')

    def test_cr_classification_rejects_empty_input_and_preserves_plenary_observations(self):
        import sys
        cases = {
            'normal': {'Rel-15': [{'spec_number': '38.331', 'wg_tdoc': 'R2-000001'}]},
            'plenary': {'Rel-15': [{'spec_number': '38.900', 'tsg_tdoc': 'RP-000001'}]},
            'empty_mapping': {},
            'empty_release': {'Rel-15': []},
            'missing': None,
        }
        for mode, data in cases.items():
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                path = BASE / 'change-requests/02_classify_and_distribute_ran.py'
                spec = importlib.util.spec_from_file_location('fixture_cr_classifier', path)
                module = importlib.util.module_from_spec(spec)
                with patch.object(sys, 'path', list(sys.path)):
                    spec.loader.exec_module(module)
                module.BASE = root
                portal = root / 'data/data_raw/change-requests/portal_data_all_ran.json'
                if data is not None:
                    portal.parent.mkdir(parents=True)
                    portal.write_text(json.dumps(data))
                prior = root / 'data/data_raw/change-requests/tsg_ran/RAN2/Rel-15/metadata/cr_list.csv'
                prior.parent.mkdir(parents=True, exist_ok=True)
                prior.write_bytes(b'prior classification')
                before = portal.read_bytes() if portal.exists() else None
                with contextlib.redirect_stdout(io.StringIO()):
                    status = module.main()
                self.assertEqual(status or 0, 0 if mode == 'normal' else 1)
                self.assertEqual(portal.read_bytes() if portal.exists() else None, before)
                reports = list((root / 'logs').rglob('classify_unresolved_*.json'))
                if mode == 'normal':
                    import csv
                    with prior.open() as stream:
                        rows = list(csv.DictReader(stream))
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(rows[0]['wg_tdoc'], 'R2-000001')
                    self.assertEqual(reports, [])
                else:
                    self.assertEqual(prior.read_bytes(), b'prior classification')
                    if mode == 'plenary':
                        self.assertEqual(len(reports), 1)
                        self.assertEqual(json.loads(reports[0].read_text()),
                                         [{**data['Rel-15'][0], '_release_key': 'Rel-15'}])
                    else:
                        self.assertEqual(reports, [])

    def _attachment_downloader(self, root):
        def write_atomic(path, content):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode() if isinstance(content, str) else content)

        common = SimpleNamespace(
            WG_LIST_NAMES={'RAN1': 'RAN1'}, source_headers=dict,
            data_raw_path=lambda kind, wg: root / 'raw' / wg,
            log_path=lambda kind, wg: root / 'logs' / wg,
            write_atomic=write_atomic,
            safe_child_path=lambda base, *parts: base.joinpath(*parts))
        path = BASE / 'emails/07_download_attachments.py'
        spec = importlib.util.spec_from_file_location('fixture_attachment_downloader', path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict('sys.modules', {'common': common}):
            spec.loader.exec_module(module)
        return module

    def test_attachment_unreadable_input_preserves_prior_failure_evidence(self):
        for mode in ('malformed', 'unreadable', 'empty_directory'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                module = self._attachment_downloader(root)
                messages = root / 'raw/RAN1/messages'
                messages.mkdir(parents=True)
                bad = messages / 'message.json'
                if mode != 'empty_directory':
                    bad.write_bytes(b'{malformed' if mode == 'malformed' else b'{}')
                prior = root / 'logs/RAN1/07_failed_attachments.jsonl'
                prior.parent.mkdir(parents=True)
                prior.write_bytes(b'previous failed attachment\n')
                before = self._snapshot(root)
                original_read = Path.read_text

                def read(path, *args, **kwargs):
                    if mode == 'unreadable' and path == bad:
                        raise OSError('fixture unreadable source')
                    return original_read(path, *args, **kwargs)

                with patch.object(Path, 'read_text', new=read), \
                        patch.object(module, 'download_one') as download, \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(module.process_wg('RAN1', workers=1), 1)
                download.assert_not_called()
                self.assertEqual(self._snapshot(root), before)

    def test_attachment_valid_zero_work_and_download_failure_contracts(self):
        for mode in ('no_attachments', 'already_complete', 'download_success', 'download_failure'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                module = self._attachment_downloader(root)
                messages = root / 'raw/RAN1/messages'
                messages.mkdir(parents=True)
                part = {'mime_type': 'application/pdf', 'url': 'https://example.invalid/file'}
                payload = {'msg_id': 'message', 'archive_code': 'archive',
                           'parts': [] if mode == 'no_attachments' else [part]}
                source = messages / 'message.json'
                source.write_text(json.dumps(payload))
                output = root / 'raw/RAN1/attachments/archive/message/application_pdf'
                if mode == 'already_complete':
                    output.parent.mkdir(parents=True)
                    output.write_bytes(b'previous complete attachment')
                prior = root / 'logs/RAN1/07_failed_attachments.jsonl'
                prior.parent.mkdir(parents=True)
                prior.write_bytes(b'previous failed attachment\n')
                source_before = source.read_bytes()

                def download(url, path):
                    if mode == 'download_failure':
                        return None
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b'complete attachment')
                    return len(b'complete attachment')

                with patch.object(module, 'download_one', side_effect=download) as called, \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(module.process_wg('RAN1', workers=1),
                                     1 if mode == 'download_failure' else 0)
                self.assertEqual(source.read_bytes(), source_before)
                self.assertEqual(called.call_count, 1 if mode.startswith('download_') else 0)
                if mode == 'already_complete':
                    self.assertEqual(output.read_bytes(), b'previous complete attachment')
                if mode == 'download_success':
                    self.assertEqual(output.read_bytes(), b'complete attachment')
                failures = [json.loads(line) for line in prior.read_text().splitlines()]
                self.assertEqual(len(failures), 1 if mode == 'download_failure' else 0)

    def _attachment_linker(self, root):
        common = SimpleNamespace(
            WG_LIST_NAMES={'RAN1': 'RAN1', 'RAN2': 'RAN2'},
            data_raw_path=lambda kind, wg: root / 'raw' / wg,
            data_processed_path=lambda kind, wg: root / 'processed' / wg,
            log_path=lambda kind, wg: root / 'logs' / wg,
            safe_child_path=lambda base, *parts: base.joinpath(*parts))
        path = BASE / 'emails/09_link_thread_attachments.py'
        spec = importlib.util.spec_from_file_location('fixture_attachment_linker', path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict('sys.modules', {'common': common}):
            spec.loader.exec_module(module)
        return module

    def test_attachment_linking_distinguishes_missing_threads_from_valid_no_attachments(self):
        import sys
        for mode in ('missing', 'empty_directory', 'empty_messages', 'missing_attachments', 'document'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                module = self._attachment_linker(root)
                threads = root / 'processed/RAN1/threads'
                if mode != 'missing':
                    threads.mkdir(parents=True)
                if mode not in ('missing', 'empty_directory'):
                    message = {'msg_id': 'message', 'archive_code': 'archive'}
                    payload = {'messages': [] if mode == 'empty_messages' else [message]}
                    (threads / 'thread.json').write_text(json.dumps(payload))
                attachment = root / 'raw/RAN1/attachments/archive/message/proposal.docx'
                if mode == 'document':
                    attachment.parent.mkdir(parents=True)
                    attachment.write_bytes(b'original proposal')
                before = self._snapshot(root)
                with patch.object(sys, 'argv', ['09_link_thread_attachments.py', '--wg', 'RAN1']), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(module.main() or 0,
                                     1 if mode in ('missing', 'empty_directory') else 0)
                log = root / 'logs/RAN1/09_link_attachments.json'
                if mode in ('missing', 'empty_directory'):
                    self.assertEqual(self._snapshot(root), before)
                    self.assertFalse(log.exists())
                else:
                    self.assertEqual(json.loads(log.read_text())['threads_processed'], 1)
                    if mode == 'document':
                        link = threads / 'thread/message__proposal.docx'
                        self.assertTrue(link.is_symlink())
                        self.assertEqual(link.read_bytes(), b'original proposal')
                        self.assertEqual(attachment.read_bytes(), b'original proposal')

    def test_attachment_linking_keeps_failure_when_later_wg_succeeds(self):
        import sys
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            module = self._attachment_linker(root)
            threads = root / 'processed/RAN2/threads'
            threads.mkdir(parents=True)
            (threads / 'thread.json').write_text(json.dumps({'messages': []}))
            with patch.object(sys, 'argv', ['09_link_thread_attachments.py', '--wg', 'RAN1,RAN2']), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(module.main(), 1)
            self.assertTrue((root / 'logs/RAN2/09_link_attachments.json').is_file())
            self.assertFalse((root / 'logs/RAN1').exists())


    def _thread_builder(self, root):
        def write_atomic(path, content):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')

        common = SimpleNamespace(
            WG_LIST_NAMES={'RAN1': 'RAN1', 'RAN2': 'RAN2'},
            data_raw_path=lambda kind, wg: root / 'raw' / wg,
            data_processed_path=lambda kind, wg: root / 'processed' / wg,
            log_path=lambda kind, wg: root / 'logs' / wg,
            write_atomic=write_atomic)
        path = BASE / 'emails/08_build_threads.py'
        spec = importlib.util.spec_from_file_location('fixture_thread_builder', path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict('sys.modules', {'common': common}):
            spec.loader.exec_module(module)
        return module

    def test_thread_build_rejects_incomplete_input_before_replacing_derived_files(self):
        import hashlib
        for mode in ('bad_first', 'bad_last', 'unreadable', 'non_object',
                     'bad_raw', 'missing', 'empty'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                module = self._thread_builder(root)
                messages = root / 'processed/RAN1/messages'
                if mode != 'missing':
                    messages.mkdir(parents=True)
                if mode not in ('missing', 'empty'):
                    good = {'msg_id': 'good', 'subject': 'Topic', 'body_original': 'original'}
                    files = [('bad.json', b'{malformed'),
                             ('good.json', json.dumps(good).encode())]
                    if mode != 'bad_first':
                        files.reverse()
                    if mode == 'non_object':
                        files[-1] = ('bad.json', b'[]')
                    if mode == 'unreadable':
                        files[-1] = ('bad.json', b'{}')
                    for filename, content in files:
                        (messages / filename).write_bytes(content)
                    if mode == 'bad_raw':
                        (messages / 'bad.json').write_text(json.dumps(good))
                        raw = root / 'raw/RAN1/messages'
                        raw.mkdir(parents=True)
                        (raw / 'bad.json').write_bytes(b'{malformed')
                out = root / 'processed/RAN1/threads'
                out.mkdir(parents=True)
                key = hashlib.md5(b'Topic').hexdigest()[:12]
                (out / f'Topic_{key}.json').write_bytes(b'previous complete thread')
                log = root / 'logs/RAN1/08_build_threads.json'
                log.parent.mkdir(parents=True)
                log.write_bytes(b'previous complete statistics')
                before = self._snapshot(root)
                read_text = Path.read_text

                def read(path, *args, **kwargs):
                    if mode == 'unreadable' and path == messages / 'bad.json':
                        raise OSError('unreadable input fixture')
                    return read_text(path, *args, **kwargs)

                with patch.object(Path, 'read_text', new=read), \
                        patch.object(module, 'write_atomic') as write, \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(module.build_threads_for_wg('RAN1'), 1)
                write.assert_not_called()
                self.assertEqual(self._snapshot(root), before)

    def test_thread_build_preserves_normal_order_and_rejects_empty_selection(self):
        for filtered in (False, True):
            with self.subTest(filtered=filtered), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                module = self._thread_builder(root)
                messages = root / 'processed/RAN1/messages'
                messages.mkdir(parents=True)
                data = [
                    {'msg_id': 'late', 'subject': 'Re: Topic ROUND 2',
                     'date_str': 'Fri, 02 Jan 2026 09:00:00 +0800', 'body_original': 'later'},
                    {'msg_id': 'early', 'subject': 'Topic ROUND 1',
                     'date_str': 'Fri, 02 Jan 2026 00:30:00 +0000', 'body_original': 'earlier'},
                    {'msg_id': 'undated', 'subject': 'Re: Topic', 'date_str': 'unknown',
                     'body_original': 'undated original'},
                ]
                for row in data:
                    (messages / f"{row['msg_id']}.json").write_text(json.dumps(row))
                if filtered:
                    raw = root / 'raw/RAN1/messages'
                    raw.mkdir(parents=True)
                    (raw / 'other.json').write_text(json.dumps({'msg_id': 'different'}))
                    before = self._snapshot(root)
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(module.build_threads_for_wg('RAN1'), 1)
                    self.assertEqual(self._snapshot(root), before)
                    continue
                before = self._snapshot(messages)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(module.build_threads_for_wg('RAN1'), 0)
                self.assertEqual(self._snapshot(messages), before)
                output = list((root / 'processed/RAN1/threads').glob('*.json'))
                stats = json.loads((root / 'logs/RAN1/08_build_threads.json').read_text())
                self.assertEqual(stats['total_messages'], 3)
                self.assertEqual(len(output), 1)
                thread = json.loads(output[0].read_text())
                self.assertEqual([row['msg_id'] for row in thread['messages']],
                                 ['early', 'late', 'undated'])
                self.assertEqual([row['body_original'] for row in thread['messages']],
                                 ['earlier', 'later', 'undated original'])
                self.assertEqual(stats['parse_date_failed'], 1)

    def test_thread_build_cli_keeps_failure_when_later_wg_succeeds(self):
        import sys
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            module = self._thread_builder(root)
            for wg, payload in (('RAN1', '{malformed'),
                                ('RAN2', json.dumps({'msg_id': 'good', 'subject': 'Topic'}))):
                messages = root / 'processed' / wg / 'messages'
                messages.mkdir(parents=True)
                (messages / 'message.json').write_text(payload)
            with patch.object(sys, 'argv', ['08_build_threads.py', '--wg', 'RAN1,RAN2']), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(module.main(), 1)
            self.assertTrue((root / 'logs/RAN2/08_build_threads.json').is_file())
            self.assertFalse((root / 'logs/RAN1/08_build_threads.json').exists())



    def _detail_crawler(self, root):
        common = SimpleNamespace(
            WG_LIST_NAMES={'RAN1': 'RAN1', 'RAN2': 'RAN2'}, source_headers=dict,
            BASE_URL='https://example.invalid',
            data_raw_path=lambda kind, wg: root / 'raw' / wg,
            log_path=lambda kind, wg: root / 'logs' / wg,
            write_atomic=lambda path, content: path.write_text(content, encoding='utf-8'),
            safe_child_path=lambda base, *parts: base.joinpath(*parts))
        path = BASE / 'emails/03_crawl_message_detail.py'
        spec = importlib.util.spec_from_file_location('fixture_detail_crawler', path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict('sys.modules', {'common': common}):
            spec.loader.exec_module(module)
        return module

    def test_detail_crawl_rejects_incomplete_index_before_dispatch_or_receipt_writes(self):
        good = {'msg_id': 'message', 'archive_code': '2601',
                'detail_url': 'https://example.invalid/detail'}
        cases = {
            'bad_first': '{malformed\n' + json.dumps(good) + '\n',
            'bad_last': json.dumps(good) + '\n{malformed\n',
            'only_bad': '{malformed\n', 'empty': '', 'blank': '\n \n',
            'non_object': '[]\n', 'missing_key': json.dumps({'msg_id': 'message'}) + '\n',
            'invalid_key': json.dumps({**good, 'detail_url': None}) + '\n',
            'unreadable': json.dumps(good) + '\n',
        }
        for mode, content in cases.items():
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                module = self._detail_crawler(root)
                index = root / 'raw/RAN1/message_index.jsonl'
                index.parent.mkdir(parents=True)
                index.write_text(content)
                prior = root / 'logs/RAN1/failed_messages.jsonl'
                prior.parent.mkdir(parents=True)
                prior.write_bytes(b'prior failed message\n')
                before = self._snapshot(root)
                original_open = open

                def read(path, *args, **kwargs):
                    if mode == 'unreadable' and Path(path) == index:
                        raise OSError('unreadable index fixture')
                    return original_open(path, *args, **kwargs)

                with patch('builtins.open', new=read), \
                        patch.object(module, 'process_message', return_value='ok') as process, \
                        patch.object(module, 'write_atomic') as write, \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(module.crawl_details_for_wg('RAN1', workers=1), 1)
                process.assert_not_called()
                write.assert_not_called()
                self.assertEqual(self._snapshot(root), before)

    def test_detail_crawl_keeps_blank_lines_resume_retry_limit_and_record_values(self):
        rows = [{'msg_id': 'message', 'archive_code': '2601',
                 'detail_url': 'https://example.invalid/detail', 'subject': '원문'},
                {'msg_id': 'next', 'archive_code': '2601',
                 'detail_url': 'https://example.invalid/next', 'subject': 'Next'}]
        for mode in ('fresh', 'already_done', 'retry_failed', 'limited'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                module = self._detail_crawler(root)
                index = root / 'raw/RAN1/message_index.jsonl'
                index.parent.mkdir(parents=True)
                content = '\n \n' + '\n\n'.join(json.dumps(row) for row in rows) + '\n'
                index.write_text(content)
                if mode in ('already_done', 'retry_failed'):
                    for row in rows:
                        output = root / 'raw/RAN1/messages/2601' / f"{row['msg_id']}.json"
                        output.parent.mkdir(parents=True, exist_ok=True)
                        output.write_text(json.dumps({'fetch_status': 'detail_failed'}))
                before = self._snapshot(root)
                with patch.object(module, 'process_message', return_value='ok') as process, \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(module.crawl_details_for_wg(
                        'RAN1', workers=1, retry_failed=mode == 'retry_failed',
                        limit=1 if mode == 'limited' else None), 0)
                expected = [] if mode == 'already_done' else rows[:1] if mode == 'limited' else rows
                self.assertEqual([call.args[0] for call in process.call_args_list], expected)
                self.assertEqual(self._snapshot(root), before)

    def test_detail_crawl_cli_preserves_failure_after_later_wg_succeeds(self):
        import sys
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            module = self._detail_crawler(root)
            good = {'msg_id': 'message', 'archive_code': '2601',
                    'detail_url': 'https://example.invalid/detail'}
            for wg, content in (('RAN1', '{malformed\n'), ('RAN2', json.dumps(good) + '\n')):
                index = root / 'raw' / wg / 'message_index.jsonl'
                index.parent.mkdir(parents=True)
                index.write_text(content)
            with patch.object(module, 'process_message', return_value='ok') as process, \
                    patch.object(sys, 'argv', ['03_crawl_message_detail.py', '--wg', 'RAN1,RAN2',
                                               '--workers', '1']), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(module.main(), 1)
            self.assertEqual(process.call_count, 1)
            self.assertEqual(process.call_args.args[0], good)



if __name__ == '__main__':
    unittest.main()
