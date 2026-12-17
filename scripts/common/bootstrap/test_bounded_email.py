#!/usr/bin/env python3
"""정확 메일의 원문 경계·native 동등성·독립 KG·벡터 반례를 합성 입력으로 검사한다.

온라인·DB·모델은 사용하지 않는다. 청크 테스트의 분할·토큰 수만 합성 함수로
주입하며, production은 원래 WG 청커와 등록된 실제 토크나이저를 호출한다.
"""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
import copy
import hashlib
from html import escape
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bounded_email as email


def scope_for(*rows):
    groups = sorted({row[0] for row in rows})
    base = {'wgs': groups, 'requested': {wg: None for wg in groups}, 'company_min_tdocs': 10,
            'full': False, 'written': {}}
    base.update(email.bs.selection_from_options(build_mode='bounded', wgs=groups,
        requested=base['requested'], mail_messages=[':'.join(row) for row in rows]))
    return base


def message(wg='RAN1', archive='2601A', mid='first.2601A'):
    return {'wg': wg, 'archive_code': archive, 'msg_id': mid}


def body_url(row):
    return ('https://list.etsi.org/scripts/wa.exe?A3=ind' + row['archive_code']
            + '&L=3GPP_TSG_RAN_WG' + row['wg'][-1] + '&P=1&T=text/plain; charset=UTF-8')


def detail_html(row, body=None):
    fields = [('Subject:', '[RAN1#125] TS 38.214 beam report'),
              ('From:', 'Synthetic Delegate <[log in to unmask]>'),
              ('Date:', 'Mon, 5 Jan 2026 09:00:00 +0000')]
    html = '<table>' + ''.join('<tr><td><b>' + key + '</b></td><td>' + escape(value)
                              + '</td></tr>' for key, value in fields)
    html += '<tr><td><b>Parts:</b></td><td><a href="' + escape(body or body_url(row), quote=True)
    return (html + '">text/plain</a> (1.0 kB)</td></tr></table>').encode()


class BoundedEmailTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.scope = scope_for(('RAN1', '2601A', 'first.2601A'))
        self.row = message()
        self.body = b'<html><pre>TS 38.214 beam report selected body.\n\nOn Monday, 5 January 2026 someone wrote:\nquoted text</pre></html>'
        self.native_load = email.load_module

    def download(self, scope=None, wg='RAN1'):
        scope = scope or self.scope
        rows = email.selected_messages(scope, wg)
        def fetch(crawler, url, limit):
            row = next(row for row in rows if row['msg_id'] in url or row['archive_code'] in url)
            content = detail_html(row) if '?A2=' in url else self.body
            self.assertLessEqual(len(content), limit)
            return content, 'utf-8'
        with patch.object(email, 'fetch_response', side_effect=fetch):
            return email.download(self.root, scope, wg)

    def normalize(self):
        self.download()
        p = email.paths(self.root, self.scope, 'RAN1')
        threader = self.native_load(email.PHASE0 / '08_build_threads.py', 'fixture_threader')
        normalizer = self.native_load(email.PHASE0 / '10_normalize_threads.py', 'fixture_normalizer')
        verifier = self.native_load(email.PHASE0 / 'verify_normalization.py', 'fixture_normalization_gate')
        source_root = p['source'].parent
        log = self.root / 'logs/tsg/RAN/email/RAN1'
        def run(root, relative, *args):
            self.assertEqual(args, ('--wg', 'RAN1'))
            if relative.name == '08_build_threads.py':
                with patch.object(threader, 'source_path', return_value=source_root), \
                     patch.object(threader, 'derived_path', return_value=p['derived']), \
                     patch.object(threader, 'log_path', return_value=log):
                    self.assertTrue(threader.build_threads_for_wg('RAN1'))
            elif relative.name == '10_normalize_threads.py':
                work = p['work'] / 'native-normalize'
                work.mkdir(parents=True)
                with patch.object(normalizer, 'WORKSPACE_ROOT', self.root):
                    self.assertEqual(normalizer._normalize('RAN1', p['derived'] / 'threads', p['threads'].parent, work), 0)
            else:
                self.assertEqual(relative.name, 'verify_normalization.py')
                with patch.object(verifier, 'WORKSPACE_ROOT', self.root), \
                     patch.object(verifier, 'unit_path', return_value=p['threads'].parent), \
                     patch.object(verifier, 'derived_path', return_value=p['derived']), \
                     patch.object(verifier, 'audit_log_path', return_value=email._normalization_audit(self.root, 'RAN1').parent):
                    self.assertEqual(verifier._verify('RAN1'), 0)
        def load(relative, name):
            return normalizer if relative.name == '10_normalize_threads.py' else self.native_load(relative, name)
        with patch.object(email, 'run_cli', side_effect=run), \
             patch.object(email, 'load_module', side_effect=load), \
             patch.object(normalizer, 'load_spec_catalog', return_value=(None, {'status': 'unavailable'})), \
             redirect_stdout(io.StringIO()):
            result = email.normalize(self.root, self.scope, 'RAN1')
            checked = email.normalized_manifest(self.root, self.scope, 'RAN1')
        self.assertEqual(result['messages_in'], 1)
        return p, checked

    def test_all_five_wg_use_official_list_and_native_source_parser(self):
        for number in range(1, 6):
            wg = f'RAN{number}'
            scope = scope_for((wg, '2601A', 'first.2601A'))
            plan = email.preflight(self.root, scope, wg)
            self.assertEqual(plan['detail_urls'], [f'https://list.etsi.org/scripts/wa.exe?A2=3GPP_TSG_RAN_WG{number};first.2601A'])
            self.assertEqual(self.download(scope, wg)['messages'], 1)
            document = email.source_manifest(self.root, scope, wg)
            source = email._json(self.root, email._expected_sources(self.root, scope, wg)[0])
            self.assertEqual(source['body_plain'], email.load_module(email.PHASE0 / '03_crawl_message_detail.py',
                             'native_decode_fixture').decode_body(self.body, 'utf-8'))
            self.assertFalse(document['plan']['full_corpus_CQ_executed'])
            self.assertEqual(document['wg'], wg)

    def test_split_archive_and_exact_selection_without_cross_product(self):
        scope = scope_for(('RAN1', '2601A', 'first.2601A'), ('RAN3', '2601B_2', 'second.2601B_2'))
        self.assertEqual([row['msg_id'] for row in email.selected_messages(scope, 'RAN3')], ['second.2601B_2'])
        self.assertEqual(self.download(scope, 'RAN3')['messages'], 1)
        with self.assertRaises(email.Refused):
            email.selected_messages(scope, 'RAN2')

    def test_existing_shared_normalization_audit_is_preserved_before_new_build(self):
        audit = email._normalization_audit(self.root, 'RAN1')
        email.save_json(self.root, audit, {'previous_run': True})
        with patch.object(email.sources, 'require_empty_workspace') as common_guard:
            with self.assertRaisesRegex(email.Refused, '기존 메일 정규화'):
                email.require_empty_workspace(self.root, self.scope)
            common_guard.assert_called_once_with(self.root, self.scope)
        self.assertEqual(json.loads(audit.read_text()), {'previous_run': True})

    def test_url_plan_rejects_large_selection_and_foreign_body_selectors(self):
        with self.assertRaises(email.Refused):
            scope = scope_for(*[('RAN1', '2601A', f'm{n}.2601A') for n in range(33)])
            email.preflight(self.root, scope, 'RAN1')
        common = self.native_load(email.PHASE0 / 'common.py', 'fixture_source_common')
        good = body_url(self.row)
        for url in (good.replace('list.etsi.org', 'other.invalid'), good.replace('https:', 'http:'),
                    good.replace('WG1', 'WG2'), good.replace('ind2601A', 'ind2601B'),
                    good + '&A2=foreign', good + '&L=3GPP_TSG_RAN_WG1', good + '#fragment'):
            with self.subTest(url=url), self.assertRaises(email.Refused):
                email.validate_body_url(url, self.row, common.WG_LIST_NAMES)

    def test_native_source_bytes_manifest_resume_and_scope_are_bound(self):
        self.download()
        p = email.paths(self.root, self.scope, 'RAN1')
        before = email.file_manifest(self.root, email.all_files(self.root, p['source']))
        with patch.object(email, 'fetch_response', side_effect=AssertionError('resume fetched network')):
            self.assertTrue(email.download(self.root, self.scope, 'RAN1')['resumed'])
        self.assertEqual(before, email.file_manifest(self.root, email.all_files(self.root, p['source'])))
        source = email._expected_sources(self.root, self.scope, 'RAN1')[0]
        value = email._json(self.root, source)
        value['body_plain'] += ' changed'
        email.save_json(self.root, source, value)
        with self.assertRaises(email.Refused):
            email.source_manifest(self.root, self.scope, 'RAN1')

    def test_valid_sha_with_changed_decoded_body_still_fails_native_byte_comparison(self):
        self.download()
        p = email.paths(self.root, self.scope, 'RAN1')
        source = email._expected_sources(self.root, self.scope, 'RAN1')[0]
        value = email._json(self.root, source)
        value['body_plain'] = 'wrong body'
        email.save_json(self.root, source, value)
        path = p['work'] / 'source-manifest.json'
        manifest = email._json(self.root, path)
        manifest['files'][email.relative_file(self.root, source)] = email.file_hash(source)
        email.save_json(self.root, path, manifest)
        with self.assertRaisesRegex(email.Refused, '디코딩'):
            email.source_manifest(self.root, self.scope, 'RAN1')

    def test_unselected_source_file_or_missing_transfer_is_rejected(self):
        self.download()
        p = email.paths(self.root, self.scope, 'RAN1')
        extra = p['source'] / '2601A' / 'extra.2601A.json'
        email.save_json(self.root, extra, {'wg': 'RAN1'})
        with self.assertRaises(email.Refused):
            email.source_manifest(self.root, self.scope, 'RAN1')
        extra.unlink()
        path = p['work'] / 'source-manifest.json'
        manifest = email._json(self.root, path)
        manifest['transfers'] = []
        email.save_json(self.root, path, manifest)
        with self.assertRaises(email.Refused):
            email.source_manifest(self.root, self.scope, 'RAN1')

    def test_foreign_detail_body_is_rejected_before_body_transfer_or_source_write(self):
        bad = detail_html(self.row, body_url(self.row).replace('WG1', 'WG2'))
        with patch.object(email, 'fetch_response', return_value=(bad, 'utf-8')) as fetch:
            with self.assertRaises(email.Refused):
                email.download(self.root, self.scope, 'RAN1')
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(email.all_files(self.root, email.paths(self.root, self.scope, 'RAN1')['source']), [])

    @patch.dict('os.environ', SPECTRA_HTTP_USER_AGENT='SPECTRA/1.0 (approved)')
    def test_transfer_reads_are_capped_and_redirects_are_rejected(self):
        url = 'https://list.etsi.org/scripts/wa.exe?A3=ind2601A&L=3GPP_TSG_RAN_WG1'
        response = SimpleNamespace(status_code=200, url=url, headers={}, encoding='utf-8',
                                   iter_content=lambda **kw: iter([b'ab', b'cd']))
        get = Mock(side_effect=lambda *a, **kw: nullcontext(response))
        crawler = SimpleNamespace(_acquire_token=lambda: None, requests=SimpleNamespace(get=get))
        with self.assertRaises(email.Refused):
            email.fetch_response(crawler, url, 3)
        self.assertEqual(get.call_args.kwargs['headers'], {'User-Agent': 'SPECTRA/1.0 (approved)'})
        self.assertFalse(get.call_args.kwargs['allow_redirects'])
        response.headers = {'Content-Length': '100'}
        with self.assertRaises(email.Refused):
            email.fetch_response(crawler, url, 20)
        response.headers, response.status_code = {}, 302
        with self.assertRaises(email.Refused):
            email.fetch_response(crawler, url, 20)

    def test_native_quote_thread_and_normalization_all_fields_are_preserved(self):
        p, manifest = self.normalize()
        records = email.read_threads(self.root, self.scope, 'RAN1')
        self.assertEqual(records[0]['messages'][0]['body_original'], 'TS 38.214 beam report selected body.')
        self.assertEqual(records[0]['spec_anchors'], ['38.214'])
        self.assertEqual(manifest['counts']['dedup_removed'], 0)
        self.assertEqual(manifest['messages'], [self.row])
        self.assertIn(email.relative_file(self.root, p['threads']), manifest['files'])

    def test_native_dedup_keeps_selected_source_accounting(self):
        normalizer = self.native_load(email.PHASE0 / '10_normalize_threads.py', 'fixture_dedup')
        row = {'sender_raw': 'Synthetic Delegate', 'subject': 'same', 'date_parsed': None,
               'body_original': 'same body', 'msg_id': 'a.2601A', 'archive_code': '2601A'}
        draft = {'wg': 'RAN1', 'thread_key': 'same', 'messages': [row, dict(row, msg_id='b.2601B', archive_code='2601B')]}
        result = normalizer.build_record(draft)[0]
        self.assertEqual((result['messages_in'], result['total_messages'], result['dedup_removed']), (2, 1, 1))
        self.assertEqual(result['messages'][0]['duplicate_archive_codes'], ['2601B'])

    def test_native_normalization_gate_is_five_actual_checks(self):
        p, manifest = self.normalize()
        audit = email._json(self.root, email._normalization_audit(self.root, 'RAN1'))
        self.assertTrue(audit['all_pass'])
        self.assertEqual(len(audit['checks']), 5)
        self.assertTrue(all(row['pass'] for row in audit['checks']))
        self.assertIn(email.relative_file(self.root, email._normalization_audit(self.root, 'RAN1')), manifest['files'])

    def test_actual_native_payload_and_point_id_for_each_wg_without_model(self):
        p, _ = self.normalize()
        record = email.read_threads(self.root, self.scope, 'RAN1')[0]
        for number in range(1, 6):
            wg = f'RAN{number}'
            loader = email.native(wg, 2, 'qdrant/01_load_email_chunks.py')
            scope = scope_for((wg, '2601A', 'first.2601A'))
            jsonl = email.paths(self.root, scope, wg)['threads']
            jsonl.parent.mkdir(parents=True, exist_ok=True)
            jsonl.write_text(json.dumps(dict(record, wg=wg)) + '\n')
            with patch.object(email, 'native', return_value=loader), \
                 patch.object(loader, 'split_giant_section_v2', return_value=['actual selected body']), \
                 patch.object(loader, 'enforce_hard_max', side_effect=lambda rows, **kw: rows), \
                 patch.object(loader, 'count_tokens', return_value=3):
                _, actual = email.native_chunks(self.root, scope, wg)
                expected = loader.message_chunks(record['thread_key'], record['messages'][0], loader.thread_anchor_fields(record))
            self.assertEqual(actual[0]['payload'], expected[0][2])
            self.assertEqual(actual[0]['point_id'], loader.generate_point_id(expected[0][0]))
            self.assertEqual(actual[0]['payload']['specAnchors'], ['38.214'])

    def test_kg_cq_detects_missing_properties_links_and_extra_D(self):
        p, _ = self.normalize()
        rows = self.native_load(Path('scripts/tsg/RAN/email/common/phase-1/email_kg_rows.py'), 'fixture_kg_rows')
        expected = email.expected_kg(email.read_threads(self.root, self.scope, 'RAN1'), rows)
        email.verify_kg(expected, copy.deepcopy(expected))
        mutations = []
        missing = copy.deepcopy(expected)
        missing['nodes'].pop(next(iter(missing['nodes'])))
        mutations.append(missing)
        wrong = copy.deepcopy(expected)
        wrong['nodes'][next(iter(wrong['nodes']))]['subject'] = 'wrong'
        mutations.append(wrong)
        missing_edge = copy.deepcopy(expected)
        missing_edge['edges'].clear()
        mutations.append(missing_edge)
        extra = copy.deepcopy(expected)
        extra['nodes'][('Spec', '38.214')] = {'specNumber': '38.214'}
        mutations.append(extra)
        for actual in mutations:
            with self.assertRaises(email.Refused):
                email.verify_kg(expected, actual)

    def test_point_id_payload_complete_inventory_and_vector_shape_are_required(self):
        document = {'point_id': 10, 'payload': {'chunkId': 'message#0', 'text': 'actual body'}}
        point = SimpleNamespace(id=10, payload=document['payload'], vector=[1.0, 0.0])
        client = SimpleNamespace(get_collections=lambda: SimpleNamespace(collections=[SimpleNamespace(name='ran1_email_chunks')]),
            get_collection=lambda name: SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(
                vectors=SimpleNamespace(size=2, distance='Cosine')))),
            scroll=lambda **kw: ([point], None))
        loader = SimpleNamespace(COLLECTION='ran1_email_chunks', EMBED_DIM=2)
        self.assertEqual(email.verify_vectors(client, loader, [document]), {10: [1.0, 0.0]})
        for key, bad in (('id', 11), ('payload', dict(document['payload'], text='wrong')),
                         ('payload', {'chunkId': 'message#0'}), ('vector', [float('nan'), 0.0]),
                         ('vector', [0.0, 0.0]), ('vector', [1.0])):
            original = getattr(point, key)
            setattr(point, key, bad)
            with self.subTest(key=key, bad=bad), self.assertRaises(email.Refused):
                email.verify_vectors(client, loader, [document])
            setattr(point, key, original)
        client.scroll = lambda **kw: ([], None)
        with self.assertRaises(email.Refused):
            email.verify_vectors(client, loader, [document])
        client.get_collections = lambda: SimpleNamespace(collections=[SimpleNamespace(name='ran1_ts_sections')])
        client.count = lambda **kw: SimpleNamespace(count=1)
        with self.assertRaisesRegex(email.Refused, '다른 자료'):
            email.verify_vectors(client, loader, [document], partial=True)

    def test_empty_pages_cannot_cycle_forever(self):
        offsets = iter(['first', 'second', 'first'])
        client = SimpleNamespace(scroll=lambda **kw: ([], next(offsets)))
        with self.assertRaises(email.Refused):
            list(email._scroll(client, 'ran1_email_chunks'))

    def test_exact_search_checks_scores_ranking_and_outside_archive(self):
        from common import embedding_registry
        documents = [{'point_id': i, 'text': 'selected body query',
                      'payload': {'chunkId': f'm#{i}', 'archiveCode': '2601A'}} for i in range(1, 5)]
        vectors = {1: [1.0, 0.0], 2: [0.8, 0.6], 3: [0.6, 0.8], 4: [0.0, 1.0]}
        bad = [None]
        def query(**kwargs):
            outside = kwargs['query_filter'] is not None and kwargs['query_filter'].must[0].match.value.startswith('__')
            ids = [] if outside else [1, 2, 3]
            if bad[0] == 'wrong rank' and ids:
                ids = [1, 2, 4]
            points = [SimpleNamespace(id=i, score=vectors[i][0], payload=documents[i - 1]['payload']) for i in ids]
            if bad[0] == 'wrong score' and points:
                points[0].score = 0.5
            return SimpleNamespace(points=points)
        client = SimpleNamespace(query_points=query)
        loader = SimpleNamespace(COLLECTION='ran1_email_chunks', EMBED_DIM=2)
        with patch.object(embedding_registry, 'embed_query_local', return_value=[1.0, 0.0]):
            probes = email.verify_search(client, loader, documents, vectors)
            self.assertEqual([row['hits'] for row in probes], [3, 3, 0])
            self.assertNotIn('query', probes[0])
            for mutation in ('wrong rank', 'wrong score'):
                bad[0] = mutation
                with self.assertRaises(email.Refused):
                    email.verify_search(client, loader, documents, vectors)

    def test_document_vector_samples_keep_native_text_once_per_message_identity(self):
        from common.email_vectors import build_message_chunks
        identity = self.native_load(email.PHASE0 / 'message_identity.py', 'fixture_vector_sample_identity')
        documents, expected = [], {}
        for thread, mid, texts in (
                ('thread-a', 'first.2601A', ['  native first input\n' + '본문' * 400, 'second chunk']),
                ('thread-a', 'second.2601A', ['other message']),
                ('thread-b', 'first.2601A', ['same source ID in a different thread'])):
            message_id = identity.message_key(thread, mid)
            rows = build_message_chunks(thread, {'msg_id': mid, 'index': 0}, ([], [], []),
                message_id=message_id, sender_key='synthetic', chunks=texts,
                chunk_key=identity.chunk_key, text_sha=lambda text: hashlib.sha256(text.encode()).hexdigest(),
                count_tokens=lambda text: 1)
            for chunk_id, text, payload in rows:
                point_id = int(hashlib.md5(chunk_id.encode()).hexdigest()[:16], 16)
                documents.append({'point_id': point_id, 'text': text, 'payload': payload})
            expected[documents[-len(rows)]['point_id']] = texts[0]
        self.assertEqual(email.document_vector_samples(documents), expected)
        self.assertEqual(len(expected), 3)
        documents[0]['payload']['messageId'] = ''
        with self.assertRaisesRegex(email.Refused, '메시지 신원'):
            email.document_vector_samples(documents)

    def test_cq_checks_document_encoder_samples_and_propagates_mismatch(self):
        documents = [
            {'point_id': 10, 'text': '  complete native input\n' + '본문' * 400,
             'payload': {'messageId': 'thread#first'}},
            {'point_id': 11, 'text': 'second chunk', 'payload': {'messageId': 'thread#first'}},
            {'point_id': 20, 'text': 'other message', 'payload': {'messageId': 'thread#second'}}]
        loader = SimpleNamespace(COLLECTION='ran1_email_chunks')
        vectors = {10: [1.0, 0.0], 11: [0.8, 0.6], 20: [0.0, 1.0]}
        evidence = [{'point_id': 10, 'input_sha256': 'synthetic-first'},
                    {'point_id': 20, 'input_sha256': 'synthetic-second'}]
        closed = []
        client = SimpleNamespace(close=lambda: closed.append(True))
        with patch.object(email, 'chunk_documents', return_value=(loader, documents)), \
             patch.object(email, '_graph', return_value=nullcontext(object())), \
             patch.object(email, '_expected_kg', return_value={}), \
             patch.object(email, '_read_graph', return_value={}), \
             patch.object(email, 'verify_kg', return_value={}), \
             patch('qdrant_client.QdrantClient', return_value=client), \
             patch.object(email, 'verify_vectors', return_value=vectors), \
             patch.object(email.sources, 'verify_document_vector_samples', return_value=evidence) as check, \
             patch.object(email, 'verify_search', return_value=[]) as search, \
             patch.object(email, 'normalized_manifest', return_value={'counts': {}}):
            result = email.cq(self.root, self.scope, 'RAN1')
            check.assert_called_once_with(loader.COLLECTION,
                {10: documents[0]['text'], 20: documents[2]['text']}, vectors)
            self.assertIs(result['document_vector_samples'], evidence)
            self.assertFalse(result['retrieval_relevance_evaluation'])
            self.assertFalse(result['full_corpus_CQ_executed'])
            search.reset_mock()
            check.side_effect = email.Refused('문서 벡터 불일치')
            with self.assertRaisesRegex(email.Refused, '문서 벡터 불일치'):
                email.cq(self.root, self.scope, 'RAN1')
            search.assert_not_called()
        self.assertEqual(closed, [True, True])

    def test_all_five_native_KG_dispatches_receive_standalone_and_scoped_input(self):
        p, _ = self.normalize()
        record = email.read_threads(self.root, self.scope, 'RAN1')[0]
        rows = self.native_load(Path('scripts/tsg/RAN/email/common/phase-1/email_kg_rows.py'), 'dispatch_rows')
        for number in range(1, 6):
            wg = f'RAN{number}'
            scope = scope_for((wg, '2601A', 'first.2601A'))
            jsonl = email.paths(self.root, scope, wg)['threads']
            jsonl.parent.mkdir(parents=True, exist_ok=True)
            current = dict(record, wg=wg)
            jsonl.write_text(json.dumps(current) + '\n')
            expected = email.expected_kg([current], rows)
            loader = email.native(wg, 1, 'neo4j/01_load_email_kg.py')
            with patch.object(email, 'normalized_manifest', return_value={}), \
                 patch.object(email, 'native', return_value=loader), \
                 patch.object(email, '_graph', side_effect=lambda *a: nullcontext(object())), \
                 patch.object(email, '_read_graph', return_value=expected), \
                 patch.object(loader, '_load', return_value={'profile': 'standalone_email'}) as load:
                result = email.load(self.root, scope, wg)
            args, summary = load.call_args.args
            self.assertEqual(args.jsonl, jsonl)
            self.assertTrue(args.standalone)
            self.assertFalse(args.prune_absent)
            self.assertFalse(args.dry_run)
            self.assertEqual(result['D_nodes'], 0)

    def test_all_five_email_provisions_explicitly_omit_formal_import(self):
        for number in range(1, 6):
            wg = f'RAN{number}'
            scope = scope_for((wg, '2601A', 'first.2601A'))
            result = {'neo4j': wg, 'neo4j_mode': 'create', 'qdrant': 'shared'}
            with patch.object(email, 'normalized_manifest', return_value={}) as manifest, \
                 patch.object(email.sources, 'provision', return_value=result) as provision:
                self.assertIs(email.provision(self.root, scope, wg), result)
            manifest.assert_called_once_with(self.root, scope, wg)
            provision.assert_called_once_with(self.root, scope, wg, phase=None,
                runner=email.run_cli, module_loader=email.load_module)

    def test_email_provision_requires_normalized_input_before_services(self):
        with patch.object(email, 'normalized_manifest', side_effect=email.Refused('정규 메일 계약 실패')), \
             patch.object(email.sources, 'provision') as provision:
            with self.assertRaisesRegex(email.Refused, '정규 메일 계약'):
                email.provision(self.root, self.scope, 'RAN1')
        provision.assert_not_called()

    def test_running_state_alone_does_not_authorize_direct_adapter(self):
        with patch.object(email, 'require_inherited_lock', side_effect=email.Refused('상속 잠금 필요')) as lock, \
             patch.object(email.bs, 'load_contract') as contract, redirect_stderr(io.StringIO()):
            self.assertEqual(email.main(['--action', 'download', '--wg', 'RAN1']), 2)
        lock.assert_called_once()
        contract.assert_not_called()


class StandaloneLoaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.input = email.load_module(Path('scripts/tsg/RAN/email/common/phase-1/email_kg_input.py'), 'fixture_email_input')
        cls.loader = email.load_module(Path('scripts/tsg/RAN/email/common/phase-1/email_kg_loader.py'), 'fixture_email_engine')
        cls.rows = email.load_module(Path('scripts/tsg/RAN/email/common/phase-1/email_kg_rows.py'), 'fixture_email_rows_engine')

    def test_full_contact_gate_remains_mandatory_and_standalone_requires_empty_maps(self):
        summary = {'senders': {'delegate'}, 'dated_senders': set(), 'undated_anchors': {'38.214'}}
        with self.assertRaisesRegex(ValueError, 'Contact'):
            self.input.validate_references(summary, set(), {})
        self.input.validate_references(summary, set(), {}, standalone=True)
        for hubs, contacts in (({'38.214'}, {}), (set(), {'delegate': ['contact-id']})):
            with self.assertRaisesRegex(ValueError, '빈 D'):
                self.input.validate_references(summary, hubs, contacts, standalone=True)

    def fixture(self, *, outside=0, foreign_relation=0):
        record = {'thread_key': 'synthetic thread', 'wg': 'RAN1', 'subject': 'selected body',
            'total_messages': 1, 'participant_count': 1, 'overmerge_suspect': False,
            'messages': [{'msg_id': 'a.2601A', 'sender_raw': 'Synthetic Delegate', 'index': 0,
                          'archive_code': '2601A', 'subject': 'selected body'}]}
        writes = []
        class Session:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def run(self, query, **kwargs): return []
        driver = SimpleNamespace(close=lambda: None)
        def scalar(driver, query, **params):
            if 'size(labels(n))' in query: return outside
            if 'WHERE NOT type(r)' in query: return foreign_relation
            if query == 'MATCH (n) RETURN count(n)': return 3 if writes else 0
            if 'MATCH (n:' in query: return 1
            return 1 if 'IN_THREAD' in query or 'SENT_BY' in query else 0
        settings = self.loader.KGSettings(Path('/fixture'), 'RAN1', 'bolt://fixture', 500,
            1.0, 'semi-official', 'active', 'semi-official', 'provisional',
            frozenset({'active', 'provisional'}), frozenset({'semi-official'}), email.E_LABELS)
        services = self.loader.KGServices(load_environment=lambda *a: None,
            open_driver=lambda *a, **kw: driver, auth=lambda: ('fixture', 'fixture'),
            session=lambda d: Session(), write=lambda *a, **kw: writes.append((a, kw)), scalar=scalar,
            rows=lambda *a, **kw: [], attached=lambda *a: {}, absent=lambda *a: {},
            stream=lambda p: iter([record]), to_message=self.rows.to_message, to_thread=self.rows.to_thread,
            validate_references=self.input.validate_references, identity=self.rows.message_identity)
        return settings, services, writes

    def test_standalone_native_engine_loads_E_only_and_full_empty_D_never_writes(self):
        summary = {'senders': {'synthetic delegate'}, 'dated_senders': set(), 'undated_anchors': set()}
        for standalone in (False, True):
            settings, services, writes = self.fixture()
            args = SimpleNamespace(jsonl=Path('/fixture/input.jsonl'), prune_absent=False, dry_run=False)
            if standalone:
                args.standalone = True
            with redirect_stdout(io.StringIO()):
                if standalone:
                    result = self.loader.load_email_kg(args, summary, settings, services)
                    self.assertEqual(result['profile'], 'standalone_email')
                    self.assertEqual((result['anchors'], result['contact_anchors']), (0, 0))
                    self.assertIsNone(result['contact_relevance_score'])
                    self.assertTrue(any(args[1] == self.loader.NODE_BATCH_CY for args, kw in writes))
                else:
                    with self.assertRaisesRegex(ValueError, 'Contact'):
                        self.loader.load_email_kg(args, summary, settings, services)
                    self.assertEqual(writes, [])

    def test_standalone_refuses_D_and_non_native_relationships_before_writes(self):
        for values in ({'outside': 1}, {'foreign_relation': 1}):
            settings, services, writes = self.fixture(**values)
            args = SimpleNamespace(jsonl=Path('/fixture/input.jsonl'), prune_absent=False, dry_run=False, standalone=True)
            with self.assertRaises(ValueError), redirect_stdout(io.StringIO()):
                self.loader.load_email_kg(args, {}, settings, services)
            self.assertEqual(writes, [])


if __name__ == '__main__':
    unittest.main()
