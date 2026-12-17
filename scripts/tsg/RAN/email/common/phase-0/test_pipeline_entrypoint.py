#!/usr/bin/env python3
"""Offline entrypoint regressions.

Spec: docs/tsg/RAN/email/email_layer_plan.md
Ontology: email collection units RAN1–5 and TSG_RAN
Cycle: E-0 invocation contract
배경: 입력 검증과 하위 단계 실패를 네트워크 호출 전에 확인한다.
사용: python3 -B scripts/tsg/RAN/email/common/phase-0/test_pipeline_entrypoint.py
LLM 호출: 0
"""
import contextlib
import importlib.util
import io
import json
import tempfile
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("email_pipeline_entry", HERE / "run_pipeline.py")
pipeline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)


class EntrypointTests(unittest.TestCase):
    def invoke(self, arguments, outcomes):
        calls = []
        def fake(step, wg, extra):
            calls.append((step, wg, extra))
            return outcomes.get((step, wg), True)
        with patch.object(sys, "argv", ["pipeline"] + arguments), patch.object(pipeline, "run_step", fake), contextlib.redirect_stdout(io.StringIO()):
            status = pipeline.main()
        return status, calls

    def test_malformed_steps_and_workers_abort_before_execution(self):
        for arguments in (["--step", "1,x"], ["--step", ""], ["--step", "1,"],
                          ["--workers2", "0"], ["--workers3", "-1"]):
            with self.subTest(arguments=arguments), patch.object(sys, "argv", ["pipeline"] + arguments), patch.object(pipeline, "run_step") as run, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    pipeline.main()
                self.assertEqual(raised.exception.code, 2)
                run.assert_not_called()

    def test_failed_step_stops_current_unit_and_fails_overall(self):
        status, calls = self.invoke(["--wg", "RAN1,RAN2", "--step", "1,2"], {(1, "RAN1"): False})
        self.assertEqual(status, 1)
        self.assertEqual([(s, w) for s, w, _ in calls], [(1, "RAN1"), (1, "RAN2"), (2, "RAN2")])

    def test_test_limit_and_worker_arguments_reach_selected_steps(self):
        status, calls = self.invoke(["--wg", "TSG_RAN", "--step", "2,3", "--test", "--workers2", "3", "--workers3", "4"], {})
        self.assertEqual(status, 0)
        self.assertEqual(calls, [(2, "TSG_RAN", ["--workers", "3", "--limit", "1"]), (3, "TSG_RAN", ["--workers", "4", "--limit", "1"])])

    def test_strict_completion_flag_reaches_only_verifier_and_rejects_partial_test(self):
        status, calls = self.invoke(['--wg', 'RAN1', '--step', '3,4', '--require-complete'], {})
        self.assertEqual(status, 0)
        self.assertEqual(calls[-1], (4, 'RAN1', ['--require-complete']))
        self.assertNotIn('--require-complete', calls[0][2])
        import yaml
        stages = yaml.safe_load((pipeline.WORKSPACE_ROOT / 'scripts/common/bootstrap/stages.yaml').read_text())
        crawl = next(stage for stage in stages['stages'] if stage['id'] == 'email.p0.crawl')
        self.assertIn('--require-complete', crawl['args'])
        with patch.object(sys, 'argv', ['pipeline', '--test', '--require-complete']), \
                patch.object(pipeline, 'run_step') as execute, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit): pipeline.main()
            execute.assert_not_called()

    def test_actual_run_step_uses_current_interpreter_script_and_root(self):
        from types import SimpleNamespace
        for returncode, expected in ((0, True), (1, False), (-2, False)):
            with patch.object(pipeline.subprocess, 'run', return_value=SimpleNamespace(returncode=returncode)) as run, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(pipeline.run_step(3, 'RAN2', ['--retry-failed']), expected)
            run.assert_called_once_with([sys.executable, str(HERE / '03_crawl_message_detail.py'),
                                         '--wg', 'RAN2', '--retry-failed'], cwd=str(pipeline.WORKSPACE_ROOT))

    def test_actual_main_and_step_dispatch_preserve_scope_and_retry_after_failure(self):
        from types import SimpleNamespace
        arguments = ['pipeline', '--wg', 'ALL', '--step', '2,3', '--test', '--start-archive', '2601a', '--retry-failed']
        for fail_first in (True, False, False):
            calls = []
            def transport(command, **kwargs):
                calls.append((command, kwargs))
                return SimpleNamespace(returncode=int(fail_first and len(calls) == 1))
            with patch.object(pipeline.subprocess, 'run', side_effect=transport), \
                    patch.object(sys, 'argv', arguments), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(pipeline.main(), int(fail_first))
            self.assertEqual(len(calls), 11 if fail_first else 12)
            for command, kwargs in calls:
                step2 = command[1].endswith('02_crawl_messages.py')
                self.assertEqual(command[:1], [sys.executable])
                self.assertEqual(kwargs, dict(cwd=str(pipeline.WORKSPACE_ROOT)))
                self.assertEqual(command[command.index('--limit') + 1], '1')
                if step2:
                    self.assertEqual(command[command.index('--start-archive') + 1], '2601A')
                else:
                    self.assertIn('--retry-failed', command)
            if fail_first:
                self.assertFalse(any(c[1].endswith('03_crawl_message_detail.py') and c[3] == 'RAN1' for c, _ in calls))


