"""Offline CLI-to-bundle-to-answer binding regressions with synthetic evidence.

Only the approved-process boundary is replaced by deterministic JSON responses.
All task files and receipts live in TemporaryDirectory and are removed afterwards.
No database, model, network, corpus or research artifact is used.
"""
from __future__ import annotations

from contextlib import ExitStack, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / '.git').exists())
for path in (HERE, ROOT / 'scripts/common', ROOT / 'scripts/common/bootstrap'):
    sys.path.insert(0, str(path))

import generate_answer as generator
import board_write_retrieval_log as writer
import audit_answer as auditor
import run_evidence_workflow as workflow_cli
from common import evidence_workflow as workflow
from common.test_answer_maintenance import Agent, packet


class EvidenceEntrypointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.output = self.root / 'logs' / 'synthetic-maintenance'
        self.request = self.root / 'request.json'
        self.request.write_text(json.dumps(packet()), encoding='utf-8')
        self.config = self.root / 'runner.json'
        self.config.write_text(json.dumps({'argv': ['synthetic-approved-agent']}), encoding='utf-8')
        self.case = self.root / 'docs/capability/answer/cases/synthetic'
        self.case.mkdir(parents=True)
        self.answer = self.case / '01_spectra_answer.md'
        self.log = self.case / 'retrieval_log.json'
        self.initial_log = {'provenance': {}, 'probes': [{'name': 'synthetic-probe', 'hits': []}]}
        workflow.write_json(self.log, self.initial_log)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(writer, 'PROJECT_ROOT', self.root))
        self.stack.enter_context(patch.object(auditor, 'PROJECT_ROOT', self.root))
        self.network = self.stack.enter_context(patch('urllib.request.urlopen', side_effect=AssertionError('No network')))
        self.retrieval = self.stack.enter_context(patch.object(
            generator, 'build_v3_retrieval_log', side_effect=AssertionError('No database or embedding calls')))
        self.agent = Agent()
        self.transport = self.stack.enter_context(patch.object(workflow, 'invoke', side_effect=self.fixture_process))

    def tearDown(self):
        self.network.assert_not_called()

    def fixture_process(self, argv, **kwargs):
        dispatched = json.loads(kwargs['input'].split('\n', 1)[1])
        response = self.agent(dispatched['stage'], dispatched['payload'])
        return subprocess.CompletedProcess(argv, 0, json.dumps({'agent': 'synthetic-reviewer', 'result': response}), '')

    def bundle(self):
        receipt = workflow.run_workflow('maintain', self.request, self.output, self.config, root=self.root)
        self.assertEqual(receipt['review_status'], 'ready_for_independent_review')
        self.answer.write_bytes((self.output / 'candidate.md').read_bytes())
        return receipt

    def seal(self, *, cli=False):
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            if cli:
                with patch.object(sys, 'argv', ['writer', '--log', str(self.log), '--answer', str(self.answer),
                                               '--seal-answer', '--evidence-workflow', str(self.output)]):
                    return writer.main()
            return writer.seal_answer(self.log, str(self.answer), False, [self.output])

    def read_log(self):
        return workflow.strict_json(self.log.read_bytes())

    def test_actual_generator_and_bootstrap_parsers_dispatch_and_save_a_replayable_bundle(self):
        def local_run(mode, request_path, output, config, **kwargs):
            return workflow.run_workflow(mode, request_path, output, config, root=self.root, **kwargs)
        argv = ['generate', '--q', 'synthetic', '--evidence-mode', 'maintain',
                '--evidence-input', str(self.request), '--evidence-output', str(self.output),
                '--runner-config', str(self.config), '--max-calls', '6', '--agent-timeout', '23']
        with patch.object(sys, 'argv', argv), patch.object(workflow_cli, 'run_workflow', side_effect=local_run) as run, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(generator.main(), 0)
        self.assertEqual(run.call_args.args, ('maintain', self.request, self.output, self.config))
        self.assertEqual(run.call_args.kwargs, {'timeout': 23, 'max_calls': 6,
                                                'resume': False, 'response_path': None})
        self.retrieval.assert_not_called()
        receipt = workflow.strict_json((self.output / 'receipt.json').read_bytes())
        self.assertEqual(receipt['physical_dispatches'], self.transport.call_count)
        self.assertEqual(receipt['review_status'], 'ready_for_independent_review')
        before = self.transport.call_count
        workflow.verified_binding(self.output, self.output / 'candidate.md', root=self.root)
        self.assertEqual(self.transport.call_count, before, 'Saved-response replay must not execute a model')

    def test_evidence_cli_rejects_missing_input_or_mixed_validation_before_dispatch(self):
        examples = [
            ['--evidence-mode', 'maintain'],
            ['--evidence-mode', 'recover', '--evidence-input', str(self.request)],
            ['--evidence-mode', 'maintain', '--evidence-input', str(self.request),
             '--evidence-output', str(self.output), '--validate', 'answer.md'],
            ['--evidence-mode', 'maintain', '--evidence-input', str(self.request),
             '--evidence-output', str(self.output), '--dry-run'],
            ['--evidence-input', str(self.request)],
            ['--runner-config', str(self.config)],
            ['--max-calls', '1'],
        ]
        for args in examples:
            with self.subTest(args=args), patch.object(sys, 'argv', ['generate', '--q', 'synthetic', *args]), \
                    redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    generator.main()
                self.assertEqual(error.exception.code, 2)
        self.retrieval.assert_not_called()
        self.transport.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_recovery_mode_cli_forwards_its_exact_mode_and_error_status(self):
        argv = ['generate', '--q', 'synthetic', '--evidence-mode', 'recover',
                '--evidence-input', str(self.request), '--evidence-output', str(self.output),
                '--runner-config', str(self.config)]
        with patch.object(sys, 'argv', argv), patch.object(workflow_cli, 'main', return_value=3) as runner:
            self.assertEqual(generator.main(), 3)
        self.assertEqual(runner.call_args.args[0], ['--mode', 'recover', '--input', str(self.request),
                                                  '--output', str(self.output), '--timeout', '3600',
                                                  '--runner-config', str(self.config)])
        self.retrieval.assert_not_called()
        self.transport.assert_not_called()

    def test_normal_retrieval_cli_stays_outside_evidence_dispatch(self):
        result = {'v3_catalog_enum': {'ie_enums': [], 'section_enums': [], 'capability_enums': []}}
        with patch.object(sys, 'argv', ['generate', '--q', 'synthetic', '--question-text', 'A question']), \
                patch.object(generator, 'build_v3_retrieval_log', return_value=result) as retrieve, \
                patch.object(workflow_cli, 'main', side_effect=AssertionError('No workflow delegation')), \
                redirect_stdout(io.StringIO()):
            generator.main()
        self.assertEqual(retrieve.call_count, 1)
        self.assertEqual(retrieve.call_args.kwargs['question_text'], 'A question')
        self.transport.assert_not_called()

    def test_writer_cli_registers_real_bundle_and_r50_checks_without_model_calls(self):
        receipt = self.bundle()
        before = self.transport.call_count
        self.assertEqual(self.seal(cli=True), 0)
        stored = self.read_log()
        self.assertEqual(stored['probes'], self.initial_log['probes'])
        self.assertEqual(len(stored['evidence_workflows']), 1)
        binding = stored['evidence_workflows'][0]
        self.assertEqual(binding['mode'], 'maintain')
        self.assertEqual(binding['directory'], 'logs/synthetic-maintenance')
        self.assertEqual(binding['candidate_sha256'], receipt['candidate_sha256'])
        self.assertEqual(stored['provenance']['answer_sha256'], workflow.sha(self.answer.read_bytes()))
        self.assertTrue(auditor.check_answer_hand_patch(self.answer, stored)['passed'])
        self.assertEqual(self.seal(), 0)
        self.assertEqual(len(self.read_log()['evidence_workflows']), 1, 'Repeated sealing preserves unique registration')
        self.assertEqual(self.transport.call_count, before)
        self.retrieval.assert_not_called()

    def test_seal_rejects_candidate_body_mismatch_without_changing_the_ledger(self):
        self.bundle()
        self.answer.write_text('A manually changed candidate.', encoding='utf-8')
        original = self.log.read_bytes()
        with self.assertRaisesRegex(ValueError, 'differs from the reviewed workflow candidate'):
            self.seal()
        self.assertEqual(self.log.read_bytes(), original)

    def test_r50_rejects_tampered_body_even_if_the_ordinary_provenance_hash_is_refreshed(self):
        self.bundle()
        self.seal()
        stored = self.read_log()
        self.answer.write_text('A different unsupported statement.', encoding='utf-8')
        stored['provenance']['answer_sha256'] = workflow.sha(self.answer.read_bytes())
        gate = auditor.check_answer_hand_patch(self.answer, stored)
        self.assertFalse(gate['passed'])
        self.assertTrue(any('workflow binding failed' in message for message in gate['violations']))
        before = self.log.read_bytes()
        with self.assertRaises(ValueError):
            self.seal()
        self.assertEqual(self.log.read_bytes(), before)

    def test_r50_rejects_saved_call_tamper_despite_unchanged_answer_bytes(self):
        self.bundle()
        self.seal()
        stored = self.read_log()
        response = self.output / 'calls/001-maintenance_criteria/response.json'
        response.write_text('{"agent":"invented","result":{}}', encoding='utf-8')
        self.assertEqual(stored['provenance']['answer_sha256'], workflow.sha(self.answer.read_bytes()))
        gate = auditor.check_answer_hand_patch(self.answer, stored)
        self.assertFalse(gate['passed'])
        self.assertTrue(any('Workflow call bytes changed' in message for message in gate['violations']))

    def test_rehashed_invented_candidate_is_still_rejected_by_saved_call_replay(self):
        self.bundle()
        self.seal()
        stored = self.read_log()
        result_path = self.output / 'result.json'
        result = workflow.strict_json(result_path.read_bytes())
        result.update(final_answer='Invented replacement', answer='Invented replacement')
        workflow.write_json(result_path, result)
        (self.output / 'candidate.md').write_text('Invented replacement', encoding='utf-8')
        self.answer.write_bytes((self.output / 'candidate.md').read_bytes())
        receipt_path = self.output / 'receipt.json'
        receipt = workflow.strict_json(receipt_path.read_bytes())
        receipt.update(result_sha256=workflow.sha(result_path.read_bytes()),
                       candidate_sha256=workflow.sha(self.answer.read_bytes()))
        workflow.write_json(receipt_path, receipt)
        stored['provenance']['answer_sha256'] = workflow.sha(self.answer.read_bytes())
        gate = auditor.check_answer_hand_patch(self.answer, stored)
        self.assertFalse(gate['passed'])
        self.assertTrue(any('does not reproduce' in message for message in gate['violations']))


if __name__ == '__main__':
    unittest.main()
