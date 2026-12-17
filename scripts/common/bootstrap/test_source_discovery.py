#!/usr/bin/env python3
"""test_source_discovery.py — 공식 Release/원본 자료 가용성 판정과 HTTP 근거 인계 검사.

Spec: docs/common/process/internal_deployment_readiness.md 원본 자료 재수집.
Ontology: 기존 CR Release 코드와 TR 입력 범위를 유지한다.
Cycle: 사내 source-only 설치 준비.
배경: 새 Release 누락과 HTTP 403을 미발행으로 처리하는 오류를 격리 fixture로 막는다.
사용: PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/common/bootstrap -p test_source_discovery.py
LLM 호출: 없음. 네트워크는 requests.Response fixture이며 실제 호스트 데이터/서비스를 사용하지 않는다.
"""
from __future__ import annotations

import copy
import csv
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from urllib.parse import parse_qs, urlparse

from docx import Document
import requests
import prepare_inputs as prep
import prepare_tr_mappings as mappings


def response(url, body, status=200):
    result = requests.Response()
    result.url, result.status_code = url, status
    result._content = body.encode() if isinstance(body, str) else body
    result.encoding = "utf-8"
    return result


def listing(url, names):
    path = requests.utils.urlparse(url).path
    links = ''.join(f'<tr><td><a href="{url}{name}">{name}</a></td></tr>' for name in names)
    return (f'<html><head><title>Directory Listing {path}</title></head><body><table><thead><tr>'
            '<th><a href="?sortby=name">name</a></th><th><a href="?sortby=date">date</a></th>'
            f'<th><a href="?sortby=size">size</a></th></tr></thead><tbody>{links}</tbody></table></body></html>')


def portal(codes):
    uid = 'dnn$ctr600$ChangeRequestList$ReleaseSearchControl$rcbReleases$i0$rtvReleases'
    labels = ''.join(f'<span class="rbText rbPrimary">{name}</span>' for name in codes)
    data = {'_uniqueId': uid, 'nodeData': [{'value': value, 'text': name, 'checkable': False}
                                         for name, value in codes.items()]}
    return (f'<html><div id="{uid.replace("$", "_")}">{labels}</div><script>'
            f'$create(Telerik.Web.UI.RadTreeView, {json.dumps(data)}, null, null, null);</script></html>')


def cr_result(url, *, positive=False):
    headers = ['', '', 'Spec #', 'CR #', 'Revision #', 'CR Cat', 'Impacted Version', 'Target Release',
               'Title', 'WG TDoc #', 'CR status at WG', 'WG meeting ref', 'WG Source information',
               'TSG TDoc #', 'CR status at TSG', 'TSG meeting ref', 'TSG Source information',
               'New Version', 'Work Items', 'Remarks']
    cells = [''] * 20
    cells[2:5] = ['38.211', '0001', '-']
    cells[7], cells[14] = 'Rel-19', 'approved'
    rows = '<tr><td>Results</td></tr>'
    if positive:
        rows += '<tr class="rgRow">' + ''.join(f'<td>{value}</td>' for value in cells) + '</tr>'
    return (f'<html><input id="fixture_CrShareUrl_txtLink" value="{url}">'
            '<input id="fixture_txtSpecificationNumber" value="38.211">'
            '<table class="rgMasterTable"><tr>' + ''.join(f'<th>{name}</th>' for name in headers) + '</tr></table>'
            f'<div class="rgInfoPart">{1 if positive else 0} items in 1 pages</div><table>{rows}</table></html>')


class DiscoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / '.git').mkdir()
        source = prep.PHASE0 / 'crawl_by_spec.py'
        isolated = root / source.relative_to(prep.PROJECT_ROOT)
        isolated.parent.mkdir(parents=True)
        isolated.write_bytes(source.read_bytes())
        seed = root / 'data/inventory/RAN/wg_spec_mapping.json'
        seed.parent.mkdir(parents=True)
        seed.write_text('{"RAN2":{"TS":["38.211"],"TR":[]}}')
        cls.cr = prep.load_module(isolated, '_source_discovery_cr_fixture')
        sys.path.insert(0, str(prep.PHASE0))
        cls.tr = prep.load_module(prep.PHASE0 / 'update_tr.py', '_source_discovery_tr_fixture')
        cls.releases = prep.load_module(prep.PHASE0 / 'download_ts_releases.py', '_source_discovery_release_fixture')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / '.git').mkdir()
        self.cr.RELEASE_CODE_OVERRIDES.clear()
        self.cr.VERIFIED_RELEASE_CODES.clear()
        self.cr.LAST_RELEASE_DISCOVERY.clear()
        self.tr.ARCHIVE_CACHE.clear()
        self.tr.HTTP_HISTORY.clear()
        self.codes = {**self.cr.RELEASES, 'Rel-20': '195', 'Rel-21': '197'}
        self.parent = 'https://www.3gpp.org/ftp/Specs/archive/38_series/'

    def test_portal_actual_widget_supports_new_releases_without_arithmetic(self):
        found = self.cr.parse_release_catalog(portal(self.codes))
        self.assertEqual(found['Rel-20'], '195')
        self.assertEqual(found['Rel-21'], '197')
        self.assertNotEqual(int(found['Rel-21']), int(found['Rel-20']) + 1)

    def test_portal_conflicts_duplicates_missing_widget_and_structure_are_rejected(self):
        valid = portal(self.codes)
        cases = [valid.replace('"197"', '"195"'), valid.replace('"190"', '"999"'),
                 valid.replace('"Rel-21"', '"Rel-20"'), valid.replace('rbText rbPrimary', 'other'),
                 valid.replace('nodeData', 'changed'), '<html>Login required</html>',
                 valid.replace('{"_uniqueId"', '{bad"_uniqueId"')]
        for html in cases:
            with self.subTest(html=html[:70]), self.assertRaises(ValueError):
                self.cr.parse_release_catalog(html)

    @patch.dict(os.environ, SPECTRA_HTTP_USER_AGENT='SPECTRA/1.0 (approved)')
    def test_fresh_discovery_writes_http_sha_and_keeps_unknown_existing_release_visible(self):
        url = self.cr.BASE_URL + '?q=1'
        with patch.object(self.cr, 'PROJECT_ROOT', self.root), \
                patch.object(self.cr.requests, 'get', return_value=response(url, portal(self.codes))) as get:
            source = self.cr._source_dir('RAN2')
            (source / 'Rel-22').mkdir(parents=True)
            names = self.cr.discover_releases('RAN2')
        self.assertEqual(get.call_args.kwargs['headers'], {'User-Agent': 'SPECTRA/1.0 (approved)'})
        self.assertEqual(names[-3:], ['Rel-20', 'Rel-21', 'Rel-22'])
        receipt = self.cr.LAST_RELEASE_DISCOVERY
        raw = self.root / receipt['raw_html']
        self.assertEqual(prep.digest(raw), receipt['sha256'])
        self.assertEqual(receipt['http_status'], 200)
        self.assertEqual(receipt['status'], 'verified')
        self.assertEqual(self.cr.release_code('Rel-21'), '197')
        with self.assertRaises(LookupError):
            self.cr.release_code('Rel-22')
        with self.assertRaises(ValueError):
            self.cr.set_release_codes(['Rel-21=196'])

    def test_portal_failed_http_retains_rejected_receipt_and_does_not_accept_codes(self):
        url = self.cr.BASE_URL + '?q=1'
        with patch.object(self.cr, 'PROJECT_ROOT', self.root), \
                patch.object(self.cr.requests, 'get', return_value=response(url, '<html>Denied</html>', 403)):
            with self.assertRaises(requests.HTTPError):
                self.cr.refresh_release_codes()
        receipt = json.loads((self.root / 'logs/common/bootstrap/inputs/portal-releases/latest.json').read_text())
        self.assertEqual(receipt['verification'], 'rejected')
        self.assertEqual(self.cr.VERIFIED_RELEASE_CODES, {})
        self.assertTrue((self.root / receipt['raw_html']).is_file())

    def empty_cr_context(self, *, control_positive=True, wrong_echo=False):
        self.cr.LAST_RELEASE_DISCOVERY.update(status='verified', codes=self.codes)
        self.cr.VERIFIED_RELEASE_CODES.update(self.codes)
        def get(url, **kwargs):
            code = parse_qs(urlparse(url).query)['release'][0]
            positive = code == '194' and control_positive
            html = cr_result(url, positive=positive)
            if wrong_echo:
                html = html.replace('fixture_txtSpecificationNumber" value="38.211',
                                    'fixture_txtSpecificationNumber" value="38.999')
            return response(url, html)
        return patch.object(self.cr.requests, 'get', side_effect=get)

    @patch.dict(os.environ, SPECTRA_HTTP_USER_AGENT='SPECTRA/1.0 (approved)')
    def test_empty_release_requires_two_zero_passes_two_positive_controls_and_preserves_keys(self):
        with patch.object(self.cr, 'PROJECT_ROOT', self.root), patch.object(self.cr.time, 'sleep'), \
                self.empty_cr_context() as get:
            report = prep.prepare_cr(self.root, 'RAN2', releases=['Rel-21'], accept_first=True, crawler=self.cr)
            self.assertEqual(get.call_count, 4)  # zero / positive / independent zero / positive
            for call in get.call_args_list:
                self.assertEqual(call.kwargs['headers'], {'User-Agent': 'SPECTRA/1.0 (approved)'})
            accepted = report['releases'][0]
            self.assertEqual(accepted['rows'], 0)
            self.assertEqual(accepted['independent_passes'], 2)
            self.assertEqual(len(accepted['positive_controls']), 2)
            path = self.cr.release_csv_path('RAN2', 'Rel-21')
            with path.open(newline='') as stream:
                reader = csv.DictReader(stream)
                self.assertEqual(reader.fieldnames, self.cr.CSV_FIELDS)
                self.assertEqual(list(reader), [])
            nonempty = dict.fromkeys(self.cr.CSV_FIELDS, '')
            nonempty.update(spec_number='38.211', cr_number='0001', revision='-', target_release='Rel-21')
            self.cr.save_csv([nonempty], path)
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                prep.prepare_cr(self.root, 'RAN2', releases=['Rel-21'], accept_first=True, crawler=self.cr)
            self.assertEqual(path.read_bytes(), before)

    def test_empty_release_rejects_portal_wide_zero_or_wrong_echo_or_single_pass(self):
        for positive, wrong_echo in ((False, False), (True, True)):
            with self.subTest(positive=positive, wrong_echo=wrong_echo), \
                    patch.object(self.cr, 'PROJECT_ROOT', self.root), patch.object(self.cr.time, 'sleep'), \
                    self.empty_cr_context(control_positive=positive, wrong_echo=wrong_echo):
                with self.assertRaises((RuntimeError, ValueError)):
                    prep.prepare_cr(self.root, 'RAN2', releases=['Rel-21'], accept_first=True, crawler=self.cr)
                self.assertFalse(self.cr.release_csv_path('RAN2', 'Rel-21').exists())
        with patch.object(self.cr, 'PROJECT_ROOT', self.root), self.assertRaises(ValueError):
            self.cr.write_verified_empty_csv(self.root / 'unverified.csv', {'rows': 0, 'independent_passes': 1})

    def fixture_responses(self):
        doc = Document()
        doc.add_paragraph('3GPP TR 38.889 V19.1.0')
        doc.add_paragraph('The study report fixture.')
        body = io.BytesIO(); doc.save(body)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as zipped:
            zipped.writestr('38889-j10.docx', body.getvalue())
        directory = self.parent + '38.889/'
        return {self.parent: response(self.parent, listing(self.parent, ['38.889', '38.819'])),
                directory: response(directory, listing(directory, ['38889-j00.zip', '38889-j10.zip',
                                                                    '38889-j10_attachments.zip'])),
                directory + '38889-j10.zip': response(directory + '38889-j10.zip', archive.getvalue())}

    def download_fixture(self, replies=None):
        seed = self.root / 'data/inventory/RAN/wg_spec_mapping.json'
        seed.parent.mkdir(parents=True, exist_ok=True)
        seed.write_text('{"RAN2":{"TS":["38.211"],"TR":["38.889","38.818"]}}')
        replies = replies or self.fixture_responses()
        with patch.object(self.tr, 'PROJECT_ROOT', self.root), patch.object(self.tr, 'MAPPING_JSON', seed), \
                patch.object(self.tr.SESSION, 'get', side_effect=lambda url, **kw: replies[url]) as get, \
                patch.object(sys, 'argv', ['update_tr.py', '--wg', 'RAN2']):
            self.tr.main()
        return get

    def test_repeated_download_requires_receipt_and_preserves_previous_raw_versions(self):
        replies = self.fixture_responses()
        dest = prep.axis.tree_path('corpus', wg='RAN2', doc_type='TR', slot='source', root=self.root) / '38.889'
        dest.mkdir(parents=True)
        old = dest / '38889-j00.docx'; old.write_bytes(b'previous raw document bytes')
        old_sha = prep.digest(old)
        first = self.download_fixture(replies)
        self.assertEqual(first.call_count, 3)
        preserved = list((dest / '.history').rglob('*38889-j00.docx'))
        self.assertEqual(len(preserved), 1)
        self.assertEqual(prep.digest(preserved[0]), old_sha)
        second = self.download_fixture(replies)
        self.assertEqual(second.call_count, 2)  # previously downloaded ZIP and every extracted member verified
        report = json.loads((self.root / prep.EVIDENCE / 'tr-download-RAN2.json').read_text())
        self.assertEqual(report['counts']['unchanged'], 1)
        (dest / '38889-j10.docx').write_bytes(b'damaged extracted document')
        third = self.download_fixture(replies)
        self.assertEqual(third.call_count, 3)
        prep.prepare_tr(self.root, 'RAN2', require_receipt=True)

    def test_release_downloader_uses_same_positive_absence_proof_and_rejects403(self):
        replies = self.fixture_responses()
        with patch.dict(sys.modules, {'update_tr': self.tr}), patch.object(self.tr, 'PROJECT_ROOT', self.root), \
                patch.object(self.tr.SESSION, 'get', side_effect=lambda url, **kw: replies[url]):
            self.assertEqual(self.releases.fetch_zip_list('38.889'),
                             ['38889-j00.zip', '38889-j10.zip'])
            self.assertIsNone(self.releases.fetch_zip_list('38.818'))
        self.tr.ARCHIVE_CACHE.clear()
        with patch.dict(sys.modules, {'update_tr': self.tr}), patch.object(self.tr, 'PROJECT_ROOT', self.root), \
                patch.object(self.tr.SESSION, 'get', return_value=response(self.parent, 'Denied', 403)):
            self.assertEqual(self.releases.fetch_zip_list('38.818'), [])
        self.assertEqual(self.releases.LAST_ZIP_LIST_RESULT['availability'], 'failed')

    def test_positive_parent_absence_and_verified_zip_reach_promotion_and_tr_pack(self):
        get = self.download_fixture()
        self.assertEqual(get.call_count, 3)  # parent + one actual directory + its latest ZIP
        path = self.root / prep.EVIDENCE / 'tr-download-RAN2.json'
        report = json.loads(path.read_text())
        self.assertEqual(report['status'], 'complete')
        self.assertEqual(report['counts'], {'updated': 1, 'unchanged': 0, 'absent_verified': 1, 'failed': 0})
        self.assertEqual(report['specs'][0]['latest_zip'], '38889-j10.zip')
        self.assertEqual(report['specs'][0]['download_receipt']['http_status'], 200)
        prepared = prep.prepare_tr(self.root, 'RAN2', require_receipt=True)
        self.assertEqual(prepared['missing_flat_specs'], [])
        self.assertEqual([row['spec'] for row in prepared['unavailable_specs']], ['38.818'])
        value, _ = mappings.pack(self.root, 'RAN2')
        self.assertEqual(value['expected_trs'], ['38.889'])
        self.assertEqual(value['declared_trs'], ['38.818', '38.889'])
        self.assertEqual(len(value['unavailable_specs']), 1)
        # No CSV/NoChange row is fabricated for an unavailable document.
        self.assertFalse(list(self.root.rglob('tr_impact_mapping.csv')))

    def test_present_directory_http403_is_failed_and_never_unpublished(self):
        directory = self.parent + '38.889/'
        replies = self.fixture_responses()
        replies[directory] = response(directory, '<html>Denied</html>', 403)
        with patch.object(self.tr, 'PROJECT_ROOT', self.root), \
                patch.object(self.tr.SESSION, 'get', side_effect=lambda url, **kw: replies[url]):
            self.assertIsNone(self.tr.get_ftp_latest('38.889'))
        self.assertEqual(self.tr.LAST_SPEC_RESULT['availability'], 'failed')
        self.assertEqual(self.tr.LAST_SPEC_RESULT['http_receipts'][-1]['http_status'], 403)
        self.assertTrue(list((self.root / 'logs/common/bootstrap/inputs/tr-http').glob('*.json')))

    def test_parent403_or_changed_directory_structure_cannot_prove_absence(self):
        cases = [(403, '<html>Denied</html>'), (200, '<html>Login</html>'),
                 (200, listing(self.parent, ['38.889']).replace('</html>', '')),
                 (200, listing(self.parent, ['38.889']).replace('sortby=size', 'changed=size'))]
        for status, body in cases:
            self.tr.ARCHIVE_CACHE.clear()
            with self.subTest(status=status, body=body[:20]), patch.object(self.tr, 'PROJECT_ROOT', self.root), \
                    patch.object(self.tr.SESSION, 'get', return_value=response(self.parent, body, status)):
                self.assertIsNone(self.tr.get_ftp_latest('38.818'))
                self.assertEqual(self.tr.LAST_SPEC_RESULT['availability'], 'failed')

    def test_ambiguous_split_family_is_not_absence_or_guessed_first_part(self):
        body = listing(self.parent, ['38.889-02', '38.819'])
        with patch.object(self.tr, 'PROJECT_ROOT', self.root), \
                patch.object(self.tr.SESSION, 'get', return_value=response(self.parent, body)):
            self.assertIsNone(self.tr.get_ftp_latest('38.889'))
        self.assertIn('part', self.tr.LAST_SPEC_RESULT['reason'])

    def test_promotion_rejects_missing_partial_stale_and_forged_receipts(self):
        with self.assertRaises(ValueError):
            prep.tr_download_evidence(self.root, 'RAN2', required=True)
        self.download_fixture()
        path = self.root / prep.EVIDENCE / 'tr-download-RAN2.json'
        valid = json.loads(path.read_text())
        for modify in (lambda r: r.update(status='failed'), lambda r: r.update(selected_specs=['38.889']),
                       lambda r: r['specs'][1].update(spec='38.889'),
                       lambda r: r['specs'][0]['parent_listing'].update(sha256='0' * 64),
                       lambda r: r['specs'][0].update(availability='absent_verified')):
            value = copy.deepcopy(valid); modify(value); prep.write_json(path, value)
            with self.subTest(value=value['status']), self.assertRaises(ValueError):
                prep.prepare_tr(self.root, 'RAN2', require_receipt=True)
        prep.write_json(path, valid)
        source = self.root / valid['specs'][0]['outputs'][0]['path']
        source.write_bytes(b'changed')
        with self.assertRaises((ValueError, zipfile.BadZipFile)):
            prep.prepare_tr(self.root, 'RAN2', require_receipt=True)

    def release_mapping(self):
        seed = self.root / 'data/inventory/RAN/wg_spec_mapping.json'
        seed.parent.mkdir(parents=True, exist_ok=True)
        seed.write_text('{"RAN1":{"TS":["38.211","38.214"],"TR":["38.889"]}}')
        return seed

    def test_release_selection_rejects_invalid_conditions_before_http_or_output(self):
        seed = self.release_mapping()
        cases = [
            ['--wg', 'unknown', '--specs', '38.211'],
            ['--wg', '../RAN1', '--specs', '38.211'],
            ['--wg', 'RAN1', '--specs', '38.999'],
            ['--wg', 'RAN1', '--specs', '38.211', '38.211'],
            ['--wg', 'RAN1', '--doc-type', 'TR', '--specs', '38.211'],
            ['--wg', 'RAN1', '--specs', '../../outside'],
            ['--wg', 'RAN1', '--min-release', '19', '--max-release', '17'],
            ['--wg', 'RAN1', '--releases', '17', '17'],
            ['--wg', 'RAN1', '--releases', '19', '--min-release', '15'],
            ['--wg', 'RAN1', '--releases', '19', '--max-release', '19'],
            ['--wg', 'RAN1', '--releases', '0'],
            ['--wg', 'RAN1', '--max-release', '36'],
            ['--wg', 'RAN1', '--spec', '38.211'],
        ]
        before = {p.relative_to(self.root).as_posix(): p.read_bytes()
                  for p in self.root.rglob('*') if p.is_file()}
        for args in cases:
            with self.subTest(args=args), patch.object(self.releases, 'PROJECT_ROOT', self.root), \
                    patch.object(self.releases, 'MAPPING_JSON', seed), \
                    patch.object(self.releases.SESSION, 'get', side_effect=AssertionError('network')), \
                    patch.object(sys, 'argv', ['download_ts_releases.py', *args]), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as stopped:
                self.releases.main()
            self.assertEqual(stopped.exception.code, 2)
            self.assertEqual({p.relative_to(self.root).as_posix(): p.read_bytes()
                              for p in self.root.rglob('*') if p.is_file()}, before)

    def test_release_final_selection_supports_bounds_exact_gaps_and_existing_default(self):
        names = ['38214-e00.zip', '38214-f00.zip', '38214-f90.zip', '38214-fa0.zip',
                 '38214-h10.zip', '38214-h11.zip', '38214-j00.zip', '38214-k00.zip',
                 '38214-j00_attachments.zip']
        default = self.releases.select_release_finals(names, 15)
        self.assertEqual(set(default), {15, 17, 19, 20})
        self.assertEqual(default[15]['filename'], '38214-fa0.zip')
        self.assertEqual(default[15]['version'], '15.10.0')
        self.assertEqual(default[17]['filename'], '38214-h11.zip')
        bounded = self.releases.select_release_finals(names, 15, 17)
        self.assertEqual(set(bounded), {15, 17})
        exact = self.releases.select_release_finals(names, releases=[17, 19])
        self.assertEqual(set(exact), {17, 19})
        self.assertNotIn('38214-j00_attachments.zip', [row['filename'] for row in exact.values()])

    def run_release_selection(self, *args):
        seed = self.release_mapping()
        names = ['38211-f00.zip', '38211-h10.zip', '38211-j00.zip', '38211-k00.zip']
        def listed(spec):
            self.releases.LAST_ZIP_LIST_RESULT.clear()
            self.releases.LAST_ZIP_LIST_RESULT.update(spec=spec, availability='available', version_zips=names)
            return names
        with patch.object(self.releases, 'PROJECT_ROOT', self.root), \
                patch.object(self.releases, 'MAPPING_JSON', seed), \
                patch.object(self.releases, 'fetch_zip_list', side_effect=listed), \
                patch.object(self.releases, 'download_release', return_value=(True, 128)) as download, \
                patch.object(sys, 'argv', ['download_ts_releases.py', '--wg', 'RAN1',
                                           '--specs', '38.211', *args]), redirect_stdout(io.StringIO()):
            try:
                self.releases.main()
            except SystemExit as stopped:
                exit_code = stopped.code
            else:
                exit_code = 0
        receipt, = (self.root / prep.EVIDENCE).glob('spec-archive-TS-RAN1*.json')
        return exit_code, json.loads(receipt.read_text()), download

    def test_release_cli_passes_only_selected_finals_and_records_exact_scope(self):
        exit_code, report, download = self.run_release_selection('--releases', '19', '17')
        self.assertEqual(exit_code, 0)
        self.assertEqual([call.args[1] for call in download.call_args_list],
                         ['38211-h10.zip', '38211-j00.zip'])
        self.assertEqual(report['selection'], {'min_release': None, 'max_release': None, 'releases': [17, 19]})
        self.assertEqual(report['selected_specs'], ['38.211'])
        self.assertFalse(report['dry_run'])
        self.assertEqual(report['status'], 'complete')
        metadata = self.root / 'data/corpus/tsg/RAN/formal/TS/RAN1/source/metadata/release_download_metadata.csv'
        with metadata.open(newline='') as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([row['release'] for row in rows], ['Rel-17', 'Rel-19'])

    def test_release_cli_missing_exact_release_fails_without_any_spec_download(self):
        exit_code, report, download = self.run_release_selection('--releases', '17', '18')
        self.assertEqual(exit_code, 1)
        download.assert_not_called()
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(report['specs'][0]['missing_requested_releases'], [18])
        self.assertFalse((self.root / 'data/corpus').exists())

    def test_release_cli_bounded_dry_run_retains_plan_without_download_or_csv(self):
        exit_code, report, download = self.run_release_selection('--min-release', '17', '--max-release', '19', '--dry-run')
        self.assertEqual(exit_code, 0)
        download.assert_not_called()
        self.assertEqual(report['status'], 'dry_run')
        self.assertTrue(report['dry_run'])
        self.assertEqual(report['selection'], {'min_release': 17, 'max_release': 19, 'releases': None})
        self.assertEqual([row['release'] for row in report['specs'][0]['selected_release_finals']], ['Rel-17', 'Rel-19'])
        self.assertFalse((self.root / 'data/corpus').exists())

    def test_release_cli_extracts_only_the_selected_synthetic_archive_and_reuses_metadata(self):
        seed = self.release_mapping()
        directory = self.parent + '38.211/'
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, 'w') as archive:
            archive.writestr('38211-h10.docx', b'isolated synthetic document bytes')
        names = ['38211-f00.zip', '38211-h10.zip', '38211-j00.zip']
        replies = {self.parent: response(self.parent, listing(self.parent, ['38.211', '38.214'])),
                   directory: response(directory, listing(directory, names)),
                   directory + '38211-h10.zip': response(directory + '38211-h10.zip', blob.getvalue())}
        with patch.dict(sys.modules, {'update_tr': self.tr}), \
                patch.object(self.releases, 'PROJECT_ROOT', self.root), \
                patch.object(self.tr, 'PROJECT_ROOT', self.root), \
                patch.object(self.releases, 'MAPPING_JSON', seed), \
                patch.object(self.tr.SESSION, 'get', side_effect=lambda url, **kw: replies[url]) as listings, \
                patch.object(self.releases.SESSION, 'get', side_effect=lambda url, **kw: replies[url]) as downloads, \
                patch.object(sys, 'argv', ['download_ts_releases.py', '--wg', 'RAN1', '--specs', '38.211',
                                           '--min-release', '17', '--max-release', '17']), \
                redirect_stdout(io.StringIO()):
            self.releases.main()
            self.assertEqual(listings.call_count, 2)
            downloads.assert_called_once_with(directory + '38211-h10.zip', timeout=180)
            self.releases.main()
            self.assertEqual(downloads.call_count, 1)
        source = self.root / 'data/corpus/tsg/RAN/formal/TS/RAN1/source/38.211'
        self.assertEqual([path.name for path in source.iterdir()], ['Rel-17'])
        self.assertEqual((source / 'Rel-17/38211-h10.zip').read_bytes(), blob.getvalue())
        self.assertEqual((source / 'Rel-17/38211-h10.docx').read_bytes(), b'isolated synthetic document bytes')
        receipt, = (self.root / prep.EVIDENCE).glob('spec-archive-TS-RAN1*.json')
        report = json.loads(receipt.read_text())
        self.assertEqual(report['counts']['existing'], 1)
        self.assertEqual(report['specs'][0]['selected_release_finals'][0]['release'], 'Rel-17')
        self.assertFalse(list(self.root.rglob('*.unshare-tmp')))

    def test_release_cli_explicit_absent_request_keeps_proof_and_fails(self):
        seed = self.release_mapping()
        def absent(spec):
            self.releases.LAST_ZIP_LIST_RESULT.clear()
            self.releases.LAST_ZIP_LIST_RESULT.update(spec=spec, availability='absent_verified',
                                                    parent_listing={'sha256': 'fixture positive absence proof'})
            return None
        with patch.object(self.releases, 'PROJECT_ROOT', self.root), \
                patch.object(self.releases, 'MAPPING_JSON', seed), \
                patch.object(self.releases, 'fetch_zip_list', side_effect=absent), \
                patch.object(self.releases, 'download_release', side_effect=AssertionError('download')), \
                patch.object(sys, 'argv', ['download_ts_releases.py', '--wg', 'RAN1', '--specs', '38.211',
                                           '--releases', '19']), redirect_stdout(io.StringIO()), \
                self.assertRaises(SystemExit) as stopped:
            self.releases.main()
        self.assertEqual(stopped.exception.code, 1)
        receipt, = (self.root / prep.EVIDENCE).glob('spec-archive-TS-RAN1*.json')
        report = json.loads(receipt.read_text())
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(report['specs'][0]['availability'], 'absent_verified')
        self.assertEqual(report['specs'][0]['missing_requested_releases'], [19])
        self.assertFalse((self.root / 'data/corpus').exists())

    def test_release_download_rejects_redirect_before_publishing_source(self):
        name = '38211-j00.zip'
        url = self.parent + '38.211/' + name
        destination = self.root / 'source'
        with patch.dict(self.releases.LAST_ZIP_LIST_RESULT,
                        {'spec': '38.211', 'download_urls': {name: url}}, clear=True), \
                patch.object(self.releases.SESSION, 'get',
                             return_value=response('https://example.invalid/redirected.zip', b'untrusted body')), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(self.releases.download_release('38.211', name, destination), (False, 0))
        self.assertFalse(destination.exists())

    def test_release_publication_rolls_back_before_and_after_link_effect(self):
        name = '38211-h10.zip'
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, 'w') as archive:
            archive.writestr('a.docx', b'first synthetic body')
            archive.writestr('nested/b.docx', b'second synthetic body')
            archive.writestr('preserved.docx', b'existing source bytes')
        raw = blob.getvalue()
        original_link = os.link
        for boundary in (1, 2, 3):
            for after in (False, True):
                for failure in (OSError, KeyboardInterrupt):
                    with self.subTest(boundary=boundary, after=after, failure=failure.__name__), \
                            tempfile.TemporaryDirectory() as td:
                        destination = Path(td) / 'release'
                        destination.mkdir()
                        previous = destination / 'preserved.docx'
                        previous.write_bytes(b'existing source bytes')
                        sibling = Path(td) / 'original-sibling.docx'
                        original_link(previous, sibling)
                        calls = 0

                        def interrupted_link(source, target):
                            nonlocal calls
                            calls += 1
                            if calls == boundary and not after:
                                raise failure('synthetic publication failure')
                            original_link(source, target)
                            if calls == boundary and after:
                                raise failure('synthetic post-publication failure')

                        with patch.dict(self.releases.LAST_ZIP_LIST_RESULT, {}, clear=True), \
                                patch.object(self.releases.SESSION, 'get', return_value=response('unused', raw)), \
                                patch.object(self.releases.os, 'link', interrupted_link), redirect_stdout(io.StringIO()):
                            if failure is KeyboardInterrupt:
                                with self.assertRaises(KeyboardInterrupt):
                                    self.releases.download_release('38.211', name, destination)
                            else:
                                self.assertEqual(self.releases.download_release('38.211', name, destination), (False, len(raw)))
                        self.assertEqual(previous.read_bytes(), b'existing source bytes')
                        self.assertEqual(sibling.read_bytes(), b'existing source bytes')
                        self.assertEqual(set(destination.iterdir()), {previous})
                        with patch.dict(self.releases.LAST_ZIP_LIST_RESULT, {}, clear=True), \
                                patch.object(self.releases.SESSION, 'get', return_value=response('unused', raw)), \
                                redirect_stdout(io.StringIO()):
                            self.assertEqual(self.releases.download_release('38.211', name, destination), (True, len(raw)))
                        self.assertEqual((destination / name).read_bytes(), raw)
                        self.assertEqual((destination / 'a.docx').read_bytes(), b'first synthetic body')
                        self.assertEqual((destination / 'nested/b.docx').read_bytes(), b'second synthetic body')
                        self.assertFalse(list(destination.glob('.release-download-*')))

    def test_release_main_retries_interruption_and_keeps_derived_separation_contract(self):
        seed = self.release_mapping()
        name = '38211-h10.zip'
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, 'w') as archive:
            archive.writestr('body.docx', b'synthetic body')
        destination = self.root / 'data/corpus/tsg/RAN/formal/TS/RAN1/source/38.211/Rel-17'

        def listed(spec):
            self.releases.LAST_ZIP_LIST_RESULT.clear()
            self.releases.LAST_ZIP_LIST_RESULT.update(spec=spec, availability='available', version_zips=[name])
            return [name]

        original_link = os.link
        def interrupted_link(source, target):
            original_link(source, target)
            raise KeyboardInterrupt('synthetic completed link interruption')

        with patch.object(self.releases, 'PROJECT_ROOT', self.root), \
                patch.object(self.releases, 'MAPPING_JSON', seed), \
                patch.object(self.releases, 'fetch_zip_list', side_effect=listed), \
                patch.object(self.releases.SESSION, 'get', return_value=response('unused', blob.getvalue())) as get, \
                patch.object(sys, 'argv', ['download_ts_releases.py', '--wg', 'RAN1', '--specs', '38.211', '--releases', '17']), \
                redirect_stdout(io.StringIO()):
            with patch.object(self.releases.os, 'link', interrupted_link), self.assertRaises(KeyboardInterrupt):
                self.releases.main()
            self.assertFalse(list(destination.iterdir()))
            self.releases.main()
            self.assertEqual((destination / 'body.docx').read_bytes(), b'synthetic body')
            # A subsequent conversion may move the extracted body to derived.
            derived = self.root / 'derived-body.docx'
            (destination / 'body.docx').rename(derived)
            self.releases.main()
        self.assertEqual(get.call_count, 2)
        self.assertEqual(derived.read_bytes(), b'synthetic body')
        self.assertFalse((destination / 'body.docx').exists())
        self.assertEqual((destination / name).read_bytes(), blob.getvalue())

    def test_filtered_and_dry_run_receipts_preserve_standard_whole_mapping_bytes(self):
        seed = self.release_mapping()
        standard = self.root / prep.EVIDENCE / 'spec-archive-TS-RAN1.json'
        standard.parent.mkdir(parents=True)
        previous = b'{"status":"complete","kind":"historical_full_receipt_fixture"}\n'
        standard.write_bytes(previous)
        names = ['38211-h10.zip', '38214-h10.zip']
        def listed(spec):
            found = [name for name in names if name.startswith(spec.replace('.', ''))]
            self.releases.LAST_ZIP_LIST_RESULT.clear()
            self.releases.LAST_ZIP_LIST_RESULT.update(spec=spec, availability='available', version_zips=found)
            return found
        cases = [
            ['--specs', '38.211', '--min-release', '17'],
            ['--min-release', '17', '--max-release', '17'],
            ['--releases', '17'],
            ['--dry-run'],
        ]
        paths = set()
        for extra in cases:
            with self.subTest(extra=extra), patch.object(self.releases, 'PROJECT_ROOT', self.root), \
                    patch.object(self.releases, 'MAPPING_JSON', seed), \
                    patch.object(self.releases, 'fetch_zip_list', side_effect=listed), \
                    patch.object(self.releases, 'download_release', return_value=(True, 128)), \
                    patch.object(sys, 'argv', ['download_ts_releases.py', '--wg', 'RAN1', *extra]), \
                    redirect_stdout(io.StringIO()):
                args = self.releases.parse_args(['--wg', 'RAN1', *extra])
                path = self.releases.release_receipt_path(args)
                self.releases.main()
            self.assertEqual(standard.read_bytes(), previous)
            self.assertNotEqual(path, standard)
            report = json.loads(path.read_text())
            self.assertEqual(report['receipt_path'], path.relative_to(self.root).as_posix())
            self.assertEqual(report['dry_run'], '--dry-run' in extra)
            self.assertEqual(len(path.stem.rsplit('-', 1)[1]), 64)
            paths.add(path)
        self.assertEqual(len(paths), len(cases))

    def test_equivalent_selection_order_reuses_receipt_and_default_live_keeps_standard_name(self):
        seed = self.release_mapping()
        with patch.object(self.releases, 'PROJECT_ROOT', self.root), \
                patch.object(self.releases, 'MAPPING_JSON', seed):
            def receipt(*args):
                return self.releases.release_receipt_path(self.releases.parse_args(['--wg', 'RAN1', *args]))
            self.assertEqual(receipt(), self.root / prep.EVIDENCE / 'spec-archive-TS-RAN1.json')
            self.assertEqual(receipt('--specs', '38.214', '38.211', '--min-release', '15'), receipt())
            self.assertEqual(receipt('--specs', '38.214', '38.211', '--releases', '19', '17'),
                             receipt('--specs', '38.211', '38.214', '--releases', '17', '19'))
            self.assertNotEqual(receipt('--specs', '38.211', '--releases', '17'),
                                receipt('--specs', '38.214', '--releases', '17'))

    def test_metadata_failure_preserves_existing_csv_hardlink_and_removes_temporary_files(self):
        path = self.root / 'metadata/release_download_metadata.csv'
        old = dict.fromkeys(self.releases.META_FIELDS, '')
        old.update(spec='38.211', release='Rel-15', status='Exists', version='15.0.0')
        self.releases.write_metadata(path, [old])
        sibling = self.root / 'previous.csv'
        os.link(path, sibling)
        before = path.read_bytes()
        new = {**old, 'release': 'Rel-19', 'version': '19.0.0', 'status': 'Downloaded'}
        def fail_after_first_row(writer, rows):
            writer.writerow(rows[0])
            raise OSError('fixture disk write failure')
        with patch.object(self.releases.csv.DictWriter, 'writerows', new=fail_after_first_row), \
                self.assertRaises(OSError):
            self.releases.write_metadata(path, [new])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(sibling.read_bytes(), before)
        self.assertEqual(set(path.parent.iterdir()), {path})
        self.assertEqual(self.releases.write_metadata(path, [new]), 2)
        self.assertNotEqual(path.read_bytes(), before)
        self.assertEqual(sibling.read_bytes(), before)

    def test_partial_tr_download_is_retained_as_partial_and_cannot_be_promoted_as_full_mapping(self):
        seed = self.root / 'data/inventory/RAN/wg_spec_mapping.json'
        seed.parent.mkdir(parents=True)
        seed.write_text('{"RAN2":{"TS":["38.211"],"TR":["38.889","38.818"]}}')
        replies = self.fixture_responses()
        with patch.object(self.tr, 'PROJECT_ROOT', self.root), patch.object(self.tr, 'MAPPING_JSON', seed), \
                patch.object(self.tr.SESSION, 'get', side_effect=lambda url, **kw: replies[url]), \
                patch.object(sys, 'argv', ['update_tr.py', '--wg', 'RAN2', '--specs', '38.889']), \
                redirect_stdout(io.StringIO()):
            self.tr.main()
        receipt, = (self.root / prep.EVIDENCE).glob('tr-download-RAN2-selection-*.json')
        report = json.loads(receipt.read_text())
        self.assertEqual(report['status'], 'complete')
        self.assertEqual(report['selected_specs'], ['38.889'])
        with self.assertRaises(ValueError):
            prep.prepare_tr(self.root, 'RAN2', require_receipt=True)
        # A copied subset receipt still cannot satisfy the complete mapping contract.
        prep.write_json(self.root / prep.EVIDENCE / 'tr-download-RAN2.json', report)
        with self.assertRaisesRegex(ValueError, '매핑 전체 범위'):
            prep.prepare_tr(self.root, 'RAN2', require_receipt=True)

    def test_partial_and_dry_tr_runs_preserve_full_receipt_and_reuse_verified_zip(self):
        self.download_fixture()
        standard = self.root / prep.EVIDENCE / 'tr-download-RAN2.json'
        before = standard.read_bytes()
        corpus = self.root / 'data/corpus'
        original_files = {p.relative_to(corpus).as_posix(): p.read_bytes()
                          for p in corpus.rglob('*') if p.is_file()}
        seed = self.root / 'data/inventory/RAN/wg_spec_mapping.json'
        replies = self.fixture_responses()
        receipt_paths = set()
        cases = [(['--specs', '38.889'], 1),
                 (['--specs', '38.818'], 0),
                 (['--dry-run'], 1),
                 (['--specs', '38.889', '--dry-run'], 1)]
        for extra, unchanged in cases:
            with self.subTest(extra=extra), patch.object(self.tr, 'PROJECT_ROOT', self.root), \
                    patch.object(self.tr, 'MAPPING_JSON', seed), \
                    patch.object(self.tr.SESSION, 'get', side_effect=lambda url, **kw: replies[url]) as get, \
                    patch.object(sys, 'argv', ['update_tr.py', '--wg', 'RAN2', *extra]), \
                    redirect_stdout(io.StringIO()) as output:
                self.tr.main()
            self.assertEqual(standard.read_bytes(), before)
            current = set((self.root / prep.EVIDENCE).glob('tr-download-RAN2-selection-*.json'))
            path, = current - receipt_paths
            receipt_paths = current
            report = json.loads(path.read_text())
            self.assertEqual(report['receipt_path'], path.relative_to(self.root).as_posix())
            self.assertIn(report['receipt_path'], output.getvalue())
            self.assertEqual(report['status'], 'dry_run' if '--dry-run' in extra else 'complete')
            self.assertEqual(report['counts']['unchanged'], unchanged)
            self.assertTrue(all(not call.args[0].endswith('.zip') for call in get.call_args_list))
            self.assertEqual({p.relative_to(corpus).as_posix(): p.read_bytes()
                              for p in corpus.rglob('*') if p.is_file()}, original_files)
        self.assertEqual(len(receipt_paths), len(cases))

    def test_tr_receipt_selection_order_is_canonical_and_explicit_full_remains_standard(self):
        self.download_fixture()
        seed = self.root / 'data/inventory/RAN/wg_spec_mapping.json'
        replies = self.fixture_responses()
        with patch.object(self.tr, 'PROJECT_ROOT', self.root), patch.object(self.tr, 'MAPPING_JSON', seed), \
                patch.object(self.tr.SESSION, 'get', side_effect=lambda url, **kw: replies[url]), \
                redirect_stdout(io.StringIO()):
            for extra in (['--specs', '38.818', '38.889'],
                          ['--specs', '38.818', '38.889', '--dry-run'],
                          ['--specs', '38.889', '38.818', '--dry-run']):
                with patch.object(sys, 'argv', ['update_tr.py', '--wg', 'RAN2', *extra]):
                    self.tr.main()
        paths = list((self.root / prep.EVIDENCE).glob('tr-download-RAN2-selection-*.json'))
        self.assertEqual(len(paths), 1)
        self.assertEqual(len(paths[0].stem.rsplit('-', 1)[1]), 64)
        full = json.loads((self.root / prep.EVIDENCE / 'tr-download-RAN2.json').read_text())
        self.assertEqual(full['status'], 'complete')
        self.assertEqual(full['receipt_path'], (prep.EVIDENCE / 'tr-download-RAN2.json').as_posix())
        prep.prepare_tr(self.root, 'RAN2', require_receipt=True)


if __name__ == '__main__':
    unittest.main()
