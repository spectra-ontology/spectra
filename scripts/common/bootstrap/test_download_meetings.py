#!/usr/bin/env python3
"""test_download_meetings.py — 부분 전송·중단 복구·원문 변조 거절을 검증한다.

Spec: docs/common/process/internal_deployment_readiness.md 작업 3.
Ontology: 회의 원본 파일의 내용 유지와 다운로드 완료 기록.
Cycle: 사내 최초 설치와 다운로드 재시도.
배경: 합성 전송 결과로 검사하며, 검증에 실패한 파일이 최종 원본 경로에 저장되지 않는지 확인한다.
사용: python3 -B scripts/common/bootstrap/test_download_meetings.py
LLM 호출: 없음.
"""
import io
import html
import importlib.util
import json
import base64
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile
from urllib.parse import unquote, quote, urlsplit

import download_meetings as dm


class Response:
    status_code = 200

    def __init__(self, content, length=None, url=None):
        self.content = content
        self.url = url
        self.headers = {"Content-Length": str(len(content) if length is None else length)}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, **kwargs):
        yield self.content


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "data/corpus/tsg/RAN/formal/meetings/RAN1/source"
        self.logs = self.root / "logs/tsg/RAN/formal/RAN1/phase-0/urls"
        self.logs.mkdir(parents=True)
        self.job = {"url": "https://www.3gpp.org/ftp/tsg_ran/WG1_RL1/TSGR1_123/Docs/a.zip",
                    "path": str(self.source.relative_to(self.root) / "TSGR1_123/Docs/a.zip")}
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("contribution.txt", "Fixture contribution")
        self.payload = buffer.getvalue()
        self.getter = lambda url, **kw: Response(self.payload, url=url)
        self.journals = self.logs / "file-receipts"
        self.source.mkdir(parents=True)
        self.meetings = self.source / 'meeting_list.txt'
        self.meetings.write_text('TSGR1_123\n')
        self.scope = self.root / 'logs/common/bootstrap/scope.json'
        self.scope.parent.mkdir(parents=True)
        self.scope.write_text(json.dumps({'wgs': ['RAN1'], 'meetings': {'RAN1': ['TSGR1_123']},
            'written': {self.meetings.relative_to(self.root).as_posix(): dm.sha256(self.meetings)}}))
        self.inventory([self.job])

    def inventory(self, jobs):
        pages = []
        base = dm.axis.ftp_url('RAN1', trailing_slash=True)
        selected = self.meetings.read_text().splitlines()
        def page(url, rows):
            body = '<title>Directory Listing ' + html.escape(url.removeprefix('https://www.3gpp.org').rstrip('/')) + '</title><table><tbody>'
            for name, kind in rows:
                suffix = '' if kind == 'directory' else Path(name).suffix
                body += '<tr><td><input type="checkbox" class="downloadInput" value="' + html.escape(name, quote=True) + '"></td><td><img src="/ftp/geticon.axd?file=' + suffix + '"></td><td><a href="' + quote(name, safe='') + '">' + html.escape(name) + '</a></td><td>2026/10/27</td><td>' + ('' if kind == 'directory' else '1 KB') + '</td></tr>'
            body += '</tbody></table><p>' + str(len(rows)) + ' items.</p><script>function download(){filesToDownload.push(filesInputs[i].value);fetch(location.pathname + "?download=multiple", {method: "POST", body: JSON.stringify(filesToDownload)});}</script>'
            entries = dm.ftp_listing.parse_listing(body, url)
            pages.append(dm.ftp_listing.save_page(self.logs, url, body, entries))
        for meeting in selected:
            chosen = [x for x in jobs if Path(x['path']).relative_to(self.source.relative_to(self.root)).parts[0] == meeting]
            page(base + meeting + '/', [('Docs', 'directory')] if chosen else [])
            if chosen:
                page(base + meeting + '/Docs/', [(unquote(urlsplit(x['url']).path.rsplit('/', 1)[-1]), 'file') for x in chosen])
        aria = ''.join(f"{x['url']}\n  dir={Path(x['path']).parent}\n  out={Path(x['path']).name}\n" for x in jobs)
        (self.logs / 'urls_aria2.txt').write_text(aria)
        manifest = {'schema': 1, 'base_url': base, 'folders': dm.ftp_listing.meeting_folders('RAN1'),
                    'meetings': selected, 'pages': pages, 'meeting_list_sha256': dm.sha256(self.meetings),
                    'urls_sha256': dm.ftp_listing.digest(aria.encode())}
        (self.logs / 'listing_manifest.json').write_text(json.dumps(manifest))

    def download(self, previous=None, getter=None):
        def fixture_getter(url, **kwargs):
            response = (getter or self.getter)(url, **kwargs)
            if response.url is None:
                response.url = url
            return response
        return dm.download_one(self.root, self.source, self.job, previous,
                               self.journals, getter=fixture_getter)

    def jobs(self, count):
        rows = [{"url": self.job["url"].replace("a.zip", f"doc-{i:04d}.zip"),
                 "path": self.job["path"].replace("a.zip", f"doc-{i:04d}.zip")}
                for i in range(count)]
        (self.logs / "urls_aria2.txt").write_text("".join(
            f"{row['url']}\n  dir={Path(row['path']).parent}\n  out={Path(row['path']).name}\n"
            for row in rows))
        self.inventory(rows)
        return rows

    @patch.dict('os.environ', SPECTRA_HTTP_USER_AGENT='SPECTRA/1.0 (approved)')
    def test_verified_file_reuses_without_network_and_detects_mutation(self):
        with patch.object(self, 'getter', wraps=self.getter) as get:
            record = self.download()
        self.assertEqual(get.call_args.kwargs['headers'],
                         {'User-Agent': 'SPECTRA/1.0 (approved)', 'Accept-Encoding': 'identity'})
        self.assertEqual(record["validation"], "zip-crc")
        self.assertEqual(record, self.download(record, lambda *a, **kw: self.fail("network reused")))
        (self.root / self.job["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "원문이 달라짐"):
            self.download(record)

    def test_truncated_transfer_never_promotes(self):
        with self.assertRaisesRegex(ValueError, "길이 불일치"):
            self.download(getter=lambda *a, **kw: Response(self.payload, len(self.payload) + 1))
        self.assertFalse((self.root / self.job["path"]).exists())
        self.assertFalse(self.journals.exists())

    def test_corrupt_archive_never_promotes(self):
        with patch.object(dm.subprocess, "run") as run:
            run.return_value.returncode = 2
            with self.assertRaisesRegex(ValueError, "아카이브"):
                self.download(getter=lambda *a, **kw: Response(b"not an archive"))
        self.assertFalse((self.root / self.job["path"]).exists())

    def test_interrupt_before_promotion_refetches_only_identical_bytes(self):
        with patch.object(dm.os, "link", side_effect=OSError("interrupted before promotion")):
            with self.assertRaises(OSError):
                self.download()
        self.assertFalse((self.root / self.job["path"]).exists())
        pending = json.loads(next(self.journals.glob("*.json")).read_text())
        with self.assertRaisesRegex(ValueError, "서버에서 변경"):
            changed = io.BytesIO()
            with zipfile.ZipFile(changed, "w") as archive:
                archive.writestr("different.txt", "Different valid archive")
            self.download(getter=lambda *a, **kw: Response(changed.getvalue()))
        self.assertEqual(pending, self.download())

    def test_interrupt_after_promotion_recovers_global_receipt_without_download(self):
        record = self.download()
        recovered = self.download(getter=lambda *a, **kw: self.fail("must recover local journal"))
        self.assertEqual(record, recovered)

    def test_unreceipted_or_missing_completed_file_fails(self):
        target = self.root / self.job["path"]
        target.parent.mkdir(parents=True)
        target.write_bytes(self.payload)
        with self.assertRaisesRegex(ValueError, "검증 기록 없는"):
            self.download()
        target.unlink()
        with self.assertRaisesRegex(ValueError, "사라짐"):
            self.download({**self.job, "bytes": 1, "sha256": "a" * 64})

    def test_escape_url_collision_and_symlink_are_rejected(self):
        listing = self.logs / "urls_aria2.txt"
        def jobs(url=self.job["url"], directory=None):
            listing.write_text(f"{url}\n  dir={directory or str(Path(self.job['path']).parent)}\n  out=a.zip\n")
            return dm.read_jobs(self.root, listing, self.source)
        self.assertEqual(jobs(), [self.job])
        for url in ("http://www.3gpp.org/ftp/a.zip", "https://attacker.example/ftp/a.zip"):
            with self.assertRaises(ValueError):
                jobs(url=url)
        with self.assertRaises(ValueError):
            jobs(directory="../outside")
        (self.source / "TSGR1_123").symlink_to(self.root)
        with self.assertRaises(ValueError):
            jobs()

    def test_scope_contract_rejects_missing_meeting_wrong_source_and_stale_header(self):
        contract = dm.scope_contract(self.root, 'RAN1', self.source, [self.job])
        self.assertEqual(contract['meetings'], {'TSGR1_123': 1})
        wrong = {**self.job, 'url': self.job['url'].replace('WG1_RL1', 'WG2_RL2')}
        with self.assertRaisesRegex(ValueError, '귀속'):
            dm.scope_contract(self.root, 'RAN1', self.source, [wrong])
        self.meetings.write_text('TSGR1_123\nTSGR1_124\n')
        self.scope.write_text(json.dumps({'wgs': ['RAN1'], 'meetings': {'RAN1': ['TSGR1_123', 'TSGR1_124']},
            'written': {self.meetings.relative_to(self.root).as_posix(): dm.sha256(self.meetings)}}))
        with self.assertRaisesRegex(ValueError, '누락|범위'):
            dm.scope_contract(self.root, 'RAN1', self.source, [self.job])
        self.meetings.write_text('RAN1 obsolete header\nTSGR1_123\nTSGR1_124\n')
        with self.assertRaisesRegex(ValueError, '정본 목록'):
            dm.scope_contract(self.root, 'RAN1', self.source, [self.job])

    def test_cancelled_meeting_is_explicitly_excluded_by_existing_normalizer(self):
        names = ['TSGR1_123', 'TSGR1_124-cancelled']
        self.meetings.write_text('\n'.join(names) + '\n')
        self.scope.write_text(json.dumps({'wgs': ['RAN1'], 'meetings': {'RAN1': names},
            'written': {self.meetings.relative_to(self.root).as_posix(): dm.sha256(self.meetings)}}))
        self.inventory([self.job])
        contract = dm.scope_contract(self.root, 'RAN1', self.source, [self.job])
        self.assertEqual(contract['excluded_by_normalizer'], ['TSGR1_124-cancelled'])
        self.assertEqual(contract['meetings']['TSGR1_124-cancelled'], 0)

    def test_partial_batch_resume_retains_completed_files_and_requires_scope_match(self):
        listing = self.logs / "urls_aria2.txt"
        second = {"url": "https://www.3gpp.org/ftp/tsg_ran/WG1_RL1/TSGR1_123/Docs/b.zip",
                  "path": self.job["path"].replace("a.zip", "b.zip")}
        listing.write_text("".join(f"{job['url']}\n  dir={Path(job['path']).parent}\n  out={Path(job['path']).name}\n"
                                   for job in (self.job, second)))
        self.inventory([self.job, second])
        def axis_path(tree, **kwargs):
            if kwargs.get('root') != self.root:
                return original_axis_path(tree, **kwargs)
            return self.source if tree == "corpus" else self.logs.parent
        def partial(url, **kwargs):
            return Response(self.payload, len(self.payload) + (1 if url == second["url"] else 0), url=url)
        original_axis_path = dm.axis.tree_path
        with patch.object(dm.axis, "tree_path", side_effect=axis_path):
            with self.assertRaisesRegex(ValueError, "미완료"):
                dm.download(self.root, "RAN1", workers=2, getter=partial)
            failed = json.loads((self.logs / 'downloads.json').read_text())
            self.assertEqual(failed['total_files'], 2)
            self.assertEqual(failed['failures'][0]['kind'], 'validation')
            self.assertTrue((self.root / self.job["path"]).exists())
            self.assertFalse((self.root / second["path"]).exists())
            called = []
            def successful(url, **kwargs):
                called.append(url)
                return Response(self.payload, url=url)
            with patch.object(dm, 'sha256', wraps=dm.sha256) as hashes:
                document = dm.download(self.root, "RAN1", workers=2, getter=successful)
            self.assertTrue(document["complete"])
            self.assertEqual(called, [second["url"]])
            self.assertIn(self.root / self.job['path'], [call.args[0] for call in hashes.call_args_list])
            listing.write_text(listing.read_text() + "\n")
            with self.assertRaisesRegex(ValueError, "목록|다름"):
                dm.download(self.root, "RAN1", getter=successful)

    def test_http_and_timeout_failures_are_safe_and_do_not_trigger_automatic_retries(self):
        jobs = self.jobs(3)
        calls = []
        secret = 'https://{fixture_user}:{fixture_password}@example.net/?token={fixture_token}'

        def getter(url, **kwargs):
            calls.append(url)
            if url == jobs[1]['url']:
                response = dm.requests.Response()
                response.status_code = 403
                raise dm.requests.HTTPError(secret, response=response)
            if url == jobs[2]['url']:
                raise dm.requests.ReadTimeout(secret)
            return Response(self.payload, url=url)

        with self.assertRaisesRegex(ValueError, '미완료 2개'):
            dm.download(self.root, 'RAN1', workers=2, getter=getter)
        document = json.loads((self.logs / 'downloads.json').read_text())
        self.assertCountEqual(calls, [job['url'] for job in jobs])
        self.assertNotIn(secret, json.dumps(document))
        failures = {row['path']: row for row in document['failures']}
        self.assertEqual(failures[jobs[1]['path']], {
            'path': jobs[1]['path'], 'reason': 'HTTPError', 'kind': 'http_403', 'http_status': 403})
        self.assertEqual(failures[jobs[2]['path']]['kind'], 'timeout')
        resumed = []

        def successful(url, **kwargs):
            resumed.append(url)
            return Response(self.payload, url=url)

        with patch.object(dm, 'sha256', wraps=dm.sha256) as hashes:
            recovered = dm.download(self.root, 'RAN1', workers=2, getter=successful)
        self.assertTrue(recovered['complete'])
        self.assertEqual(recovered['failures'], [])
        self.assertCountEqual(resumed, [jobs[1]['url'], jobs[2]['url']])
        self.assertIn(self.root / jobs[0]['path'], [call.args[0] for call in hashes.call_args_list])

    def test_aggregate_writes_scale_with_output_and_journals_remain_per_file(self):
        jobs = self.jobs(128)
        aggregate_sizes, journals, pending_sizes = [], [], []
        original = dm.write_manifest
        original_wait = dm.wait

        def measured(path, document):
            original(path, document)
            (aggregate_sizes if path.name == "downloads.json" else journals).append(path.stat().st_size)

        def measured_wait(pending, **kwargs):
            pending_sizes.append(len(pending))
            self.assertLessEqual(len(pending), 8)
            return original_wait(pending, **kwargs)

        with patch.object(dm, "write_manifest", side_effect=measured), patch.object(dm, "wait", side_effect=measured_wait):
            document = dm.download(self.root, "RAN1", workers=4, getter=self.getter)
        self.assertEqual(max(pending_sizes), 8)
        self.assertTrue(document["complete"])
        self.assertEqual(set(document["files"]), {row["path"] for row in jobs})
        self.assertEqual(len(journals), len(jobs))
        # Geometric checkpoints serialize fewer than three final record tables;
        # account separately for the repeated fixed header in each document.
        header_bytes = aggregate_sizes[0]
        self.assertLess(sum(size - header_bytes for size in aggregate_sizes),
                        3 * (aggregate_sizes[-1] - header_bytes))
        recovered = dm.download(self.root, "RAN1", workers=4,
                                getter=lambda *a, **kw: self.fail("completed source redownloaded"))
        self.assertEqual(recovered["files"], document["files"])

    def test_killed_process_recovers_journals_missing_from_aggregate(self):
        jobs = self.jobs(4)
        ready = self.root / "blocked"
        code = r"""
import base64, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[2])
import download_meetings as dm
from test_download_meetings import Response
root = Path(sys.argv[1]); payload = base64.b64decode(sys.argv[3])
def getter(url, **kwargs):
    if url.endswith('doc-0001.zip'):
        (root / 'blocked').write_text('waiting before source promotion')
        time.sleep(60)
    return Response(payload, url=url)
dm.download(root, 'RAN1', workers=4, getter=getter)
"""
        process = subprocess.Popen([sys.executable, "-B", "-c", code, str(self.root),
                                    str(Path(__file__).parent), base64.b64encode(self.payload).decode()],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 15
            while not (ready.exists() and len(list(self.journals.glob("*.json"))) == 3
                       and sum((self.root / row["path"]).is_file() for row in jobs) == 3):
                if process.poll() is not None:
                    self.fail(f"download child stopped: {process.communicate()[1].decode()}")
                if time.monotonic() >= deadline:
                    self.fail("download child did not reach the durable-journal interruption point")
                time.sleep(0.01)
            process.kill()
            process.communicate(timeout=5)
            aggregate = json.loads((self.logs / "downloads.json").read_text())
            self.assertEqual(aggregate["files"], {})
            self.assertFalse(aggregate["complete"])
            called = []

            def getter(url, **kwargs):
                called.append(url)
                return Response(self.payload, url=url)

            document = dm.download(self.root, "RAN1", workers=4, getter=getter)
            self.assertTrue(document["complete"])
            self.assertEqual(called, [jobs[1]["url"]])
            self.assertEqual(len(document["files"]), 4)
            for row in document["files"].values():
                self.assertEqual(row["sha256"], dm.sha256(self.root / row["path"]))
        finally:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=5)


class FailureClassificationTests(unittest.TestCase):
    def test_http_codes_remain_distinct_without_assuming_transience(self):
        for status, kind in ((401, 'http_401'), (403, 'http_403'), (429, 'http_429'),
                             (500, 'http_5xx'), (503, 'http_5xx'), (404, 'http_other')):
            with self.subTest(status=status):
                response = dm.requests.Response()
                response.status_code = status
                record = dm.failure_record({'path': 'safe.zip'}, dm.requests.HTTPError(
                    'private-password token=secret', response=response))
                self.assertEqual(record, {'path': 'safe.zip', 'reason': 'HTTPError',
                                          'http_status': status, 'kind': kind})
        record = dm.failure_record({'path': 'safe.zip'}, dm.requests.HTTPError('secret'))
        self.assertEqual(record['kind'], 'http_unclassified')

    def test_non_http_failure_types_never_copy_exception_text(self):
        for error, kind in ((dm.requests.Timeout, 'timeout'), (dm.requests.ConnectTimeout, 'timeout'),
                            (dm.requests.exceptions.SSLError, 'tls'),
                            (dm.requests.ConnectionError, 'connection'), (OSError, 'io'),
                            (ValueError, 'validation'), (zipfile.BadZipFile, 'validation'),
                            (RuntimeError, 'other')):
            with self.subTest(error=error):
                record = dm.failure_record({'path': 'safe.zip'}, error('private-password'))
                self.assertEqual(record['kind'], kind)
                self.assertNotIn('private-password', json.dumps(record))


class SpecialDownloadTests(unittest.TestCase):
    def setUp(self):
        self.f = DownloadTests(methodName='runTest')
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.remote_name = 'a\x7f.zip'
        self.job = {"url": self.f.job['url'].replace('a.zip', 'a%7F.zip'),
                    "path": self.f.job['path'].replace('a.zip', 'a%7F.zip')}
        self.f.inventory([self.job])
        inventory = dm.scope_contract(self.f.root, 'RAN1', self.f.source, [self.job])['official_inventory']
        self.job['source_transport'] = inventory['special_downloads'][self.job['path']]
        self.job['name_mapping'] = inventory['name_mappings'][self.job['path']]
        self.calls = []

    def outer(self, names=None, payload=None):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            for name in (names if names is not None else [self.remote_name]):
                archive.writestr(name, self.f.payload if payload is None else payload)
        return buffer.getvalue()

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        self.assertEqual(url, self.job['source_transport']['url'])
        self.assertEqual(kwargs['json'], [self.remote_name])
        self.assertFalse(kwargs['allow_redirects'])
        return Response(self.outer(), url=url)

    def download(self, *, job=None, previous=None, poster=None):
        return dm.download_one(self.f.root, self.f.source, job or self.job, previous,
                               self.f.journals, getter=lambda *a, **kw: self.fail('GET fallback'),
                               poster=poster or self.post)

    def test_exact_selection_records_both_identities_and_reuses_without_http(self):
        result = self.download()
        self.assertEqual((self.f.root / self.job['path']).read_bytes(), self.f.payload)
        self.assertEqual(result['name_mapping']['remote_name'], self.remote_name)
        self.assertEqual(result['transport_receipt']['remote_member'], self.remote_name)
        self.assertEqual(result['final_url'], self.job['source_transport']['url'])
        self.assertEqual(result['bytes'], len(self.f.payload))
        self.assertEqual(self.download(previous=result, poster=lambda *a, **kw: self.fail('POST reused')), result)
        self.assertEqual(len(self.calls), 1)

    def test_empty_wrong_duplicate_and_directory_outer_members_never_promote(self):
        cases = [[], ['wrong.zip'], [self.remote_name, 'other.zip'], ['sub/' + self.remote_name]]
        for names in cases:
            with self.subTest(names=names), self.assertRaises(ValueError):
                self.download(poster=lambda url, **kw: Response(self.outer(names), url=url))
            self.assertFalse((self.f.root / self.job['path']).exists())
            self.assertEqual(list(self.f.source.rglob('*.part')), [])

    def test_length_and_redirect_failures_preserve_original_get_boundary(self):
        for response in [Response(self.outer(), length=1, url=self.job['source_transport']['url']),
                         Response(self.outer(), url='https://attacker.example/unrelated.zip')]:
            with self.subTest(url=response.url), self.assertRaises(ValueError):
                self.download(poster=lambda *a, **kw: response)
            self.assertFalse((self.f.root / self.job['path']).exists())
        called = []
        response = Response(b'HTTP 400 body', url=self.f.job['url']); response.status_code = 400
        with self.assertRaises(ValueError):
            dm.download_one(self.f.root, self.f.source, self.f.job, None, self.f.journals,
                getter=lambda *a, **kw: response, poster=lambda *a, **kw: called.append(True))
        self.assertEqual(called, [])

    def test_crc_corruption_and_unsafe_inner_names_are_rejected(self):
        corrupt = bytearray(self.outer()); corrupt[30 + len(self.remote_name)] ^= 1
        with self.assertRaises((ValueError, zipfile.BadZipFile)):
            self.download(poster=lambda url, **kw: Response(bytes(corrupt), url=url))
        for name in ['../escape.txt', '/absolute.txt', 'bad\x7f.txt', 'bad\n.txt', 'sub\\escape.txt']:
            inner = io.BytesIO()
            with zipfile.ZipFile(inner, 'w') as archive:
                archive.writestr(name, 'unsafe')
            with self.subTest(name=repr(name)), self.assertRaises(ValueError):
                self.download(poster=lambda url, **kw: Response(self.outer(payload=inner.getvalue()), url=url))
            self.assertFalse((self.f.root / self.job['path']).exists())
        self.assertEqual(list(self.f.source.rglob('*.part')), [])

    def test_missing_html_contract_or_forged_normal_filename_cannot_select_post(self):
        for job in [{k: v for k, v in self.job.items() if k != 'source_transport'},
                    {**self.job, 'url': self.f.job['url']},
                    {**self.job, 'source_transport': {**self.job['source_transport'], 'listing_page_sha256': 'invalid'}},
                    {**self.job, 'source_transport': {**self.job['source_transport'], 'selection': ['wrong.zip']}}]:
            with self.subTest(job=job), self.assertRaises(ValueError):
                self.download(job=job, poster=lambda *a, **kw: self.fail('unverified POST'))

    def test_saved_transport_mutation_is_rejected_before_local_reuse(self):
        record = self.download()
        for key, value in [('remote_member', 'other.zip'), ('selected_sha256', '0' * 64),
                           ('selected_bytes', 1), ('final_url', self.f.job['url']),
                           ('http_sha256', 'invalid'), ('content_length', '1')]:
            changed = {**record, 'transport_receipt': {**record['transport_receipt'], key: value}}
            # Keep the immutable journal and caller record mutually consistent so
            # the transport validation, rather than duplicate-record checks, fires.
            journal = next(self.f.journals.glob('*.json')); original = journal.read_text()
            journal.write_text(json.dumps(changed))
            try:
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, '전송 검증 기록'):
                    self.download(previous=changed, poster=lambda *a, **kw: self.fail('tampered reuse'))
            finally:
                journal.write_text(original)

    def test_nul_truncation_cannot_disguise_outer_or_inner_member_identity(self):
        outer = self.outer(names=[self.remote_name + 'Z'])
        outer = outer.replace((self.remote_name + 'Z').encode(), self.remote_name.encode() + b'\x00')
        with zipfile.ZipFile(io.BytesIO(outer)) as archive:
            self.assertEqual(archive.infolist()[0].filename, self.remote_name)
            self.assertNotEqual(archive.infolist()[0].orig_filename, self.remote_name)
        with self.assertRaises(ValueError):
            self.download(poster=lambda url, **kw: Response(outer, url=url))
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, 'w') as archive:
            archive.writestr('contribution.txtZ', 'source')
        payload = inner.getvalue().replace(b'contribution.txtZ', b'contribution.txt\x00')
        with self.assertRaises(ValueError):
            self.download(poster=lambda url, **kw: Response(self.outer(payload=payload), url=url))
        self.assertFalse((self.f.root / self.job['path']).exists())

    def test_batch_enriches_only_verified_jobs_and_original_extractor_keeps_safe_name(self):
        original_axis_path = dm.axis.tree_path
        def axis_path(tree, **kwargs):
            if kwargs.get('root') != self.f.root:
                return original_axis_path(tree, **kwargs)
            return self.f.source if tree == 'corpus' else self.f.logs.parent
        with patch.object(dm.axis, 'tree_path', side_effect=axis_path):
            result = dm.download(self.f.root, 'RAN1', workers=1,
                getter=lambda *a, **kw: self.fail('DEL GET'), poster=self.post)
        self.assertTrue(result['complete'])
        script = dm.ROOT / 'scripts/tsg/RAN/formal/RAN4/phase-0/extract/extract_meetings.py'
        spec = importlib.util.spec_from_file_location('_del_archive_extract', script)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        module.SOURCE_DIR, module.EXTRACT_DIR = self.f.source, self.f.root / 'derived'
        status = module.extract_zip_recursive(self.f.root / self.job['path'])[0]
        self.assertEqual(status, 'success')
        outputs = list(module.EXTRACT_DIR.rglob('contribution.txt'))
        self.assertEqual(len(outputs), 1)
        self.assertIn('a%7F', outputs[0].parts)
        self.assertNotIn('\x7f', str(outputs[0]))


if __name__ == "__main__":
    unittest.main()