class CollectionScopeTests(unittest.TestCase):
    """A malformed small-sample request must fail before it expands the crawl."""

    @classmethod
    def setUpClass(cls):
        cls.modules = {}
        for name in ("01_crawl_archives", "02_crawl_messages", "02b_refresh_message_index", "03_crawl_message_detail",
                     "04_verify", "06_strip_quotes", "07_download_attachments"):
            spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            cls.modules[name] = module

    def test_archive_inventory_deduplicates_and_preserves_selected_scope(self):
        module = self.modules['01_crawl_archives']
        list_name = module.WG_LIST_NAMES['RAN1']
        link = f'<a href="?A1=ind2601A&amp;L={list_name}">January</a>'
        body = link + link + '<a href="?A1=ind1501A&amp;L=' + list_name + '">old</a>'
        for href in ('?A1=ind2601B&L=3GPP_TSG_RAN_WG2',
                     'https://other.invalid/scripts/wa.exe?A1=ind2601C',
                     '?A1=ind2601D&A1=ind2601E', '?redirect=A1=ind2601E'):
            body += f'<a href="{href}">unrelated</a>'
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                patch.object(module, 'fetch_page', return_value=body), patch.object(module.time, 'sleep'), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(module.crawl_archives('RAN1'), 1)
            rows = [json.loads(line) for line in (Path(td) / 'archives.jsonl').read_text().splitlines()]
            self.assertEqual([row['archive_code'] for row in rows], ['2601A'])
            self.assertEqual(rows[0]['url'], f'{module.BASE_URL}?A1=ind2601A&L={list_name}')

    def test_archive_inventory_invalid_resume_preserves_bytes_and_reports_failure(self):
        module = self.modules['01_crawl_archives']
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                patch.object(module, 'fetch_page') as fetch, patch.object(sys, 'argv', ['archives', '--wg', 'RAN1']), \
                contextlib.redirect_stdout(io.StringIO()):
            path = Path(td) / 'archives.jsonl'
            valid = json.dumps(dict(archive_code='2601A', url='https://example.invalid')) + '\n'
            for invalid in ('', '\n', '{broken', '[]\n', valid + valid):
                path.write_text(invalid)
                self.assertEqual(module.main(), 1)
                self.assertEqual(path.read_text(), invalid)
                fetch.assert_not_called()
            path.write_text(valid)
            self.assertEqual(module.main(), 0)
            self.assertEqual(path.read_text(), valid)
            fetch.assert_not_called()

    def test_archive_inventory_atomic_failure_and_retry(self):
        module = self.modules['01_crawl_archives']
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                patch.object(module, 'fetch_page', return_value='<a href="?A1=ind2601A">January</a>'), \
                patch.object(module.time, 'sleep'), contextlib.redirect_stdout(io.StringIO()):
            path = Path(td) / 'archives.jsonl'
            path.write_bytes(b'previous inventory bytes\n')
            import atomic_io
            for operation in ('fsync', 'replace'):
                for failure in (OSError, KeyboardInterrupt):
                    with patch.object(atomic_io.os, operation, side_effect=failure('synthetic publication')):
                        with self.assertRaises(failure): module.crawl_archives('RAN1')
                    self.assertEqual(path.read_bytes(), b'previous inventory bytes\n')
                    self.assertFalse(list(Path(td).glob('.*.tmp')))
                    self.assertEqual(module.crawl_archives('RAN1'), 1)
                    self.assertEqual(json.loads(path.read_text())['archive_code'], '2601A')
                    path.write_bytes(b'previous inventory bytes\n')

    def test_archive_inventory_main_force_fetch_failure_and_recovery(self):
        module = self.modules['01_crawl_archives']
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                patch.object(module.time, 'sleep'), patch.object(sys, 'argv', ['archives', '--wg', 'RAN1', '--force']), \
                contextlib.redirect_stdout(io.StringIO()):
            path = Path(td) / 'archives.jsonl'
            path.write_bytes(b'previous inventory bytes\n')
            for response in (None, '<html>Login required</html>'):
                with patch.object(module, 'fetch_page', return_value=response):
                    self.assertEqual(module.main(), 1)
                self.assertEqual(path.read_bytes(), b'previous inventory bytes\n')
            with patch.object(module, 'fetch_page', return_value='<a href="?A1=ind2601A">January</a>'):
                self.assertEqual(module.main(), 0)
                self.assertEqual(module.load_archive_records(path, require_url=True)[0]['archive_code'], '2601A')
            with patch.object(module, 'fetch_page') as fetch, patch.object(sys, 'argv', ['archives', '--wg', 'RAN1']):
                self.assertEqual(module.main(), 0)
                fetch.assert_not_called()

    def test_refresh_rejects_damaged_sources_before_fetch(self):
        module = self.modules['02b_refresh_message_index']
        valid = json.dumps(dict(archive_code='2601A', url='https://example.invalid')) + '\n'
        message = json.dumps(dict(archive_code='2601A', msg_id='existing')) + '\n'
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                patch.object(module, 'fetch_a1') as fetch, contextlib.redirect_stdout(io.StringIO()):
            archives, index = Path(td) / 'archives.jsonl', Path(td) / 'message_index.jsonl'
            for bad in ('', '[]\n', valid + valid, '{"archive_code":"2613A","url":"fixture"}\n',
                        '{"archive_code":"2601A","url":null}\n'):
                archives.write_text(bad)
                index.write_text(message)
                self.assertFalse(module.refresh_wg('RAN1', workers=1)['ok'])
                self.assertEqual(archives.read_text(), bad)
                self.assertEqual(index.read_text(), message)
                fetch.assert_not_called()
            archives.write_text(valid)
            for bad in ('{broken\n', '[]\n', message + message,
                        '{"archive_code":"2601A","msg_id":""}\n'):
                index.write_text(bad)
                self.assertFalse(module.refresh_wg('RAN1', workers=1)['ok'])
                self.assertEqual(index.read_text(), bad)
                fetch.assert_not_called()

    def test_refresh_legacy_eof_and_interrupted_archive_recovery(self):
        module = self.modules['02b_refresh_message_index']
        record = dict(archive_code='2601A', url='https://list.etsi.org/scripts/wa.exe?A1=ind2601A')
        page = self.index_page()
        first = module.parse_messages(page, 'RAN1', '2601A', record['url'])[0]
        second_row = page[page.index('>') + 1:].replace('synthetic.2601A', 'second.2601A')
        page = page.replace('</table>', second_row)
        for failure in (OSError, KeyboardInterrupt):
            with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                    patch.object(module, 'fetch_a1', return_value=page), contextlib.redirect_stdout(io.StringIO()):
                root = Path(td)
                (root / 'archives.jsonl').write_text(json.dumps(record) + '\n')
                index = root / 'message_index.jsonl'
                index.write_text(json.dumps(first))
                before = index.read_bytes()
                with patch('os.fsync', side_effect=failure('synthetic append')):
                    with self.assertRaises(failure): module.refresh_wg('RAN1', workers=1)
                self.assertEqual(index.read_bytes(), before)
                self.assertEqual(module.refresh_wg('RAN1', workers=1)['added'], 1)
                self.assertTrue(index.read_bytes().startswith(before + b'\n'))
                self.assertEqual(len(module.index_identities(index)['2601A']), 2)
                complete = index.read_bytes()
                self.assertEqual(module.refresh_wg('RAN1', workers=1)['added'], 0)
                self.assertEqual(index.read_bytes(), complete)

    def test_refresh_validates_whole_returned_archive_before_append(self):
        module = self.modules['02b_refresh_message_index']
        record = dict(archive_code='2601A', url='https://list.etsi.org/scripts/wa.exe?A1=ind2601A')
        valid = dict(archive_code='2601A', msg_id='new')
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                patch.object(module, 'fetch_a1', return_value='synthetic'), contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            (root / 'archives.jsonl').write_text(json.dumps(record) + '\n')
            index = root / 'message_index.jsonl'
            original = (json.dumps(dict(archive_code='2601A', msg_id='existing')) + '\n').encode()
            index.write_bytes(original)
            for invalid in ([valid, dict(archive_code='2601B', msg_id='foreign')], [valid, valid],
                            [valid, dict(archive_code='2601A', msg_id='')], [valid, None]):
                with patch.object(module, 'parse_messages', return_value=invalid):
                    with self.assertRaises(ValueError): module.refresh_wg('RAN1', workers=1)
                self.assertEqual(index.read_bytes(), original)
            with patch.object(module, 'parse_messages', return_value=[valid]):
                self.assertEqual(module.refresh_wg('RAN1', workers=1)['added'], 1)
                complete = index.read_bytes()
                self.assertEqual(module.refresh_wg('RAN1', workers=1)['added'], 0)
                self.assertEqual(index.read_bytes(), complete)

    def detail_fixture(self):
        record = dict(wg='RAN1', archive_code='2601A', msg_id='synthetic.2601A',
                      detail_url='https://list.etsi.org/scripts/wa.exe?A2=3GPP_TSG_RAN_WG1;synthetic.2601A')
        detail = (b'<table><tr><td><b>Subject:</b></td><td>Synthetic</td></tr>'
                  b'<tr><td><b>From:</b></td><td>Sender</td></tr>'
                  b'<tr><td><b>Parts</b></td><td><a href="/scripts/wa.exe?A3=fixture">text/plain</a></td></tr></table>')
        def fetch(url):
            return (detail if 'A2=' in url else b'<pre>Synthetic body</pre>'), 'utf-8'
        return record, fetch

    def test_quote_strip_empty_and_malformed_sources_preserve_previous_outputs(self):
        module = self.modules['06_strip_quotes']
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'ProcessPoolExecutor', ThreadPoolExecutor), \
                patch.object(module, 'source_path', return_value=Path(td) / 'source'), \
                patch.object(module, 'derived_path', return_value=Path(td) / 'derived'), \
                patch.object(module, 'log_path', return_value=Path(td) / 'logs'), \
                patch.object(sys, 'argv', ['strip', '--wg', 'RAN1']), contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            raw = root / 'source/messages/message.json'
            raw.parent.mkdir(parents=True)
            self.assertEqual(module.main(), 1)
            output = root / 'derived/messages/message.json'
            output.parent.mkdir(parents=True)
            output.write_bytes(b'previous output')
            for value in ([], None, 7, {'body_plain': 7, 'fetch_status': 'ok'},
                          {'body_plain': [], 'fetch_status': 'ok'}):
                raw.write_text(json.dumps(value))
                before = raw.read_bytes()
                self.assertIn('error', module.process_message(str(raw)))
                self.assertEqual(module.main(), 1)
                self.assertEqual(raw.read_bytes(), before)
                self.assertEqual(output.read_bytes(), b'previous output')

    def test_attachment_empty_or_ambiguous_sources_fail_before_transport(self):
        module = self.modules['07_download_attachments']
        record = dict(msg_id='synthetic', archive_code='2601A',
                      parts=[dict(mime_type='example.zip', url='https://list.etsi.org/scripts/wa.exe?A3=synthetic')])
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td) / 'source'), \
                patch.object(module, 'log_path', return_value=Path(td) / 'logs'), \
                patch.object(module, 'download_one') as fetch, contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            messages = root / 'source/messages'
            messages.mkdir(parents=True)
            self.assertFalse(module.process_wg('RAN1', workers=1))
            first = messages / 'first.json'
            second = messages / 'second.json'
            first.write_text(json.dumps(record))
            for invalid in (record, {**record, 'msg_id': 'some/id'}, {**record, 'msg_id': 'foreign-wg', 'wg': 'RAN2'},
                            {**record, 'msg_id': 'foreign-url', 'parts': [dict(mime_type='example.zip', url='https://other.invalid/?A3=synthetic')]}):
                second.write_text(json.dumps(invalid))
                self.assertFalse(module.process_wg('RAN1', workers=1))
                fetch.assert_not_called()
            second.unlink()
            outside = root / 'outside'
            outside.mkdir()
            attachments = root / 'source/attachments'
            attachments.symlink_to(outside, target_is_directory=True)
            self.assertFalse(module.process_wg('RAN1', workers=1))
            fetch.assert_not_called()
            self.assertFalse(list(outside.iterdir()))

    def test_attachment_actual_main_download_failure_recovery_and_resume(self):
        module = self.modules['07_download_attachments']
        from types import SimpleNamespace
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td) / 'source'), \
                patch.object(module, 'log_path', return_value=Path(td) / 'logs'), \
                patch.object(module, '_acquire_token'), patch.object(module.time, 'sleep'), \
                patch.object(sys, 'argv', ['attachments', '--wg', 'RAN1', '--workers', '1']), \
                contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            raw = root / 'source/messages/2601A/synthetic.json'
            raw.parent.mkdir(parents=True)
            url = 'https://list.etsi.org/scripts/wa.exe?A3=synthetic'
            raw.write_text(json.dumps(dict(msg_id='synthetic', archive_code='2601A',
                parts=[dict(mime_type='example.zip', url=url), dict(mime_type='example.zip', url=url + '-second')],
                wg='RAN1')))
            original = raw.read_bytes()
            close = Mock()
            response = SimpleNamespace(status_code=200, content=b'', raise_for_status=lambda: None, close=close)
            with patch.object(module.requests, 'get', return_value=response):
                self.assertEqual(module.main(), 1)
            failures = root / 'logs/07_failed_attachments.jsonl'
            self.assertEqual(len(failures.read_text().splitlines()), 2)
            self.assertFalse((root / 'source/attachments/2601A/synthetic/example.zip').exists())
            response.content = b'PKsynthetic opaque fixture'
            with patch.object(module.requests, 'get', return_value=response) as get:
                self.assertEqual(module.main(), 0)
                self.assertEqual(get.call_count, 2)
            folder = root / 'source/attachments/2601A/synthetic'
            self.assertEqual({p.name for p in folder.iterdir()}, {'example.zip', 'example_2.zip'})
            self.assertTrue(all(p.read_bytes() == response.content for p in folder.iterdir()))
            self.assertEqual(failures.read_bytes(), b'')
            with patch.object(module.requests, 'get') as get:
                self.assertEqual(module.main(), 0)
                get.assert_not_called()
            self.assertEqual(close.call_count, 4)
            self.assertEqual(raw.read_bytes(), original)

    def test_attachment_download_rejects_empty_redirect_and_foreign_responses_and_closes(self):
        module = self.modules['07_download_attachments']
        from types import SimpleNamespace
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as td, patch.object(module, '_acquire_token'), patch.object(module.time, 'sleep'):
            path = Path(td) / 'attachment.zip'
            path.write_bytes(b'previous')
            for content, code in ((b'', 200), (b'redirect', 302), (b'<h1>Error', 200)):
                close = Mock()
                response = SimpleNamespace(status_code=code, content=content, raise_for_status=lambda: None, close=close)
                with patch.object(module.requests, 'get', return_value=response) as get:
                    self.assertIsNone(module.download_one('https://list.etsi.org/scripts/wa.exe?A3=synthetic', path, max_retries=1))
                    self.assertFalse(get.call_args.kwargs.get('allow_redirects', True))
                close.assert_called_once()
                self.assertEqual(path.read_bytes(), b'previous')
            with patch.object(module.requests, 'get') as get:
                for url in ('https://other.invalid/?A3=synthetic',
                            'https://list.etsi.org/scripts/wa.exe?A3=synthetic&A3=',
                            'https://list.etsi.org/scripts/wa.exe?A3=',
                            'http://list.etsi.org/scripts/wa.exe?A3=synthetic'):
                    self.assertIsNone(module.download_one(url, path, max_retries=1))
                get.assert_not_called()
            close = Mock()
            content = b'<h1>Error synthetic\n\x89PNGpayload'
            response = SimpleNamespace(status_code=200, content=content, raise_for_status=lambda: None, close=close)
            with patch.object(module.requests, 'get', return_value=response):
                self.assertEqual(module.download_one('https://list.etsi.org/scripts/wa.exe?A3=synthetic', path), 11)
            self.assertEqual(path.read_bytes(), b'\x89PNGpayload')
            close.assert_called_once()
            import os
            import source_slot
            sibling = path.with_name('original-sibling.zip')
            sibling.hardlink_to(path)
            before = path.read_bytes()
            for failure in (OSError, KeyboardInterrupt):
                close.reset_mock()
                with patch.object(module.requests, 'get', return_value=response), \
                        patch.object(source_slot.os, 'replace', side_effect=failure('synthetic byte publication')):
                    if failure is KeyboardInterrupt:
                        with self.assertRaises(failure):
                            module.download_one('https://list.etsi.org/scripts/wa.exe?A3=synthetic', path, max_retries=1)
                    else:
                        self.assertIsNone(module.download_one('https://list.etsi.org/scripts/wa.exe?A3=synthetic', path, max_retries=1))
                self.assertEqual(close.call_count, 1)
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(sibling.read_bytes(), before)
                self.assertEqual({p.name for p in Path(td).iterdir()}, {path.name, sibling.name})
            response.content = b'new opaque attachment'
            with patch.object(module.requests, 'get', return_value=response):
                self.assertEqual(module.download_one('https://list.etsi.org/scripts/wa.exe?A3=synthetic', path), len(response.content))
            self.assertEqual(path.read_bytes(), response.content)
            self.assertEqual(sibling.read_bytes(), before)
            self.assertNotEqual(os.stat(path).st_ino, os.stat(sibling).st_ino)

    def test_attachment_report_publication_faults_preserve_previous_bytes_and_retry(self):
        module = self.modules['07_download_attachments']
        import atomic_io
        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            report = root / '07_failed_attachments.jsonl'
            stats_path = root / '07_download_attachments.json'
            for operation in ('fsync', 'replace'):
                for failure in (OSError, KeyboardInterrupt):
                    report.write_bytes(b'previous failures')
                    stats_path.write_bytes(b'previous stats')
                    with patch.object(atomic_io.os, operation, side_effect=failure('synthetic reports')):
                        with self.assertRaises(failure):
                            module.write_run_reports(root, 'RAN1', dict(ok=0, failed=0, total_bytes=0), [])
                    self.assertEqual(report.read_bytes(), b'previous failures')
                    self.assertEqual(stats_path.read_bytes(), b'previous stats')
                    self.assertFalse(list(root.glob('.*.tmp')))
                    module.write_run_reports(root, 'RAN1', dict(ok=0, failed=0, total_bytes=0), [])
                    self.assertEqual(report.read_bytes(), b'')
                    self.assertEqual(json.loads(stats_path.read_text())['failed'], 0)

    def test_quote_strip_atomic_publication_dry_run_and_repeat(self):
        module = self.modules['06_strip_quotes']
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'ProcessPoolExecutor', ThreadPoolExecutor), \
                patch.object(module, 'source_path', return_value=Path(td) / 'source'), \
                patch.object(module, 'derived_path', return_value=Path(td) / 'derived'), \
                patch.object(module, 'log_path', return_value=Path(td) / 'logs'), \
                patch.object(sys, 'argv', ['strip', '--wg', 'RAN1']), contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            raw = root / 'source/messages/archive/message.json'
            raw.parent.mkdir(parents=True)
            body = 'Agreed synthetic change.\n\nFrom: Previous sender\nSent: Yesterday\nQuoted body'
            raw.write_text(json.dumps(dict(body_plain=body, fetch_status='ok', msg_id='fixture')))
            original = raw.read_bytes()
            output = root / 'derived/messages/archive/message.json'
            output.parent.mkdir(parents=True)
            output.write_bytes(b'previous output')
            with patch.object(sys, 'argv', ['strip', '--wg', 'RAN1', '--dry-run']):
                self.assertEqual(module.main(), 0)
            self.assertEqual(output.read_bytes(), b'previous output')
            self.assertFalse((root / 'logs').exists())
            import atomic_io
            for operation in ('fsync', 'replace'):
                for failure in (OSError, KeyboardInterrupt):
                    output.write_bytes(b'previous output')
                    with patch.object(atomic_io.os, operation, side_effect=failure('synthetic publication')):
                        with self.assertRaises(failure): module.main()
                    self.assertEqual(output.read_bytes(), b'previous output')
                    self.assertEqual(raw.read_bytes(), original)
                    self.assertFalse(list(output.parent.glob('.*.tmp')))
                    self.assertEqual(module.main(), 0)
                    self.assertEqual(json.loads(output.read_text())['body_original'], 'Agreed synthetic change.')
            self.assertEqual(module.main(), 0)
            self.assertEqual(raw.read_bytes(), original)
            with patch.object(module, 'derived_path', return_value=root / 'source'):
                with self.assertRaises(ValueError): module.main()
            self.assertEqual(raw.read_bytes(), original)

    def test_quote_verify_requires_current_source_coverage_and_content(self):
        module = self.modules['06_strip_quotes']
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'ProcessPoolExecutor', ThreadPoolExecutor), \
                patch.object(module, 'source_path', return_value=Path(td) / 'source'), \
                patch.object(module, 'derived_path', return_value=Path(td) / 'derived'), \
                patch.object(module, 'log_path', return_value=Path(td) / 'logs'), \
                patch.object(sys, 'argv', ['strip', '--wg', 'RAN1']), contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            raw = root / 'source/messages/message.json'
            raw.parent.mkdir(parents=True)
            raw.write_text(json.dumps(dict(body_plain='Current synthetic body.', fetch_status='ok')))
            output = root / 'derived/messages/message.json'
            output.parent.mkdir(parents=True)
            output.write_text(json.dumps(dict(body_plain='Old text', body_original='Old text', quote_removed=False)))
            verify_args = ['strip', '--wg', 'RAN1', '--verify']
            with patch.object(sys, 'argv', verify_args): self.assertEqual(module.main(), 1)
            self.assertEqual(module.main(), 0)
            with patch.object(sys, 'argv', verify_args): self.assertEqual(module.main(), 0)

            missing = raw.with_name('missing.json')
            missing.write_bytes(raw.read_bytes())
            with patch.object(sys, 'argv', verify_args): self.assertEqual(module.main(), 1)
            missing.unlink()
            output.write_text('[]')
            with patch.object(sys, 'argv', verify_args): self.assertEqual(module.main(), 1)
            self.assertEqual(module.main(), 0)
            with patch.object(sys, 'argv', verify_args): self.assertEqual(module.main(), 0)
            value = json.loads(output.read_text())
            value['quote_removed'] = 0
            output.write_text(json.dumps(value))
            with patch.object(sys, 'argv', verify_args): self.assertEqual(module.main(), 1)
            raw.write_text(json.dumps(dict(body_plain=None, fetch_status='no_body_url')))
            self.assertEqual(module.main(), 0)
            with patch.object(sys, 'argv', verify_args): self.assertEqual(module.main(), 0)

    def test_quote_strip_native_process_pool_and_preserved_language_rules(self):
        module = self.modules['06_strip_quotes']
        with tempfile.TemporaryDirectory() as td, patch.dict(sys.modules, {module.__name__: module}), \
                patch.object(module, 'source_path', return_value=Path(td) / 'source'), \
                patch.object(module, 'derived_path', return_value=Path(td) / 'derived'), \
                patch.object(module, 'log_path', return_value=Path(td) / 'logs'), \
                patch.object(sys, 'argv', ['strip', '--wg', 'RAN1']), contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            raw = root / 'source/messages/message.json'
            raw.parent.mkdir(parents=True)
            headers = ('From: Sender\nSent: Yesterday', '发件人：sender\n收件人：reader',
                       '送信者：sender\n宛先：reader', '보낸 사람: sender\n받는 사람: reader',
                       'De: sender\nEnvoyé: yesterday', 'Von: sender\nGesendet: yesterday',
                       'De: sender\nEnviado: yesterday', 'Da: sender\nInviato: yesterday')
            for header in headers:
                raw.write_text(json.dumps(dict(body_plain='Current synthetic proposal.\n\n' + header + '\nquoted',
                                               fetch_status='recovered_from_quote')))
                result = module.process_message(str(raw))
                self.assertEqual(result['body_original'], 'Current synthetic proposal.')
                self.assertTrue(result['quote_removed'])
            before = raw.read_bytes()
            self.assertEqual(module.main(), 0)
            self.assertEqual(module.main(), 0)
            self.assertEqual(raw.read_bytes(), before)
            self.assertEqual(json.loads((root / 'derived/messages/message.json').read_text())['body_original'],
                             'Current synthetic proposal.')

    def test_verifier_rejects_missing_empty_and_malformed_inventories(self):
        module = self.modules['04_verify']
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                patch.object(sys, 'argv', ['verify', '--wg', 'RAN1']), contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            self.assertEqual(module.main(), 1)
            archive = root / 'archives.jsonl'
            index = root / 'message_index.jsonl'
            valid = json.dumps(dict(archive_code='2601A', url='https://example.invalid')) + '\n'
            message = json.dumps(dict(archive_code='2601A', msg_id='message')) + '\n'
            for bad in ('', '{broken\n', valid + valid):
                archive.write_text(bad)
                index.write_text(message)
                before = {p.name: p.read_bytes() for p in root.iterdir()}
                self.assertEqual(module.main(), 1)
                self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, before)
            archive.write_text(valid)
            for bad in ('', '{broken\n', message + message):
                index.write_text(bad)
                self.assertEqual(module.main(), 1)
                self.assertEqual(index.read_text(), bad)
            index.write_text(message)
            # Missing detail files remain an explicit progress warning.
            self.assertEqual(module.main(), 0)

    def test_verifier_statuses_calendar_and_repeat_are_read_only(self):
        module = self.modules['04_verify']
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                patch.object(sys, 'argv', ['verify', '--wg', 'RAN1']):
            root = Path(td)
            (root / 'archives.jsonl').write_text(json.dumps(dict(archive_code='9911A', url='https://example.invalid')) + '\n')
            (root / 'message_index.jsonl').write_text(json.dumps(dict(archive_code='9911A', msg_id='message')) + '\n')
            message = root / 'messages/9911A/message.json'
            message.parent.mkdir(parents=True)
            for value, expected in (('ok', 0), ('no_body_url', 0), ('detail_failed', 1), ('body_failed', 1), ([], 1)):
                message.write_text(json.dumps(dict(fetch_status=value)))
                before = message.read_bytes()
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(module.main(), expected)
                    self.assertEqual(module.main(), expected)
                self.assertIn('1999:', output.getvalue())
                self.assertNotIn('2099:', output.getvalue())
                self.assertEqual(message.read_bytes(), before)

    def test_strict_verifier_requires_every_index_identity_and_preserves_partial_progress(self):
        module = self.modules['04_verify']
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            (root / 'archives.jsonl').write_text(json.dumps(dict(archive_code='2601A', url='https://example.invalid')) + '\n')
            (root / 'message_index.jsonl').write_text(''.join(json.dumps(dict(archive_code='2601A', msg_id=msg)) + '\n' for msg in ('one', 'two')))
            def execute(strict):
                with patch.object(sys, 'argv', ['verify', '--wg', 'RAN1'] + (['--require-complete'] if strict else [])):
                    return module.main()
            self.assertEqual(execute(False), 0)
            self.assertEqual(execute(True), 1)
            messages = root / 'messages/2601A'
            messages.mkdir(parents=True)
            def store(name, **changes):
                record = dict(archive_code='2601A', msg_id=name, wg='RAN1', fetch_status='ok')
                record.update(changes)
                (messages / (name + '.json')).write_text(json.dumps(record))
            store('one')
            store('orphan')  # Equal file counts do not prove index coverage.
            self.assertEqual(execute(True), 1)
            (messages / 'orphan.json').unlink()
            store('two', msg_id='one')
            self.assertEqual(execute(True), 1)
            store('two', wg='RAN2')
            self.assertEqual(execute(True), 1)
            store('two', fetch_status='no_body_url')
            original = (messages / 'two.json').read_bytes()
            (messages / 'two.json').unlink()
            foreign = root / 'unowned.json'
            foreign.write_bytes(original)
            (messages / 'two.json').symlink_to(foreign)
            self.assertEqual(execute(True), 1)
            (messages / 'two.json').unlink()
            (messages / 'two.json').write_bytes(original)
            before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
            self.assertEqual(execute(True), 0)
            self.assertEqual(execute(True), 0)
            self.assertEqual(before, {p: p.read_bytes() for p in root.rglob('*') if p.is_file()})

    def test_detail_invalid_index_preflight_preserves_outputs_without_fetch(self):
        module = self.modules['03_crawl_message_detail']
        record, _ = self.detail_fixture()
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                patch.object(module, 'fetch_with_rate_limit') as fetch, contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            index = root / 'message_index.jsonl'
            variants = ['', json.dumps(record) + '\n' + json.dumps(record)]
            for key, value in (('archive_code', '../outside'), ('msg_id', 'part/id'), ('msg_id', 7), ('detail_url', None)):
                variants.append(json.dumps(record) + '\n' + json.dumps({**record, key: value}))
            for url in ('https://other.invalid/?A2=3GPP_TSG_RAN_WG1;synthetic.2601A',
                        'https://list.etsi.org/scripts/wa.exe?A2=3GPP_TSG_RAN_WG2;synthetic.2601A',
                        'https://list.etsi.org/scripts/wa.exe?A2=3GPP_TSG_RAN_WG1;foreign'):
                variants.append(json.dumps({**record, 'detail_url': url}))
            for content in variants:
                index.write_text(content)
                self.assertFalse(module.crawl_details_for_wg('RAN1', workers=1))
                self.assertEqual(index.read_text(), content)
                fetch.assert_not_called()
                self.assertFalse((root / 'messages').exists())

    def test_detail_atomic_publication_corrupt_resume_and_retry(self):
        module = self.modules['03_crawl_message_detail']
        record, fetch = self.detail_fixture()
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                patch.object(module, 'fetch_with_rate_limit', side_effect=fetch), contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            (root / 'message_index.jsonl').write_text(json.dumps(record) + '\n')
            output = root / 'messages/2601A/synthetic.2601A.json'
            output.parent.mkdir(parents=True)
            for failure in (OSError, KeyboardInterrupt):
                output.write_bytes(b'previous corrupt bytes')
                with patch('os.fsync', side_effect=failure('synthetic output')):
                    with self.assertRaises(failure): module.crawl_details_for_wg('RAN1', workers=1)
                self.assertEqual(output.read_bytes(), b'previous corrupt bytes')
                self.assertFalse(list(output.parent.glob('.*.tmp')))
                self.assertTrue(module.crawl_details_for_wg('RAN1', workers=1))
                saved = json.loads(output.read_text())
                self.assertEqual((saved['fetch_status'], saved['body_plain']), ('ok', 'Synthetic body'))
                with patch.object(module, 'fetch_with_rate_limit') as blocked:
                    self.assertTrue(module.crawl_details_for_wg('RAN1', workers=1))
                    blocked.assert_not_called()
            output.write_text(json.dumps({**saved, 'msg_id': 'foreign'}))
            self.assertTrue(module.crawl_details_for_wg('RAN1', workers=1))
            self.assertEqual(json.loads(output.read_text())['msg_id'], record['msg_id'])
            for status in (None, [], True, 'unknown'):
                output.write_text(json.dumps({**saved, 'fetch_status': status}))
                self.assertTrue(module.crawl_details_for_wg('RAN1', workers=1))
                self.assertEqual(json.loads(output.read_text())['fetch_status'], 'ok')

    def test_detail_login_response_is_retryable_failure(self):
        module = self.modules['03_crawl_message_detail']
        record, fetch = self.detail_fixture()
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                patch.object(sys, 'argv', ['detail', '--wg', 'RAN1', '--workers', '1', '--retry-failed']), \
                contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            (root / 'message_index.jsonl').write_text(json.dumps(record) + '\n')
            with patch.object(module, 'fetch_with_rate_limit', return_value=(b'<html><body>Login required</body></html>', 'utf-8')):
                self.assertEqual(module.main(), 1)
            output = root / 'messages/2601A/synthetic.2601A.json'
            self.assertEqual(json.loads(output.read_text())['fetch_status'], 'detail_failed')
            with patch.object(module, 'fetch_with_rate_limit', side_effect=fetch):
                self.assertEqual(module.main(), 0)
            self.assertEqual(json.loads(output.read_text())['fetch_status'], 'ok')

    def test_detail_foreign_part_and_symlink_preserve_local_bytes(self):
        module = self.modules['03_crawl_message_detail']
        record, fetch = self.detail_fixture()
        foreign = fetch(record['detail_url'])[0].replace(b'/scripts/wa.exe?A3=fixture', b'https://other.invalid/?A3=fixture')
        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            output = root / 'messages/2601A/synthetic.2601A.json'
            output.parent.mkdir(parents=True)
            output.write_bytes(b'prior bytes')
            with patch.object(module, 'fetch_with_rate_limit', return_value=(foreign, 'utf-8')) as transport:
                with self.assertRaises(ValueError): module.process_message(record, root / 'messages')
                self.assertEqual(transport.call_count, 1)
            self.assertEqual(output.read_bytes(), b'prior bytes')
            output.unlink()
            victim = root / 'local-original.txt'
            victim.write_bytes(b'local original bytes')
            output.symlink_to(victim)
            with patch.object(module, 'fetch_with_rate_limit') as transport:
                with self.assertRaises(ValueError): module.process_message(record, root / 'messages')
                transport.assert_not_called()
            self.assertEqual(victim.read_bytes(), b'local original bytes')

    def test_detail_html_fallback_preserves_table_cells_rows_and_inline_text(self):
        module = self.modules['03_crawl_message_detail']
        html = ('<body>Before<table><caption>Measurements</caption>'
                '<tr><th>Case</th><th>Value</th></tr>'
                '<tr><td><b>1</b></td><td>2</td></tr>'
                '<tr><td>3</td><td><span>4</span> units</td></tr>'
                '</table>After</body>')
        rendered = module.decode_body(html.encode(), 'utf-8')
        self.assertEqual([line for line in rendered.splitlines() if line],
                         ['Before', 'Measurements', 'Case\tValue', '1\t2', '3\t4 units', 'After'])
        self.assertNotIn('12', rendered)
        self.assertEqual(module.decode_body(b'<body>pre <b>bold</b> text</body>', 'utf-8'),
                         'pre bold text')

    def test_detail_pre_body_priority_and_empty_body_are_unchanged(self):
        module = self.modules['03_crawl_message_detail']
        text = 'left\tright\n  next line'
        html = '<body><pre>' + text + '</pre><table><tr><td>Ignored</td></tr></table></body>'
        self.assertEqual(module.decode_body(html.encode(), 'utf-8'), text)
        self.assertIsNone(module.decode_body(None, 'utf-8'))
        for html in (b'', b'<body></body>', b'<body><pre></pre></body>'):
            with self.subTest(html=html):
                self.assertEqual(module.decode_body(html, 'utf-8'), '')
        parts = [{'mime_type': 'text/html', 'url': 'html-body'},
                 {'mime_type': 'text/plain', 'url': 'plain-body'}]
        self.assertEqual(module.select_body_url(parts, 'iframe-body'), ('plain-body', 'text/plain'))

    def test_detail_codec_and_no_body_observation_contract(self):
        module = self.modules['03_crawl_message_detail']
        record, fetch = self.detail_fixture()
        for charset, codec, text in (('utf-8', 'utf-8', '합성 본문'), ('gb2312', 'gb18030', '中文正文')):
            self.assertEqual(module.decode_body(('<pre>' + text + '</pre>').encode(codec), charset), text)
        sender = '中文 Sender'
        html = f'<table><tr><td><b>From:</b></td><td>{sender}</td></tr></table>'.encode()
        self.assertEqual(module.parse_detail_page(html, record['detail_url'], hints={'sender_raw': sender})['sender_raw'], sender)
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'source_path', return_value=Path(td)), \
                contextlib.redirect_stdout(io.StringIO()):
            root = Path(td)
            (root / 'message_index.jsonl').write_text(json.dumps(record) + '\n')
            with patch.object(module, 'fetch_with_rate_limit', return_value=(html, 'utf-8')):
                self.assertTrue(module.crawl_details_for_wg('RAN1', workers=1))
            saved = json.loads((root / 'messages/2601A/synthetic.2601A.json').read_text())
            self.assertEqual(saved['fetch_status'], 'no_body_url')
            with patch.object(module, 'fetch_with_rate_limit') as transport:
                self.assertTrue(module.crawl_details_for_wg('RAN1', workers=1, retry_failed=True))
                transport.assert_not_called()

    def test_invalid_cli_bounds_stop_before_source_or_network_access(self):
        cases = {
            "02_crawl_messages": [("--limit", "0"), ("--limit", "-1"), ("--workers", "0"),
                                  ("--start-archive", "not-a-code"), ("--start-archive", "2613A")],
            "02b_refresh_message_index": [("--recent", "0"), ("--recent", "-1"), ("--workers", "0"),
                                         ("--timeout", "0"), ("--codes", ""), ("--codes", ","),
                                         ("--codes", "2601A,"), ("--codes", "2613A"),
                                         ("--codes", "2601A", "--recent", "1")],
            "03_crawl_message_detail": [("--limit", "0"), ("--limit", "-1"), ("--workers", "0")],
            "06_strip_quotes": [("--limit", "0"), ("--limit", "-1")],
            "07_download_attachments": [("--limit", "0"), ("--limit", "-1"), ("--workers", "0")],
        }
        for name, arguments_list in cases.items():
            module = self.modules[name]
            for arguments in arguments_list:
                with self.subTest(module=name, arguments=arguments), patch.object(sys, "argv", [name, *arguments]), \
                        patch.object(module, "source_path") as source, patch("requests.get") as fetch, \
                        contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as raised:
                        module.main()
                    self.assertEqual(raised.exception.code, 2)
                    source.assert_not_called()
                    fetch.assert_not_called()

    def test_invalid_programmatic_bounds_stop_before_source_access(self):
        calls = [
            ("02_crawl_messages", "crawl_messages_for_wg", {"limit": 0}),
            ("02_crawl_messages", "crawl_messages_for_wg", {"workers": 0}),
            ("03_crawl_message_detail", "crawl_details_for_wg", {"limit": 0}),
            ("03_crawl_message_detail", "crawl_details_for_wg", {"workers": 0}),
            ("02b_refresh_message_index", "refresh_wg", {"recent": 0}),
            ("02b_refresh_message_index", "refresh_wg", {"only_codes": []}),
            ("02b_refresh_message_index", "refresh_wg", {"timeout": 0}),
            ("02b_refresh_message_index", "refresh_wg", {"only_codes": ["2601A"], "recent": 1}),
            ("06_strip_quotes", "process_wg", {"limit": 0}),
            ("07_download_attachments", "process_wg", {"limit": 0}),
            ("07_download_attachments", "process_wg", {"workers": 0}),
        ]
        for name, function, arguments in calls:
            module = self.modules[name]
            with self.subTest(function=function, arguments=arguments), patch.object(module, "source_path") as source:
                with self.assertRaises(ValueError):
                    getattr(module, function)("RAN1", **arguments)
                source.assert_not_called()

    def test_single_archive_scope_and_unknown_code_preserve_existing_index(self):
        module = self.modules["02b_refresh_message_index"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archives = [{"archive_code": code, "url": "https://example.invalid/" + code}
                        for code in ("2601A", "2601B")]
            (root / "archives.jsonl").write_text("".join(json.dumps(a) + "\n" for a in archives))
            index = root / "message_index.jsonl"
            index.write_text(json.dumps(dict(archive_code='2601A', msg_id='existing')) + '\n')
            original = index.read_bytes()
            with patch.object(module, "source_path", return_value=root), \
                    patch.object(module, "fetch_a1", return_value="synthetic page") as fetch, \
                    patch.object(module, "parse_messages", return_value=[]), contextlib.redirect_stdout(io.StringIO()):
                result = module.refresh_wg("RAN1", only_codes=["2601B"], workers=1)
                self.assertTrue(result["ok"])
                fetch.assert_called_once_with(archives[1]["url"], timeout=60)
                fetch.reset_mock()
                self.assertFalse(module.refresh_wg("RAN1", only_codes=["2601C"])["ok"])
                fetch.assert_not_called()
                self.assertEqual(index.read_bytes(), original)

    def test_valid_partition_codes_and_calendar_months(self):
        from common import is_nr_archive_code, parse_archive_code
        self.assertEqual(parse_archive_code("2601a_2"), "2601A_2")
        self.assertTrue(is_nr_archive_code("2601A_2"))
        for code in ("2600A", "2613A", "2601F", "2601A/../x"):
            self.assertFalse(is_nr_archive_code(code))

    def index_page(self, wg="RAN1", href=None, table_id=True, empty=False):
        name = self.modules["02_crawl_messages"].WG_LIST_NAMES[wg]
        attributes = f'id="{name}-a1-table"' if table_id else 'class="width-100"'
        href = href or f"/scripts/wa.exe?A2={name};synthetic.2601A&S="
        row = "" if empty else f'<tr><td><a href="{href}">Synthetic subject</a></td><td>Sender</td><td>Date</td></tr>'
        return f"<table {attributes}>{row}</table>"

    def test_index_parser_accepts_only_the_selected_list_and_real_empty_tables(self):
        module = self.modules["02_crawl_messages"]
        for wg in module.WG_LIST_NAMES:
            url = "https://list.etsi.org/scripts/wa.exe?A1=2601A"
            for identified in (False, True):
                rows = module.parse_messages(self.index_page(wg, table_id=identified), wg, "2601A", url)
                self.assertEqual(rows[0]["msg_id"], "synthetic.2601A")
                self.assertEqual(rows[0]["wg"], wg)
            self.assertEqual(module.parse_messages(self.index_page(wg, empty=True), wg, "2601A", url), [])
        for body in ("<html>Login required</html>", self.index_page(empty=True, table_id=False),
                     self.index_page(href="https://other.invalid/?A2=3GPP_TSG_RAN_WG1;synthetic"),
                     self.index_page(href="/scripts/wa.exe?A2=3GPP_TSG_RAN_WG2;synthetic"),
                     self.index_page(href="/scripts/wa.exe?A2=3GPP_TSG_RAN_WG1;")):
            with self.subTest(body=body), self.assertRaises(ValueError):
                module.parse_messages(body, "RAN1", "2601A", url)

    def test_index_error_page_fails_initial_and_incremental_collection(self):
        initial = self.modules["02_crawl_messages"]
        refresh = self.modules["02b_refresh_message_index"]
        record = {"archive_code": "2601A", "url": "https://list.etsi.org/scripts/wa.exe?A1=2601A"}
        with patch.object(initial, "fetch_with_rate_limit", return_value="<html>Login</html>"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(initial.crawl_archive(record, "RAN1"), ("2601A", None))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "archives.jsonl").write_text(json.dumps(record) + "\n")
            index = root / "message_index.jsonl"
            original = (json.dumps(dict(archive_code='2601A', msg_id='existing')) + '\n').encode()
            index.write_bytes(original)
            with patch.object(refresh, "source_path", return_value=root), \
                    patch.object(refresh, "fetch_a1", return_value="<html>Login</html>"), contextlib.redirect_stdout(io.StringIO()):
                self.assertFalse(refresh.refresh_wg("RAN1", only_codes=["2601A"], workers=1)["ok"])
            self.assertEqual(index.read_bytes(), original)

    def test_archive_sort_keys_validate_month_week_and_keep_existing_order(self):
        key = self.modules["02_crawl_messages"].archive_code_to_sortkey
        self.assertEqual(key("1604A"), 20160400)
        self.assertLess(key("1604B"), key("1605A"))
        self.assertEqual(key("2601A_2"), key("2601A"))
        for invalid in (None, "", "2613A", "2600A", "2601F", "2601A/elsewhere"):
            self.assertEqual(key(invalid), 0)

    def test_index_resume_repairs_partial_archives_and_survives_interruption(self):
        module = self.modules['02_crawl_messages']
        record = dict(archive_code='2601A', url='https://list.etsi.org/scripts/wa.exe?A1=2601A')
        page = self.index_page()
        second_row = page[page.index('>') + 1:].replace('synthetic.2601A', 'second.2601A')
        page = page.replace('</table>', second_row)
        first = module.parse_messages(page, 'RAN1', '2601A', record['url'])[0]
        for failure in (None, 'receipt', 'interrupt'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                (root / 'archives.jsonl').write_text(json.dumps(record) + '\n')
                index = root / 'message_index.jsonl'
                index.write_text(json.dumps(first, ensure_ascii=False))
                before = index.read_bytes()
                receipt = root / 'logs/02_completed_archives.json'
                with (patch.object(module, 'source_path', return_value=root),
                      patch.object(module, 'log_path', return_value=root / 'logs'),
                      patch.object(module, 'fetch_with_rate_limit', return_value=page) as fetch,
                      contextlib.redirect_stdout(io.StringIO())):
                    def run():
                        return module.crawl_messages_for_wg('RAN1', workers=1, all_archives=True)
                    if failure == 'receipt':
                        with patch.object(module, 'write_json_atomic', side_effect=OSError('receipt')):
                            with self.assertRaises(OSError):
                                run()
                        self.assertFalse(receipt.exists())
                        self.assertEqual(run(), (0, True))
                    elif failure == 'interrupt':
                        with patch.object(module.os, 'fsync', side_effect=KeyboardInterrupt):
                            with self.assertRaises(KeyboardInterrupt):
                                run()
                        self.assertEqual(index.read_bytes(), before)
                        self.assertFalse(receipt.exists())
                        self.assertEqual(run(), (1, True))
                    else:
                        self.assertEqual(run(), (1, True))
                    self.assertTrue(index.read_bytes().startswith(before + b'\n'))
                    self.assertEqual(len(module.index_identities(index)['2601A']), 2)
                    self.assertEqual(json.loads(receipt.read_text())['archives']['2601A']['messages'], 2)
                    fetch.reset_mock()
                    complete = index.read_bytes()
                    self.assertEqual(run(), (0, True))
                    fetch.assert_not_called()
                    self.assertEqual(index.read_bytes(), complete)

    def test_empty_archive_receipt_and_malformed_index_preservation(self):
        module = self.modules['02_crawl_messages']
        record = dict(archive_code='2601A', url='https://list.etsi.org/scripts/wa.exe?A1=2601A')
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / 'archives.jsonl').write_text(json.dumps(record) + '\n')
            index = root / 'message_index.jsonl'
            with (patch.object(module, 'source_path', return_value=root),
                  patch.object(module, 'log_path', return_value=root / 'logs'),
                  patch.object(module, 'fetch_with_rate_limit', return_value=self.index_page(empty=True)) as fetch,
                  contextlib.redirect_stdout(io.StringIO())):
                self.assertEqual(module.crawl_messages_for_wg('RAN1', workers=1), (0, True))
                fetch.reset_mock()
                self.assertEqual(module.crawl_messages_for_wg('RAN1', workers=1), (0, True))
                fetch.assert_not_called()
                index.write_bytes(b'{broken JSON\n')
                with self.assertRaises(ValueError):
                    module.crawl_messages_for_wg('RAN1', workers=1)
                self.assertEqual(index.read_bytes(), b'{broken JSON\n')
                fetch.assert_not_called()

    def test_bad_attachment_input_preserves_previous_outputs_and_never_fetches(self):
        module = self.modules["07_download_attachments"]
        bad_records = ["{broken", "[]", '{"parts": null}', '{"parts": [1]}',
                       '{"parts": [{"url": 5}]}', '{"archive_code": "../../escape"}',
                       '{"msg_id": ".."}']
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, logs = root / "source", root / "logs"
            messages = source / "messages" / "2601A"
            messages.mkdir(parents=True)
            logs.mkdir()
            (logs / "07_failed_attachments.jsonl").write_text("previous failed attachment receipt\n")
            (logs / "07_download_attachments.json").write_text("previous stats bytes\n")
            # A valid download is discovered before the bad record. Preflight
            # must finish before any queued attachment starts downloading.
            (messages / "a-valid.json").write_text(json.dumps({
                "msg_id": "valid", "archive_code": "2601A",
                "parts": [{"mime_type": "example.zip", "url": "https://list.etsi.org/scripts/wa.exe?A3=synthetic"}]}))
            bad = messages / "z-bad.json"
            with patch.object(module, "source_path", return_value=source), \
                    patch.object(module, "log_path", return_value=logs), \
                    patch.object(module, "download_one") as fetch, contextlib.redirect_stdout(io.StringIO()):
                for record in bad_records:
                    bad.write_text(record)
                    before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
                    self.assertFalse(module.process_wg("RAN1", workers=1))
                    self.assertEqual({p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}, before)
                    fetch.assert_not_called()
                bad.write_text('{"parts": []}')
                before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
                native_read = Path.read_text
                def unreadable(path, *args, **kwargs):
                    if path == bad:
                        raise OSError("synthetic unreadable message")
                    return native_read(path, *args, **kwargs)
                with patch.object(Path, "read_text", unreadable):
                    self.assertFalse(module.process_wg("RAN1", workers=1))
                self.assertEqual({p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}, before)
                fetch.assert_not_called()


class ThreadBuildPreservationTests(unittest.TestCase):
    """A partial source read cannot replace the derived thread generation."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.raw = self.root / "source"
        self.derived = self.root / "derived"
        self.logs = self.root / "logs"
        for directory in (self.raw / "messages", self.derived / "messages",
                          self.derived / "threads", self.logs):
            directory.mkdir(parents=True)
        self.good = self.derived / "messages" / "good.json"
        self.bad = self.derived / "messages" / "bad.json"
        message = {"msg_id": "good", "subject": "Synthetic thread",
                   "date_str": "Mon, 02 Nov 2026 09:00:00 +0900",
                   "sender_raw": "Synthetic", "body_original": "Source body"}
        self.good.write_text(json.dumps(message))
        self.bad.write_text("{invalid JSON")
        for name in ("good.json", "bad.json"):
            (self.raw / "messages" / name).write_text("original source bytes")
        (self.derived / "threads" / "prior.json").write_text(json.dumps(dict(thread_key='Prior thread', messages=[])))
        (self.logs / "08_build_threads.json").write_text("previous receipt bytes")
        (self.root / "threads.jsonl").write_text("previous canonical index bytes")
        (self.root / "manifest.json").write_text("previous mapping bytes")
        spec = importlib.util.spec_from_file_location("email_thread_build", HERE / "08_build_threads.py")
        self.builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.builder)
        for name, value in (("source_path", self.raw), ("derived_path", self.derived),
                            ("log_path", self.logs)):
            patcher = patch.object(self.builder, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file()}

    def invoke(self):
        with patch.object(sys, 'argv', ['threads', '--wg', 'RAN1']), contextlib.redirect_stdout(io.StringIO()):
            return self.builder.main() == 0

    def test_malformed_message_preserves_every_existing_output_byte(self):
        before = self.snapshot()
        self.assertFalse(self.invoke())
        self.assertEqual(self.snapshot(), before)

    def test_unreadable_message_preserves_every_existing_output_byte(self):
        self.bad.write_text(self.good.read_text())
        before = self.snapshot()
        read_text = Path.read_text

        def fail_bad(path, *args, **kwargs):
            if path == self.bad:
                raise OSError("synthetic unreadable input")
            return read_text(path, *args, **kwargs)

        with patch.object(Path, "read_text", fail_bad):
            self.assertFalse(self.invoke())
        self.assertEqual(self.snapshot(), before)

    def test_empty_or_malformed_thread_inputs_preserve_generation_and_receipt(self):
        self.bad.unlink()
        saved = self.good.read_bytes()
        self.good.unlink()
        before = self.snapshot()
        self.assertFalse(self.invoke())
        self.assertEqual(self.snapshot(), before)
        valid = json.loads(saved)
        for value in ([], None, 3, {**valid, 'subject': []}, {**valid, 'body_original': 3},
                      {**valid, 'msg_id': None}, {**valid, 'sender_raw': {}}, {**valid, 'wg': 'RAN2'}):
            self.good.write_text(json.dumps(value))
            before = self.snapshot()
            self.assertFalse(self.invoke())
            self.assertEqual(self.snapshot(), before)
        self.good.write_bytes(saved)
        raw_good = self.raw / 'messages/good.json'
        raw_before = raw_good.read_bytes()
        raw_good.unlink()
        before = self.snapshot()
        self.assertFalse(self.invoke())
        self.assertEqual(self.snapshot(), before)
        raw_good.write_bytes(raw_before)
        self.bad.write_bytes(saved)
        before = self.snapshot()
        self.assertFalse(self.invoke())
        self.assertEqual(self.snapshot(), before)

    def test_thread_publication_rolls_back_partial_install_and_retry_preserves_user_files(self):
        self.bad.unlink()
        previous = self.derived / 'threads/prior.json'
        previous.write_text(json.dumps(dict(thread_key='Prior thread', messages=[])))
        note = self.derived / 'threads/user-notes.json'
        note.write_text(json.dumps(dict(notes='preserve user annotation')))
        linked = self.derived / 'threads/attachment-links'
        linked.mkdir()
        (linked / 'attachment.txt').write_bytes(b'attachment link fixture')
        import atomic_io
        native_replace = atomic_io.os.replace
        for failure in (OSError, KeyboardInterrupt):
            before = self.snapshot()
            failed = False
            def fail_receipt(source, target):
                nonlocal failed
                if Path(target) == self.logs / '08_build_threads.json' and not failed:
                    failed = True
                    raise failure('synthetic final receipt install')
                return native_replace(source, target)
            with patch.object(atomic_io.os, 'replace', fail_receipt):
                with self.assertRaises(failure): self.invoke()
            self.assertTrue(failed)
            self.assertEqual(self.snapshot(), before)
            self.assertFalse(list(self.derived.glob('.threads-*')))
        self.assertTrue(self.invoke())
        self.assertFalse(previous.exists())
        self.assertEqual(json.loads(note.read_text()), dict(notes='preserve user annotation'))
        self.assertEqual((linked / 'attachment.txt').read_bytes(), b'attachment link fixture')
        self.assertTrue(self.invoke())

    def test_thread_verifier_rejects_wrong_content_and_damaged_outputs_then_recovers(self):
        self.bad.unlink()
        (self.derived / 'threads/prior.json').unlink()
        self.assertTrue(self.invoke())
        path = next((self.derived / 'threads').glob('*.json'))
        def verify():
            with contextlib.redirect_stdout(io.StringIO()):
                return self.builder.build_threads_for_wg('RAN1', verify=True)
        self.assertTrue(verify())
        original = path.read_bytes()
        for field, value in (('wg', 'RAN2'), ('total_messages', True), ('messages', [])):
            obj = json.loads(original)
            obj[field] = value
            path.write_text(json.dumps(obj))
            self.assertFalse(verify())
        for payload in ('[]', '{broken'):
            path.write_text(payload)
            self.assertFalse(verify())
        obj = json.loads(original)
        obj['messages'][0]['body_original'] = 'Foreign synthetic body'
        path.write_text(json.dumps(obj))
        self.assertFalse(verify())
        path.write_bytes(original)
        self.assertTrue(verify())
        with patch.object(sys, 'argv', ['threads', '--wg', 'RAN1', '--verify']), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.builder.main(), 0)

    def test_thread_staging_failure_and_double_fault_keep_recovery_bytes(self):
        self.bad.unlink()
        import atomic_io
        for failure in (OSError, KeyboardInterrupt):
            before = self.snapshot()
            with patch.object(atomic_io.os, 'fsync', side_effect=failure('synthetic staging')):
                with self.assertRaises(failure): self.invoke()
            self.assertEqual(self.snapshot(), before)
            self.assertFalse(list(self.derived.glob('.threads-*')))
        previous = self.derived / 'threads/prior.json'
        previous_bytes = previous.read_bytes()
        receipt = self.logs / '08_build_threads.json'
        receipt_bytes = receipt.read_bytes()
        native_replace = atomic_io.os.replace
        failed = False
        def fail_install_and_restore(source, target):
            nonlocal failed
            if Path(target) == receipt and not failed:
                failed = True
                raise OSError('synthetic receipt install')
            if failed and Path(target) == previous:
                raise OSError('synthetic previous-thread rollback')
            return native_replace(source, target)
        with patch.object(atomic_io.os, 'replace', fail_install_and_restore):
            with self.assertRaisesRegex(RuntimeError, '복구 실패'):
                self.invoke()
        recovery = list(self.derived.glob('.threads-*'))
        self.assertEqual(len(recovery), 1)
        backups = [p for p in recovery[0].glob('previous-*') if p.read_bytes() == previous_bytes]
        self.assertEqual(len(backups), 1)
        self.assertEqual(receipt.read_bytes(), receipt_bytes)
        native_replace(backups[0], previous)
        import shutil
        shutil.rmtree(recovery[0])
        self.assertTrue(self.invoke())

    def test_thread_dates_rounds_participants_and_spec_refs_use_current_messages(self):
        self.bad.unlink()
        self.good.unlink()
        for identity, date, round_num in (
                ('b', 'Mon, 02 Nov 2026 01:00:00 +0000', 2),
                ('a', 'Mon, 02 Nov 2026 10:00:00 +0900', 1),
                ('c', 'Mon, 02 Nov 2026 02:00:00 +0000', 3),
                ('d', 'unknown synthetic date', 4)):
            message = dict(msg_id=identity, subject=f'Re: [Fixture] TS 38.331 change ROUND {round_num}',
                           date_str=date, sender_raw='Synthetic sender', body_original='Synthetic body')
            (self.derived / 'messages' / (identity + '.json')).write_text(json.dumps(message))
            (self.raw / 'messages' / (identity + '.json')).write_bytes(b'raw counterpart')
        self.assertTrue(self.invoke())
        paths = list((self.derived / 'threads').glob('*.json'))
        self.assertEqual(len(paths), 1)
        thread = json.loads(paths[0].read_text())
        self.assertEqual([m['msg_id'] for m in thread['messages']], ['a', 'b', 'c', 'd'])
        self.assertEqual([m['round_num'] for m in thread['messages']], [1, 2, 3, 4])
        self.assertEqual(thread['earliest_date'], '2026-11-02T10:00:00+09:00')
        self.assertEqual(thread['latest_date'], '2026-11-02T02:00:00+00:00')
        self.assertEqual(thread['participants'], ['Synthetic sender'])
        self.assertEqual(thread['spec_refs'], ['38.331'])
        self.assertEqual(thread['bracket_ids'], ['Fixture'])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(self.builder.build_threads_for_wg('RAN1', verify=True))

    def test_complete_input_rebuilds_threads_and_removes_stale_generation(self):
        self.bad.unlink()
        source_before = {p: p.read_bytes() for p in self.raw.rglob("*.json")}
        self.assertTrue(self.invoke())
        threads = list((self.derived / "threads").glob("*.json"))
        self.assertEqual(len(threads), 1)
        self.assertEqual(json.loads(threads[0].read_text())["messages"][0]["msg_id"], "good")
        self.assertFalse((self.derived / "threads" / "prior.json").exists())
        self.assertEqual({p: p.read_bytes() for p in source_before}, source_before)
        self.assertEqual((self.root / "threads.jsonl").read_text(), "previous canonical index bytes")


class ThreadAttachmentPublicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.derived, self.raw, self.logs = (self.root / name for name in ('derived', 'raw', 'logs'))
        self.threads = self.derived / 'threads'
        self.threads.mkdir(parents=True)
        self.logs.mkdir()
        self.receipt = self.logs / '09_link_attachments.json'
        self.receipt.write_bytes(b'previous receipt')
        self.stem = 'topic_0123456789ab'
        self.thread = self.threads / (self.stem + '.json')
        self.message = dict(msg_id='synthetic', archive_code='2601A', body_original='[cid:chart.png]')
        self.thread.write_text(json.dumps(dict(wg='RAN1', thread_key='topic', messages=[self.message])))
        self.attachments = self.raw / 'attachments/2601A/synthetic'
        self.attachments.mkdir(parents=True)
        (self.attachments / 'report.zip').write_bytes(b'opaque document fixture')
        (self.attachments / 'chart.png').write_bytes(b'c' * 2048)
        (self.attachments / 'image001.png').write_bytes(b'i' * 6000)
        spec = importlib.util.spec_from_file_location('email_thread_links', HERE / '09_link_thread_attachments.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        for name, value in (('source_path', self.raw), ('derived_path', self.derived), ('log_path', self.logs)):
            patcher = patch.object(self.module, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def invoke(self):
        with patch.object(sys, 'argv', ['links', '--wg', 'RAN1']), contextlib.redirect_stdout(io.StringIO()):
            return self.module.main()

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): ('link', __import__('os').readlink(p)) if p.is_symlink()
                else ('file', p.read_bytes()) for p in self.root.rglob('*') if p.is_symlink() or p.is_file()}

    def test_empty_or_malformed_threads_fail_before_any_link_cleanup(self):
        leftover = self.threads / 'previous_0123456789ab'
        leftover.mkdir()
        (leftover / 'synthetic__report.zip').symlink_to(self.attachments / 'report.zip')
        valid = self.thread.read_bytes()
        self.thread.unlink()
        before = self.snapshot()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.snapshot(), before)
        for value in ([], dict(wg='RAN2', thread_key='topic', messages=[self.message]),
                      dict(wg='RAN1', thread_key='topic', messages=[]),
                      dict(wg='RAN1', thread_key='topic', messages=[{**self.message, 'msg_id': '../unsafe'}])):
            self.thread.write_text(json.dumps(value))
            before = self.snapshot()
            self.assertEqual(self.invoke(), 1)
            self.assertEqual(self.snapshot(), before)
        self.thread.write_bytes(valid)
        self.assertEqual(self.invoke(), 0)

    def test_meaningful_links_and_stale_owned_cleanup_preserve_user_paths(self):
        note = self.threads / 'user-notes.json'
        note.write_text(json.dumps(dict(notes='user annotation')))
        user_dir = self.threads / 'user-links'
        user_dir.mkdir()
        user_link = user_dir / 'reference'
        user_link.symlink_to(self.attachments / 'report.zip')
        stale_dir = self.threads / 'stale_0123456789ab'
        stale_dir.mkdir()
        stale = stale_dir / 'synthetic__report.zip'
        stale.symlink_to(self.attachments / 'report.zip')
        (stale_dir / 'notes.txt').write_bytes(b'user notes')
        self.assertEqual(self.invoke(), 0)
        links = self.threads / self.stem
        self.assertEqual({p.name for p in links.iterdir()}, {'synthetic__report.zip', 'synthetic__chart.png'})
        self.assertTrue(user_link.is_symlink())
        self.assertFalse(stale.is_symlink())
        self.assertEqual((stale_dir / 'notes.txt').read_bytes(), b'user notes')
        self.assertEqual(json.loads(note.read_text()), dict(notes='user annotation'))
        before = self.snapshot()
        self.assertEqual(self.invoke(), 0)
        self.assertEqual({k: v for k, v in self.snapshot().items() if k != 'logs/09_link_attachments.json'},
                         {k: v for k, v in before.items() if k != 'logs/09_link_attachments.json'})

    def test_real_file_collision_and_symlink_directory_fail_without_mutation(self):
        out = self.threads / self.stem
        out.mkdir()
        target = out / 'synthetic__report.zip'
        target.write_bytes(b'user output file')
        before = self.snapshot()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.snapshot(), before)
        target.unlink()
        out.rmdir()
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'user.txt').write_bytes(b'preserve outside')
        out.symlink_to(outside, target_is_directory=True)
        before = self.snapshot()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.snapshot(), before)

    def test_receipt_failure_restores_links_and_retries_without_touching_sources(self):
        out = self.threads / self.stem
        out.mkdir()
        old = out / 'synthetic__report.zip'
        old.symlink_to('old-layout/report.zip')
        import atomic_io
        native_replace = atomic_io.os.replace
        for operation in ('fsync', 'replace'):
            for failure in (OSError, KeyboardInterrupt):
                before = self.snapshot()
                failed = False
                def fail_receipt(source, target):
                    nonlocal failed
                    if Path(target) == self.receipt and not failed:
                        failed = True
                        raise failure('synthetic receipt install')
                    return native_replace(source, target)
                with patch.object(atomic_io.os, operation,
                                  side_effect=failure('synthetic fsync') if operation == 'fsync' else fail_receipt):
                    if failure is KeyboardInterrupt:
                        with self.assertRaises(failure): self.invoke()
                    else:
                        self.assertEqual(self.invoke(), 1)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(list(self.derived.glob('.links-*')))
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(old.resolve(), self.attachments / 'report.zip')
        self.assertEqual(self.invoke(), 0)

    def test_signature_policy_and_unreadable_image_preserve_existing_generation(self):
        import hashlib
        chart = self.attachments / 'chart.png'
        hashes = self.derived / 'sig_hashes.json'
        hashes.write_text(json.dumps([hashlib.md5(chart.read_bytes()).hexdigest()]))
        self.assertEqual(self.invoke(), 0)
        out = self.threads / self.stem
        self.assertEqual({p.name for p in out.iterdir()}, {'synthetic__report.zip'})
        hashes.write_text('[]')
        self.assertEqual(self.invoke(), 0)
        self.assertTrue((out / 'synthetic__chart.png').is_symlink())
        for invalid in ('{}', 'null', '[3]', '["bad"]', '{broken'):
            hashes.write_text(invalid)
            before = self.snapshot()
            self.assertEqual(self.invoke(), 1)
            self.assertEqual(self.snapshot(), before)
        hashes.write_text(json.dumps(['0' * 32]))
        before = self.snapshot()
        native_read = Path.read_bytes
        def unreadable(path):
            if path == chart: raise OSError('synthetic unreadable signature candidate')
            return native_read(path)
        with patch.object(Path, 'read_bytes', unreadable):
            self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.invoke(), 0)

    def test_late_malformed_input_and_link_name_ambiguity_do_not_partially_publish(self):
        late = self.threads / 'zzz_0123456789ab.json'
        late.write_text('{broken')
        before = self.snapshot()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.snapshot(), before)
        late.unlink()
        (self.attachments / 'nested__report.zip').write_bytes(b'first document')
        other = self.raw / 'attachments/2601A/synthetic__nested'
        other.mkdir()
        (other / 'report.zip').write_bytes(b'second document')
        thread = json.loads(self.thread.read_text())
        thread['messages'].append({**self.message, 'msg_id': 'synthetic__nested'})
        self.thread.write_text(json.dumps(thread))
        before = self.snapshot()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.snapshot(), before)

    def test_link_rollback_double_fault_keeps_previous_link_backup_and_retry(self):
        out = self.threads / self.stem
        out.mkdir()
        old = out / 'synthetic__report.zip'
        old.symlink_to('old-layout/report.zip')
        import atomic_io
        native_replace = atomic_io.os.replace
        failed = False
        def fail_install_and_restore(source, target):
            nonlocal failed
            if Path(target) == self.receipt and not failed:
                failed = True
                raise OSError('synthetic receipt install')
            if failed and Path(target) == old:
                raise OSError('synthetic rollback')
            return native_replace(source, target)
        with patch.object(atomic_io.os, 'replace', fail_install_and_restore):
            with self.assertRaisesRegex(RuntimeError, '백업 보존'): self.invoke()
        work, = self.derived.glob('.links-*')
        backups = [p for p in work.glob('previous-*') if p.is_symlink()]
        self.assertEqual(len(backups), 1)
        self.assertEqual(__import__('os').readlink(backups[0]), 'old-layout/report.zip')
        self.assertEqual(self.receipt.read_bytes(), b'previous receipt')
        native_replace(backups[0], old)
        __import__('shutil').rmtree(work)
        self.assertEqual(self.invoke(), 0)

    def test_actual_thread_builder_output_reaches_linker_and_preserves_user_json(self):
        spec = importlib.util.spec_from_file_location('connected_thread_builder', HERE / '08_build_threads.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        raw_messages = self.raw / 'messages'
        derived_messages = self.derived / 'messages'
        raw_messages.mkdir()
        derived_messages.mkdir()
        message = {**self.message, 'subject': '[Fixture] attachment topic', 'wg': 'RAN1'}
        for directory in (raw_messages, derived_messages):
            (directory / 'synthetic.json').write_text(json.dumps(message))
        user_json = self.threads / 'user-notes.json'
        user_json.write_text(json.dumps(dict(notes='keep annotation')))
        with patch.object(builder, 'source_path', return_value=self.raw), \
                patch.object(builder, 'derived_path', return_value=self.derived), \
                patch.object(builder, 'log_path', return_value=self.logs), \
                patch.object(sys, 'argv', ['threads', '--wg', 'RAN1']), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(builder.main(), 0)
        self.assertEqual(self.invoke(), 0)
        paths = [p for p in self.threads.iterdir() if p.is_dir()]
        self.assertEqual(len(paths), 1)
        self.assertEqual({p.name for p in paths[0].iterdir()}, {'synthetic__report.zip', 'synthetic__chart.png'})
        self.assertEqual(json.loads(user_json.read_text()), dict(notes='keep annotation'))
        self.assertEqual(self.invoke(), 0)

    def test_declared_attachment_filter_priority_and_size_boundaries(self):
        import hashlib
        cases = [('signature.p7s', 6000, True, False), ('multipart-part.zip', 6000, True, False),
                 ('ATT123.doc', 6000, True, False), ('document.pdf', 0, False, True),
                 ('R1-12345', 0, False, True), ('RP-12345', 0, False, True),
                 ('image01.png', 6000, False, False), ('image01.png', 6000, True, True),
                 ('a' * 32 + '.jpg', 6000, False, False), ('opaque.bin', 0, False, True),
                 ('unique.png', 1023, True, False), ('unique.png', 1024, True, True),
                 ('unique.png', 5119, False, False), ('unique.png', 5120, False, True)]
        for name, size, referenced, expected in cases:
            path = self.attachments / name
            path.write_bytes(b'x' * size)
            self.assertEqual(self.module.is_meaningful(path, {name.lower()} if referenced else set(), set()), expected)
        logo = self.attachments / 'logo.png'
        for size, expected in ((51199, False), (51200, True)):
            logo.write_bytes(b'l' * size)
            digest = hashlib.md5(logo.read_bytes()).hexdigest()
            self.assertEqual(self.module.is_meaningful(logo, {'logo.png'}, {digest}), expected)


class NormalizationPublicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.derived, self.output = self.root / 'derived', self.root / 'records'
        self.threads = self.derived / 'threads'
        self.threads.mkdir(parents=True)
        self.output.mkdir()
        for name in ('threads.jsonl', 'manifest.json', 'masking_missing_report.json'):
            (self.output / name).write_bytes(b'previous ' + name.encode())
        self.thread = self.threads / 'topic_0123456789ab.json'
        message = dict(index=0, msg_id='synthetic-a', archive_code='2601A', sender_raw='Synthetic Name',
                       subject='[RAN1#101] TS 38.101-1 topic', date_str='1 Oct synthetic',
                       date_parsed='2026-10-01T01:00:00+00:00', body_original='TS 38.101-1 discussion',
                       round_num=None, body_original_len=len('TS 38.101-1 discussion'))
        self.value = dict(wg='RAN1', thread_key='TS 38.101-1 topic', subject=message['subject'],
                          total_messages=2, earliest_date=message['date_parsed'], latest_date=message['date_parsed'],
                          participants=['Synthetic Name <[log in to unmask]>'], participant_count=1,
                          archive_codes=['2601A', '2601B'], bracket_ids=['RAN1#101'], spec_refs=['38.101-1'],
                          messages=[message, {**message, 'index': 1, 'msg_id': 'synthetic-b', 'archive_code': '2601B'}])
        self.thread.write_text(json.dumps(self.value))
        spec = importlib.util.spec_from_file_location('email_normalization', HERE / '10_normalize_threads.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        for name, value in (('WORKSPACE_ROOT', self.root), ('derived_path', self.derived), ('unit_path', self.output)):
            patcher = patch.object(self.module, name, value) if name == 'WORKSPACE_ROOT' else patch.object(self.module, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.catalog = patch.object(self.module, 'load_spec_catalog', return_value=(frozenset({'38.101-1', '38.331'}),
                                    dict(status='active', primary=dict(path='synthetic.xlsx'), supplements=[], numbers=2)))
        self.catalog.start()
        self.addCleanup(self.catalog.stop)

    def invoke(self):
        with patch.object(sys, 'argv', ['normalize', '--wg', 'RAN1']), contextlib.redirect_stdout(io.StringIO()):
            return self.module.main()

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def test_normalization_ignores_user_json_and_preserves_declared_records(self):
        note = self.threads / 'user-notes.json'
        note.write_text(json.dumps(dict(notes='preserve user annotation')))
        self.assertEqual(self.invoke(), 0)
        rows = [json.loads(line) for line in (self.output / 'threads.jsonl').read_text().splitlines()]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['wg'], 'RAN1')
        self.assertEqual(row['messages_in'], 2)
        self.assertEqual(row['total_messages'], 1)
        self.assertEqual(row['dedup_removed'], 1)
        self.assertEqual(row['messages'][0]['duplicate_archive_codes'], ['2601B'])
        self.assertEqual(row['meeting_anchors'], ['101'])
        self.assertEqual(row['spec_anchors'], ['38.101-1'])
        self.assertEqual(row['participant_keys'], ['synthetic name'])
        self.assertEqual(json.loads((self.output / 'manifest.json').read_text())['counts']['threads'], 1)
        self.assertEqual(json.loads((self.output / 'masking_missing_report.json').read_text())['email_masked_pct'], 100.0)
        before = self.snapshot()
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.snapshot(), before)

        self.value['participants'] = ['Synthetic Name <fixture@example.com>']
        self.thread.write_text(json.dumps(self.value))
        self.assertEqual(self.invoke(), 0)
        report = json.loads((self.output / 'masking_missing_report.json').read_text())
        self.assertEqual((report['email_plaintext_leaks'], report['email_masked_pct']), (1, 0.0))
        self.assertNotIn('100% masked', report['note'])

    def test_normalization_rejects_bad_source_identity_and_encoding_without_partial_output(self):
        saved = self.thread.read_bytes()
        for value in ([], None, {**self.value, 'wg': 'RAN2'}, {**self.value, 'total_messages': True},
                      {**self.value, 'messages': []}, {**self.value, 'participants': [3]},
                      {**self.value, 'total_messages': 1, 'messages': [{**self.value['messages'][0], 'body_original': []}]},
                      {**self.value, 'earliest_date': True},
                      {**self.value, 'latest_date': '9999-12-31T23:59:59-23:00'},
                      {**self.value, 'total_messages': 1, 'messages': [{**self.value['messages'][0], 'archive_code': '../unsafe'}]},
                      {**self.value, 'total_messages': 1, 'messages': [{**self.value['messages'][0], 'index': True}]},
                      {**self.value, 'messages': [self.value['messages'][0], {**self.value['messages'][1], 'msg_id': 'synthetic-a'}]}):
            self.thread.write_text(json.dumps(value))
            before = self.snapshot()
            self.assertEqual(self.invoke(), 1)
            self.assertEqual(self.snapshot(), before)
        self.thread.write_bytes(saved.replace(b'discussion', b'discussion\xff'))
        before = self.snapshot()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.snapshot(), before)
        self.thread.write_bytes(saved)
        self.assertEqual(self.invoke(), 0)

    def test_normalization_empty_and_late_bad_sources_preserve_outputs_and_user_tmp(self):
        user_tmp = self.output / 'threads.jsonl.tmp'
        user_tmp.write_bytes(b'user scratch must survive')
        late = self.threads / 'zzz_0123456789ab.json'
        late.write_text('{broken')
        before = self.snapshot()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.snapshot(), before)
        late.unlink()
        self.thread.unlink()
        before = self.snapshot()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.snapshot(), before)

    def test_normalization_report_install_and_fsync_failure_restore_generation_then_retry(self):
        import atomic_io
        native_replace = atomic_io.os.replace
        for operation in ('fsync', 'replace'):
            for failure in (OSError, KeyboardInterrupt):
                before = self.snapshot()
                failed = False
                def fail_final(source, target):
                    nonlocal failed
                    if Path(target) == self.output / 'masking_missing_report.json' and not failed:
                        failed = True
                        raise failure('synthetic last report install')
                    return native_replace(source, target)
                with patch.object(atomic_io.os, operation,
                                  side_effect=failure('synthetic normalization fsync') if operation == 'fsync' else fail_final):
                    if failure is KeyboardInterrupt:
                        with self.assertRaises(failure): self.invoke()
                    else:
                        self.assertEqual(self.invoke(), 1)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(list(self.output.glob('.normalize-*')))
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.invoke(), 0)

    def test_normalization_rollback_double_fault_keeps_generation_backup_for_recovery(self):
        import atomic_io
        native_replace = atomic_io.os.replace
        failed = False
        jsonl = self.output / 'threads.jsonl'
        previous = jsonl.read_bytes()
        def fail_install_and_restore(source, target):
            nonlocal failed
            if Path(target) == self.output / 'masking_missing_report.json' and not failed:
                failed = True
                raise OSError('synthetic last report install')
            if failed and Path(target) == jsonl:
                raise OSError('synthetic JSONL recovery failure')
            return native_replace(source, target)
        with patch.object(atomic_io.os, 'replace', fail_install_and_restore):
            with self.assertRaisesRegex(self.module.NormalizationRecoveryError, '백업 보존'): self.invoke()
        work, = self.output.glob('.normalize-*')
        self.assertEqual((work / 'previous-threads.jsonl').read_bytes(), previous)
        self.assertEqual((self.output / 'manifest.json').read_bytes(), b'previous manifest.json')
        self.assertEqual((self.output / 'masking_missing_report.json').read_bytes(), b'previous masking_missing_report.json')
        native_replace(work / 'previous-threads.jsonl', jsonl)
        __import__('shutil').rmtree(work)
        self.assertEqual(self.invoke(), 0)

    def test_actual_builder_and_linker_output_reaches_normalized_records(self):
        raw, logs = self.root / 'raw', self.root / 'logs'
        logs.mkdir()
        message = {**self.value['messages'][0], 'wg': 'RAN1'}
        for directory in (raw / 'messages', self.derived / 'messages'):
            directory.mkdir(parents=True)
            (directory / 'synthetic.json').write_text(json.dumps(message))
        attachment = raw / 'attachments/2601A/synthetic-a/document.pdf'
        attachment.parent.mkdir(parents=True)
        attachment.write_bytes(b'synthetic opaque document')
        user_note = self.threads / 'user-notes.json'
        user_note.write_text(json.dumps(dict(notes='preserve through all stages')))
        for filename in ('08_build_threads.py', '09_link_thread_attachments.py'):
            spec = importlib.util.spec_from_file_location('connected_' + filename[:2], HERE / filename)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            with patch.object(module, 'source_path', return_value=raw), \
                    patch.object(module, 'derived_path', return_value=self.derived), \
                    patch.object(module, 'log_path', return_value=logs), \
                    patch.object(sys, 'argv', [filename, '--wg', 'RAN1']), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(module.main(), 0)
        self.assertEqual(self.invoke(), 0)
        record, = [json.loads(line) for line in (self.output / 'threads.jsonl').read_text().splitlines()]
        self.assertEqual((record['wg'], record['total_messages'], record['spec_anchors']), ('RAN1', 1, ['38.101-1']))
        self.assertEqual(record['messages'][0]['body_original'], message['body_original'])
        self.assertEqual(json.loads(user_note.read_text()), dict(notes='preserve through all stages'))
        self.assertEqual(self.invoke(), 0)

    def test_actual_spec_catalog_reads_synthetic_workbook_and_optional_supplements(self):
        import openpyxl
        import hashlib
        inventory, phase1 = self.root / 'inventory', self.root / 'phase1'
        inventory.mkdir()
        source = inventory / 'List_of_Specifications_synthetic.xlsx'
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.append(['Spec number'])
        sheet.append(['38.101-1'])
        workbook.save(source)
        workbook.close()
        supplement = phase1 / 'RAN1/specs.jsonld'
        supplement.parent.mkdir(parents=True)
        self.catalog.stop()
        with contextlib.redirect_stderr(io.StringIO()):
            for invalid in ([], {'@graph': 3}, {'@graph': [3]}, {'@graph': [{'tdoc:specNumber': []}]}):
                supplement.write_text(json.dumps(invalid))
                known, provenance = self.module.load_spec_catalog(inventory, phase1)
                self.assertEqual(known, frozenset({'38.101-1'}))
                self.assertEqual(provenance['status'], 'active')
            supplement.write_text(json.dumps({'@graph': [{'tdoc:specNumber': '38.101-3'}]}))
            known, provenance = self.module.load_spec_catalog(inventory, phase1)
            self.assertEqual(known, frozenset({'38.101-1', '38.101-3'}))
            self.assertEqual(provenance['supplements'][0]['added'], 1)
            self.assertEqual(provenance['primary']['sha256'], hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertEqual(provenance['supplements'][0]['sha256'], hashlib.sha256(supplement.read_bytes()).hexdigest())
            with patch.object(self.module, 'SPEC_INVENTORY_DIR', inventory), \
                    patch.object(self.module.axis, 'tree_path', return_value=phase1):
                self.assertEqual(self.invoke(), 0)
                self.assertEqual(json.loads((self.output / 'manifest.json').read_text())['spec_catalog']['numbers'], 2)
            supplement.write_bytes(b'{"@graph": []}\xff')
            known, _ = self.module.load_spec_catalog(inventory, phase1)
            self.assertEqual(known, frozenset({'38.101-1'}))
            source.write_bytes(b'not a workbook')
            known, provenance = self.module.load_spec_catalog(inventory, phase1)
            self.assertIsNone(known)
            self.assertEqual(provenance['status'], 'unavailable')
            with patch.object(self.module, 'SPEC_INVENTORY_DIR', inventory), \
                    patch.object(self.module.axis, 'tree_path', return_value=phase1):
                self.assertEqual(self.invoke(), 0)
                self.assertEqual(json.loads((self.output / 'manifest.json').read_text())['spec_catalog']['status'], 'unavailable')


class OvermergeCharacterizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.derived, self.audit = self.root / 'derived', self.root / 'audit'
        self.threads = self.derived / 'threads'
        self.threads.mkdir(parents=True)
        self.audit.mkdir()
        self.report = self.audit / 'overmerge_characterization_RAN1.json'
        self.report.write_bytes(b'previous observation bytes')
        dates = ['2026-01-01T00:00:00+00:00', '2026-04-01T00:00:00+00:00']
        self.value = dict(wg='RAN1', thread_key='Generic fixture', subject='Generic fixture',
                          archive_codes=['2601A', '2604A'], messages=[dict(date_parsed=d) for d in dates])
        self.thread = self.threads / 'generic_0123456789ab.json'
        self.thread.write_text(json.dumps(self.value))
        spec = importlib.util.spec_from_file_location('overmerge_characterization', HERE / 'characterize_overmerge.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        for name, value in (('WORKSPACE_ROOT', self.root), ('derived_path', self.derived), ('audit_log_path', self.audit)):
            patcher = patch.object(self.module, name, value) if name == 'WORKSPACE_ROOT' else patch.object(self.module, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def invoke(self, extra=()):
        with patch.object(sys, 'argv', ['characterize', '--wg', 'RAN1', *extra]), contextlib.redirect_stdout(io.StringIO()):
            return self.module.main()

    def test_observation_population_excludes_user_json_and_has_expected_gap_bands(self):
        (self.threads / 'user-notes.json').write_text(json.dumps(dict(notes='user annotation')))
        meeting = {**self.value, 'subject': '[RAN1#101] topic', 'thread_key': '[RAN1#101] topic',
                   'messages': [dict(date_parsed='2026-01-01T09:00:00+09:00'),
                                dict(date_parsed='2026-04-01T00:00:00+00:00')]}
        (self.threads / 'meeting_0123456789ab.json').write_text(json.dumps(meeting))
        (self.threads / 'singleton_0123456789ab.json').write_text(json.dumps({**self.value, 'messages': [dict(date_parsed=None)]}))
        self.assertEqual(self.invoke(), 0)
        result = json.loads(self.report.read_text())
        table = result['crosstab_maxgap_x_meetingbracket']
        self.assertEqual(table['multi_total'], dict(with_meeting=1, no_meeting=1))
        self.assertEqual((result['source_threads'], result['date_eligible_threads']), (3, 2))
        self.assertEqual(table['90']['no_meeting'], 1)
        self.assertEqual(table['90']['with_meeting'], 1)
        self.assertEqual(table['180']['no_meeting'], 0)
        self.assertEqual(result['samples_nomeeting_ge60d'][0]['max_gap_days'], 90.0)
        before = self.report.read_bytes()
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.report.read_bytes(), before)

    def test_incomplete_or_malformed_observation_preserves_previous_evidence(self):
        bad = self.threads / 'zzz_0123456789ab.json'
        for value in ('{broken', '[]', json.dumps({**self.value, 'wg': 'RAN2'}),
                      json.dumps({**self.value, 'messages': [3, 4]}),
                      json.dumps({**self.value, 'messages': [dict(date_parsed='9999-12-31T23:59:59-23:00')]})):
            bad.write_text(value)
            before = self.report.read_bytes()
            self.assertEqual(self.invoke(), 1)
            self.assertEqual(self.report.read_bytes(), before)
        bad.write_bytes(json.dumps(self.value).encode() + b'\xff')
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.report.read_bytes(), b'previous observation bytes')
        bad.unlink()
        self.thread.unlink()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.report.read_bytes(), b'previous observation bytes')

    def test_observation_atomic_errors_and_keyboard_preserve_old_report_then_retry(self):
        import atomic_io
        source_before = self.thread.read_bytes()
        for operation in ('fsync', 'replace'):
            for failure in (OSError, KeyboardInterrupt):
                before = self.report.read_bytes()
                with patch.object(atomic_io.os, operation, side_effect=failure('synthetic observation publication')):
                    with self.assertRaises(failure): self.invoke()
                self.assertEqual(self.report.read_bytes(), before)
                self.assertEqual(self.thread.read_bytes(), source_before)
                self.assertFalse(list(self.audit.glob('.*.tmp')))
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.invoke(['--sample-cap', '0']), 0)
        self.assertEqual(json.loads(self.report.read_text())['samples_nomeeting_ge60d'], [])
        with patch.object(sys, 'argv', ['characterize', '--wg', 'RAN1', '--sample-cap', '-1']), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result: self.module.main()
        self.assertEqual(result.exception.code, 2)


class SplitCutoffDerivationTests(unittest.TestCase):
    def setUp(self):
        OvermergeCharacterizationTests.setUp(self)
        self.value['messages'][0]['subject'] = '[RAN1#101] first'
        self.value['messages'][1]['subject'] = '[RAN1#102] second'
        self.thread.write_text(json.dumps(self.value))
        self.report = self.audit / 'split_cutoff_derivation_RAN1.json'
        self.report.write_bytes(b'previous cutoff observation')
        spec = importlib.util.spec_from_file_location('cutoff_derivation', HERE / 'derive_split_cutoff.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        for name, value in (('WORKSPACE_ROOT', self.root), ('derived_path', self.derived), ('audit_log_path', self.audit)):
            patcher = patch.object(self.module, name, value) if name == 'WORKSPACE_ROOT' else patch.object(self.module, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def invoke(self, extra=()):
        with patch.object(sys, 'argv', ['derive', '--wg', 'RAN1', *extra]), contextlib.redirect_stdout(io.StringIO()):
            return self.module.main()

    def test_shared_draft_reader_ownership_legacy_and_strict_bytes(self):
        reader = self.module.load_draft_thread
        legacy = self.threads / 'legacy.json'
        legacy.write_text(json.dumps(self.value))
        self.assertEqual(reader(legacy, 'RAN1'), self.value)
        notes = self.threads / 'notes.json'
        for raw in (b'{broken', b'[]', b'{"notes":"user"}', b'\xff'):
            notes.write_bytes(raw)
            self.assertIsNone(reader(notes, 'RAN1'))
        generated = self.threads / 'bad_0123456789ab.json'
        for raw in (b'{broken', b'[]', b'\xff', b'{"wg":"RAN1","thread_key":"x","messages":[3]}'):
            generated.write_bytes(raw)
            with self.assertRaises(ValueError): reader(generated, 'RAN1')
        generated.unlink()
        generated.symlink_to(self.thread)
        with self.assertRaises(ValueError): reader(generated, 'RAN1')
        notes.unlink()
        notes.symlink_to(self.thread)
        self.assertIsNone(reader(notes, 'RAN1'))
        self.assertEqual(self.thread.read_text(), json.dumps(self.value))

    def test_cutoff_population_and_divergence_keep_original_sensitivity(self):
        note = self.threads / 'user-notes.json'
        note.write_text(json.dumps(dict(notes='user annotation')))
        same = {**self.value, 'messages': [dict(subject='[RAN1#101] same', date_parsed='2026-01-01T09:00:00+09:00'),
                                          dict(subject='[RAN1#101] same', date_parsed='2026-04-01T00:00:00+00:00')]}
        (self.threads / 'same_0123456789ab.json').write_text(json.dumps(same))
        self.assertEqual(self.invoke(), 0)
        result = json.loads(self.report.read_text())
        self.assertEqual((result['n_draft_threads'], result['n_adjacent_pairs'], result['n_divergent_pairs']), (2, 2, 1))
        self.assertEqual(result['divergent_pair_pct'], 50.0)
        self.assertEqual(result['gap_pctile_divergent']['50'], 90.0)
        self.assertEqual(result['gap_pctile_nondivergent']['50'], 90.0)
        self.assertEqual(result['cutoff_sensitivity']['90'], dict(threads_split=1, boundaries_split=1))
        self.assertEqual(result['cutoff_sensitivity']['120'], dict(threads_split=0, boundaries_split=0))
        self.assertEqual(result['split_samples_ge30d'][0]['after_meetings'], ['102'])
        before = self.report.read_bytes()
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.report.read_bytes(), before)
        self.assertEqual(json.loads(note.read_text()), dict(notes='user annotation'))
        self.assertEqual(self.module.percentiles([])['50'], None)
        self.assertEqual(self.module.percentiles([1, 2, 3, 4])['50'], 3)

    def test_cutoff_incomplete_input_preserves_previous_observation(self):
        bad = self.threads / 'zzz_0123456789ab.json'
        variants = ['{broken', '[]', json.dumps({**self.value, 'wg': 'RAN2'}),
                    json.dumps({**self.value, 'messages': [3]}),
                    json.dumps({**self.value, 'messages': [dict(subject=1, date_parsed=None)]}),
                    json.dumps({**self.value, 'messages': [dict(subject='ok', date_parsed='9999-12-31T23:59:59-23:00')]})]
        for value in variants:
            with self.subTest(value=value):
                bad.write_text(value)
                before = self.report.read_bytes()
                self.assertEqual(self.invoke(), 1)
                self.assertEqual(self.report.read_bytes(), before)
        bad.write_bytes(json.dumps(self.value).encode() + b'\xff')
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.report.read_bytes(), b'previous cutoff observation')
        bad.unlink()
        self.thread.unlink()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.report.read_bytes(), b'previous cutoff observation')

    def test_cutoff_atomic_faults_cap_validation_and_retry(self):
        import atomic_io
        source_before = self.thread.read_bytes()
        for operation in ('fsync', 'replace'):
            for failure in (OSError, KeyboardInterrupt):
                before = self.report.read_bytes()
                with patch.object(atomic_io.os, operation, side_effect=failure('synthetic cutoff publication')):
                    with self.assertRaises(failure): self.invoke()
                self.assertEqual(self.report.read_bytes(), before)
                self.assertEqual(self.thread.read_bytes(), source_before)
                self.assertFalse(list(self.audit.glob('.*.tmp')))
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.invoke(['--sample-cap', '0']), 0)
        self.assertEqual(json.loads(self.report.read_text())['split_samples_ge30d'], [])
        with patch.object(sys, 'argv', ['derive', '--wg', 'RAN1', '--sample-cap', '-1']), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result: self.module.main()
        self.assertEqual(result.exception.code, 2)


class ThreadSignalMeasurementTests(unittest.TestCase):
    def setUp(self):
        OvermergeCharacterizationTests.setUp(self)
        first = dict(subject='Same subject', sender_raw='Alice <[log in to unmask]>', body_original='Same body',
                     archive_code='2601A', date_parsed='2026-01-01T00:00:00+00:00', round_num=42)
        second = {**first, 'archive_code': '2604A', 'date_parsed': '2026-04-01T00:00:00+00:00', 'round_num': None}
        self.value.update(bracket_ids=[], messages=[first, second, dict(second)])
        self.thread.write_text(json.dumps(self.value))
        self.report = self.audit / 'thread_signals_RAN1.json'
        self.report.write_bytes(b'previous signal observation')
        spec = importlib.util.spec_from_file_location('thread_signal_measurement', HERE / 'measure_thread_signals.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        for name, value in (('WORKSPACE_ROOT', self.root), ('derived_path', self.derived), ('audit_log_path', self.audit)):
            patcher = patch.object(self.module, name, value) if name == 'WORKSPACE_ROOT' else patch.object(self.module, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def invoke(self):
        with patch.object(sys, 'argv', ['measure', '--wg', 'RAN1']), contextlib.redirect_stdout(io.StringIO()):
            return self.module.main()

    def test_measured_population_and_proxy_counts_match_synthetic_inputs(self):
        other = {**self.value, 'thread_key': 'Generic-fixture', 'messages': [{**self.value['messages'][0], 'round_num': None, 'body_original': 'Other body'}]}
        (self.threads / 'other_0123456789ab.json').write_text(json.dumps(other))
        (self.threads / 'user-notes.json').write_text(json.dumps(dict(notes='annotation')))
        self.assertEqual(self.invoke(), 0)
        result = json.loads(self.report.read_text())
        self.assertEqual((result['n_draft_threads'], result['total_messages_in_threads'], result['multi_msg_threads']), (2, 4, 1))
        self.assertEqual(result['thread_size_buckets'], {'1': 1, '2-5': 1, '6-10': 0, '11-50': 0, '51+': 0})
        self.assertEqual(result['max_gap_days_pctile']['50'], 90.0)
        self.assertEqual(result['round_num'], dict(threads_with_any_round=1, msgs_with_round=1, msgs_total=4, msg_round_coverage_pct=25.0))
        self.assertEqual(result['oversplit_proxy']['deep_key_collision_groups'], 1)
        self.assertEqual(result['oversplit_proxy']['extra_threads_if_merged'], 1)
        expected = dict(cross_archive_dup_signatures=1, cross_archive_dup_messages=3,
                        intra_archive_extra_dup_messages=1, any_archive_extra_dup_messages=2)
        self.assertEqual({k: result['dedup_proxy'][k] for k in expected}, expected)
        before = self.report.read_bytes()
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.report.read_bytes(), before)

    def test_invalid_or_incomplete_measurement_preserves_previous_evidence(self):
        bad = self.threads / 'zzz_0123456789ab.json'
        values = ['{broken', '[]', json.dumps({**self.value, 'wg': 'RAN2'}),
                  json.dumps({**self.value, 'bracket_ids': [None]}), json.dumps({**self.value, 'messages': [3]}),
                  json.dumps({**self.value, 'messages': [{**self.value['messages'][0], 'body_original': 3}]}),
                  json.dumps({**self.value, 'messages': [{**self.value['messages'][0], 'round_num': True}]}),
                  json.dumps({**self.value, 'messages': [{**self.value['messages'][0], 'date_parsed': '9999-12-31T23:59:59-23:00'}]})]
        for value in values:
            with self.subTest(value=value):
                bad.write_text(value)
                before = self.report.read_bytes()
                self.assertEqual(self.invoke(), 1)
                self.assertEqual(self.report.read_bytes(), before)
        bad.write_bytes(json.dumps(self.value).encode() + b'\xff')
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.report.read_bytes(), b'previous signal observation')
        bad.unlink()
        self.thread.unlink()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.report.read_bytes(), b'previous signal observation')

    def test_measurement_atomic_faults_preserve_sources_and_retry(self):
        import atomic_io
        source_before = self.thread.read_bytes()
        for operation in ('fsync', 'replace'):
            for failure in (OSError, KeyboardInterrupt):
                before = self.report.read_bytes()
                with patch.object(atomic_io.os, operation, side_effect=failure('synthetic measurement publication')):
                    with self.assertRaises(failure): self.invoke()
                self.assertEqual(self.report.read_bytes(), before)
                self.assertEqual(self.thread.read_bytes(), source_before)
                self.assertFalse(list(self.audit.glob('.*.tmp')))
        self.assertEqual(self.invoke(), 0)


class RetryShellPublicationTests(unittest.TestCase):
    UNITS = ('RAN1', 'RAN2', 'RAN3', 'RAN4', 'RAN5', 'TSG_RAN')

    def setUp(self):
        import os
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / 'scripts/tsg/RAN/email/common/phase-0'
        self.directory.mkdir(parents=True)
        for name in ('retry_attachments.sh', 'retry_until_done.sh'):
            (self.directory / name).write_bytes((HERE / name).read_bytes())
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        shim = self.bin / 'python3'
        shim.write_text('''#!/usr/bin/python3 -B
import socket
def forbidden(*args, **kwargs): raise AssertionError('network forbidden')
socket.socket.connect = forbidden
socket.create_connection = forbidden
import json, os, sys
from pathlib import Path
root = Path.cwd()
mode = (root / 'mode').read_text()
args = sys.argv[1:]
if '--wg' in args:
    wg = args[args.index('--wg') + 1]
    if mode == 'child_error': raise SystemExit(1)
    if mode == 'stale': raise SystemExit(0)
    if any(arg.endswith('07_download_attachments.py') for arg in args):
        report = root / 'logs/tsg/RAN/email' / wg / '07_failed_attachments.jsonl'
        report.parent.mkdir(parents=True, exist_ok=True)
        candidate = report.with_name('next-' + wg)
        candidate.write_text('{"error":"synthetic"}' if mode == 'failure_no_newline' else '')
        os.replace(candidate, report)
    raise SystemExit(0)
if 'count' in args:
    print('invalid' if mode == 'count_error' else ('1 -' if mode == 'remaining' else '0 -'))
else:
    print('synthetic final statistics')
''')
        shim.chmod(0o755)
        sleep = self.bin / 'sleep'
        sleep.write_text('#!/bin/sh\nexit 0\n')
        sleep.chmod(0o755)
        self.env = {**os.environ, 'PATH': str(self.bin) + ':' + os.environ['PATH'], 'PYTHONDONTWRITEBYTECODE': '1'}
        self.reports = []
        for wg in self.UNITS:
            report = self.root / 'logs/tsg/RAN/email' / wg / '07_failed_attachments.jsonl'
            report.parent.mkdir(parents=True)
            report.write_bytes(b'previous failure evidence\n')
            self.reports.append(report)

    def invoke(self, name, mode):
        import subprocess
        (self.root / 'mode').write_text(mode)
        return subprocess.run(['bash', str(self.directory / name)], cwd=self.root / 'bin', env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)

    def test_attachment_child_failure_preserves_previous_failure_evidence(self):
        result = self.invoke('retry_attachments.sh', 'child_error')
        self.assertEqual(result.returncode, 1)
        self.assertEqual([p.read_bytes() for p in self.reports], [b'previous failure evidence\n'] * 6)

    def test_attachment_requires_fresh_atomic_report_and_supports_successful_rerun(self):
        for report in self.reports: report.write_bytes(b'')
        self.assertEqual(self.invoke('retry_attachments.sh', 'stale').returncode, 1)
        self.assertEqual(self.invoke('retry_attachments.sh', 'success').returncode, 0)
        self.assertEqual(self.invoke('retry_attachments.sh', 'success').returncode, 0)
        self.assertEqual([p.read_bytes() for p in self.reports], [b''] * 6)

    def test_attachment_failure_record_without_newline_is_counted(self):
        result = self.invoke('retry_attachments.sh', 'failure_no_newline')
        self.assertEqual(result.returncode, 1)
        self.assertIn('no_progress', result.stdout)

    def test_attachment_report_destination_conflicts_preserve_all_prior_evidence(self):
        target = self.reports[0]
        target.unlink()
        external = self.root / 'user-note'
        external.write_bytes(b'user note')
        target.symlink_to(external)
        self.assertEqual(self.invoke('retry_attachments.sh', 'success').returncode, 1)
        self.assertEqual(external.read_bytes(), b'user note')
        self.assertEqual([p.read_bytes() for p in self.reports[1:]], [b'previous failure evidence\n'] * 5)
        target.unlink()
        target.mkdir()
        self.assertEqual(self.invoke('retry_attachments.sh', 'success').returncode, 1)
        self.assertEqual([p.read_bytes() for p in self.reports[1:]], [b'previous failure evidence\n'] * 5)

    def test_detail_embedded_statistics_uses_current_shared_status_contract(self):
        import common
        script = (HERE / 'retry_until_done.sh').read_text()
        embedded = script.split("<<'EOF'\n", 1)[1].split('\nEOF', 1)[0]
        def count():
            output = io.StringIO()
            with patch.object(common, 'source_path', side_effect=lambda wg: self.root / 'source' / wg), \
                    patch.object(sys, 'argv', ['-', str(HERE), 'count', *self.UNITS]), contextlib.redirect_stdout(output):
                exec(compile(embedded, str(HERE / 'retry_until_done.sh') + ':messages_stats', 'exec'), {})
            return output.getvalue().strip()
        self.assertEqual(count(), '0 ' + ','.join(self.UNITS))
        paths = []
        for wg in self.UNITS:
            path = self.root / 'source' / wg / 'messages' / 'message.json'
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(fetch_status='ok')))
            paths.append(path)
        paths[0].write_text(json.dumps(dict(fetch_status='no_body_url')))
        paths[1].write_text(json.dumps(dict(fetch_status='detail_failed')))
        paths[2].write_bytes(b'\xff')
        paths[3].write_text(json.dumps(dict(fetch_status=['unknown'])))
        before = [p.read_bytes() for p in paths]
        self.assertEqual(count(), '3 -')
        self.assertEqual([p.read_bytes() for p in paths], before)
        for path in paths: path.write_text(json.dumps(dict(fetch_status='ok')))
        self.assertEqual(count(), '0 -')
        self.assertEqual(count(), '0 -')

    def test_detail_shell_propagates_child_and_count_failures_then_retries(self):
        for mode in ('child_error', 'count_error', 'remaining'):
            self.assertEqual(self.invoke('retry_until_done.sh', mode).returncode, 1)
        self.assertEqual(self.invoke('retry_until_done.sh', 'success').returncode, 0)
        self.assertEqual(self.invoke('retry_until_done.sh', 'success').returncode, 0)


class ArchiveAuditBoundaryTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import Mock
        from types import SimpleNamespace
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.raw, self.audit = self.root / 'raw', self.root / 'audit'
        self.raw.mkdir()
        self.audit.mkdir()
        self.archive = self.raw / 'archives.jsonl'
        self.record = dict(archive_code='2601A', wg='RAN1', url='https://list.etsi.org/scripts/wa.exe?A1=ind2601A')
        self.archive.write_text(json.dumps(self.record) + '\n')
        spec = importlib.util.spec_from_file_location('archive_audit_verifier', HERE / 'verify_emails_etsi.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.response = SimpleNamespace(status_code=200, text='<a href="?A1=ind2601A&amp;L=3GPP_TSG_RAN_WG1">January</a>', close=Mock())
        self.session = SimpleNamespace(get=Mock(return_value=self.response), close=Mock())
        for name, value in (('WORKSPACE_ROOT', self.root), ('source_path', self.raw), ('audit_log_path', self.audit)):
            patcher = patch.object(self.module, name, value) if name == 'WORKSPACE_ROOT' else patch.object(self.module, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def invoke(self, extra=()):
        with patch.object(self.module.requests, 'Session', return_value=self.session), \
                patch.object(sys, 'argv', ['audit', '--wg', 'RAN1', '--sleep', '0', *extra]), contextlib.redirect_stdout(io.StringIO()):
            return self.module.main()

    @patch.dict('os.environ', SPECTRA_HTTP_USER_AGENT='SPECTRA/1.0 (approved)')
    def test_remote_scope_matches_collector_and_closes_response(self):
        self.response.text += ''.join('<a href="' + href + '">unrelated</a>' for href in (
            '?A1=ind2601B&L=3GPP_TSG_RAN_WG2', 'https://other.invalid/scripts/wa.exe?A1=ind2601C',
            '?A1=ind2601D&A1=ind2601E', '?redirect=A1=ind2601E', '?A1=ind2613A'))
        result = self.module.verify_wg('RAN1', self.session)
        self.assertTrue(result['match'])
        self.assertEqual(result['etsi_nr'], 1)
        self.response.close.assert_called_once()
        self.assertIs(self.session.get.call_args.kwargs['allow_redirects'], False)
        self.assertEqual(self.session.get.call_args.kwargs['headers'], {'User-Agent': 'SPECTRA/1.0 (approved)'})

    def test_local_damage_and_missing_population_fail_without_mutation(self):
        valid = json.dumps(self.record) + '\n'
        for value in ('', valid + '{broken\n', '[]\n', valid + valid,
                      json.dumps({**self.record, 'wg': 'RAN2'}) + '\n'):
            self.archive.write_text(value)
            before = self.archive.read_bytes()
            self.assertTrue(self.module.verify_wg('RAN1', self.session).get('error'))
            self.assertEqual(self.archive.read_bytes(), before)
        self.archive.write_bytes(valid.encode() + b'\xff')
        self.assertTrue(self.module.verify_wg('RAN1', self.session).get('error'))
        self.archive.unlink()
        self.response.text = '<a href="?A1=ind1501A">old</a>'
        self.assertTrue(self.module.verify_wg('RAN1', self.session).get('error'))

    def test_http_and_empty_nr_errors_close_responses_and_collector_uses_same_policy(self):
        from unittest.mock import Mock
        for status in (302, 503):
            self.response.status_code = status
            self.response.close.reset_mock()
            result = self.module.verify_wg('RAN1', self.session)
            self.assertTrue(result.get('error'))
            self.assertEqual(result['http_status'], status)
            self.response.close.assert_called_once()
        self.response.status_code = 200
        for html in ('<html>No archives</html>', '<a href="?A1=ind1501A">old only</a>'):
            self.response.text = html
            self.assertTrue(self.module.verify_wg('RAN1', self.session).get('error'))
        spec = importlib.util.spec_from_file_location('archive_collector_audit_boundary', HERE / '01_crawl_archives.py')
        collector = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(collector)
        self.response.text = 'synthetic archive page'
        self.response.raise_for_status = Mock()
        for failure in (None, self.module.requests.HTTPError, KeyboardInterrupt):
            self.response.close.reset_mock()
            self.response.raise_for_status.side_effect = failure('synthetic HTTP boundary') if failure else None
            with patch.object(collector.requests, 'get', return_value=self.response) as get, contextlib.redirect_stdout(io.StringIO()):
                if failure is KeyboardInterrupt:
                    with self.assertRaises(KeyboardInterrupt): collector.fetch_page('https://list.etsi.org/scripts/wa.exe')
                else:
                    self.assertEqual(collector.fetch_page('https://list.etsi.org/scripts/wa.exe'), None if failure else self.response.text)
            self.response.close.assert_called_once()
            self.assertIs(get.call_args.kwargs['allow_redirects'], False)

    def test_current_coverage_policy_and_lifecycle_normal_error_and_retry(self):
        self.archive.write_text(json.dumps(self.record) + '\n' + json.dumps({**self.record, 'archive_code': '2601B'}) + '\n')
        self.assertEqual(self.invoke(), 0)
        payload = json.loads(next(self.audit.glob('*.json')).read_text())
        self.assertEqual(payload['results'][0]['extra_count'], 1)
        self.session.close.assert_called_once()
        self.session.close.reset_mock()
        self.session.get.side_effect = self.module.requests.RequestException('synthetic network failure')
        self.assertEqual(self.invoke(), 1)
        self.session.close.assert_called_once()
        self.session.close.reset_mock()
        self.session.get.side_effect = KeyboardInterrupt('synthetic cancellation')
        with self.assertRaises(KeyboardInterrupt): self.invoke()
        self.session.close.assert_called_once()
        self.session.get.side_effect = None
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.invoke(), 0)

    def test_atomic_publication_preserves_existing_audit_and_releases_session(self):
        import atomic_io
        from datetime import datetime
        from unittest.mock import Mock
        fixed = datetime(2026, 1, 1)
        clock = Mock()
        clock.now.return_value = fixed
        previous = self.audit / ('emails_etsi_verify_' + fixed.strftime('%Y%m%d_%H%M%S_%f') + '.json')
        previous.write_bytes(b'previous audit evidence')
        for operation in ('fsync', 'replace'):
            for failure in (OSError, KeyboardInterrupt):
                self.session.close.reset_mock()
                with patch.object(self.module, 'datetime', clock), patch.object(atomic_io.os, operation, side_effect=failure('synthetic audit publication')):
                    with self.assertRaises(failure): self.invoke()
                self.assertEqual(previous.read_bytes(), b'previous audit evidence')
                self.assertFalse(list(self.audit.glob('.*.tmp')))
                self.session.close.assert_called_once()
        self.assertEqual(self.invoke(), 0)

    def test_invalid_sleep_aborts_before_transport(self):
        for value in ('-1', 'nan', 'inf'):
            with patch.object(self.module.requests, 'Session') as session, \
                    patch.object(sys, 'argv', ['audit', '--sleep', value]), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as result: self.module.main()
            self.assertEqual(result.exception.code, 2)
            session.assert_not_called()


class NormalizationIntegrityTests(unittest.TestCase):
    def setUp(self):
        NormalizationPublicationTests.setUp(self)
        self.assertEqual(NormalizationPublicationTests.invoke(self), 0)
        spec = importlib.util.spec_from_file_location('email_integrity', HERE / 'verify_normalization.py')
        self.gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.gate)
        self.audit = self.root / 'audit'
        self.audit.mkdir()
        self.result = self.audit / 'normalization_integrity_RAN1.json'
        self.result.write_bytes(b'previous gate evidence')
        for name, value in (('WORKSPACE_ROOT', self.root), ('derived_path', self.derived),
                            ('unit_path', self.output), ('audit_log_path', self.audit)):
            patcher = patch.object(self.gate, name, value) if name == 'WORKSPACE_ROOT' else patch.object(self.gate, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def invoke(self):
        with patch.object(sys, 'argv', ['integrity', '--wg', 'RAN1']), contextlib.redirect_stdout(io.StringIO()):
            return self.gate.main()

    def test_actual_normalizer_gate_chain_ignores_user_json_and_repeats(self):
        note = self.threads / 'user-notes.json'
        note.write_text('{"notes":"user annotation"}')
        self.assertEqual(self.invoke(), 0)
        before = self.result.read_bytes()
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.result.read_bytes(), before)
        self.assertEqual(json.loads(self.result.read_text())['all_pass'], True)
        self.assertEqual(json.loads(note.read_text()), {'notes': 'user annotation'})

    def test_frozen_message_content_and_native_types_are_enforced(self):
        path = self.output / 'threads.jsonl'
        saved = path.read_text()
        row = json.loads(saved)
        mutations = [dict(wg='RAN2'), dict(total_messages=True), dict(messages_in=True),
                     dict(participant_count=True), dict(participants=[3]), dict(overmerge_suspect=1),
                     dict(messages=[{**row['messages'][0], 'body_original': 'altered text'}]),
                     dict(messages=[{**row['messages'][0], 'msg_id': 'foreign-message'}]),
                     dict(messages=[{**row['messages'][0], 'duplicate_archive_codes': []}])]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                path.write_text(json.dumps({**row, **mutation}) + '\n')
                self.assertEqual(self.invoke(), 1)
                self.assertFalse(json.loads(self.result.read_text())['all_pass'])
        path.write_text(saved)
        self.assertEqual(self.invoke(), 0)

    def test_incomplete_or_malformed_inputs_preserve_previous_audit(self):
        for filename in ('manifest.json', 'masking_missing_report.json', 'threads.jsonl'):
            path = self.output / filename
            saved = path.read_bytes()
            for broken in (b'[]', b'{bad', b'\xff'):
                path.write_bytes(broken)
                self.result.write_bytes(b'previous gate evidence')
                self.assertEqual(self.invoke(), 1)
                self.assertEqual(self.result.read_bytes(), b'previous gate evidence')
            path.write_bytes(saved)
        self.thread.unlink()
        self.result.write_bytes(b'previous gate evidence')
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.result.read_bytes(), b'previous gate evidence')

    def test_zero_population_and_damaged_source_are_rejected(self):
        for filename in ('manifest.json', 'masking_missing_report.json'):
            path = self.output / filename
            value = json.loads(path.read_text())
            for mapping in (value, value.get('counts', {})):
                for key in mapping:
                    if type(mapping[key]) is int: mapping[key] = 0
            if filename.startswith('masking'):
                value.update(empty_body_pct=None, email_masked_pct=None)
            path.write_text(json.dumps(value))
        (self.output / 'threads.jsonl').write_text('')
        self.thread.unlink()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.result.read_bytes(), b'previous gate evidence')
        self.thread.write_text('{broken')
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.result.read_bytes(), b'previous gate evidence')

    def test_existing_masking_and_broken_link_gates_remain_blocking(self):
        self.value['participants'] = ['Name <person@example.com>']
        self.thread.write_text(json.dumps(self.value))
        self.assertEqual(NormalizationPublicationTests.invoke(self), 0)
        self.assertEqual(self.invoke(), 1)
        checks = json.loads(self.result.read_text())['checks']
        self.assertFalse(checks[3]['pass'])
        self.value['participants'] = ['Name <[log in to unmask]>']
        self.thread.write_text(json.dumps(self.value))
        self.assertEqual(NormalizationPublicationTests.invoke(self), 0)
        broken = self.threads / 'user-broken-link'
        broken.symlink_to(self.root / 'missing')
        self.assertEqual(self.invoke(), 1)
        self.assertFalse(json.loads(self.result.read_text())['checks'][4]['pass'])
        broken.unlink()
        self.assertEqual(self.invoke(), 0)

    def test_atomic_gate_result_failure_preserves_previous_then_retry(self):
        import atomic_io
        for operation in ('fsync', 'replace'):
            for failure in (OSError, KeyboardInterrupt):
                self.result.write_bytes(b'previous gate evidence')
                with patch.object(atomic_io.os, operation, side_effect=failure('synthetic gate write')):
                    if failure is KeyboardInterrupt:
                        with self.assertRaises(failure): self.invoke()
                    else:
                        self.assertEqual(self.invoke(), 1)
                self.assertEqual(self.result.read_bytes(), b'previous gate evidence')
                self.assertFalse(list(self.audit.glob('.*.tmp')))
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.invoke(), 0)


if __name__ == "__main__":
    unittest.main()
