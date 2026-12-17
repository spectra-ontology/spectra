#!/usr/bin/env python3
"""Check declaration previews against scope helpers without installation work.

Spec: docs/common/process/internal_install_guide.md.
Cycle: synthetic scope declarations → readonly preview → scope-preparer comparison.
LLM calls: 0. Network access: 0. All prepared fixtures use temporary directories.
"""
from __future__ import annotations

from contextlib import ExitStack, redirect_stderr, redirect_stdout
import ast
import io
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preview_install as preview


class PreviewInstallTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.seeds = self.root / "scripts/common/bootstrap/seeds"
        self.seeds.mkdir(parents=True)
        self.names = ["TSGR1_110", "TSGR1_111", "TSGR1_112"]
        (self.seeds / "meeting_list_ran1.txt").write_text("\n".join(self.names) + "\n")
        (self.seeds / "wg_spec_mapping_ran.json").write_text(json.dumps({"RAN1": {"TS": ["38.214", "38.213"]}}))
        self.scope = self.root / "logs/common/bootstrap/scope.json"
        self.state = self.scope.with_name("state.json")
        step = SimpleNamespace(wg="RAN1", seeds=[self.root / "inputs/meeting_list.txt"],
                               seed_specs=[{"doc_type": "meetings", "file": "meeting_list.txt"}])
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for target, name, value in ((preview.prepare_scope, "PROJECT_ROOT", self.root),
                                    (preview.prepare_scope, "STATE_FILE", self.state),
                                    (preview.sg, "PROJECT_ROOT", self.root),
                                    (preview.sg, "SEED_STORE", self.seeds),
                                    (preview.sg, "SCOPE_FILE", self.scope),
                                    (preview, "ROOT", self.root)):
            self.stack.enter_context(patch.object(target, name, value))
        self.stack.enter_context(patch.object(preview.sg, "load", return_value={}))
        self.stack.enter_context(patch.object(preview.sg, "expand", return_value=[step]))

    def args(self, argv):
        args = preview.parser().parse_args(argv)
        args.show, args.details, args.list_meetings = False, False, None
        return args

    def accepted(self, action):
        try:
            value = action()
        except (preview.Refused, ValueError, OSError, SystemExit):
            return False
        return value != 2

    def test_meeting_range_and_folder_checks_match_preparer_acceptance(self):
        cases = [
            ["--scope", "RAN1:110-111"],
            ["--scope", "RAN1", "--meeting", "RAN1:TSGR1_111"],
            ["--scope", "RAN1:111-110"],
            ["--scope", "RAN1:"],
            ["--scope", "RAN1:999"],
            ["--scope", "RAN1", "--scope", "RAN1"],
            ["--scope", "RAN1", "--meeting", "RAN1:unknown"],
            ["--scope", "RAN1:110", "--meeting", "RAN1:TSGR1_111"],
            ["--scope", "RAN1", "--meeting", "RAN1:TSGR1_110", "--exclude-meeting", "RAN1:TSGR1_110"],
            ["--scope", "RAN1", "--meeting", "RAN1:TSGR1_110", "--meeting", "RAN1:TSGR1_110"],
            ["--scope", "RAN1", "--meeting", "RAN2:TSGR2_110"],
            ["--scope", "RAN1", "--min-company-tdocs", "0"],
        ]
        for argv in cases:
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                args = self.args(["--build-mode", "full", *argv])
                before = {str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
                observed = self.accepted(lambda: preview.scope_preview(args, root=self.root))
                after = {str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
                self.assertEqual(before, after)
                prepared = self.accepted(lambda: preview.prepare_scope._main(args))
                self.assertEqual(observed, prepared)

    def test_saved_selection_is_reused_without_writing(self):
        args = self.args(["--build-mode", "full", "--scope", "RAN1:110-111", "--exclude-meeting", "RAN1:TSGR1_110"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(preview.prepare_scope._main(args), 0)
        before = self.scope.read_bytes()
        result = preview.scope_preview(self.args([]), root=self.root)
        self.assertEqual(result["meetings"]["RAN1"]["folders"], ["TSGR1_111"])
        self.assertEqual(self.scope.read_bytes(), before)

    def test_started_run_rejects_changed_scope_and_company_policy(self):
        args = self.args(["--build-mode", "full", "--scope", "RAN1:110"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(preview.prepare_scope._main(args), 0)
        self.state.write_text(json.dumps({"context": {"started": True}, "steps": {}}))
        for argv in (["--scope", "RAN1:111"], ["--min-company-tdocs", "1"]):
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()):
                args = self.args(["--build-mode", "full", *argv])
                self.assertFalse(self.accepted(lambda: preview.scope_preview(args, root=self.root)))
                self.assertFalse(self.accepted(lambda: preview.prepare_scope._main(args)))

    def test_fresh_wg_and_meeting_selection_require_a_mode_without_writes(self):
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        for argv in (["--scope", "RAN1"], ["--scope", "RAN1:110"],
                     ["--scope", "RAN1", "--meeting", "RAN1:TSGR1_110"]):
            with self.subTest(argv=argv), self.assertRaisesRegex(preview.Refused, "--build-mode full"):
                preview.scope_preview(self.args(argv), root=self.root)
        self.assertEqual({path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}, before)
        self.assertFalse(self.scope.exists())

    def test_missing_material_inputs_explain_correction_before_any_write(self):
        prefix = ['--build-mode', 'bounded', '--scope', 'RAN1']
        cases = [([], '--document'),
                 (['--spec', 'RAN1:38.214', '--release', '18'], '--data-kind'),
                 (['--data-kind', 'TS'], '--spec'),
                 (['--data-kind', 'TS', '--spec', 'RAN1:38.214'], '--release'),
                 (['--data-kind', 'TS', '--spec', 'RAN1:38', '--release', '18'], 'RAN1:38.214')]
        before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        for options, hint in cases:
            argv = [*prefix, *options]
            with self.subTest(options=options), self.assertRaises(preview.Refused) as raised:
                preview.scope_preview(self.args(argv), root=self.root)
            self.assertIn(hint, str(raised.exception))
            stderr = io.StringIO()
            with patch.object(preview.prepare_scope, 'bootstrap_lock', side_effect=AssertionError('lock')), \
                 patch.object(sys, 'argv', ['prepare', *argv]), redirect_stderr(stderr):
                self.assertEqual(preview.prepare_scope.main(), 2)
            self.assertIn(hint, stderr.getvalue())
            self.assertEqual({path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}, before)

        with self.assertRaises(preview.Refused) as raised:
            preview.scope_preview(self.args(prefix), root=self.root)
        command = next(line.removeprefix('예시: ') for line in str(raised.exception).splitlines()
                       if line.startswith('예시: '))
        words = shlex.split(command)
        self.assertEqual(words[:3], ['PYTHON=python3.10', 'bash', 'scripts/common/bootstrap/install.sh'])
        self.assertIn('--preview', words)
        corrected = preview.scope_preview(self.args([word for word in words[3:] if word != '--preview']), root=self.root)
        self.assertEqual(corrected['mode'], 'bounded')
        guide = [*prefix, '--data-kind', 'TS', '--spec', 'RAN1:38.214', '--release', '18']
        self.assertEqual(corrected, preview.scope_preview(self.args(guide), root=self.root))
        exact = preview.scope_preview(self.args([*prefix, '--document', 'RAN1:TS:38.214:18']), root=self.root)
        self.assertEqual(exact['selection']['documents'],
                         [{'wg': 'RAN1', 'kind': 'TS', 'spec': '38.214', 'release': 18}])
        self.assertNotEqual(exact['namespace'], corrected['namespace'])
        self.assertEqual(corrected['counts']['spec_release_pairs'], 1)
        self.assertEqual({path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}, before)
        self.assertFalse(self.scope.exists())

    def test_explicit_full_counts_only_selected_local_meeting_folders(self):
        result = preview.scope_preview(self.args(["--build-mode", "full", "--scope", "RAN1:110-111"]),
                                       root=self.root)
        self.assertEqual(result["counts"], {"working_groups": 1, "meeting_folders": 2,
                                           "specifications": None, "spec_release_pairs": None})
        self.assertIn("TS·TR·CR·메일은 WG 범위", result["limits"])
        self.assertFalse(self.scope.exists())

    def test_bounded_counts_explicit_spec_release_pairs_without_meeting_downloads(self):
        result = preview.scope_preview(self.args(["--build-mode", "bounded", "--scope", "RAN1",
            "--data-kind", "TS", "--spec", "RAN1:38.214", "--spec", "RAN1:38.213", "--release", "18"]),
            root=self.root)
        self.assertEqual(result["counts"], {"working_groups": 1, "meeting_folders": 0,
                                           "specifications": 2, "spec_release_pairs": 2})
        self.assertEqual(result["meetings"], {})
        self.assertFalse(self.scope.exists())

    def test_document_preview_binds_kind_and_release_without_cartesian_downloads(self):
        self.stack.enter_context(patch.object(preview.sg, 'expand', return_value=[
            SimpleNamespace(wg=wg, seeds=[], seed_specs=[]) for wg in ('RAN1', 'RAN3')]))
        (self.seeds / 'wg_spec_mapping_ran.json').write_text(json.dumps({
            'RAN1': {'TS': ['38.211', '38.214'], 'TR': ['38.843']},
            'RAN3': {'TR': ['38.743'], 'TS': ['38.460']}}))
        arguments = ['--build-mode', 'bounded', '--scope', 'RAN1', '--scope', 'RAN3',
                     '--document', 'RAN1:TS:38.211:18', '--document', 'RAN1:TS:38.214:19',
                     '--document', 'RAN3:TR:38.743:19']
        before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        result = preview.scope_preview(self.args(arguments), root=self.root)
        self.assertEqual(result['counts'], {'working_groups': 2, 'meeting_folders': 0,
                                           'specifications': 3, 'spec_release_pairs': 3})
        self.assertEqual(result['meetings'], {})
        self.assertEqual(len(result['selection']['documents']), 3)
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertFalse(self.scope.exists())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(preview.prepare_scope._main(self.args(arguments)), 0)
        saved = json.loads(self.scope.read_text())
        self.assertEqual(saved['selection'], result['selection'])
        self.assertEqual(saved['namespace'], result['namespace'])
        saved_before = self.scope.read_bytes()
        replay = preview.scope_preview(self.args([]), root=self.root)
        self.assertEqual(replay['selection'], result['selection'])
        self.assertEqual(self.scope.read_bytes(), saved_before)
        bad = arguments.copy()
        bad[-1] = 'RAN3:TS:38.743:19'
        with self.assertRaisesRegex(preview.Refused, '초기 매핑'):
            preview.scope_preview(self.args(bad), root=self.root)
        self.assertEqual(self.scope.read_bytes(), saved_before)

    def test_bounded_meeting_range_resolves_bis_and_e_folders_without_ts_inputs(self):
        names = ['TSGR1_110', 'TSGR1_110bis-e', 'TSGR1_111-e', 'TSGR1_112']
        (self.seeds / 'meeting_list_ran1.txt').write_text('\n'.join(names) + '\n')
        (self.seeds / 'wg_spec_mapping_ran.json').unlink()
        args = self.args(['--build-mode', 'bounded', '--data-kind', 'tdoc', '--scope', 'RAN1:110-111'])
        before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        result = preview.scope_preview(args, root=self.root)
        self.assertEqual(result['meetings']['RAN1']['folders'], names[:3])
        self.assertEqual(result['counts'], {'working_groups': 1, 'meeting_folders': 3,
                                          'specifications': None, 'spec_release_pairs': None})
        self.assertIn('TDoc 수·수신량·소요 시간은 원격 목록 조회 전이라 미상', result['limits'])
        self.assertIn('참조된 다른 회의·규격은 자동 수집하지 않', result['limits'])
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertFalse(self.scope.exists())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(preview.prepare_scope._main(args), 0)
        saved = json.loads(self.scope.read_text())
        self.assertEqual(saved['meetings'], {'RAN1': names[:3]})
        self.assertEqual(saved['selection'], {'data_kinds': ['tdoc'], 'specs': {}, 'releases': [], 'mail': None})
        self.assertEqual(list(saved['written']), ['inputs/meeting_list.txt'])
        self.assertEqual((self.root / 'inputs/meeting_list.txt').read_text(), '\n'.join(names[:3]) + '\n')

    def test_independent_material_previews_match_prepared_scope_without_other_seeds(self):
        (self.seeds / 'wg_spec_mapping_ran.json').unlink()
        cases = [
            ['--data-kind', 'meetings', '--scope', 'RAN1:110-111'],
            ['--scope', 'RAN1', '--cr-pack',
             'RAN1:18:https://www.3gpp.org/ftp/tsg_ran/TSG_RAN/TSGR_102/Docs/RP-233707.zip'],
            ['--scope', 'RAN1', '--mail-message', 'RAN1:2311C:88b80529.2311C'],
        ]
        for selection in cases:
            with self.subTest(selection=selection), redirect_stdout(io.StringIO()):
                args = self.args(['--build-mode', 'bounded', *selection])
                self.scope.unlink(missing_ok=True)
                before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
                observed = preview.scope_preview(args, root=self.root)
                self.assertEqual({path: path.read_bytes() for path in before}, before)
                self.assertFalse(self.scope.exists())
                self.assertEqual(preview.prepare_scope._main(args), 0)
                prepared = json.loads(self.scope.read_text())
                self.assertEqual(prepared['selection'], observed['selection'])
                self.assertEqual(prepared['namespace'], observed['namespace'])
                kind = prepared['selection']['data_kinds'][0]
                if kind == 'meetings':
                    self.assertEqual(observed['counts']['meeting_folders'], 2)
                    self.assertEqual(list(prepared['written']), ['inputs/meeting_list.txt'])
                else:
                    self.assertEqual(observed['meetings'], {})
                    self.assertEqual(prepared['written'], {})
                    self.assertEqual(observed['counts']['cr_packs' if kind == 'CR' else 'email_messages'], 1)

    def test_exact_mail_limit_matches_preparer_before_writes(self):
        for count in (32, 33):
            argv = ['--build-mode', 'bounded', '--scope', 'RAN1']
            for number in range(count):
                argv.extend(['--mail-message', f'RAN1:2311C:m{number}.2311C'])
            args = self.args(argv)
            before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
            with self.subTest(messages=count), redirect_stdout(io.StringIO()):
                if count == 32:
                    observed = preview.scope_preview(args, root=self.root)
                    self.assertEqual(observed['counts']['email_messages'], 32)
                    self.assertEqual(preview.prepare_scope._main(args, validate_only=True), 0)
                else:
                    with self.assertRaisesRegex(preview.Refused, '32개'):
                        preview.scope_preview(args, root=self.root)
                    with self.assertRaisesRegex(preview.Refused, '32개'):
                        preview.prepare_scope._main(args, validate_only=True)
            self.assertEqual({path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}, before)
            self.assertFalse(self.scope.exists())

    def test_bounded_exact_two_meetings_and_rejected_conditions_match_prepare_before_writes(self):
        prefix = ['--build-mode', 'bounded', '--data-kind', 'tdoc']
        cases = [(['--scope', 'RAN1', '--meeting', 'RAN1:TSGR1_110', '--meeting', 'RAN1:TSGR1_112'], True),
                 (['--scope', 'RAN1:110-112', '--meeting', 'RAN1:TSGR1_111'], True),
                 (['--scope', 'RAN1:110-', '--meeting', 'RAN1:TSGR1_111'], True),
                 (['--scope', 'RAN1'], False), (['--scope', 'RAN1:110-'], False),
                 (['--scope', 'RAN1:-112'], False), (['--scope', 'RAN1:999'], False),
                 (['--scope', 'RAN1:0-112'], False), (['--scope', 'RAN1:110-999'], False),
                 (['--scope', 'RAN1:0-999'], False),
                 (['--scope', 'RAN1', '--meeting', 'RAN1:TSGR1_999'], False),
                 (['--scope', 'RAN1:110', '--meeting', 'RAN1:TSGR1_111'], False)]
        for argv, accepted in cases:
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                args = self.args([*prefix, *argv])
                before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
                self.assertEqual(self.accepted(lambda: preview.scope_preview(args, root=self.root)), accepted)
                self.assertEqual(self.accepted(lambda: preview.prepare_scope._main(args, validate_only=True)), accepted)
                self.assertEqual({path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}, before)
        with patch.object(preview.prepare_scope, 'bootstrap_lock', side_effect=AssertionError('lock')), \
             patch.object(sys, 'argv', ['prepare', *prefix, '--scope', 'RAN1', '--meeting', 'RAN1:TSGR1_999']), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(preview.prepare_scope.main(), 2)
        self.assertFalse(self.scope.exists())

    def test_bounded_meeting_alias_collisions_are_rejected_before_writes_but_bis_is_separate(self):
        names = ['TSGR1_110', 'TSGR1_110-e', 'TSGR1_110bis-e', 'TSGR1_111', 'TSGR1_112-cancelled']
        (self.seeds / 'meeting_list_ran1.txt').write_text('\n'.join(names) + '\n')
        prefix = ['--build-mode', 'bounded', '--data-kind', 'tdoc']
        cases = [(['--scope', 'RAN1:110-111'], False),
                 (['--scope', 'RAN1', '--meeting', 'RAN1:TSGR1_110',
                   '--meeting', 'RAN1:TSGR1_110-e'], False),
                 (['--scope', 'RAN1', '--meeting', 'RAN1:TSGR1_110',
                   '--meeting', 'RAN1:TSGR1_110bis-e'], True),
                 (['--scope', 'RAN1', '--meeting', 'RAN1:TSGR1_110-e',
                   '--meeting', 'RAN1:TSGR1_110bis-e'], True),
                 (['--scope', 'RAN1:112'], False)]
        for argv, accepted in cases:
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                args = self.args([*prefix, *argv])
                before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
                self.assertEqual(self.accepted(lambda: preview.scope_preview(args, root=self.root)), accepted)
                self.assertEqual(self.accepted(lambda: preview.prepare_scope._main(args, validate_only=True)), accepted)
                self.assertEqual({path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}, before)
        args = self.args([*prefix, '--scope', 'RAN1:110-111'])
        with self.assertRaisesRegex(preview.Refused, 'RAN1#110: TSGR1_110, TSGR1_110-e'):
            preview.scope_preview(args, root=self.root)
        with patch.object(preview.prepare_scope, 'bootstrap_lock', side_effect=AssertionError('lock')), \
             patch.object(sys, 'argv', ['prepare', *prefix, '--scope', 'RAN1:110-111']), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(preview.prepare_scope.main(), 2)
        full = preview.scope_preview(self.args(['--build-mode', 'full', '--scope', 'RAN1:110-111']), root=self.root)
        self.assertEqual(full['meetings']['RAN1']['folders'], names[:4])

    def test_stdlib_meeting_identity_matches_all_wg_normalizers_and_current_seeds(self):
        root = Path(__file__).resolve().parents[3]
        for number in range(1, 6):
            wg = f'RAN{number}'
            source = root / f'scripts/tsg/RAN/formal/{wg}/phase-10/core/config_loader.py'
            definition = next(node for node in ast.parse(source.read_text()).body
                              if isinstance(node, ast.FunctionDef) and node.name == 'normalize_meeting_id')
            # 실제 함수만 실행해 dotenv·개인 설정·서비스와 무관하게 설치 전 문법을 대조한다.
            namespace = {'re': re, 'WG': wg}
            exec(compile(ast.Module(body=[definition], type_ignores=[]), str(source), 'exec'), namespace)
            cases = {f'TSGR{number}_100': f'{wg}#100',
                     f'TSGR{number}_100-e': f'{wg}#100',
                     f'TSGR{number}_100b_e': f'{wg}#100b',
                     f'TSGR{number}_100bis-e': f'{wg}#100bis',
                     f'TSGR{number}_100_eBis': f'{wg}#100bis',
                     f'TSGR{number}__100_Malta': f'{wg}#100',
                     f'TSGR{number}_100-cancelled': '', f'TSGR{number}_AH': ''}
            seed = root / f'scripts/common/bootstrap/seeds/meeting_list_{wg.lower()}.txt'
            names = [*cases, *preview.sg.meeting_names(seed.read_text(), wg)]
            for name in names:
                with self.subTest(wg=wg, folder=name):
                    actual = preview.sg.meeting_identity(name, wg)
                    self.assertEqual(actual, namespace['normalize_meeting_id'](name, wg=wg))
                    if name in cases:
                        self.assertEqual(actual, cases[name])

    def test_started_bounded_scope_does_not_reexpand_changed_meeting_seed(self):
        args = self.args(['--build-mode', 'bounded', '--data-kind', 'tdoc', '--scope', 'RAN1:110-111'])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(preview.prepare_scope._main(args), 0)
        self.state.write_text(json.dumps({'context': {'started': True}, 'steps': {}}))
        original = self.scope.read_bytes()
        (self.seeds / 'meeting_list_ran1.txt').write_text('TSGR1_110\nTSGR1_110bis-e\nTSGR1_111\nTSGR1_112\n')
        with self.assertRaisesRegex(preview.Refused, '실제 회의 폴더'):
            preview.scope_preview(self.args([]), root=self.root)
        with self.assertRaisesRegex(preview.Refused, '실제 회의 폴더'):
            preview.prepare_scope._main(self.args([]), validate_only=True)
        self.assertEqual(self.scope.read_bytes(), original)

    def test_legacy_full_resume_preserves_scope_and_existing_failed_download_state(self):
        self.scope.parent.mkdir(parents=True)
        legacy = {"requested": {"RAN1": None}, "wgs": ["RAN1"], "full": False,
                  "meetings": {"RAN1": self.names}, "written": {}}
        self.scope.write_text(json.dumps(legacy))
        self.state.write_text(json.dumps({"context": {"started": True},
            "steps": {"p0.meetings.download@RAN1": {"status": "failed", "completed_files": 67993}}}))
        before = {path: path.read_bytes() for path in (self.scope, self.state)}
        result = preview.scope_preview(self.args([]), root=self.root)
        self.assertEqual(result["mode"], "full")
        self.assertNotIn("build_mode", result)
        self.assertEqual(result["counts"]["meeting_folders"], 3)
        for argv in (["--scope", "RAN1:110"], ["--build-mode", "bounded", "--scope", "RAN1",
                "--data-kind", "TS", "--spec", "RAN1:38.214", "--release", "18"]):
            with self.subTest(argv=argv), self.assertRaises(preview.Refused):
                preview.scope_preview(self.args(argv), root=self.root)
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_smoke_rejects_work_scope_options_and_abbreviated_flags(self):
        for argv in (["--smoke", "--scope", "RAN1"], ["--smoke", "--release", "18"],
                     ["--smoke", "--min-company-tdocs", "1"]):
            with self.subTest(argv=argv), self.assertRaises(preview.Refused):
                preview.scope_preview(self.args(argv), root=self.root)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            preview.parser().parse_args(["--sco", "RAN1"])
        self.assertEqual(raised.exception.code, 2)

    def test_explicit_memory_reserve_requires_an_available_observation(self):
        for memory in ({"state": "unknown", "available_bytes": None}, {"state": "observed", "available_bytes": 5}):
            stdout = io.StringIO()
            with self.subTest(memory=memory), patch.object(preview, "memory_snapshot", return_value=memory), \
                 patch.dict("os.environ", {"SPECTRA_MIN_AVAILABLE_MEMORY_BYTES": "6"}, clear=True), \
                 redirect_stdout(stdout), redirect_stderr(io.StringIO()):
                self.assertEqual(preview.main(["--smoke", "--profile", "cpu"]), 2)
            report = json.loads(stdout.getvalue())
            self.assertIn('--preview', report['next'])
            self.assertNotIn('--plan', report['next'])

    def test_blocked_disk_preview_keeps_next_action_at_preview(self):
        stdout = io.StringIO()
        with patch.object(preview, 'disk_budget', return_value={'state': 'blocked'}), \
             patch.dict('os.environ', {}, clear=True), redirect_stdout(stdout):
            self.assertEqual(preview.main(['--smoke', '--profile', 'cpu']), 2)
        report = json.loads(stdout.getvalue())
        self.assertIn('--preview', report['next'])
        self.assertNotIn('--plan', report['next'])
        self.assertFalse(self.scope.exists())

    def test_maximum_without_a_persistent_baseline_remains_unknown(self):
        stdout = io.StringIO()
        with patch.dict("os.environ", {"SPECTRA_MAX_NEW_BYTES": "1000"}, clear=True), redirect_stdout(stdout):
            self.assertEqual(preview.main(["--smoke", "--profile", "cpu"]), 0)
        report = json.loads(stdout.getvalue())
        self.assertEqual(report["maximum_growth"]["state"], "unknown")
        self.assertIsNone(report["estimate"]["total_peak_bytes"])
        self.assertIn('--plan', report['next'])
        self.assertTrue(all(report["estimate"][key] is None for key in
                            ("source_file_count", "source_download_bytes", "processing_seconds")))
        self.assertFalse(self.scope.exists())

    def test_smoke_preview_uses_the_shared_runner_map_and_preserves_unselected_families(self):
        import run_smoke
        profile = run_smoke.manifest(run_smoke.DEFAULT_MANIFEST)
        profile = {key: value for key, value in profile.items() if key not in {'email', 'updates'}}
        expected = run_smoke.phase_coverage(profile, run_smoke.execution_steps(profile))
        stdout = io.StringIO()
        with patch.object(run_smoke, 'manifest', return_value=profile) as manifest, \
                patch.object(run_smoke, 'execution_steps', wraps=run_smoke.execution_steps) as steps, \
                patch.object(run_smoke, 'phase_coverage', wraps=run_smoke.phase_coverage) as coverage, \
                patch.dict('os.environ', {}, clear=True), redirect_stdout(stdout):
            self.assertEqual(preview.main(['--smoke', '--profile', 'cpu']), 0)
        report = json.loads(stdout.getvalue())
        manifest.assert_called_once_with(run_smoke.DEFAULT_MANIFEST)
        steps.assert_called_once_with(profile)
        coverage.assert_called_once()
        self.assertEqual(report['phase_coverage'], expected)
        self.assertEqual(report['selection']['mode'], 'smoke')
        self.assertEqual(report['phase_coverage']['integration']['steps'], ['formal.integration'])
        for phase in ['Phase-10', 'Phase-11', *[f'Email-E{number}' for number in range(6)]]:
            self.assertEqual(report['phase_coverage'][phase]['status'], 'NOT_SELECTED', phase)

    def test_fresh_stdlib_python_has_no_writes_processes_network_or_environment_changes(self):
        script = '''
import os, sys
def audit(event, args):
    if event == "open":
        mode, flags = args[1], args[2]
        if (isinstance(mode, str) and any(letter in mode for letter in "wax+")) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
            raise AssertionError("preview attempted a write")
    if event in {"os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.chmod", "os.utime", "os.putenv", "os.unsetenv", "subprocess.Popen", "socket.__new__", "socket.connect"}:
        raise AssertionError("preview attempted a side effect: " + event)
sys.addaudithook(audit)
sys.path.insert(0, sys.argv[1])
import preview_install
code = preview_install.main(["--smoke", "--profile", "cpu"])
assert code == 0
assert not {"yaml", "torch", "requests", "dotenv"}.intersection(sys.modules)
'''
        result = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", script, str(Path(__file__).resolve().parent)],
                                capture_output=True, text=True, env={"PYTHONDONTWRITEBYTECODE": "1"}, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual((report["writes"], report["network"], report["execute"]), (0, 0, False))
        self.assertEqual(report["preview_kind"], "declared_selection_and_observed_resources")
        phases = report['phase_coverage']
        self.assertEqual(set(phases), {f'Phase-{number}' for number in range(1, 12)} |
                         {f'Email-E{number}' for number in range(6)} | {'integration'})
        self.assertTrue(all(row['status'] == 'PLANNED' for row in phases.values()))
        self.assertEqual(phases['integration']['steps'], ['formal.integration'])


if __name__ == "__main__":
    unittest.main()
