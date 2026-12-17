"""Exercise injection verifiers with synthetic graph and retrieval records."""
import importlib.abc
import importlib.util
from collections import Counter
from contextlib import ExitStack, nullcontext, redirect_stdout
import io
import json
import os
import shutil
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = next(p for p in Path(__file__).resolve().parents if (p / '.git').exists())


class StubLoader(importlib.abc.Loader):
    def create_module(self, spec):
        return None

    def exec_module(self, module):
        pass


class Session:
    def __init__(self, records):
        self.records = records
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def run(self, query, **params):
        self.queries.append(query)
        return SimpleNamespace(data=lambda: self.records)


class InjectionCQBoundaryTests(unittest.TestCase):
    def load(self, wg):
        path = ROOT / f'scripts/tsg/RAN/email/RAN{wg}/phase-5/validation/01_validate_injection_cq.py'
        spec = importlib.util.spec_from_file_location(f'injection_fixture_{wg}', path)
        module = importlib.util.module_from_spec(spec)
        original_spec = importlib.util.spec_from_file_location
        original_read = Path.read_text

        def file_spec(name, source, *args, **kwargs):
            if name in ('deliberation_context', 'generate_answer_gate'):
                return importlib.util.spec_from_loader(name, StubLoader())
            return original_spec(name, source, *args, **kwargs)

        def read(path, *args, **kwargs):
            if path.name == 's3_injection_manifest.json':
                return json.dumps(dict(hard=dict(theta_approve=dict(tdoc=.5, resolution=.5, section=.5))))
            if path.name == 's3_theta_manifest.json':
                return '{}'
            return original_read(path, *args, **kwargs)

        with (patch.dict(os.environ), patch.object(sys, 'path', list(sys.path)),
              patch.object(importlib.util, 'spec_from_file_location', side_effect=file_spec),
              patch.object(Path, 'read_text', read)):
            spec.loader.exec_module(module)
        return module

    def test_section_ground_truth_uses_exact_spec_relationship(self):
        for wg in range(1, 6):
            with self.subTest(wg=wg):
                module = self.load(wg)
                row = dict(chunkId='chunk', d_entity='38.521-1-4', channel='section')
                module.dc._extract_d_entities = lambda _: dict(tdocs=[], resolutions=[], sections=[('38.521-1', '4')], specs=[])
                module.dc._reverse_join_hard = lambda *args: [row]
                module.dc._reverse_join_easy = lambda *args: []
                session = Session([dict(cid='chunk', de='38.521-1-4', ch='section', st='candidate', rel=.8)])
                driver = SimpleNamespace(session=lambda **kwargs: session)
                build = dict(_deliberation_meta=dict(
                    hard=dict(candidates_after_theta=1, kept_after_topk=1, injected_after_qdrant=1),
                    easy=dict(candidates=0, injected_after_cap=0)))
                self.assertTrue(module.cq_5_1(driver, {}, build)['pass'])
                self.assertIn('BELONGS_TO_SPEC', session.queries[0])
                self.assertIn('sp.specNumber=p[0]', session.queries[0])
                self.assertNotIn('STARTS WITH', session.queries[0])

    def test_real_hit_rejects_degraded_easy_and_nonfinite_scores(self):
        for wg in range(1, 6):
            with self.subTest(wg=wg):
                module = self.load(wg)
                module.dc.SEM_CHANNELS = ('tdoc', 'resolution', 'section')
                module._qdrant_payload = lambda _: dict(chunkId='chunk', text='body')
                hard = dict(deliberation_chunkId='chunk', text='body', channel='tdoc', d_entity='R1-1', relevance_score=.8)
                build = dict(_deliberation_context=[hard], _deliberation_threads=[],
                             _deliberation_meta=dict(method='score-bearing'))
                session = Session([dict(rel=.8)])
                driver = SimpleNamespace(session=lambda **kwargs: session)
                self.assertTrue(module.cq_5_6(driver, build)['pass'])
                build['_deliberation_threads'] = dict(status='unavailable')
                self.assertFalse(module.cq_5_6(driver, build)['pass'])
                build['_deliberation_threads'] = []
                for score in (float('inf'), float('nan'), True, '.8', None):
                    hard['relevance_score'] = score
                    session.records = [dict(rel=score)]
                    self.assertFalse(module.cq_5_6(driver, build)['pass'])

    def test_ran2_independent_payload_lookup_rejects_ambiguous_chunk(self):
        module = self.load(2)
        module.dc.QDRANT, module.dc.EMAIL_COLL = 'http://example.invalid', 'synthetic'
        payload = dict(chunkId='chunk', text='body')
        for count in (0, 1, 2):
            response = dict(result=dict(points=[dict(payload=payload) for _ in range(count)]))
            with patch.object(module.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(response).encode())) as fetch:
                actual = module._qdrant_payload('chunk')
            self.assertEqual(actual, payload if count == 1 else None)
            self.assertEqual(json.loads(fetch.call_args.args[0].data)['limit'], 2)
        response = dict(result=dict(points=[dict(payload=payload)], next_page_offset='more'))
        with patch.object(module.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(response).encode())):
            self.assertIsNone(module._qdrant_payload('chunk'))

    def test_all_wg_independent_payload_identity_and_ambiguity(self):
        for wg in range(1, 6):
            with self.subTest(wg=wg):
                self._assert_independent_payload_identity_and_ambiguity(wg)

    def _assert_independent_payload_identity_and_ambiguity(self, wg):
        module = self.load(wg)
        module.dc.QDRANT, module.dc.EMAIL_COLL = 'http://example.invalid', 'synthetic'
        payload = dict(chunkId='chunk', text='body')
        responses = [(dict(points=[]), None),
                     (dict(points=[dict(payload=payload)]), payload),
                     (dict(points=[dict(payload=payload)] * 2), None),
                     (dict(points=[dict(payload=payload)], next_page_offset='more'), None),
                     (dict(points=[dict(payload=dict(chunkId='other', text='body'))]), None),
                     (dict(points=[dict(payload=None)]), None)]
        module.dc.SEM_CHANNELS = ('tdoc', 'resolution', 'section')
        sessions = []
        def read_session(**options):
            sessions.append(options)
            return Session([dict(rel=.8)])
        driver = SimpleNamespace(session=read_session)
        build = dict(_deliberation_context=[dict(deliberation_chunkId='chunk', text='body', channel='tdoc',
                                                d_entity='R1-1', relevance_score=.8)],
                     _deliberation_threads=[], _deliberation_meta=dict(method='score-bearing'))
        for result, expected in responses:
            with patch.object(module.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(dict(result=result)).encode())) as fetch:
                self.assertEqual(module._qdrant_payload('chunk'), expected)
                self.assertEqual(json.loads(fetch.call_args.args[0].data)['limit'], 2)
            with patch.object(module.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(dict(result=result)).encode())):
                self.assertEqual(module.cq_5_6(driver, build)['pass'], expected is not None)
        self.assertTrue(sessions)
        self.assertTrue(all(options == dict(default_access_mode=module.READ_ACCESS) for options in sessions))

    def test_all_wg_main_publication_and_driver_recovery(self):
        for wg in range(1, 6):
            with self.subTest(wg=wg):
                self._assert_main_publication_and_driver_recovery(wg)

    def _assert_main_publication_and_driver_recovery(self, wg):
        module = self.load(wg)
        sys.path.insert(0, str(ROOT / "scripts/common"))
        from common import atomic_io
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            stack.enter_context(redirect_stdout(io.StringIO()))
            stack.enter_context(patch.object(module, 'RESULTS_DIR', root))
            module._MAN = dict(hard=dict(per_channel_topk_p99={}, global_topk_p99=None),
                               easy=dict(per_spec_cap=None))
            module.dc.NEO4J_URI = 'synthetic'
            auth = stack.enter_context(patch.object(module.credentials, 'neo4j_auth', return_value=('fixture', 'fixture')))
            module.dc._extract_d_entities = lambda log: {}
            module.dc.build_deliberation_context = lambda log: dict(_deliberation_context=[], _deliberation_threads=[])
            fix = dict(sections=[], specs=[], tdocs=[], resolutions=[])
            stack.enter_context(patch.object(module, 'sample_fixtures', return_value=fix))
            # Explicit predicate stubs isolate main's publication/lifecycle boundary.
            verdict = dict(actual={}, expected='synthetic boundary', **{'pass': True})
            for number in range(1, 8):
                stack.enter_context(patch.object(module, f'cq_5_{number}', return_value=verdict))
            drivers = []
            def connect(*args, **kwargs):
                self.assertEqual(kwargs['auth'], auth.return_value)
                driver = SimpleNamespace(closed=False)
                driver.close = lambda: setattr(driver, 'closed', True)
                drivers.append(driver)
                return driver
            stack.enter_context(patch.object(module.GraphDatabase, 'driver', side_effect=connect))
            self.assertEqual(module.main(), 0)
            paths = [root / name for name in ('cq_injection_results.json', 'cq_test_dataset.json')]
            normal = [p.read_bytes() for p in paths]
            self.assertEqual(module.main(), 0)
            self.assertEqual([p.read_bytes() for p in paths], normal)
            for operation in ('fsync', 'replace'):
                for failure in (OSError, KeyboardInterrupt):
                    with patch.object(atomic_io.os, operation, side_effect=failure('synthetic publication')):
                        with self.assertRaises(failure): module.main()
                    self.assertEqual([p.read_bytes() for p in paths], normal)
                    self.assertFalse(list(root.glob('.*.tmp')))
                    self.assertEqual(module.main(), 0)
            for failure in (OSError, KeyboardInterrupt):
                with patch.object(module, 'sample_fixtures', side_effect=failure('synthetic query')):
                    with self.assertRaises(failure): module.main()
                self.assertEqual([p.read_bytes() for p in paths], normal)
                self.assertEqual(module.main(), 0)
            with patch.object(module, 'cq_5_6', return_value=dict(actual={}, expected='missing', **{'pass': False})):
                self.assertEqual(module.main(), 1)
                self.assertFalse(json.loads(paths[0].read_text())['metadata']['gate_100pct'])
            self.assertEqual(module.main(), 0)
            self.assertEqual([p.read_bytes() for p in paths], normal)
            self.assertTrue(all(driver.closed for driver in drivers))


    def test_all_wg_native_counts_and_threshold_equality(self):
        for wg in range(1, 6):
            with self.subTest(wg=wg):
                self._assert_native_counts_and_threshold_equality(wg)

    def _assert_native_counts_and_threshold_equality(self, wg):
        module = self.load(wg)
        row = dict(chunkId='chunk', d_entity='38.521-1-4', channel='section')
        module.dc._extract_d_entities = lambda _: dict(tdocs=[], resolutions=[], sections=[('38.521-1', '4')], specs=[])
        module.dc._reverse_join_hard = lambda *args: [row]
        module.dc._reverse_join_easy = lambda *args: []
        session = Session([dict(cid='chunk', de='38.521-1-4', ch='section', st='candidate', rel=.8)])
        driver = SimpleNamespace(session=lambda **kwargs: session)
        hard = dict(candidates_after_theta=1, kept_after_topk=1, injected_after_qdrant=1)
        easy = dict(candidates=0, injected_after_cap=0)
        build = dict(_deliberation_meta=dict(hard=hard, easy=easy))
        self.assertTrue(module.cq_5_1(driver, {}, build)['pass'])
        for counts, field in ((hard, 'candidates_after_theta'), (hard, 'kept_after_topk'),
                              (hard, 'injected_after_qdrant'), (easy, 'candidates'), (easy, 'injected_after_cap')):
            previous = counts[field]
            for invalid in (bool(previous), float(previous), str(previous), -1):
                counts[field] = invalid
                self.assertFalse(module.cq_5_1(driver, {}, build)['pass'])
            counts[field] = previous
            self.assertTrue(module.cq_5_1(driver, {}, build)['pass'])
        hard['truncation'] = dict(per_channel_truncated=dict(section=0), global_truncated=0)
        easy['truncation'] = dict(per_spec_truncated={'38.521-1': 0})
        for counts, field in ((hard['truncation'], 'global_truncated'),
                              (hard['truncation']['per_channel_truncated'], 'section'),
                              (easy['truncation']['per_spec_truncated'], '38.521-1')):
            for invalid in (False, 0., '0', -1):
                counts[field] = invalid
                self.assertFalse(module.cq_5_1(driver, {}, build)['pass'])
            counts[field] = 0
            self.assertTrue(module.cq_5_1(driver, {}, build)['pass'])
        module.dc._load_manifest = lambda: dict(theta_approve=dict(tdoc=1., resolution=.5, section=.5))
        module._E4 = dict(theta=dict(approve={ch: dict(theta=1. if ch == 'tdoc' else .5) for ch in module.CHANNELS}))
        original_read = Path.read_text
        def read(path, *args, **kwargs):
            return '# fixture pipeline source' if path == module.PIPELINE / 'deliberation_context.py' else original_read(path, *args, **kwargs)
        with patch.object(Path, 'read_text', read):
            for invalid in (True, '1', float('nan'), float('inf')):
                module.THETA['tdoc'] = invalid
                self.assertFalse(module.cq_5_2()['pass'])
            module.THETA['tdoc'] = 1.
            self.assertTrue(module.cq_5_2()['pass'])
        result = SimpleNamespace(single=lambda: dict(c=False))
        official_driver = SimpleNamespace(session=lambda **kwargs: nullcontext(SimpleNamespace(run=lambda *args, **kwargs: result)))
        blocks = dict(_deliberation_context=[], _deliberation_threads=[])
        self.assertFalse(module.cq_5_3(official_driver, blocks)['pass'])
        result.single = lambda: dict(c=0)
        self.assertTrue(module.cq_5_3(official_driver, blocks)['pass'])

    def test_all_wg_changed_generation_publication_rollback_and_recovery(self):
        for wg in range(1, 6):
            with self.subTest(wg=wg):
                self._assert_changed_generation_publication_rollback_and_recovery(wg)

    def _assert_changed_generation_publication_rollback_and_recovery(self, wg):
        module = self.load(wg)
        with tempfile.TemporaryDirectory() as td, patch.object(module, 'RESULTS_DIR', Path(td)):
            root = Path(td)
            names = ('cq_injection_results.json', 'cq_test_dataset.json')
            old = {name: dict(generation='old', artifact=name) for name in names}
            new = {name: dict(generation='new', artifact=name) for name in names}
            module._publish_results(old)
            for name in names: (root / name).chmod(0o640)
            previous = {name: (root / name).read_bytes() for name in names}
            replace = module.os.replace
            for target in names:
                for timing in ('before', 'after'):
                    for exception in (OSError, KeyboardInterrupt):
                        fired = False
                        def fail(source, destination):
                            nonlocal fired
                            destination = Path(destination)
                            if destination == root / target and not fired:
                                fired = True
                                if timing == 'after': replace(source, destination)
                                raise exception('synthetic generation publication')
                            return replace(source, destination)
                        with patch.object(module.os, 'replace', side_effect=fail):
                            with self.assertRaises(exception): module._publish_results(new)
                        self.assertTrue(fired)
                        self.assertEqual(previous, {name: (root / name).read_bytes() for name in names})
                        self.assertTrue(all((root / name).stat().st_mode & 0o777 == 0o640 for name in names))
                        self.assertFalse(list(root.glob('.json-set-*')))
                        module._publish_results(new)
                        self.assertTrue(all(json.loads((root / name).read_text())['generation'] == 'new' for name in names))
                        module._publish_results(old)
            def double_failure(source, destination):
                destination = Path(destination)
                if destination == root / names[1] and Path(source).parent.name == 'new':
                    raise OSError('synthetic second artifact failure')
                if destination == root / names[0] and Path(source).parent.name == 'previous':
                    raise OSError('synthetic rollback failure')
                return replace(source, destination)
            with patch.object(module.os, 'replace', side_effect=double_failure):
                with self.assertRaisesRegex(RuntimeError, '복구 파일 보존'):
                    module._publish_results(new)
            scratch, = root.glob('.json-set-*')
            self.assertEqual((scratch / 'previous' / names[0]).read_bytes(), previous[names[0]])
            self.assertEqual((root / names[1]).read_bytes(), previous[names[1]])
            replace(scratch / 'previous' / names[0], root / names[0])
            shutil.rmtree(scratch)
            module._publish_results(new)
            for name in names: (root / name).unlink()
            def absent_failure(source, destination):
                if Path(destination) == root / names[1]: raise KeyboardInterrupt('synthetic first generation failure')
                return replace(source, destination)
            with patch.object(module.os, 'replace', side_effect=absent_failure):
                with self.assertRaises(KeyboardInterrupt): module._publish_results(new)
            self.assertTrue(all(not (root / name).exists() for name in names))
            self.assertFalse(list(root.glob('.json-set-*')))
            module._publish_results(new)

    def test_all_wg_actual_predicates_connected_main_and_ambiguous_hit_retry(self):
        for wg in range(1, 6):
            with self.subTest(wg=wg):
                self._assert_actual_predicates_connected_main_and_ambiguous_hit_retry(wg)

    def _assert_actual_predicates_connected_main_and_ambiguous_hit_retry(self, wg):
        module = self.load(wg)
        entity = f'R{wg}-1'
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            stack.enter_context(redirect_stdout(io.StringIO()))
            stack.enter_context(patch.object(module, 'RESULTS_DIR', root))
            module._E4 = dict(theta=dict(approve={ch: dict(theta=.5) for ch in module.CHANNELS}))
            module._MAN = dict(hard=dict(per_channel_topk_p99={}, global_topk_p99=None), easy=dict(per_spec_cap=None))
            dc = module.dc
            dc.NEO4J_URI = 'synthetic'
            auth = stack.enter_context(patch.object(module.credentials, 'neo4j_auth', return_value=('fixture', 'fixture')))
            dc._MANIFEST = root / 'synthetic_manifest.json'
            dc.QDRANT, dc.EMAIL_COLL = 'http://example.invalid', 'synthetic'
            dc.SEM_CHANNELS = module.CHANNELS
            dc._load_manifest = lambda: dict(theta_approve=module.THETA)
            hard = dict(deliberation_chunkId='chunk', text='body', channel='tdoc',
                        d_entity=entity, relevance_score=.8, source_tier='informal', citation='deliberation=chunk')
            meta = dict(method='score-bearing', hard=dict(candidates_after_theta=1, kept_after_topk=1,
                        injected_after_qdrant=1, qdrant_missing_chunkIds=[],
                        truncation=dict(per_channel_truncated={}, global_truncated=0)),
                        easy=dict(candidates=0, injected_after_cap=0, truncation=dict(per_spec_truncated={})))
            def extract(log):
                return dict(tdocs=[r['tdocNumber'] for r in log.get('_fixtures', {}).get('tdocs', [])],
                            resolutions=[], sections=[], specs=[])
            dc._extract_d_entities = extract
            dc._reverse_join_hard = lambda driver, entities, theta: [dict(chunkId='chunk', d_entity=entity, channel='tdoc')]
            dc._reverse_join_easy = lambda driver, specs: []
            # Pipeline/grounding adapters are synthetic; every validator predicate below is actual.
            def build(log):
                if dc.NEO4J_URI == 'bolt://localhost:9' or dc._MANIFEST.name.startswith('__nonexistent'):
                    return dict(_deliberation_context=dict(status='unavailable'),
                                _deliberation_threads=dict(status='unavailable'), _deliberation_meta={})
                selected = extract(log)['tdocs'] == [entity]
                return dict(_deliberation_context=[hard] if selected else [],
                            _deliberation_threads=[], _deliberation_meta=meta)
            dc.build_deliberation_context = build
            module.ga.validate_grounding = lambda answer, path: dict(
                missing_deliberation_ids=['deadbeefdeadbeef#deadbeefdead#9'] if 'deadbeef' in answer else [])
            drivers, sessions = [], []
            def query(cypher, **params):
                if 'RETURN DISTINCT t.tdocNumber AS td' in cypher: rows = [dict(td=entity)]
                elif 'RETURN DISTINCT' in cypher: rows = []
                elif 'RETURN a.context_chunk_id AS cid' in cypher:
                    rows = [dict(cid='chunk', de=entity, ch='tdoc', st='candidate', rel=.8)]
                elif 'RETURN a.relevance_score AS rel' in cypher: rows = [dict(rel=.8)]
                elif "source_tier='official'" in cypher: rows = [dict(c=0)]
                else: raise AssertionError(cypher)
                return SimpleNamespace(data=lambda: rows, single=lambda: rows[0] if rows else None)
            def connect(*args, **kwargs):
                self.assertEqual(kwargs['auth'], auth.return_value)
                def session(**options):
                    sessions.append(options)
                    return nullcontext(SimpleNamespace(run=query))
                driver = SimpleNamespace(session=session, closed=False)
                driver.close = lambda: setattr(driver, 'closed', True)
                drivers.append(driver)
                return driver
            stack.enter_context(patch.object(module.GraphDatabase, 'driver', side_effect=connect))
            read_text = Path.read_text
            def read(path, *args, **kwargs):
                return '# synthetic pipeline source' if path == module.PIPELINE / 'deliberation_context.py' else read_text(path, *args, **kwargs)
            stack.enter_context(patch.object(Path, 'read_text', read))
            count = 1
            def fetch(*args, **kwargs):
                return io.BytesIO(json.dumps(dict(result=dict(points=[dict(payload=dict(chunkId='chunk', text='body'))] * count))).encode())
            stack.enter_context(patch.object(module.urllib.request, 'urlopen', side_effect=fetch))
            self.assertEqual(module.main(), 0)
            result = root / 'cq_injection_results.json'
            normal = result.read_bytes()
            self.assertEqual(json.loads(normal)['metadata']['passed'], 7)
            count = 2
            self.assertEqual(module.main(), 1)
            failed = json.loads(result.read_text())
            self.assertFalse(failed['results']['CQ-5.6']['pass'])
            self.assertEqual(failed['metadata']['passed'], 6)
            count = 1
            self.assertEqual(module.main(), 0)
            self.assertEqual(result.read_bytes(), normal)
            self.assertTrue(all(driver.closed for driver in drivers))
            self.assertTrue(sessions)
            self.assertTrue(all(options == dict(default_access_mode=module.READ_ACCESS) for options in sessions))


class InventoryManifestBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        # 실제 연결은 아래 fake driver가 처리한다. 개인 .env 대신 합성 자격증명을 사용한다.
        self.stack.enter_context(patch.dict(os.environ, {
            'NEO4J_USER': 'synthetic-email-user', 'NEO4J_PASSWORD': 'synthetic-email-cq-password'}))
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(redirect_stdout(io.StringIO()))
        self.modules = []
        directory = ROOT / 'scripts/tsg/RAN/email/RAN2/phase-5/neo4j'
        for name in ('00_anchor_inventory', '01_injection_manifest'):
            spec = importlib.util.spec_from_file_location('actual_' + name, directory / (name + '.py'))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.modules.append(module)
        self.inventory, self.manifest = self.modules
        self.theta, self.inv, self.out = (self.root / name for name in ('theta.json', 'inventory.json', 'manifest.json'))
        self.thresholds = dict(theta=dict(approve={ch: dict(theta=.5) for ch in self.inventory.SEM_CHANNELS}))
        self.theta.write_text(json.dumps(self.thresholds))
        for module in self.modules:
            for key, value in (('_ROOT', self.root), ('E4_THETA', self.theta)):
                self.stack.enter_context(patch.object(module, key, value))
        self.stack.enter_context(patch.object(self.inventory, 'OUT_PATH', self.inv))
        self.stack.enter_context(patch.object(self.manifest, 'S2_INV', self.inv))
        self.stack.enter_context(patch.object(self.manifest, 'OUT_PATH', self.out))
        self.edges = [('tdoc', 't1', .9), ('tdoc', 't1', .7), ('tdoc', 't2', .3),
                      ('resolution', 'r1', .8), ('section', 's1', .6), ('section', 's2', .4)]
        self.easy_degrees = [1, 2, 4]
        self.drivers = []
        self.failure = None
        self.stack.enter_context(patch.object(self.inventory.GraphDatabase, 'driver', side_effect=self.driver))

    def driver(self, *args, **kwargs):
        driver = SimpleNamespace(session=lambda **kwargs: nullcontext(SimpleNamespace(run=self.query)), closed=False)
        driver.close = lambda: setattr(driver, 'closed', True)
        self.drivers.append(driver)
        return driver

    def query(self, query, **params):
        if self.failure:
            raise self.failure
        if 'WITH t, count(a)' in query:
            edges = self.edges
            if 'ch' in params:
                edges = [e for e in edges if e[0] == params['ch'] and params['th'] is not None
                         and e[2] >= params['th']]
            return SimpleNamespace(value=lambda: list(Counter(e[1] for e in edges).values()))
        if 'WITH sp.specNumber' in query:
            rows = [dict(spec=str(i), n=n) for i, n in enumerate(self.easy_degrees)]
        elif 'RETURN a.state AS state, count' in query:
            rows = [dict(state='candidate', n=len(self.edges))] if self.edges else []
        elif 'a.source_tier' in query:
            rows = [dict(st='hard', n=len(self.edges))] if self.edges else []
        elif 'a.channel AS ch, a.state' in query:
            rows = [dict(ch=ch, state='candidate', n=len(scores), rmin=min(scores), rmax=max(scores))
                    for ch in self.inventory.SEM_CHANNELS
                    if (scores := [e[2] for e in self.edges if e[0] == ch])]
        elif 'UNWIND keys' in query:
            rows = [dict(k=k, n=len(self.edges)) for k in ('state', 'channel', 'relevance_score')] if self.edges else []
        elif 'context_chunk_id' in query:
            rows = [dict(ch=e[0], cid='cid' + str(i)) for i, e in enumerate(self.edges)]
        else:
            raise AssertionError(query)
        return SimpleNamespace(data=lambda: rows)

    def test_actual_inventory_to_manifest_normal_empty_error_and_rerun(self):
        self.inventory.main()
        first = self.inv.read_bytes()
        self.inventory.main()
        self.assertEqual(first, self.inv.read_bytes())
        inventory = json.loads(first)
        self.assertEqual(inventory['approve_counts'], dict(tdoc=2, resolution=1, section=1))
        self.assertEqual(inventory['fanout_semantic_candidate_all']['p99'], 2)
        self.manifest.main()
        normal = self.out.read_bytes()
        self.manifest.main()
        self.assertEqual(normal, self.out.read_bytes())
        manifest = json.loads(normal)
        self.assertEqual(manifest['hard']['per_channel_topk_p99'], dict(tdoc=2, resolution=1, section=1))
        self.assertEqual(manifest['easy']['per_spec_cap'], 2)
        self.failure = OSError('synthetic session failure')
        for module, path in ((self.inventory, self.inv), (self.manifest, self.out)):
            original = path.read_bytes()
            with self.assertRaisesRegex(OSError, 'synthetic session'):
                module.main()
            self.assertEqual(original, path.read_bytes())
        self.failure = None
        self.edges, self.easy_degrees = [], []
        for channel in self.inventory.SEM_CHANNELS:
            self.thresholds['theta']['approve'][channel]['theta'] = None
        self.theta.write_text(json.dumps(self.thresholds))
        self.inventory.main()
        self.manifest.main()
        empty = json.loads(self.out.read_text())
        self.assertEqual(empty['hard']['theta_approve'], dict.fromkeys(self.inventory.SEM_CHANNELS))
        self.assertEqual(empty['hard']['per_channel_topk_p99'], dict.fromkeys(self.inventory.SEM_CHANNELS))
        self.assertIsNone(empty['hard']['global_topk_p99'])
        self.assertIsNone(empty['easy']['per_spec_cap'])
        self.assertTrue(all(driver.closed for driver in self.drivers))

    def test_stale_thresholds_and_corrupt_numeric_inputs_preserve_outputs(self):
        self.inventory.main()
        self.manifest.main()
        original_inv, original_out = self.inv.read_bytes(), self.out.read_bytes()
        count = len(self.drivers)
        self.thresholds['theta']['approve']['tdoc']['theta'] = .8
        self.theta.write_text(json.dumps(self.thresholds))
        with self.assertRaisesRegex(ValueError, 'rerun inventory'):
            self.manifest.main()
        self.assertEqual(self.out.read_bytes(), original_out)
        for bad in (True, '.5', float('nan'), float('inf'), {}, []):
            self.thresholds['theta']['approve']['tdoc']['theta'] = bad
            self.theta.write_text(json.dumps(self.thresholds))
            for module in self.modules:
                with self.assertRaises(ValueError):
                    module.main()
            self.assertEqual(self.inv.read_bytes(), original_inv)
            self.assertEqual(self.out.read_bytes(), original_out)
        self.thresholds['theta']['approve']['tdoc']['theta'] = .5
        self.theta.write_text(json.dumps(self.thresholds))
        for bad in (False, 1.5, 0, -1, '2', float('nan')):
            inventory = json.loads(original_inv)
            inventory['fanout_by_channel_theta']['tdoc']['p99'] = bad
            self.inv.write_text(json.dumps(inventory))
            with self.assertRaises(ValueError):
                self.manifest.main()
            self.assertEqual(self.out.read_bytes(), original_out)
        self.assertEqual(len(self.drivers), count)
        self.inv.write_bytes(original_inv)
        self.manifest.main()
        self.assertEqual(self.out.read_bytes(), original_out)

    def test_ran1_inventory_normal_empty_source_errors_and_atomic_recovery(self):
        self._assert_inventory_normal_empty_source_errors_and_atomic_recovery(1)

    def test_ran2_inventory_normal_empty_source_errors_and_atomic_recovery(self):
        self._assert_inventory_normal_empty_source_errors_and_atomic_recovery(2)

    def test_ran3_inventory_normal_empty_source_errors_and_atomic_recovery(self):
        self._assert_inventory_normal_empty_source_errors_and_atomic_recovery(3)

    def test_ran4_inventory_normal_empty_source_errors_and_atomic_recovery(self):
        self._assert_inventory_normal_empty_source_errors_and_atomic_recovery(4)

    def test_ran5_inventory_normal_empty_source_errors_and_atomic_recovery(self):
        self._assert_inventory_normal_empty_source_errors_and_atomic_recovery(5)

    def _assert_inventory_normal_empty_source_errors_and_atomic_recovery(self, wg):
        sys.path.insert(0, str(ROOT / 'scripts/common'))
        from common import atomic_io
        source = ROOT / f'scripts/tsg/RAN/email/RAN{wg}/phase-5/neo4j/00_anchor_inventory.py'
        spec = importlib.util.spec_from_file_location(f'ran{wg}_actual_inventory', source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.inventory = module
        sessions, session_fault = [], None
        def read_driver(*args, **kwargs):
            driver = self.driver(*args, **kwargs)
            original_session = driver.session
            def session(**options):
                sessions.append(options)
                if session_fault is not None: raise session_fault
                return original_session(**options)
            driver.session = session
            return driver
        self.stack.enter_context(patch.object(module.GraphDatabase, 'driver', side_effect=read_driver))
        for key, value in (('_ROOT', self.root), ('E4_THETA', self.theta), ('OUT_PATH', self.inv)):
            self.stack.enter_context(patch.object(module, key, value))
        module.main()
        normal = self.inv.read_bytes()
        self.assertEqual(json.loads(normal)['approve_counts'], dict(tdoc=2, resolution=1, section=1))
        for bad in (True, '.5', float('nan'), float('inf')):
            self.thresholds['theta']['approve']['tdoc']['theta'] = bad
            self.theta.write_text(json.dumps(self.thresholds))
            count = len(self.drivers)
            with self.assertRaises(ValueError): module.main()
            self.assertEqual(len(self.drivers), count)
            self.assertEqual(self.inv.read_bytes(), normal)
        self.thresholds['theta']['approve']['tdoc']['theta'] = .5
        self.theta.write_text(json.dumps(self.thresholds))
        query = self.query
        for bad in (True, 0, -1, 1.5, '2'):
            def invalid_degree(cypher, **params):
                if 'WITH t, count(a)' in cypher:
                    return SimpleNamespace(value=lambda: [bad])
                return query(cypher, **params)
            with patch.object(self, 'query', side_effect=invalid_degree), self.assertRaises(ValueError):
                module.main()
            self.assertEqual(self.inv.read_bytes(), normal)
        for rows in ([dict(state='candidate', n=True)], [dict(state='candidate', n=1)] * 2):
            with self.assertRaises(ValueError): module.grouped_counts(rows, 'state')
        self.assertEqual(module.grouped_counts([dict(state=None, n=1)], 'state'), {None: 1})
        for fragment, mutate in (
                ('RETURN a.state AS state, count', lambda rows: rows + [dict(rows[0])]),
                ('a.source_tier', lambda rows: [dict(rows[0], n=True)]),
                ('a.channel AS ch, a.state', lambda rows: rows + [dict(rows[0])]),
                ('a.channel AS ch, a.state', lambda rows: [dict(rows[0], rmin=1., rmax=0.)]),
                ('a.channel AS ch, a.state', lambda rows: [dict(rows[0], rmax=float('nan'))]),
                ('UNWIND keys', lambda rows: rows + [dict(rows[0])])):
            def invalid_rows(cypher, **params):
                result = query(cypher, **params)
                return SimpleNamespace(data=lambda: mutate(result.data())) if fragment in cypher else result
            with patch.object(self, 'query', side_effect=invalid_rows), self.assertRaises(ValueError):
                module.main()
            self.assertEqual(self.inv.read_bytes(), normal)
            module.main()
            self.assertEqual(self.inv.read_bytes(), normal)
        for operation in ('fsync', 'replace'):
            for failure in (OSError, KeyboardInterrupt):
                with patch.object(atomic_io.os, operation, side_effect=failure('synthetic publish failure')):
                    with self.assertRaises(failure): module.main()
                self.assertEqual(self.inv.read_bytes(), normal)
                self.assertFalse(list(self.root.glob('.*.tmp')))
                module.main()
                self.assertEqual(self.inv.read_bytes(), normal)
        for location in ('session', 'query'):
            for exception in (OSError, KeyboardInterrupt):
                if location == 'session': session_fault = exception('synthetic inventory session failure')
                else: self.failure = exception('synthetic inventory query failure')
                try:
                    with self.assertRaises(exception): module.main()
                    self.assertEqual(self.inv.read_bytes(), normal)
                finally: session_fault, self.failure = None, None
                module.main()
                self.assertEqual(self.inv.read_bytes(), normal)
        self.edges = []
        for channel in module.SEM_CHANNELS:
            self.thresholds['theta']['approve'][channel]['theta'] = None
        self.theta.write_text(json.dumps(self.thresholds))
        module.main()
        empty = json.loads(self.inv.read_text())
        self.assertIsNone(empty['fanout_semantic_candidate_all']['p99'])
        self.assertEqual(empty['approve_counts'], dict.fromkeys(module.SEM_CHANNELS, 0))
        self.assertTrue(all(driver.closed for driver in self.drivers))
        self.assertTrue(all(options == dict(default_access_mode=module.READ_ACCESS) for options in sessions))

    def test_ran1_manifest_current_inventory_caps_and_atomic_recovery(self):
        self._assert_manifest_current_inventory_caps_and_atomic_recovery(1)

    def test_ran2_manifest_current_inventory_caps_and_atomic_recovery(self):
        self._assert_manifest_current_inventory_caps_and_atomic_recovery(2)

    def test_ran3_manifest_current_inventory_caps_and_atomic_recovery(self):
        self._assert_manifest_current_inventory_caps_and_atomic_recovery(3)

    def test_ran4_manifest_current_inventory_caps_and_atomic_recovery(self):
        self._assert_manifest_current_inventory_caps_and_atomic_recovery(4)

    def test_ran5_manifest_current_inventory_caps_and_atomic_recovery(self):
        self._assert_manifest_current_inventory_caps_and_atomic_recovery(5)

    def _assert_manifest_current_inventory_caps_and_atomic_recovery(self, wg):
        from common import atomic_io
        source = ROOT / f'scripts/tsg/RAN/email/RAN{wg}/phase-5/neo4j/01_injection_manifest.py'
        spec = importlib.util.spec_from_file_location(f'ran{wg}_actual_injection_manifest', source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for key, value in (('_ROOT', self.root), ('E4_THETA', self.theta), ('S2_INV', self.inv),
                           ('OUT_PATH', self.out)):
            self.stack.enter_context(patch.object(module, key, value))
        inventory_path = source.with_name('00_anchor_inventory.py')
        invspec = importlib.util.spec_from_file_location(f'ran{wg}_connected_inventory', inventory_path)
        self.inventory = importlib.util.module_from_spec(invspec)
        invspec.loader.exec_module(self.inventory)
        for key, value in (('_ROOT', self.root), ('E4_THETA', self.theta), ('OUT_PATH', self.inv)):
            self.stack.enter_context(patch.object(self.inventory, key, value))
        sessions, session_fault = [], None
        def read_driver(*args, **kwargs):
            driver = self.driver(*args, **kwargs)
            original_session = driver.session
            def session(**options):
                sessions.append(options)
                if session_fault is not None: raise session_fault
                return original_session(**options)
            driver.session = session
            return driver
        self.stack.enter_context(patch.object(module.GraphDatabase, 'driver', side_effect=read_driver))
        self.inventory.main()
        module.main()
        normal = self.out.read_bytes()
        self.assertEqual(json.loads(normal)['easy']['per_spec_cap'], 2)
        self.assertEqual(json.loads(normal)['spec'],
                         f'docs/tsg/RAN/email/RAN{wg}/phase-5/design-spec/anchor_injection_spec.md')
        self.assertEqual(json.loads(self.inv.read_text())['neo4j'], self.inventory.NEO4J_URI)
        self.thresholds['theta']['approve']['tdoc']['theta'] = .8
        self.theta.write_text(json.dumps(self.thresholds))
        count = len(self.drivers)
        with self.assertRaisesRegex(ValueError, 'rerun inventory'): module.main()
        self.assertEqual(len(self.drivers), count)
        self.assertEqual(self.out.read_bytes(), normal)
        self.thresholds['theta']['approve']['tdoc']['theta'] = .5
        self.theta.write_text(json.dumps(self.thresholds))
        for bad in (True, '.5', float('nan'), float('inf')):
            self.thresholds['theta']['approve']['tdoc']['theta'] = bad
            self.theta.write_text(json.dumps(self.thresholds))
            calls = len(self.drivers)
            with self.assertRaises(ValueError): module.main()
            self.assertEqual(len(self.drivers), calls)
            self.assertEqual(self.out.read_bytes(), normal)
        self.thresholds['theta']['approve']['tdoc']['theta'] = .5
        self.theta.write_text(json.dumps(self.thresholds))
        original_inventory = self.inv.read_bytes()
        for bad in (False, 1.5, 0, -1, '2', float('nan')):
            inventory = json.loads(original_inventory)
            inventory['fanout_by_channel_theta']['tdoc']['p99'] = bad
            self.inv.write_text(json.dumps(inventory))
            with self.assertRaises(ValueError): module.main()
            self.assertEqual(self.out.read_bytes(), normal)
        self.inv.write_bytes(original_inventory)
        for bad in (True, 0, -1, 1.5, '2'):
            self.easy_degrees = [bad]
            with self.assertRaises(ValueError): module.main()
            self.assertEqual(self.out.read_bytes(), normal)
        self.easy_degrees = [1, 2, 4]
        query = self.query
        for rows in ([dict(spec='', n=1)], [dict(spec='one', n=1)] * 2):
            def ambiguous(cypher, **params):
                return SimpleNamespace(data=lambda: rows) if 'WITH sp.specNumber' in cypher else query(cypher, **params)
            with patch.object(self, 'query', side_effect=ambiguous), self.assertRaises(ValueError):
                module.main()
            self.assertEqual(self.out.read_bytes(), normal)
        for location in ('session', 'query'):
            for exception in (OSError, KeyboardInterrupt):
                if location == 'session': session_fault = exception('synthetic easy session failure')
                else: self.failure = exception('synthetic easy query failure')
                try:
                    with self.assertRaises(exception): module.main()
                    self.assertEqual(self.out.read_bytes(), normal)
                finally: session_fault, self.failure = None, None
                module.main()
                self.assertEqual(self.out.read_bytes(), normal)
        for operation in ('fsync', 'replace'):
            for failure in (OSError, KeyboardInterrupt):
                with patch.object(atomic_io.os, operation, side_effect=failure('synthetic publication')):
                    with self.assertRaises(failure): module.main()
                self.assertEqual(self.out.read_bytes(), normal)
                self.assertFalse(list(self.root.glob('.*.tmp')))
                module.main()
                self.assertEqual(self.out.read_bytes(), normal)
        self.edges, self.easy_degrees = [], []
        for channel in module.SEM_CHANNELS:
            self.thresholds['theta']['approve'][channel]['theta'] = None
        self.theta.write_text(json.dumps(self.thresholds))
        self.inventory.main()
        module.main()
        empty = json.loads(self.out.read_text())
        self.assertIsNone(empty['easy']['per_spec_cap'])
        self.assertIsNone(empty['hard']['global_topk_p99'])
        self.assertTrue(all(driver.closed for driver in self.drivers))
        self.assertTrue(all(options == dict(default_access_mode=module.READ_ACCESS) for options in sessions))


if __name__ == '__main__':
    unittest.main()
