#!/usr/bin/env python3
"""test_prepare_internal_release.py — 배포 후보의 유출·경로·닫힘 반례 시험.

Spec: docs/common/process/internal_deployment_readiness.md 작업 2.
LLM 호출: 0건. 작은 임시 저장소만 사용한다.
"""
from __future__ import annotations

from contextlib import redirect_stdout
import ast
import gzip
import hashlib
import io
import json
import shutil
import re
import shlex
from pathlib import Path
import subprocess
import sys
import tempfile
import tarfile
from textwrap import dedent
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'common'))
from axis import tree_path
import prepare_internal_release as release


def readme_shell_blocks(readme):
    return [dedent(body) for _, body in re.findall(
        r'^([ ]{0,3})```bash\n(.*?)\n^\1```$', readme, re.MULTILINE | re.DOTALL)]


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "source"
        self.root.mkdir()
        subprocess.run(["git", "-c", "init.templateDir=", "init", "--quiet", str(self.root)], check=True)
        self.put("scripts/common/common/axis.py", "from pathlib import Path\nPROJECT_ROOT = next(p for p in Path(__file__).resolve().parents if (p / '.git').exists())\n")
        self.put("scripts/common/bootstrap/requirements.txt", "PyYAML==6.0.3\n")
        self.put(".env.example", "NEO4J_PASSWORD=\n")
        self.put("LICENSE", "Fixture license.\n")
        # Generated entry points require these actual destination documents.
        # A minimal archive fixture must satisfy the same document closure.
        for name in ("internal_distribution_guide", "internal_project_overview", "internal_install_guide", "internal_user_manual",
                     "internal_ontology_guide", "internal_agent_guide", "internal_components",
                     "internal_deployment_readiness", "internal_agent_workflow",
                     "internal_update_guide", "internal_backup_guide", "internal_embedding_guide"):
            self.put(f"docs/common/process/{name}.md", "# Fixture guide\n")
        # The Korean landing page uses these two linked onboarding figures.
        for guide, asset in (("internal_project_overview", "project-overview/standards-knowledge"),
                             ("internal_distribution_guide", "distribution-guide/first-use")):
            self.put(f"docs/common/process/{guide}.md",
                     f"# Fixture guide\n![Fixture](assets/{asset}.png)\n")
            image = self.root / f"docs/common/process/assets/{asset}.png"
            image.parent.mkdir(parents=True, exist_ok=True)
            image.write_bytes(b"\x89PNG\r\n\x1a\n\x00\xff\x80\x00")
        self.put(release.REPOSITORY_README_ASSET,
                 '<svg xmlns="http://www.w3.org/2000/svg"><title>Fixture</title></svg>\n')
        self.put("docs/common/process/internal_agent_workflow.md",
                 "# Fixture workflow\n[Update](internal_update_guide.md)\n[Backup](internal_backup_guide.md)\n")
        for name in release.AGENT_SKILLS:
            self.put(f".claude/skills/{name}/SKILL.md",
                     f"---\nname: {name}\ndescription: Fixture workflow\n---\n\n# Workflow\n")
        for path in ("scripts/capability/answer/answer_pipeline/system_prompt.md",
                     "docs/capability/feature-planning/steps/process.md",
                     "docs/tsg/build/standards/extraction_policy.md",
                     "docs/tsg/build/standards/reembedding_policy.md",
                     "docs/common/standards/record_keeping_standard.md",
                     "docs/common/standards/versioning_standard.md"):
            self.put(path, "# Fixture contract\n")
        self.put("docs/common/standards/record_keeping_standard.md",
                 "# Fixture contract\n[Versioning](versioning_standard.md)\n")

    def put(self, path: str, value: str = "placeholder\n") -> Path:
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(value)
        return p

    def names(self, report):
        return {r["path"] for r in report["files"]}

    def test_localizations_do_not_expand_the_distribution_allowlist(self):
        guide = "docs/en/common/process/internal_agent_workflow.md"
        prompt = "docs/en/capability/answer/cases/sr_standards_board/PROMPT_TEMPLATE_fresh_session.md"
        case = "docs/en/capability/answer/cases/private/example.md"
        self.put(guide, f"# English guide\n[Private case]({case})\n")
        self.put(prompt, "# English prompt template\n")
        self.put(case, "# Private\n")
        self.put("docs/en/publication/private.md", "# Private\n")
        self.put("docs/publication/private.md", "# Private\n")
        accepted, _ = release.discover(self.root)
        paths = {path.relative_to(self.root).as_posix() for path in accepted}
        self.assertIn(guide, paths)
        self.assertIn(prompt, paths)
        self.assertNotIn(case, paths)
        self.assertNotIn("docs/en/publication/private.md", paths)
        self.assertEqual(
            release.english_document(".claude/skills/flywheel-cycle/SKILL.md"),
            release.english_document(".agents/skills/flywheel-cycle/SKILL.md"),
        )

    def test_live_rule_sections_point_to_canonical_agents_and_projection_is_idempotent(self):
        text = ('[CLAUDE.md §3.1](../../../CLAUDE.md)\n'
                '[CLAUDE.md](../../CLAUDE.md) §1.2\n'
                '`CLAUDE.md` §0.5; CLAUDE.md **§1.2 정책\n'
                'CLAUDE.md §3.1의 위임과 CLAUDE.md §1.20은 구분한다.\n'
                'CLAUDE.md는 @AGENTS.md를 가져옵니다.\n'
                '과거 문서 CLAUDE.md §9.9\n')
        expected = text.replace('[CLAUDE.md §3.1](../../../CLAUDE.md)',
                                '[AGENTS.md §3.1](../../../AGENTS.md)')
        expected = expected.replace('[CLAUDE.md](../../CLAUDE.md) §1.2',
                                    '[AGENTS.md](../../AGENTS.md) §1.2')
        expected = expected.replace('`CLAUDE.md` §0.5', '`AGENTS.md` §0.5')
        expected = expected.replace('CLAUDE.md **§1.2', 'AGENTS.md **§1.2')
        expected = expected.replace('CLAUDE.md §3.1의', 'AGENTS.md §3.1의')
        page = self.put('docs/common/process/fixture.md', text)
        history = self.put('docs/capability/answer/flywheel/cycles/fixture.md', text)
        result = release.project_distribution_operational_references(self.root)
        self.assertEqual(page.read_text(), expected)
        self.assertEqual(history.read_text(), text)
        self.assertEqual(result['projected_files'][0]['sha256'], hashlib.sha256(expected.encode()).hexdigest())
        self.assertEqual(release.project_distribution_operational_references(self.root)['projected_files'], [])

    def authored_cq_fixture(self):
        import materialize_formal_cq as cq
        definitions = []
        for wg in cq.WGS:
            for phase in (range(1, 10) if wg != "TSG_RAN" else (9,)):
                value = {"metadata": {}, "questions": [{"id": "fixture", "question": "Fixture question?"}]}
                relative = cq.SEEDS / wg / f"phase-{phase}.json"
                raw = json.dumps(value).encode()
                self.put(relative.as_posix(), raw.decode())
                definitions.append({"wg": wg, "phase": phase, "path": relative.as_posix(),
                    "sha256": cq.sha(raw), "question_field": "questions", "question_count": 1,
                    "questions_sha256": cq.sha(cq.canonical(value["questions"])),
                    "existing_producer": cq.DELEGATED.get((wg, phase))})
        index = {"schema": 1, "classification": "authored_competency_question_contracts",
                 "definitions": definitions, "definition_count": 46, "question_count": 46}
        self.put(cq.INDEX.as_posix(), json.dumps(index))
        return cq, index

    def test_authored_cq_validation_binds_all_selected_definitions(self):
        cq, _ = self.authored_cq_fixture()
        report = release.inventory(self.root)
        self.assertEqual(len(report["authored_cq_bindings"]), 47)
        target = Path(self.tmp.name) / "cq-candidate"
        result = release.export(self.root, target, report)
        self.assertEqual(result["authored_cq_bindings"], release.authored_cq_bindings(target))
        relative = cq.SEEDS / "RAN1/phase-2.json"
        self.assertEqual((self.root/relative).read_bytes(), (target/relative).read_bytes())

    def test_authored_cq_question_drift_rejects_inventory_and_stale_export_before_creation(self):
        cq, _ = self.authored_cq_fixture()
        report = release.inventory(self.root)
        path = self.root / cq.SEEDS / "RAN1/phase-2.json"
        value = json.loads(path.read_text())
        value["questions"][0]["question"] = "Changed definition?"
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, "CQ 정본 SHA"):
            release.inventory(self.root)
        target = Path(self.tmp.name) / "must-not-be-created"
        with self.assertRaisesRegex(ValueError, "CQ 정본 SHA"):
            release.export(self.root, target, report)
        self.assertFalse(target.exists())

    def test_authored_cq_file_hash_update_alone_and_missing_selected_binding_are_rejected(self):
        cq, index = self.authored_cq_fixture()
        report = release.inventory(self.root)
        target = Path(self.tmp.name) / "missing-binding"
        report["files"] = [row for row in report["files"] if row["path"] != index["definitions"][0]["path"]]
        with self.assertRaisesRegex(ValueError, "formal_cq_binding_missing"):
            release.export(self.root, target, report)
        self.assertFalse(target.exists())
        entry = index["definitions"][0]
        path = self.root / entry["path"]
        value = json.loads(path.read_text())
        value["questions"][0]["expected"] = "changed answer"
        path.write_text(json.dumps(value))
        entry["sha256"] = cq.sha(path.read_bytes())
        (self.root/cq.INDEX).write_text(json.dumps(index))
        with self.assertRaisesRegex(ValueError, "CQ 질문·기대값 계약"):
            release.inventory(self.root)

    def test_partial_authored_cq_component_requires_complete_contract(self):
        self.put("scripts/common/bootstrap/materialize_formal_cq.py", "# Fixture producer\n")
        with self.assertRaises(OSError):
            release.inventory(self.root)

    def test_raw_outputs_history_cases_and_repairs_are_excluded(self):
        excluded = [".env", "data/document.txt", "logs/run.json", "vectordb/cache.json", "ontology/input/seed.json", "ontology/output/parsed.json", "ontology/intermediate/aliases.json", "docs/publication/patent/private.md", "scripts/publication/paper/private.py", "docs/capability/answer/cases/person/question.md", "scripts/tsg/RAN/formal/RAN1/phase-3/neo4j/migrate_to_release_aware.py", "scripts/tsg/RAN/formal/RAN4/phase-11/migration/repair.py", "scripts/common/common/__pycache__/x.pyc", "scripts/common/bootstrap/.venv-cpu/lib/python3.10/site-packages/private.py"]
        private_directories = ("paper", "papers", "patent", "patents")
        excluded.extend(f"scripts/common/{name}/private.py" for name in private_directories)
        excluded.extend(f"docs/common/{name}/private.md" for name in private_directories)
        excluded.extend([
            "scripts/tsg/RAN/formal/common/migration/test_legacy_release_migration.py",
            "scripts/tsg/RAN/email/common/phase-6/test_f_vector_group_metadata.py",
        ])
        for p in excluded:
            self.put(p)
        self.put("docs/common/process/internal_install_guide.md", "# Fixture guide\n" + "".join(
            f"[Synthetic private document](../{name}/private.md)\n" for name in private_directories))
        legacy_repairs = {
            'scripts/tsg/RAN/formal/common/phase-7/audit_ts_split_foreign_keys.py',
            'scripts/tsg/RAN/formal/common/phase-7/reconcile_asn1_fragments.py',
            'scripts/tsg/RAN/formal/common/phase-7/reconcile_ts_chunk_metadata.py',
            'scripts/tsg/RAN/formal/common/phase-7/reconcile_ts_source_context_split.py',
            'scripts/tsg/RAN/formal/common/phase-7/test_reconcile_asn1_fragments.py',
            'scripts/tsg/RAN/formal/common/phase-7/test_ts_chunk_metadata.py',
            'scripts/tsg/RAN/formal/common/phase-7/test_ts_publication_preflight.py',
            'scripts/tsg/RAN/formal/common/phase-7/test_ts_source_context_reconciliation.py',

            "scripts/tsg/RAN/formal/common/phase-7/reconcile_ie_description_math.py",
            "scripts/tsg/RAN/formal/common/phase-7/reconcile_ts_search_presentation.py",
            "scripts/tsg/RAN/formal/common/phase-7/reconcile_ts_source_scopes.py",
            "scripts/tsg/RAN/formal/common/phase-7/test_reconcile_ts_search_presentation.py",
            "scripts/tsg/RAN/formal/common/phase-7/test_reconcile_ts_source_scopes.py",
        }
        for legacy_repair in legacy_repairs:
            self.put(legacy_repair, "raise RuntimeError('legacy repair must stay local')\n")
        self.put("ontology/schema/s.ttl")
        self.put("ontology/config/c.json", "{}")
        self.put("scripts/common/bootstrap/seeds/list.txt")
        names = self.names(release.inventory(self.root))
        self.assertTrue({"ontology/schema/s.ttl", "ontology/config/c.json", "scripts/common/bootstrap/seeds/list.txt", ".env.example"} <= names)
        self.assertFalse(set(excluded) & names)
        self.assertFalse(legacy_repairs & names)
        self.assertFalse(any(p.startswith(".git/") for p in names))

    def test_untracked_local_import_is_discovered(self):
        self.put("scripts/common/common/main.py", "import helper\n")
        self.put("scripts/common/common/helper.py", "VALUE = 1\n")
        report = release.inventory(self.root)
        self.assertIn("scripts/common/common/helper.py", self.names(report))
        self.assertFalse(any(r["in_source_index"] for r in report["files"]))
        self.assertFalse([d for d in report["diagnostics"] if d["kind"] in {"missing_dependency", "unresolved_import"}])

    def test_regressions_with_synthetic_credentials_and_imports_are_included(self):
        common = Path(__file__).resolve().parent.parent
        paths = (
            "infra/test_provision_neo4j_instance.py",
            "bootstrap/test_bootstrap_runtime.py",
            "bootstrap/test_download_meetings.py",
            "bootstrap/test_ftp_listing.py",
            "bootstrap/bounded_meetings.py",
            "bootstrap/test_bounded_meetings.py",
            "bootstrap/bounded_meeting_update.py",
            "bootstrap/test_bounded_meeting_update.py",
            "bootstrap/test_phase1_count_contract.py",
            "data-integrity/test_check_resident_rule_pointers.py",
        )
        for path in paths:
            self.put("scripts/common/" + path, (common / path).read_text(encoding="utf-8"))
        report = release.inventory(self.root)
        for path in paths:
            relative = "scripts/common/" + path
            with self.subTest(path=relative):
                self.assertIn(relative, self.names(report))
                self.assertFalse([row for row in report["diagnostics"]
                                  if row["path"] == relative and row["kind"].startswith("sensitive_")])

    def test_edit_after_privacy_scan_cannot_rebind_unchecked_bytes(self):
        original = b"VALUE = 1\n"
        source = self.put("scripts/common/common/changing.py", original.decode())
        scan = release.sensitive_findings
        def edit_after_scan(path, text):
            findings = scan(path, text)
            if path == source:
                source.write_text("CONTACT = 'private" + chr(64) + "example.invalid'\n")
            return findings
        with patch.object(release, "sensitive_findings", side_effect=edit_after_scan):
            report = release.inventory(self.root)
        row = next(row for row in report["files"] if row["path"] == source.relative_to(self.root).as_posix())
        self.assertEqual(row["sha256"], hashlib.sha256(original).hexdigest())
        self.assertTrue(scan(source, source.read_text()))
        with self.assertRaisesRegex(ValueError, "source_changed_during_export"):
            release.export(self.root, Path(self.tmp.name) / "changed-candidate", report)

    def test_incremental_execution_history_is_not_a_fresh_configuration(self):
        for phase, name in ((10, "incremental_state.json"), (11, "phase11_state.json")):
            for wg in range(1, 6):
                folder = (tree_path('scripts', wg=f'RAN{wg}', phase=phase, root=self.root) / 'config').relative_to(self.root).as_posix()
                self.put(f"{folder}/{name}", '{"status":"completed","old_host_result":true}')
                self.put(f"{folder}/settings.yaml", "enabled: true\n")
        names = self.names(release.inventory(self.root))
        self.assertEqual(sum(p.endswith("settings.yaml") for p in names), 10)
        self.assertFalse(any(p.endswith(("incremental_state.json", "phase11_state.json")) for p in names))

    def test_nested_zip_retry_dependency_is_selected_and_privacy_checked(self):
        folder = "scripts/common/corpus-collection/src/scripts/extract"
        helper = f"{folder}/retry_failed.py"
        consumer = f"{folder}/test_nested_zip_publish.py"
        self.put(helper, "def extract_with_7z(source, destination):\n    return True\n")
        self.put(consumer, "import retry_failed as retry\n")
        report = release.inventory(self.root)
        self.assertTrue({helper, consumer} <= self.names(report))
        self.assertFalse([d for d in report["diagnostics"] if d["severity"] == "error"])

        self.put(helper, "API_KEY = 'synthetic-delivery-credential'\n")
        report = release.inventory(self.root)
        self.assertNotIn(helper, self.names(report))
        self.assertTrue(any(row["path"] == helper and
                            row["reason"] == "sensitive_content_candidate"
                            for row in report["excluded"]))
        self.assertTrue(any(d["path"] == consumer and d["kind"] == "excluded_dependency"
                            and d.get("dependency") == helper for d in report["diagnostics"]))

    def test_root_discovery_sys_path_and_declared_distribution_resolve(self):
        self.put("scripts/common/common/helper.py", "VALUE = 1\n")
        self.put("scripts/common/checks/main.py", "from pathlib import Path\nimport sys\nsys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / '.git').exists()) / 'scripts/common/common'))\nimport helper\nimport yaml\n")
        report = release.inventory(self.root)
        self.assertFalse([d for d in report["diagnostics"] if d["severity"] == "error"])
        self.assertGreater(report["dependencies"]["checked"]["declared_external_imports"], 0)

    def test_selected_namespace_package_resolves_and_runs_without_init_file(self):
        self.put("scripts/common/ontology/jsonld_context.py", "VALUE = 7\n")
        self.put("scripts/common/ontology/rdf_mapping.py", "VALUE = 11\n")
        consumer = self.put("scripts/common/checks/namespace_consumer.py",
            "from pathlib import Path\nimport sys\n"
            "sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents "
            "if (p / '.git').exists()) / 'scripts/common'))\n"
            "from ontology import jsonld_context, rdf_mapping\n"
            "print(jsonld_context.VALUE + rdf_mapping.VALUE)\n")
        report = release.inventory(self.root)
        self.assertFalse([d for d in report["diagnostics"] if d["severity"] == "error"])
        self.assertTrue({"scripts/common/ontology/jsonld_context.py",
                         "scripts/common/ontology/rdf_mapping.py"} <= self.names(report))
        self.assertFalse((self.root / "scripts/common/ontology/__init__.py").exists())
        result = subprocess.run([sys.executable, "-I", "-B", str(consumer)],
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), "18")

    def test_concrete_package_after_namespace_portion_keeps_import_precedence(self):
        self.put("scripts/common/checks/shared/local.py", "VALUE = 1\n")
        self.put("scripts/common/fixtures/shared/__init__.py", "VALUE = 2\n")
        consumer = self.put("scripts/common/checks/main.py",
            "from pathlib import Path\nimport sys\n"
            "sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents "
            "if (p / '.git').exists()) / 'scripts/common/fixtures'))\nimport shared\n")
        selected, _ = release.discover(self.root)
        selected = [p for p in selected if p.name != "__init__.py"]
        diagnostics, _ = release.dependency_diagnostics(
            self.root, selected, {p: "" if p.relative_to(self.root).as_posix() in release.DOCUMENT_ASSETS
                                   else p.read_text() for p in selected})
        self.assertTrue(any(d["path"] == consumer.relative_to(self.root).as_posix()
                            and d["kind"] == "excluded_dependency"
                            and d.get("dependency", "").endswith("shared/__init__.py")
                            for d in diagnostics))

    def test_empty_or_excluded_namespace_portions_do_not_satisfy_delivery(self):
        self.put("scripts/common/checks/main.py", "import vacant\nimport hidden\n")
        (self.root / "scripts/common/checks/vacant").mkdir()
        hidden = self.put("scripts/common/checks/hidden/part.py", "VALUE = 1\n")
        selected, _ = release.discover(self.root)
        selected = [p for p in selected if p != hidden]
        diagnostics, _ = release.dependency_diagnostics(
            self.root, selected, {p: "" if p.relative_to(self.root).as_posix() in release.DOCUMENT_ASSETS
                                   else p.read_text() for p in selected})
        self.assertEqual({d["dependency"] for d in diagnostics if d["kind"] == "unresolved_import"},
                         {"vacant", "hidden"})

    def test_concrete_parent_blocks_dotted_namespace_child_from_other_portion(self):
        self.put("scripts/common/checks/shared/tools/helper.py", "VALUE = 1\n")
        self.put("scripts/common/fixtures/shared/__init__.py", "VALUE = 2\n")
        consumer = self.put("scripts/common/checks/main.py",
            "from pathlib import Path\nimport sys\n"
            "sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents "
            "if (p / '.git').exists()) / 'scripts/common/fixtures'))\nimport shared.tools\n")
        report = release.inventory(self.root)
        self.assertTrue(any(d["kind"] == "unresolved_import" and d.get("dependency") == "shared.tools"
                            for d in report["diagnostics"]))
        result = subprocess.run([sys.executable, "-I", "-B", str(consumer)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No module named 'shared.tools'", result.stderr)
        (self.root / "scripts/common/fixtures/shared/__init__.py").unlink()
        self.put("scripts/common/fixtures/shared.py", "VALUE = 3\n")
        report = release.inventory(self.root)
        self.assertTrue(any(d["kind"] == "unresolved_import" and d.get("dependency") == "shared.tools"
                            for d in report["diagnostics"]))
        result = subprocess.run([sys.executable, "-I", "-B", str(consumer)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("'shared' is not a package", result.stderr)

    def test_dotted_import_requires_selected_concrete_parent_initialization(self):
        parent = self.put("scripts/common/fixtures/shared/__init__.py",
                          "import builtins\nbuiltins.delivery_parent_marker = 7\n")
        self.put("scripts/common/fixtures/shared/tools/helper.py",
                 "import builtins\nVALUE = builtins.delivery_parent_marker\n")
        consumer = self.put("scripts/common/checks/main.py",
            "from pathlib import Path\nimport sys\n"
            "sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents "
            "if (p / '.git').exists()) / 'scripts/common/fixtures'))\n"
            "import shared.tools.helper\nprint(shared.tools.helper.VALUE)\n")
        selected, _ = release.discover(self.root)
        selected = [p for p in selected if p != parent]
        diagnostics, _ = release.dependency_diagnostics(
            self.root, selected, {p: "" if p.relative_to(self.root).as_posix() in release.DOCUMENT_ASSETS
                                   else p.read_text() for p in selected})
        self.assertTrue(any(d["kind"] == "excluded_dependency" and
                            d.get("dependency") == parent.relative_to(self.root).as_posix()
                            for d in diagnostics))
        source_run = subprocess.run([sys.executable, "-I", "-B", str(consumer)],
                                    capture_output=True, text=True, check=True)
        self.assertEqual(source_run.stdout.strip(), "7")
        delivered = Path(self.tmp.name) / "missing-parent-candidate"
        (delivered / ".git").mkdir(parents=True)
        for path in selected:
            output = delivered / path.relative_to(self.root)
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, output)
        candidate_run = subprocess.run([sys.executable, "-I", "-B",
            str(delivered / consumer.relative_to(self.root))], capture_output=True, text=True)
        self.assertNotEqual(candidate_run.returncode, 0)
        self.assertIn("delivery_parent_marker", candidate_run.stderr)

    def test_namespace_import_search_path_inherited_from_entrypoint_is_reviewed(self):
        self.put("scripts/common/ontology/jsonld_context.py", "VALUE = 7\n")
        self.put("scripts/common/ontology/rdf_mapping.py", "from ontology.jsonld_context import VALUE\n")
        # The repository's top-level ontology directory contains schemas, while
        # the entrypoint adds scripts/common for this reusable Python helper.
        self.put("ontology/schema/fixture.ttl", "# Fixture schema\n")
        report = release.inventory(self.root)
        self.assertFalse([d for d in report["diagnostics"] if d["severity"] == "error"])
        self.assertTrue(any(d["kind"] == "inferred_import_search_path" and
                            d.get("dependency") == "ontology.jsonld_context"
                            for d in report["diagnostics"]))

    def test_report_code_guides_and_curated_base_survive_derived_configs_do_not(self):
        self.put("scripts/capability/answer/reports/generate_report.py", "VALUE=1\n")
        self.put("docs/capability/answer/reports/example_guide.md", "# Guide\n")
        self.put("docs/capability/answer/reports/session_output.md", "historical\n")
        self.put("ontology/config/domain_synonyms_base.json", "{}")
        derived = ["ontology/config/domain_synonyms_merged.json", "ontology/config/tsg/RAN/formal/RAN1/domain_synonyms.json", "ontology/config/tsg/RAN/formal/RAN1/tr_new_domains.json", "ontology/config/tsg/RAN/formal/RAN1/cr_domain_index.json", "ontology/config/tsg/RAN/formal/RAN1/section_domain_mapping.json", "ontology/config/tsg/RAN/formal/RAN1/feature_catalog_auto.yaml"]
        for p in derived:
            self.put(p, "{}")
        report = release.inventory(self.root)
        self.assertTrue({"scripts/capability/answer/reports/generate_report.py", "docs/capability/answer/reports/example_guide.md", "ontology/config/domain_synonyms_base.json"} <= self.names(report))
        self.assertFalse(set(derived) & self.names(report))
        self.assertNotIn("docs/capability/answer/reports/session_output.md", self.names(report))

    def test_prior_answer_fixture_is_withheld_with_required_regression_followup(self):
        fixture = "scripts/capability/answer/answer_pipeline/testdata/rule33_replay_source_ledger.json"
        self.put(fixture, '{"case": "prior", "full_chunk_reads": []}')
        self.put("scripts/capability/answer/answer_pipeline/test_audit_gates.py", "from pathlib import Path\nPIPELINE_DIR=Path(__file__).resolve().parent\nREPLAY_SOURCE=PIPELINE_DIR / 'testdata/rule33_replay_source_ledger.json'\ntext=REPLAY_SOURCE.read_text()\n")
        report = release.inventory(self.root)
        self.assertNotIn(fixture, self.names(report))
        self.assertTrue(any(d["kind"] == "historical_test_fixture_required" and d["dependency"] == fixture for d in report["diagnostics"]))
        self.assertEqual(release.summary(report)["required_followups"]["historical_test_fixture_required"], 1)

    def test_reexport_preserves_only_policy_checked_script_omissions(self):
        legacy = "scripts/tsg/RAN/email/RAN1/phase-2/qdrant/03_migrate_identity_vectors.py"
        ordinary = "scripts/common/common/still_required.py"
        prior = self.root / "internal_release_manifest.json"
        prior.write_text(json.dumps({"excluded": [
            {"path": legacy, "reason": "previous"},
            {"path": ordinary, "reason": "arbitrary"},
            {"path": "docs/publication/private_title.md", "reason": "excluded_directory"},
        ]}))
        report = release.inventory(self.root)
        inherited = [row for row in report["excluded"] if row.get("origin")]
        self.assertEqual(inherited, [{"path": legacy,
            "reason": "maintenance_or_research_only", "origin": "prior_manifest_policy_recheck"}])
        self.assertFalse(any(row["path"] == ordinary for row in report["excluded"]))
        prior.write_text(json.dumps({"excluded": [{"path": "../escape.py"}]}))
        with self.assertRaisesRegex(ValueError, "unsafe_prior_exclusion"):
            release.inventory(self.root)

    def test_optional_historical_fixture_requires_matching_skip_guard(self):
        script = "scripts/capability/answer/answer_pipeline/test_audit_gates.py"
        fixture = "scripts/capability/answer/answer_pipeline/testdata/rule33_replay_source_ledger.json"
        template = (
            "import unittest\nfrom pathlib import Path\n"
            "PIPELINE_DIR=Path(__file__).resolve().parent\n"
            "REPLAY_SOURCE=PIPELINE_DIR / 'testdata/rule33_replay_source_ledger.json'\n"
            "OTHER=PIPELINE_DIR / 'other.json'\n"
            "class Replay(unittest.TestCase):\n"
            " @unittest.skipUnless({guard}, 'local fixture')\n"
            " def test_replay(self):\n"
            "  text=REPLAY_SOURCE.read_text()\n"
        )
        for guard, expected in (("REPLAY_SOURCE.exists()", "optional"),
                                ("OTHER.exists()", "required"),
                                ("True", "required")):
            with self.subTest(guard=guard):
                self.put(script, template.format(guard=guard))
                report = release.inventory(self.root)
                rows = [d for d in report["diagnostics"] if d.get("dependency") == fixture]
                self.assertEqual([d["kind"] for d in rows], ["historical_test_fixture_" + expected])
                followups = release.summary(report)["required_followups"]
                self.assertEqual(followups.get("historical_test_fixture_required", 0),
                                 int(expected == "required"))

    def test_existing_identity_vector_migration_is_not_new_collection_producer(self):
        folder = "scripts/tsg/RAN/email/RAN1/phase-2/qdrant/"
        self.put(folder + "03_migrate_identity_vectors.py", "VALUE=1\n")
        self.put(folder + "01_load_email_chunks.py", "VALUE=1\n")
        names = self.names(release.inventory(self.root))
        self.assertNotIn(folder + "03_migrate_identity_vectors.py", names)
        self.assertIn(folder + "01_load_email_chunks.py", names)

    def test_dynamic_command_and_reference_literals_are_explicit_reviews(self):
        self.put("scripts/common/common/main.py", "import subprocess\nPOLICY='scripts/publication/excluded.py'\ndef execute(argv):\n return subprocess.run(argv)\n")
        report = release.inventory(self.root)
        rows = {(d["kind"], d["severity"]) for d in report["diagnostics"]}
        self.assertIn(("dynamic_command", "review"), rows)
        self.assertIn(("unverified_path_literal", "review"), rows)
        self.assertFalse([d for d in report["diagnostics"] if d["severity"] == "error"])

    def test_detailed_document_closure_handles_parenthesized_paths(self):
        self.put("docs/common/process/internal_install_guide.md", "[설계](detail(CR).md)\n")
        self.put("docs/common/process/detail(CR).md", "# Details\n")
        report = release.inventory(self.root)
        self.assertIn("docs/common/process/detail(CR).md", self.names(report))
        self.assertFalse([d for d in report["diagnostics"] if d["kind"] == "missing_dependency"])

    def test_historical_answer_audit_stays_local_and_readme_uses_current_procedure(self):
        historical = "docs/capability/answer/standards/evidence_followup.md"
        readme = "docs/capability/answer/README.md"
        original_history = "# Historical fixture audit\n[Local evidence](../evaluation/private.md)\n"
        original_readme = ("# Answer workflow\n\n"
            "보존된 평가·답변의 산술 정정과 현행 재사용 기준은\n"
            "[`근거 기록의 현행 적용 안내`](standards/evidence_followup.md)를 함께 확인합니다.\n")
        self.put(historical, original_history)
        self.put(readme, original_readme)
        self.put("docs/common/process/internal_user_manual.md",
                 "# Fixture manual\n[Answer](../../capability/answer/README.md)\n")
        report = release.inventory(self.root)
        self.assertIn(readme, self.names(report))
        self.assertNotIn(historical, self.names(report))
        self.assertIn({"path": historical, "reason": "development_or_private_history_only"},
                      report["excluded"])
        target = Path(self.tmp.name) / "current-answer-procedure"
        result = release.export(self.root, target, report)
        projected = (target / readme).read_bytes()
        self.assertFalse((target / historical).exists())
        self.assertNotIn("evidence_followup.md", projected.decode())
        self.assertIn("internal_user_manual.md#evidence-workflows", projected.decode())
        self.assertIn("원문 연결·검토·개정", projected.decode())
        self.assertEqual((self.root / historical).read_text(), original_history)
        self.assertEqual((self.root / readme).read_text(), original_readme)
        record = next(row for row in result["generated_files"] if row["path"] == readme)
        self.assertEqual(record["sha256"], hashlib.sha256(projected).hexdigest())
        self.assertFalse([d for d in result["diagnostics"] if d["severity"] == "error"])
        self.assertEqual(release.project_distribution_operational_references(target)["projected_files"], [])

    def test_collection_history_outputs_are_excluded_and_live_guides_remain(self):
        from pathlib import PurePosixPath

        prefix = "scripts/common/corpus-collection/"
        for name in ("data-status-report.md", "survey-report.md", "changelog.md"):
            self.assertEqual(release.exclusion(PurePosixPath(prefix + "docs/" + name)),
                             "development_or_private_history_only")
        self.assertIsNone(release.exclusion(PurePosixPath(prefix + "docs/cleanup-guide.md")))
        with tempfile.TemporaryDirectory() as tmp:
            self.root = Path(tmp)
            self.put(prefix + "README.md",
                     "# 과거 수집 현황 기록\ncat docs/data-status-report.md\n"
                     "- [docs/data-status-report.md](docs/data-status-report.md) — 과거 수집 현황 기록\n")
            self.put(prefix + "docs/README.md",
                     "| 과거 수집 현황 기록 | [data-status-report.md](data-status-report.md) |\n"
                     "| 과거 데이터 조사 기록 | [survey-report.md](survey-report.md) |\n"
                     "수치는 [data-status-report.md](data-status-report.md) 에만 적는다.\n")
            self.put(prefix + "docs/cleanup-guide.md", "# Current collection verification\n")
            other = self.put(prefix + "docs/specs/README.md",
                             "[Past counts](../data-status-report.md)\n"
                             "[Past survey](../survey-report.md)\n"
                             "[Unknown](unreviewed-missing.md)\n")
            release.project_distribution_operational_references(self.root)
            for name in ("README.md", "docs/README.md"):
                text = (self.root / prefix / name).read_text()
                self.assertNotIn("data-status-report.md", text)
                self.assertNotIn("survey-report.md", text)
            projected = release.project_distribution_document_links(self.root)
            self.assertEqual(projected["reasons"], {"supported_distribution_replacement": 2})
            self.assertEqual([d["dependency"] for d in projected["diagnostics"]],
                             [prefix + "docs/specs/unreviewed-missing.md"])
            self.assertEqual(other.read_text().count("../cleanup-guide.md"), 2)
            self.assertEqual(release.project_distribution_operational_references(self.root)["projected_files"], [])
            self.assertEqual(release.project_distribution_document_links(self.root)["changed_links"], 0)

    def test_email_analysis_links_are_projected_for_all_explicitly_excluded_wgs(self):
        links = []
        for wg in ("RAN1", "RAN2", "RAN3", "RAN4", "RAN5"):
            for phase in (6, 7):
                path = tree_path("docs", wg=wg, track="email", phase=phase,
                                 root=self.root) / "README.md"
                relative = path.relative_to(self.root).as_posix()
                links.append(f"[{wg} E{phase}]({relative})\n")
        retained = "[Supported](docs/tsg/RAN/email/RAN2/phase-2/README.md)\n"
        unknown = "[Unknown](docs/tsg/RAN/email/RAN6/phase-6/README.md)\n"
        fenced = "```md\n[Example](docs/tsg/RAN/email/RAN3/phase-6/README.md)\n```\n"
        page = self.put("README.md", "".join([*links, retained, unknown, fenced]))
        self.put("docs/tsg/RAN/email/RAN2/phase-2/README.md", "# Supported\n")
        report = release.project_distribution_document_links(self.root)
        self.assertEqual(report["reasons"], {"outside_distribution_scope": 10})
        self.assertEqual(report["changed_links"], 10)
        self.assertEqual(len(report["diagnostics"]), 1)
        self.assertEqual(report["diagnostics"][0]["dependency"],
                         "docs/tsg/RAN/email/RAN6/phase-6/README.md")
        self.assertEqual(report["diagnostics"][0]["severity"], "error")
        projected = page.read_text()
        self.assertEqual(projected.count("현 배포 범위 밖 문서"), 10)
        self.assertIn(retained, projected)
        self.assertIn(unknown, projected)
        self.assertIn(fenced, projected)

    def test_feature_history_links_keep_their_original_meaning_after_projection(self):
        text = (
            "- [CP_SW_team Q&A 케이스](../answer/cases/CP_SW_team/) — 기존 Q&A 케이스\n"
            "당시 기록은 [`flywheel/cycles/fp-cycle-07/evolution-validation.md`]"
            "(flywheel/cycles/fp-cycle-07/evolution-validation.md) §11에 있습니다.\n"
        )
        path = self.put("docs/capability/feature-planning/README.md", text)
        report = release.project_distribution_document_links(self.root)
        self.assertEqual(report["reasons"], {"excluded_historical_reference": 2})
        self.assertFalse(report["diagnostics"])
        projected = path.read_text()
        self.assertIn("CP_SW_team Q&A 케이스 (개발 원본의 역사·참고 자료, 배포 제외:", projected)
        self.assertIn("evolution-validation.md`) §11에 있습니다.", projected)
        self.assertFalse(list(release.distribution_document_links(projected)))
        self.assertEqual(release.project_distribution_document_links(self.root)["changed_links"], 0)

    def test_only_linked_reviewed_intro_images_survive_export_and_archive(self):
        import hashlib
        image = "docs/common/process/assets/project-overview/standards-knowledge.png"
        unlinked = "docs/common/process/assets/project-overview/evidence-workflow.png"
        unrelated = "docs/common/process/assets/project-overview/private.png"
        research = "docs/publication/paper/private.png"
        raw = b"\x89PNG\r\n\x1a\n\x00\xff\x80\x00"
        for name in (image, unlinked, unrelated, research):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        self.put("docs/common/process/internal_project_overview.md",
                 "# Overview\n![Architecture](assets/project-overview/standards-knowledge.png)\n")
        report = release.inventory(self.root)
        self.assertIn(image, self.names(report))
        self.assertFalse({unlinked, unrelated, research} & self.names(report))
        out = Path(self.tmp.name) / "image-copy"
        exported = release.export(self.root, out, report)
        self.assertEqual((out / image).read_bytes(), raw)
        self.assertIn("![Architecture]", (out / "docs/common/process/internal_project_overview.md").read_text())
        self.assertFalse([d for d in exported["diagnostics"] if d["severity"] == "error"])
        entry = next(row for row in exported["files"] if row["path"] == image)
        self.assertEqual(entry["sha256"], hashlib.sha256(raw).hexdigest())
        archive = Path(self.tmp.name) / "images.tar.gz"
        release.package(out, archive)
        with tarfile.open(archive) as stream:
            self.assertEqual(stream.extractfile("spectra/" + image).read(), raw)

    def test_reviewed_intro_image_with_wrong_format_is_rejected(self):
        image = "docs/common/process/assets/project-overview/standards-knowledge.png"
        self.put(image, "arbitrary text")
        self.put("docs/common/process/internal_project_overview.md",
                 "![Architecture](assets/project-overview/standards-knowledge.png)\n")
        with self.assertRaisesRegex(ValueError, "invalid_document_asset"):
            release.inventory(self.root)

    def test_only_reviewed_linked_self_contained_svg_sources_are_exported(self):
        source = "docs/common/process/assets/distribution-guide/first-use.svg"
        other = "docs/common/process/assets/distribution-guide/private.svg"
        xml = '<svg xmlns="http://www.w3.org/2000/svg"><text>Local figure</text></svg>'
        self.put(source, xml)
        self.put(other, xml)
        self.put("docs/common/process/internal_distribution_guide.md",
                 "# Guide\n[Editable figure](assets/distribution-guide/first-use.svg)\n"
                 "[Other figure](assets/distribution-guide/private.svg)\n")
        self.assertIn(source, self.names(release.inventory(self.root)))
        self.assertNotIn(other, self.names(release.inventory(self.root)))
        for content in ('<html/>', '<svg xmlns="http://www.w3.org/2000/svg">',
                        '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
                        '<svg xmlns="http://www.w3.org/2000/svg"><image href="https://example.org/private.png"/></svg>',
                        '<svg xmlns="http://www.w3.org/2000/svg"><rect fill="url(https://example.org/pattern)"/></svg>',
                        '<svg xmlns="http://www.w3.org/2000/svg"><rect onclick="alert(1)"/></svg>',
                        '<!DOCTYPE svg [<!ENTITY value "secret">]><svg xmlns="http://www.w3.org/2000/svg"/>'):
            with self.subTest(content=content):
                self.put(source, content)
                with self.assertRaisesRegex(ValueError, "invalid_document_asset_source"):
                    release.inventory(self.root)

    def test_privacy_projection_preserves_operational_declarations_and_history(self):
        self.put("scripts/common/common/axis.py", "KINDS_BY_PATH = {'publication': ('paper', 'patent'), 'publication/paper': ('ongoing',), 'publication/paper/ongoing': ('private-track',), 'capability': ('answer',)}\nFLAT_EXEMPT_BY_PATH = {'publication/paper': ('private-guide.md',), 'common': ('README.md',)}\ndef operation(x):\n    return x + 1\n")
        self.put("scripts/common/data-integrity/audit_filename_versioning.py", "WHITELIST_RELATIVE = {'scripts/publication/paper/private.py', 'scripts/common/kept.py'}\n")
        self.put("scripts/common/data-integrity/audit_doc_inline_dates.py", "PATH_ALLOW = ('docs/publication/paper/private.md', 'docs/common/kept.md')\n")
        self.put("scripts/common/data-integrity/check_absolute_paths.py", "EXEMPT = [('docs/publication/paper/private.md', 'RECORD', 1, 'private'), ('docs/common/kept.md', 'RECORD', 2, 'keep')]\n")
        self.put("scripts/common/data-integrity/frozen_sources.py", "SOURCE_LEDGERS = (('scripts/publication/paper/private-track', 'logs/publication/paper/private-track/ledger.json'), ('scripts/common/kept', 'logs/common/kept.json'))\nHISTORY_ROOTS = ('logs/publication/paper/private-track/history.json', 'logs/common/history.json')\ndef operation(x):\n    return x + 1\n")
        self.put("docs/common/standards/directory_structure_guide.md", "# 운영 경로\n운영 규칙은 그대로 유지한다.\n## 변경 이력\n- publication/paper/private.md 연구 이동 기록\n- tsg/RAN 정규 경로 사용법\n")
        originals = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        import shutil
        out = Path(self.tmp.name) / 'privacy-copy'
        shutil.copytree(self.root, out)
        result = release.project_distribution_privacy(out)
        self.assertEqual(len(result['projected_files']), 6)
        axis = {}
        exec((out/'scripts/common/common/axis.py').read_text(), axis)
        self.assertEqual(axis['KINDS_BY_PATH']['publication'], ('paper', 'patent'))
        self.assertEqual(axis['KINDS_BY_PATH']['publication/paper'], ('ongoing',))
        self.assertEqual(axis['KINDS_BY_PATH']['publication/paper/ongoing'], ())
        self.assertEqual(axis['FLAT_EXEMPT_BY_PATH']['common'], ('README.md',))
        self.assertEqual(axis['operation'](5), 6)
        frozen = {}
        exec((out/'scripts/common/data-integrity/frozen_sources.py').read_text(), frozen)
        self.assertEqual(frozen['SOURCE_LEDGERS'], (('scripts/common/kept', 'logs/common/kept.json'),))
        self.assertEqual(frozen['HISTORY_ROOTS'], ('logs/common/history.json',))
        self.assertEqual(frozen['operation'](5), 6)
        for filename, variable, expected in (
            ('audit_filename_versioning.py', 'WHITELIST_RELATIVE', {'scripts/common/kept.py'}),
            ('audit_doc_inline_dates.py', 'PATH_ALLOW', ('docs/common/kept.md',)),
            ('check_absolute_paths.py', 'EXEMPT', [('docs/common/kept.md', 'RECORD', 2, 'keep')])):
            namespace = {};exec((out/'scripts/common/data-integrity'/filename).read_text(), namespace)
            self.assertEqual(namespace[variable], expected)
        document = (out/'docs/common/standards/directory_structure_guide.md').read_text()
        self.assertIn('운영 규칙은 그대로 유지한다.', document)
        self.assertIn('- tsg/RAN 정규 경로 사용법', document)
        self.assertNotIn('private.md', document)
        self.assertEqual(release.project_distribution_privacy(out)['projected_files'], [])
        self.assertTrue(all(p.read_bytes() == before for p, before in originals.items()))

    def test_native_relocation_paths_use_synthetic_tracks_and_keep_lookup_rules(self):
        native = Path(__file__).resolve().parent.parent / 'data-integrity/frozen_sources.py'
        original = native.read_bytes()
        relative = 'scripts/common/data-integrity/frozen_sources.py'

        def lookup_namespace(text):
            tree = ast.parse(text)
            selected = [node for node in tree.body
                        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'TRACK_RELOCATIONS'
                                                                for t in node.targets)
                        or isinstance(node, ast.FunctionDef) and node.name == 'current_location']
            namespace = {}
            exec(compile(ast.Module(body=selected, type_ignores=[]), str(native), 'exec'), namespace)
            return namespace

        def check_projection(source):
            self.put(relative, source.decode() if isinstance(source, bytes) else source)
            result = release.project_distribution_privacy(self.root)
            projected = (self.root / relative).read_text()
            before, after = lookup_namespace(source), lookup_namespace(projected)
            original_pairs, projected_pairs = before['TRACK_RELOCATIONS'], after['TRACK_RELOCATIONS']
            self.assertEqual(type(projected_pairs), type(original_pairs))
            self.assertEqual(len(projected_pairs), len(original_pairs))
            expected_changes = 0
            for (old, new), (synthetic_old, synthetic_new) in zip(original_pairs, projected_pairs):
                for path, synthetic_path in ((old, synthetic_old), (new, synthetic_new)):
                    already_synthetic = bool(re.fullmatch(r'fixture-track-[a-f0-9]{8}', Path(path).name))
                    self.assertEqual(path == synthetic_path, already_synthetic)
                    expected_changes += not already_synthetic
                    self.assertEqual(Path(path).parent, Path(synthetic_path).parent)
                    self.assertRegex(Path(synthetic_path).name, r'^fixture-track-[a-f0-9]{8}$')
                    if not already_synthetic:
                        self.assertNotIn(Path(path).name, projected)
                self.assertEqual(Path(synthetic_old).name, Path(synthetic_new).name)
                for axis in ('docs', 'scripts', 'logs'):
                    for suffix in ('', '/retained.json'):
                        self.assertEqual(before['current_location'](axis + '/' + old + suffix),
                                         axis + '/' + new + suffix)
                        self.assertEqual(after['current_location'](axis + '/' + synthetic_old + suffix),
                                         axis + '/' + synthetic_new + suffix)
                outside = 'data/' + synthetic_old + '/retained.json'
                self.assertEqual(after['current_location'](outside), outside)
                sibling = 'docs/' + synthetic_old + '-other/retained.json'
                self.assertEqual(after['current_location'](sibling), sibling)
            self.assertEqual(len({old for old, _ in projected_pairs}), len(projected_pairs))
            changes = sum(row['categories'].get('synthetic_relocation_paths', 0)
                          for row in result['projected_files'] if row['path'] == relative)
            self.assertEqual(changes, expected_changes)
            self.assertFalse(result['operational_predicates_modified'])
            self.assertEqual(release.project_distribution_privacy(self.root)['projected_files'], [])
            return projected

        with self.subTest(source='actual_native'):
            check_projection(original)
        # 배포본에서도 미투영 경로의 제거와 대소문자 별칭 보존을 반드시 실행한다.
        pairs = lookup_namespace(original)['TRACK_RELOCATIONS']
        names = [f'private-fixture-{index // 2}' for index in range(len(pairs))]
        names = [name.upper() if index % 2 else name for index, name in enumerate(names)]
        fixture_pairs = tuple((str(Path(old).parent / name), str(Path(new).parent / name))
                              for (old, new), name in zip(pairs, names))
        declaration = next(node for node in ast.parse(original).body if isinstance(node, ast.Assign)
                           and any(isinstance(target, ast.Name) and target.id == 'TRACK_RELOCATIONS'
                                   for target in node.targets))
        lines = original.decode().splitlines(keepends=True)
        lines[declaration.lineno - 1:declaration.end_lineno] = ['TRACK_RELOCATIONS = ' + repr(fixture_pairs) + '\n']
        with self.subTest(source='unprojected_fixture'):
            projected_fixture = check_projection(''.join(lines))
        with self.subTest(source='already_projected_fixture'):
            self.assertEqual(check_projection(projected_fixture), projected_fixture)
        self.assertEqual(native.read_bytes(), original)

    def test_reviewed_content_replaces_only_bound_input_and_detects_reintroduced_excerpt(self):
        relative = "docs/common/process/fixture.md"
        before = "# Fixture\nsynthetic local-only example\nKeep the command.\n"
        after = "# Fixture\n<synthetic example>\nKeep the command.\n"
        self.put(relative, before)
        sha = lambda value: hashlib.sha256(value.encode()).hexdigest()
        policy = {"schema": 1, "files": [{"path": relative,
            "input_sha256": sha(before), "output_sha256": sha(after), "rules": [{
                "start_line": 2, "line_count": 1,
                "sha256": sha("synthetic local-only example\n"),
                "replacement": "<synthetic example>\n"}]}]}
        self.put(release.REVIEWED_CONTENT_POLICY, json.dumps(policy))
        self.assertEqual(len(release.reviewed_content_findings(relative, before.encode(), policy)), 1)
        result = release.project_reviewed_distribution_content(self.root)
        self.assertEqual(len(result), 1)
        self.assertEqual((self.root/relative).read_text(), after)
        self.assertEqual(release.project_reviewed_distribution_content(self.root), [])
        self.assertEqual(release.reviewed_content_findings(relative, after.encode(), policy), [])
        shifted = "new line\n" + before
        self.assertEqual(release.reviewed_content_findings(relative, shifted.encode(), policy)[0]["line"], 3)
        (self.root/relative).write_text(shifted)
        with self.assertRaisesRegex(ValueError, "requires_review"):
            release.project_reviewed_distribution_content(self.root)
        self.assertEqual((self.root/relative).read_text(), shifted)

    def test_reviewed_content_rejects_bad_replacement_and_escaping_paths(self):
        relative = "docs/common/process/fixture.md"
        before = "Synthetic input\n"
        self.put(relative, before)
        sha = lambda value: hashlib.sha256(value.encode()).hexdigest()
        entry = {"path": relative, "input_sha256": sha(before), "output_sha256": sha("expected\n"),
                 "rules": [{"start_line": 1, "line_count": 1, "sha256": sha(before), "replacement": "wrong\n"}]}
        self.put(release.REVIEWED_CONTENT_POLICY, json.dumps({"schema": 1, "files": [entry]}))
        with self.assertRaisesRegex(ValueError, "replacement_mismatch"):
            release.project_reviewed_distribution_content(self.root)
        self.assertEqual((self.root/relative).read_text(), before)
        entry["path"] = "../outside.md"
        self.put(release.REVIEWED_CONTENT_POLICY, json.dumps({"schema": 1, "files": [entry]}))
        with self.assertRaisesRegex(ValueError, "invalid_reviewed_content_policy"):
            release.project_reviewed_distribution_content(self.root)

    def test_export_manifest_binds_the_reviewed_output_bytes(self):
        relative = "docs/common/process/internal_user_manual.md"
        before, after = "# Synthetic input\n", "# Synthetic replacement\n"
        self.put(relative, before)
        sha = lambda value: hashlib.sha256(value.encode()).hexdigest()
        policy = {"schema": 1, "files": [{"path": relative,
            "input_sha256": sha(before), "output_sha256": sha(after), "rules": [{
                "start_line": 1, "line_count": 1, "sha256": sha(before), "replacement": after}]}]}
        self.put(release.REVIEWED_CONTENT_POLICY, json.dumps(policy))
        out = Path(self.tmp.name) / "reviewed-export"
        result = release.export(self.root, out, release.inventory(self.root))
        self.assertEqual((out/relative).read_text(), after)
        self.assertEqual((self.root/relative).read_text(), before)
        row = next(row for row in result["generated_files"] if row["path"] == relative)
        self.assertEqual(row["sha256"], sha(after))
        self.assertEqual(len(result["reviewed_content_projection"]["projected_files"]), 1)

    def test_reviewed_policy_binds_after_reference_changes_and_supports_reexport(self):
        relative = "docs/common/process/internal_user_manual.md"
        original = "# Synthetic local note\n\nCLAUDE.md §1.2의 실행 정책을 따릅니다.\n"
        staged = release.canonical_agent_rule_references(original)
        projected = staged.replace("# Synthetic local note\n", "# Shared deployment guide\n")
        self.assertNotEqual(original, staged)
        self.put(relative, original)
        sha = lambda value: hashlib.sha256(value.encode()).hexdigest()
        policy = {"schema": 1, "files": [{"path": relative,
            "input_sha256": sha(staged), "output_sha256": sha(projected), "rules": [{
                "start_line": 1, "line_count": 1, "sha256": sha("# Synthetic local note\n"),
                "replacement": "# Shared deployment guide\n"}]}]}
        self.put(release.REVIEWED_CONTENT_POLICY, json.dumps(policy))
        first = Path(self.tmp.name) / "first-reviewed-export"
        second = Path(self.tmp.name) / "second-reviewed-export"
        for source, output in ((self.root, first), (first, second)):
            report = release.export(source, output, release.inventory(source))
            self.assertEqual((output / relative).read_text(), projected)
            rows = report["files"] + report["generated_files"]
            self.assertEqual(next(row["sha256"] for row in rows if row["path"] == relative),
                             sha(projected))
        self.assertEqual((self.root / relative).read_text(), original)
        self.put(relative, original + "Unreviewed change.\n")
        with self.assertRaisesRegex(ValueError, "reviewed_content_changed_requires_review"):
            release.export(self.root, Path(self.tmp.name) / "changed-reviewed-export",
                           release.inventory(self.root))

    def test_local_reference_maintenance_is_projected_without_changing_runtime(self):
        import argparse
        import ast

        repository = Path(__file__).resolve().parents[3]
        relative = "scripts/tsg/RAN/formal/RAN5/phase-3/neo4j/01_load_ts_structure.py"
        original = (repository / relative).read_bytes()
        policy = json.loads((repository / release.REVIEWED_CONTENT_POLICY).read_text())
        entry = next(row for row in policy["files"] if row["path"] == relative)
        self.put(relative, original.decode())
        self.put(release.REVIEWED_CONTENT_POLICY, json.dumps({"schema": 1, "files": [entry]}))

        release.project_reviewed_distribution_content(self.root)
        projected = (self.root / relative).read_bytes()
        compile(projected, relative, "exec")
        before, after = ast.parse(original), ast.parse(projected)
        runtime_before = {node.name: ast.dump(node, include_attributes=False)
                          for node in before.body if isinstance(node, ast.FunctionDef)
                          and node.name != "main" and not node.name.startswith("_reference")}
        runtime_after = {node.name: ast.dump(node, include_attributes=False)
                         for node in after.body if isinstance(node, ast.FunctionDef)
                         and node.name != "main"}
        self.assertEqual(runtime_after, runtime_before)
        names = {node.id for node in ast.walk(after) if isinstance(node, ast.Name)}
        self.assertFalse(any(name.startswith("_reference") for name in names))
        self.assertNotIn(b"--references-only", projected)
        main = next(node for node in after.body if isinstance(node, ast.FunctionDef) and node.name == "main")
        original_main = next(node for node in before.body if isinstance(node, ast.FunctionDef) and node.name == "main")
        def runtime_body(node):
            start = next(i for i, statement in enumerate(node.body)
                         if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
                         and isinstance(statement.value.func, ast.Name) and statement.value.func.id == "print")
            return [ast.dump(statement, include_attributes=False) for statement in node.body[start:]]
        self.assertEqual(runtime_body(main), runtime_body(original_main))
        env = dict(argparse=argparse, Path=Path, NEO4J_URI="bolt://synthetic:7691")
        exec(compile(ast.Module(body=[main], type_ignores=[]), relative, "exec"), env)
        output = io.StringIO()
        with patch.object(sys, "argv", [relative, "--help"]), redirect_stdout(output), \
                self.assertRaises(SystemExit) as caught:
            env["main"]()
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("--dry-run", output.getvalue())
        self.assertIn("--neo4j-uri", output.getvalue())
        self.assertEqual((repository / relative).read_bytes(), original)
        self.assertEqual(release.project_reviewed_distribution_content(self.root), [])

    def test_reviewed_content_policy_structure_is_validated(self):
        for policy in ({"schema": 1}, {"schema": 1, "files": {}},
                       {"schema": 1, "files": [{"path": "../outside"}]}):
            with self.subTest(policy=policy), self.assertRaisesRegex(ValueError, "invalid_reviewed_content_policy"):
                release.validate_reviewed_content_policy(policy)

    def test_operational_projection_closes_live_memory_pointers_preserving_gates_and_history(self):
        relative = "docs/common/process/spectra_operations_rulebook.md"
        original = (
            "SoT=`scripts/capability/answer/answer_pipeline/system_prompt.md` §0.8a~d + "
            "`docs/capability/answer/flywheel/lessons/taxonomy.yaml` R36~R41 + memory "
            "`feedback_unworked_corner_root_overclaim`(답변·audit 시 로드).\n"
            "**3.4 WG 전체 엄밀 검수**(WG 완료 후 필수, 다음 WG/논문/특허 전) — 5영역×Phase 0~11 전수.\n"
            "CQ **100% PASS 아니면 다음 Phase 금지**, FAIL 합리화 금지.\n"
            "영향 spec docs+Phase README+CLAUDE.md+`implementation_process.md` 동시\n"
            "**적재 현황 실측 표·핵심 IE PASS 목록·v2 상세 = `implementation_process.md`/lessons + "
            "memory(`project_spectra_system_2026-05-14` 등) 정본**\n"
            "(memory `feedback_domain_vocab_mandatory`)\n"
            "역사 사례 식별자: `feedback_historical_fixture`; never from model memory.\n"
        )
        source = self.put(relative, original)
        process = self.put("docs/capability/answer/flywheel/process/flywheel-process.md",
            "## 5. 관련 문서 · memory\n"
            "- [implementation_process.md — 배포 운영 규칙](../../../../common/process/spectra_operations_rulebook.md) — 구축 공정 교훈\n"
            "- memory: `feedback_domain_vocab_mandatory` (도메인 어휘 활용) · `critical_llm_via_claude_not_openrouter` (LLM 작업은 Claude 세션) · `feedback_local_embedding_only` (임베딩은 로컬) · `feedback_accuracy_denominator_inflation` (자기 평가는 정답이 아니다) · `feedback_verify_validation_data` (LLM 한 번의 판정을 정답으로 두지 않는다)\n")
        history = self.put("docs/capability/answer/flywheel/lessons/historical_fixture.md",
                           "Historical attribution: memory `feedback_domain_vocab_mandatory`.\n")
        history_bytes = history.read_bytes()
        baseline = self.put("docs/common/baselines/README.md",
            "# Baseline history\nRAN4: 172679, measured 2026-05-05.\n" +
            '본문 누락 원인·복구 절차·재발 방지 조건은\n[구현 프로세스](../process/implementation_process.md)의 교훈 61에서 관리한다.' + "\n")
        result = release.project_distribution_operational_references(self.root)
        projected = source.read_text()
        self.assertEqual(result["projected_files"][0]["changed_references"], 5)
        self.assertNotIn("(답변·audit 시 로드)", projected)
        self.assertNotIn("implementation_process.md", projected)
        self.assertNotIn("논문/특허", projected)
        for contract in ("§0.8a~d", "R36~R41", "5영역×Phase 0~11 전수",
                         "CQ **100% PASS 아니면 다음 Phase 금지**, FAIL 합리화 금지.",
                         "feedback_historical_fixture", "never from model memory"):
            self.assertIn(contract, projected)
        self.assertIn("현재 PC", projected)
        self.assertNotIn("implementation_process.md", process.read_text())
        self.assertNotIn("- memory:", process.read_text())
        self.assertNotIn("critical_llm_via_claude_not_openrouter", process.read_text())
        self.assertIn("독립 검토·회귀", process.read_text())
        self.assertEqual(history.read_bytes(), history_bytes)
        self.assertIn("RAN4: 172679, measured 2026-05-05.", baseline.read_text())
        self.assertIn("§3.5·§3.6", baseline.read_text())
        self.assertNotIn("교훈 61", baseline.read_text())
        self.assertNotIn("implementation_process.md", baseline.read_text())
        self.assertEqual(release.project_distribution_operational_references(self.root)["projected_files"], [])

    def test_email_operational_note_is_added_once_across_repeated_exports(self):
        path = self.put("scripts/common/corpus-collection/docs/emails.md",
            "- **본문 추출**: LISTSERV A3 응답은 HTML 래퍼 → `<pre>` 태그에서 실제 텍스트 추출\n")
        first = release.project_distribution_operational_references(self.root)
        self.assertEqual(len(first["projected_files"]), 1)
        original = path.read_bytes()
        self.assertEqual(original.decode().count("현재 수집기의 `decode_body()`"), 1)
        self.assertEqual(release.project_distribution_operational_references(self.root)["projected_files"], [])
        self.assertEqual(path.read_bytes(), original)

    def test_operational_projection_is_distribution_only_and_manifest_tracks_projected_bytes(self):
        import hashlib
        relative = "scripts/capability/answer/answer_pipeline/system_prompt.md"
        original = (
            "Domain vocabulary consultation discipline.\n"
            "see `feedback_domain_vocab_mandatory`.\n"
            "(SoT: memory `feedback_domain_vocab_mandatory`; 사례는 lessons store.)\n"
            "Mapping consultation is mandatory; never invent evidence from model memory.\n"
            "Historical lesson attribution (memory `lesson_binary_grep_false_absence`).\n"
        )
        self.put(relative, original)
        out = Path(self.tmp.name) / "operational-candidate"
        result = release.export(self.root, out, release.inventory(self.root))
        projected = (out / relative).read_bytes()
        self.assertEqual((self.root / relative).read_text(), original)
        self.assertNotIn("SoT: memory", projected.decode())
        self.assertIn("Rule 21·22", projected.decode())
        self.assertIn("lesson_binary_grep_false_absence", projected.decode())
        self.assertIn("never invent evidence from model memory", projected.decode())
        record = next(row for row in result["generated_files"] if row["path"] == relative)
        self.assertEqual(record["sha256"], hashlib.sha256(projected).hexdigest())
        self.assertEqual(record["bytes"], len(projected))
        self.assertNotIn(relative, self.names(result))
        self.assertFalse(result["operational_reference_projection"]["developer_documents_modified"])

    def test_vocab_operational_policy_is_seeded_without_developer_mapping_history(self):
        relative = "docs/tsg/RAN/domain-vocab/integration_policy.md"
        original = (
            '# Domain Vocab Integration Policy (4-layer)\n\n> SoT — fixture operational contract\n'
            '> root cause: Q1 표준 엔지니어 피드백 6 결함 중 4 결함 = "domain vocab 미활용" (메모리 `feedback_domain_vocab_mandatory`).\n'
            '**"vocab 활용" 선언 = 4-layer 모두 PASS** (한 layer만 fix = 무효)\n'
            'L1 코드 · L2 LLM context · L3 system_prompt · L4 사전 데이터\n'
            '- 매핑 spec · 사용법: `domain_mapping_spec.md` (§7, 본 폴더)\n'
            '- 메모리: `feedback_domain_vocab_mandatory`\n'
        )
        self.put(relative, original)
        self.put("docs/tsg/RAN/domain-vocab/domain_mapping_spec.md", "# Developer mapping history\n")
        report = release.inventory(self.root)
        self.assertIn(relative, self.names(report))
        self.assertNotIn("docs/tsg/RAN/domain-vocab/domain_mapping_spec.md", self.names(report))
        out = Path(self.tmp.name) / "vocab-policy-candidate"
        result = release.export(self.root, out, report)
        projected = (out / relative).read_text()
        self.assertEqual((self.root / relative).read_text(), original)
        self.assertIn('**"vocab 활용" 선언 = 4-layer 모두 PASS** (한 layer만 fix = 무효)', projected)
        self.assertIn("현재 PC", projected)
        self.assertIn("Rule 21·22", projected)
        self.assertNotIn("domain_mapping_spec.md", projected)
        self.assertNotIn("Q1 표준 엔지니어", projected)
        self.assertNotIn("메모리", projected)
        self.assertTrue((out / "scripts/tsg/RAN/domain-vocab/README.md").is_file())
        self.assertTrue((out / "ontology/config/README.md").is_file())
        self.assertEqual(next(row for row in result["operational_reference_projection"]["projected_files"]
                              if row["path"] == relative)["changed_references"], 4)
        self.assertEqual(release.project_distribution_operational_references(out)["projected_files"], [])

    def test_private_checker_examples_use_selftest_only_name_fixture_and_detect_mutation(self):
        source = '''import re
PUB_ONLY_MD = frozenset()
BARE_MD = re.compile(r"[A-Za-z0-9_-]+\\.md")
# Bare fixture names in commentary must be projected as well: private-method.md.
SELFTEST_RED = [('docs/common/fixture.md', 'V-05', 'SoT private-method.md'), ('docs/common/fixture.md', 'V-02', 'docs/publication/paper/ongoing/private-track/private-method.md'), ('docs/common/fixture.md', 'V-03', 'P7 invention_disclosure_example.md')]
SELFTEST_GREEN = [('docs/common/fixture.md', 'ordinary prose')]
def scan_lines(rel, lines):
    result = []
    for line in lines:
        if 'SoT ' in line and any(name in line for name in PUB_ONLY_MD):
            result.append((1, 'V-05', line))
        if 'publication/' in line:
            result.append((1, 'V-02', line))
        if 'P7 ' in line and 'invention_disclosure' in line:
            result.append((1, 'V-03', line))
    return result
def selftest():
    """Original assertions."""
    fails = 0
    for rel, want, text in SELFTEST_RED:
        fails += want not in {row[1] for row in scan_lines(rel, text.split('\\n'))}
    for rel, text in SELFTEST_GREEN:
        fails += bool(scan_lines(rel, text.split('\\n')))
    return 1 if fails else 0
'''
        self.put('scripts/common/data-integrity/check_track_vocabulary_leak.py', source)
        result = release.project_distribution_privacy(self.root)
        path = self.root/'scripts/common/data-integrity/check_track_vocabulary_leak.py'
        namespace = {};exec(path.read_text(), namespace)
        self.assertNotIn('private-method', path.read_text())
        self.assertNotIn('private-track', path.read_text())
        self.assertEqual(namespace['PUB_ONLY_MD'], frozenset())
        self.assertEqual(namespace['selftest'](), 0)
        self.assertEqual(namespace['PUB_ONLY_MD'], frozenset())
        self.assertEqual(namespace['scan_lines']('', ['SoT private-method.md']), [])
        namespace['scan_lines'] = lambda *_: []
        self.assertEqual(namespace['selftest'](), 1)
        self.assertEqual(namespace['PUB_ONLY_MD'], frozenset())
        self.assertEqual(len(result['projected_files']), 1)
        self.assertEqual(release.project_distribution_privacy(self.root)['projected_files'], [])

    def test_native_dynamic_registry_fixture_keeps_positive_and_negative_checks(self):
        native = Path(__file__).resolve().parent.parent / 'data-integrity/check_track_vocabulary_leak.py'
        original = native.read_bytes()
        relative = 'scripts/common/data-integrity/check_track_vocabulary_leak.py'
        self.put(relative, original.decode())
        result = release.project_distribution_privacy(self.root)
        projected = (self.root / relative).read_text()
        before_tree, after_tree = ast.parse(original), ast.parse(projected)
        before_functions = {n.name: n for n in before_tree.body if isinstance(n, ast.FunctionDef)}
        after_functions = {n.name: n for n in after_tree.body if isinstance(n, ast.FunctionDef)}
        self.assertEqual(ast.dump(before_functions['scan_lines']), ast.dump(after_functions['scan_lines']))

        namespace = {'__file__': str(native), '__name__': '_release_native_checker'}
        exec(compile(original, str(native), 'exec'), namespace)
        projected_namespace = {'PY_REL': namespace['PY_REL']}
        name = '_record_role_structural_selftests'
        exec(compile(ast.Module(body=[after_functions[name]], type_ignores=[]), str(native), 'exec'),
             projected_namespace)
        original_cases = list(namespace[name]())
        projected_cases = list(projected_namespace[name]())
        self.assertEqual(original_cases[:-2], projected_cases[:-2])
        self.assertEqual([case[:2] for case in original_cases[-2:]], [case[:2] for case in projected_cases[-2:]])
        self.assertIn('WWW-fixture-track', projected_cases[-2][2])
        self.assertIsNone(projected_cases[-2][1])
        self.assertEqual(projected_cases[-1][1], 'V-01')
        for rel, expected, text in [*original_cases[-2:], *projected_cases[-2:]]:
            got = {row[1] for row in namespace['scan_lines'](rel, text.splitlines())}
            self.assertEqual(got, {expected} if expected else set())
        # 학회 접두어를 지우면 정상 철자 설명도 거절되는 반례를 실제 검사기로 확인한다.
        rel, _, text = projected_cases[-2]
        without_venue = text.replace('WWW-fixture-track', 'other-fixture-track')
        self.assertIn('V-01', {row[1] for row in namespace['scan_lines'](rel, without_venue.splitlines())})
        self.assertFalse(result['operational_predicates_modified'])
        self.assertEqual(release.project_distribution_privacy(self.root)['projected_files'], [])
        self.assertEqual(native.read_bytes(), original)

    def test_native_dynamic_fixture_policy_accepts_only_the_reviewed_output(self):
        repository = Path(__file__).resolve().parents[3]
        relative = 'scripts/common/data-integrity/check_track_vocabulary_leak.py'
        source = (repository / relative).read_bytes()
        policy = json.loads((repository / release.REVIEWED_CONTENT_POLICY).read_text())
        entry = next(row for row in policy['files'] if row['path'] == relative)
        self.assertEqual(hashlib.sha256(source).hexdigest(), entry['output_sha256'])
        self.assertEqual(entry['output_sha256'],
                         '25612ab12b3bf05a488c4bf810c7e2f3e230292563c9d5e719834fbc8b31dde5')
        # 입력 해시·교체 규칙·재유입 지문은 기존 검토와 같은 바이트를 유지한다.
        unchanged = {key: value for key, value in entry.items() if key != 'output_sha256'}
        encoded = json.dumps(unchanged, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
        self.assertEqual(hashlib.sha256(encoded).hexdigest(),
                         'a8d48c8dd8f200184a6a8c6e9ef09bdf2e74b998e304bfd2044e2af36bfb589d')
        fixture = b'WWW-fixture-track'
        self.assertEqual(source.count(fixture), 1)
        previous = source.replace(fixture, b'WWW-2099-Fixture', 1)
        self.assertEqual(hashlib.sha256(previous).hexdigest(),
                         '5804e94ed138de7c5fd74b0c02ade31cb6f46cdf5341d03641badbc9b20bb593')
        self.assertEqual(len(previous.splitlines()), len(source.splitlines()))
        self.assertEqual(sum(before != after for before, after
                             in zip(previous.splitlines(), source.splitlines())), 1)
        self.put(release.REVIEWED_CONTENT_POLICY, json.dumps({'schema': 1, 'files': [entry]}))
        self.put(relative, previous.decode())
        with self.assertRaisesRegex(ValueError, 'reviewed_content_changed_requires_review:'):
            release.project_reviewed_distribution_content(self.root)
        projected = release.project_distribution_privacy(self.root)
        self.assertEqual(len(projected['projected_files']), 1)
        self.assertEqual((self.root / relative).read_bytes(), source)
        self.assertEqual(release.project_reviewed_distribution_content(self.root), [])
        self.assertEqual(release.project_distribution_privacy(self.root)['projected_files'], [])
        self.assertEqual(release.project_reviewed_distribution_content(self.root), [])
        self.put(relative, source.decode() + '\n# synthetic unreviewed edit\n')
        with self.assertRaisesRegex(ValueError, 'reviewed_content_changed_requires_review:'):
            release.project_reviewed_distribution_content(self.root)

    def test_export_metadata_is_recomputed_after_privacy_projection(self):
        relative = 'scripts/common/data-integrity/audit_doc_inline_dates.py'
        source = "PATH_ALLOW = ('docs/publication/paper/private-method.md', 'docs/common/kept.md')\n"
        self.put(relative, source)
        self.put('docs/common/kept.md', '# Kept\n')
        before = release.inventory(self.root)
        self.assertTrue(any('private-method' in row.get('dependency', '') for row in before['diagnostics']))
        out = Path(self.tmp.name)/'private-export'
        result = release.export(self.root, out, before)
        self.assertFalse(any('private-method' in row.get('dependency', '') for row in result['diagnostics']))
        self.assertFalse(any('private-method' in row.get('target', '') for row in result['dependencies']['edges']))
        self.assertEqual((self.root/relative).read_text(), source)
        generated = next(row for row in result['generated_files'] if row['path'] == relative)
        import hashlib
        self.assertEqual(generated['sha256'], hashlib.sha256((out/relative).read_bytes()).hexdigest())
        self.assertNotIn(relative, self.names(result))

    def test_onboarding_entrypoints_survive_export_without_research_or_host_data(self):
        # Onboarding pages must be seeded even before another document links to them.
        guides = ("internal_project_overview", "internal_install_guide", "internal_user_manual",
                  "internal_ontology_guide", "internal_agent_guide", "internal_components",
                  "internal_deployment_readiness", "internal_embedding_guide")
        for name in guides:
            if name == "internal_project_overview":
                self.put(f"docs/common/process/{name}.md",
                         "# Guide\n![Fixture](assets/project-overview/standards-knowledge.png)\n")
            else:
                self.put(f"docs/common/process/{name}.md", "# Guide\n")
        self.put("ontology/input/README.md", "# Authored input guide\n")
        self.put("docs/publication/paper/private.md", "# Research\n")
        self.put("data/corpus/example.txt", "host raw data\n")
        report = release.inventory(self.root)
        out = Path(self.tmp.name) / "onboarding-candidate"
        release.export(self.root, out, report)
        for name in guides:
            self.assertTrue((out / f"docs/common/process/{name}.md").is_file())
        for page in (out / "README.md", out / "README.ko.md", out / "docs/README.md"):
            for target in release.MARKDOWN_LINK.findall(page.read_text()):
                if not target.startswith(("https:", "http:", "#")):
                    self.assertTrue((page.parent / target.split("#", 1)[0]).is_file(), (page.name, target))
        self.assertFalse((out / "docs/publication").exists())
        self.assertFalse((out / "data").exists())
        # A fresh release repository must retain its authored guide when added to
        # Git while continuing to ignore local generated inputs and credentials.
        def ignored(name):
            return subprocess.run(["git", "-C", str(out), "check-ignore", "--no-index", "--quiet", "--", name],
                                  check=False).returncode
        self.assertEqual(ignored("ontology/input/README.md"), 1)
        self.assertEqual(ignored(".env.example"), 1)
        for name in ("ontology/input/raw.json", "ontology/input/tsg/RAN/formal/RAN1/parsed.json",
                     ".env", ".env.production", ".env.testing", "data/raw.zip"):
            self.assertEqual(ignored(name), 0, name)

    def test_excluded_import_and_missing_subprocess_are_diagnostics(self):
        self.put("scripts/common/common/main.py", "import scripts.publication.helper\nimport subprocess\nsubprocess.run(['python3', 'missing.py'])\n")
        self.put("scripts/publication/helper.py", "VALUE = 1\n")
        kinds = {(d["kind"], d.get("dependency")) for d in release.inventory(self.root)["diagnostics"]}
        self.assertIn(("excluded_dependency", "scripts/publication/helper.py"), kinds)
        self.assertTrue(any(k == "missing_dependency" and p.endswith("missing.py") for k, p in kinds))

    def test_distribution_dependency_metadata_preserves_public_paths_and_hashes_private_cases(self):
        private = ["docs/capability/answer/cases/private-example/input.md",
                   "docs/capability/feature-planning/cases/example-case/input.json",
                   "docs/capability/answer/cases/합성-사례/input.md"]
        public = ["docs/capability/answer/cases/README.md",
                  "docs/capability/answer/cases/sr_standards_board/PROMPT_TEMPLATE_fresh_session.md",
                  "ontology/config/example_schema.json", "scripts/common/schema/cases/example.py",
                  "docs/capability/answer/cases-extra/example.md"]
        edges = [{"source": "scripts/example.py", "target": value, "kind": "generated_input"}
                 for value in private + public]
        edges.append({"source": "scripts/example.py", "target": private[0], "kind": "static_reads"})
        dependencies = {"checked": {"generated_inputs": len(private + public)},
                        "system_python_bridges": [], "edges": edges}
        before = json.dumps(dependencies, sort_keys=True)
        result = release.distribution_dependency_metadata(dependencies)
        self.assertEqual(json.dumps(dependencies, sort_keys=True), before)
        self.assertEqual(result["checked"], dependencies["checked"])
        self.assertEqual(result["system_python_bridges"], [])
        for index, target in enumerate(private):
            with self.subTest(private_case=index):
                row = result["edges"][index]
                self.assertNotIn("target", row)
                self.assertEqual(row["target_kind"], "local_private_case_input")
                self.assertEqual(row["local_input_path_sha256"], hashlib.sha256(target.encode("utf-8")).hexdigest())
                self.assertEqual(row["source"], edges[index]["source"])
                self.assertEqual(row["kind"], "generated_input")
        self.assertEqual(result["edges"][len(private):], edges[len(private):])

    def test_refreshed_distribution_dependencies_project_only_private_input_metadata(self):
        target = "docs/capability/answer/cases/private-example/input.md"
        dependencies = {"checked": {"generated_inputs": 1}, "edges": [
            {"source": "scripts/example.py", "target": target, "kind": "generated_input"}]}
        diagnostics = [{"path": "scripts/example.py", "line": 1, "kind": "dynamic_read", "severity": "review"}]
        sensitive = {"path": "withheld.py", "line": 2, "kind": "sensitive_fixture", "severity": "review"}
        document = {"path": "docs/example.md", "line": 3, "kind": "reference_review", "severity": "review"}
        report = {"files": [], "generated_files": [], "diagnostics": [sensitive],
                  "document_link_projection": {"diagnostics": [document]}}
        before = json.dumps(report, sort_keys=True)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(release, "dependency_diagnostics", return_value=(diagnostics, dependencies)):
                refreshed = release.refresh_distribution_dependencies(Path(directory), report)
        self.assertEqual(refreshed["diagnostics"], diagnostics + [sensitive, document])
        self.assertEqual(json.dumps(report, sort_keys=True), before)
        self.assertEqual(dependencies["edges"][0]["target"], target)
        self.assertNotIn("target", refreshed["dependencies"]["edges"][0])
        self.assertEqual(refreshed["dependencies"]["edges"][0]["local_input_path_sha256"],
                         hashlib.sha256(target.encode("utf-8")).hexdigest())

    def test_static_read_generated_input_and_dynamic_read_are_distinct(self):
        self.put("scripts/common/common/main.py", "from pathlib import Path\nROOT=Path(__file__).resolve().parents[3]\ntext=(ROOT / 'ontology/schema/missing.ttl').read_text()\np=(ROOT / 'logs/runtime.json').read_text()\ndef load(p):\n return p.read_text()\n")
        report = release.inventory(self.root)
        diagnostics = report["diagnostics"]
        self.assertTrue(any(d["kind"] == "missing_dependency" and d.get("dependency") == "ontology/schema/missing.ttl" for d in diagnostics))
        self.assertTrue(any(d["kind"] == "dynamic_read" and d["severity"] == "review" for d in diagnostics))
        self.assertGreater(report["dependencies"]["checked"]["generated_inputs"], 0)

    def test_sensitive_values_are_withheld_and_redacted(self):
        token = "sk-" + "a" * 30
        email = "person" + "@" + "private-company.example"
        self.put("scripts/common/common/private.py", f"TOKEN='{token}'\nCONTACT='{email}'\n")
        self.put("docs/common/process/private.md", "internal\n" + email)
        report = release.inventory(self.root)
        encoded = json.dumps(report)
        self.assertNotIn(token, encoded)
        self.assertNotIn(email, encoded)
        self.assertNotIn("scripts/common/common/private.py", self.names(report))
        self.assertTrue(any(d["kind"].startswith("sensitive_") for d in report["diagnostics"]))

    def test_github_token_families_are_withheld_without_metadata_reexposure(self):
        tokens = ["gh" + family + "_" + "x" * 36 for family in "opusr"]
        for index, token in enumerate(tokens):
            self.put(f"scripts/common/common/credential_{index}.py", f"TOKEN = {token!r}\n")
        report = release.inventory(self.root)
        encoded = json.dumps(report)
        for index, token in enumerate(tokens):
            self.assertNotIn(token, encoded)
            self.assertNotIn(f"scripts/common/common/credential_{index}.py", self.names(report))
        findings = [d for d in report["diagnostics"] if d["kind"] == "sensitive_credential_token"]
        self.assertEqual(len(findings), len(tokens))

    def test_local_source_review_evidence_is_excluded_even_when_named_config(self):
        relative = "ontology/config/feature_grounding_assertions.json"
        name = "sk-" + "CounterConfiguration-r18"
        content = json.dumps({"evidenceQuote": name}, indent=2)
        path = self.put(relative, content)
        self.assertNotIn(relative, self.names(release.inventory(self.root)))
        token = "sk-" + "z" * 30
        mixed = json.dumps({"evidenceQuote": name + " " + token}, indent=2)
        self.assertTrue(release.sensitive_findings(path, mixed))
        self.assertTrue(release.sensitive_findings(path.with_name("other.json"), content))
        self.assertTrue(release.sensitive_findings(path, json.dumps({"token": name}, indent=2)))

    def test_review_outputs_never_copy_and_empty_examples_keep_personal_evidence_ignored(self):
        marker = "SYNTHETIC_PRIVATE_REVIEW_BODY_74129"
        originals = {}
        for relative in release.LOCAL_REVIEW_OUTPUTS:
            path = self.put(relative, json.dumps({"sourceQuote": marker}))
            originals[path] = path.read_bytes()
        report = release.inventory(self.root)
        self.assertFalse(self.names(report).intersection(release.LOCAL_REVIEW_OUTPUTS))
        self.assertNotIn(marker, json.dumps(report))
        target = Path(self.tmp.name) / "empty-review-candidate"
        result = release.export(self.root, target, report)
        generated = {row["path"] for row in result["generated_files"]}
        for relative, value in release.LOCAL_REVIEW_TEMPLATES.items():
            example = Path(relative).with_suffix(".example.json").as_posix()
            self.assertIn(example, generated)
            self.assertEqual(json.loads((target / example).read_text()), value)
            self.assertFalse((target / relative).exists())
            self.assertNotIn(marker, (target / example).read_text())
            ignored = subprocess.run(["git", "-C", str(target), "check-ignore", "--no-index", relative],
                                     capture_output=True, text=True)
            self.assertEqual(ignored.returncode, 0)
            template_ignored = subprocess.run(["git", "-C", str(target), "check-ignore", "--no-index", example],
                                              capture_output=True, text=True)
            self.assertEqual(template_ignored.returncode, 1)
        for path, before in originals.items():
            self.assertEqual(path.read_bytes(), before)
        self.assertNotIn(marker, json.dumps(result))

    def test_empty_review_templates_are_regenerated_when_reexporting(self):
        for relative in release.LOCAL_REVIEW_TEMPLATES:
            example = Path(relative).with_suffix(".example.json").as_posix()
            self.put(example, json.dumps({"sourceQuote": "SYNTHETIC_ACCIDENTAL_TEMPLATE_DATA"}))
        report = release.inventory(self.root)
        target = Path(self.tmp.name) / "regenerated-review-candidate"
        result = release.export(self.root, target, report)
        for relative, value in release.LOCAL_REVIEW_TEMPLATES.items():
            example = Path(relative).with_suffix(".example.json").as_posix()
            self.assertEqual(json.loads((target / example).read_text()), value)
        self.assertNotIn("SYNTHETIC_ACCIDENTAL_TEMPLATE_DATA", json.dumps(result))

    def test_note_scope_rules_ship_digest_and_reject_conflicting_digest(self):
        import hashlib
        relative = "ontology/config/tsg/RAN/formal/RAN2/capability_source_note_scopes.json"
        quote = "A synthetic NOTE used only by this test."
        value = {"schema": 1, "records": [{"table": 1, "noteSourcePlain": quote,
                    "rows": [{"acceptedRow": 2, "nativeLabel": "syntheticField"}]}]}
        original = self.put(relative, json.dumps(value))
        before = original.read_bytes()
        target = Path(self.tmp.name) / "digest-rule-candidate"
        result = release.export(self.root, target, release.inventory(self.root))
        projected = json.loads((target / relative).read_text())
        self.assertNotIn("noteSourcePlain", projected["records"][0])
        self.assertEqual(projected["records"][0]["noteSourcePlainSHA256"],
                         hashlib.sha256(quote.encode()).hexdigest())
        self.assertEqual(projected["records"][0]["rows"], value["records"][0]["rows"])
        self.assertNotIn(quote, json.dumps(result))
        self.assertEqual(original.read_bytes(), before)
        value["records"][0]["noteSourcePlainSHA256"] = "0" * 64
        original.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, "conflicting_note_rule"):
            release.export(self.root, Path(self.tmp.name) / "conflicting-rule", release.inventory(self.root))

    def test_only_declared_host_metadata_reads_are_outside_source_inputs(self):
        source = "scripts/tsg/RAN/formal/common/cr_hybrid_search.py"
        self.put(source, "from pathlib import Path\nPath('/proc/self/cgroup').read_text()\nPath('/proc/meminfo').read_text()\n")
        lifecycle = "scripts/tsg/RAN/formal/common/test_entity_loader_lifecycle.py"
        self.put(lifecycle, "from pathlib import Path\nPath('/proc/meminfo').read_text()\nPath('/proc/pressure/memory').read_text()\n")
        report = release.inventory(self.root)
        self.assertFalse(any(d["kind"] == "outside_source_dependency" for d in report["diagnostics"]))
        self.assertEqual(report["dependencies"]["checked"]["runtime_host_metadata"], 4)
        self.put(source, "from pathlib import Path\nPath('/proc/version').read_text()\n")
        self.put(lifecycle, "from pathlib import Path\nPath('/proc/self/cgroup').read_text()\n")
        self.put("scripts/common/common/other.py", "from pathlib import Path\nPath('/proc/meminfo').read_text()\nPath('/proc/pressure/memory').read_text()\n")
        report = release.inventory(self.root)
        self.assertEqual(sum(d["kind"] == "outside_source_dependency" for d in report["diagnostics"]), 4)

    def test_actual_bounded_document_security_tests_are_exported_with_exact_source_sha(self):
        relative = "scripts/common/bootstrap/test_bounded_documents.py"
        project = Path(__file__).resolve().parents[3]
        before = (project / relative).read_bytes()
        original = self.put(relative, before.decode("utf-8"))
        report = release.inventory(self.root)
        self.assertIn(relative, self.names(report))
        self.assertFalse(any(row["path"] == relative and row.get("selection") == "withheld"
                             for row in report["diagnostics"]))
        target = Path(self.tmp.name) / "bounded-document-tests-candidate"
        result = release.export(self.root, target, report)
        selected = {row["path"]: row for row in [*result["files"], *result["generated_files"]]}
        self.assertEqual(selected[relative]["sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual((target / relative).read_bytes(), before)
        self.assertEqual(original.read_bytes(), before)

    def test_symlink_file_and_directory_are_not_followed(self):
        secret = Path(self.tmp.name) / "outside.txt"
        secret.write_text("sensitive")
        (self.root / "scripts/common/common/link.txt").symlink_to(secret)
        (self.root / "scripts/common/external").symlink_to(secret.parent, target_is_directory=True)
        report = release.inventory(self.root)
        self.assertFalse(any("link.txt" in p or "/external/" in p for p in self.names(report)))
        self.assertEqual(sum(r["reason"] == "symlink" for r in report["excluded"]), 2)

    def test_rootfile_with_symlink_ancestor_is_not_read(self):
        outside = Path(self.tmp.name) / "outside"
        (outside / "skills/spectra-answer").mkdir(parents=True)
        (outside / "skills/spectra-answer/SKILL.md").write_text("external")
        shutil.rmtree(self.root / ".claude")
        (self.root / ".claude").symlink_to(outside, target_is_directory=True)
        self.assertNotIn(".claude/skills/spectra-answer/SKILL.md", self.names(release.inventory(self.root)))

    def test_distribution_config_index_replaces_history_without_following_its_links(self):
        import hashlib
        relative = "ontology/config/README.md"
        original = "# SYNTHETIC_LEGACY_CONFIG_INDEX\n[Old](../../docs/common/process/legacy_config_fixture.md)\n"
        self.put(relative, original)
        legacy = "docs/common/process/legacy_config_fixture.md"
        self.put(legacy, "# SYNTHETIC_LEGACY_CONFIG_DETAIL\n")
        catalog_original = "# SYNTHETIC_LEGACY_CONFIG_CATALOG\n"
        self.put("ontology/config/FEATURE_CATALOG_README.md", catalog_original)
        report = release.inventory(self.root)
        self.assertNotIn(relative, self.names(report))
        self.assertNotIn(legacy, self.names(report))
        target = Path(self.tmp.name) / "config-index-candidate"
        result = release.export(self.root, target, report)
        generated = {row["path"]: row for row in result["generated_files"]}
        raw = (target / relative).read_bytes()
        self.assertEqual(raw.decode(), release.generated_files(result)[relative])
        self.assertEqual(generated[relative]["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertNotIn("SYNTHETIC_LEGACY_CONFIG", raw.decode())
        self.assertIn("04 `--fresh`", raw.decode())
        self.assertFalse((target / legacy).exists())
        self.assertEqual((self.root / relative).read_text(), original)
        self.assertEqual((self.root / "ontology/config/FEATURE_CATALOG_README.md").read_text(), catalog_original)
        self.assertNotIn("SYNTHETIC_LEGACY_CONFIG", (target / "ontology/config/FEATURE_CATALOG_README.md").read_text())
        self.assertFalse(any(row.get("severity") == "error" for row in result["diagnostics"]))

    def source_context_fixture(self):
        relative = release.GENERATED_SOURCE_CONTEXT_PLAN
        value = {"schema": "reviewed-source-context-splits",
                 "records": [{"edition": ["RAN1", "38.211", "Rel19"],
                              "newText": "SYNTHETIC_LOCAL_SOURCE_QUOTE"}],
                 "sourceSections": [{"text": "SYNTHETIC_LOCAL_SOURCE_QUOTE"}],
                 "preparation": {"path": "local-source-fixture.json"}}
        raw = gzip.compress(json.dumps(value).encode(), mtime=0)
        original = self.put(relative, "")
        original.write_bytes(raw)
        return relative, original, raw

    def test_source_context_plan_export_is_empty_deterministic_and_preserves_original(self):
        import hashlib
        relative, original, before = self.source_context_fixture()
        report = release.inventory(self.root)
        self.assertNotIn(relative, self.names(report))
        outputs = []
        for name in ("first-empty-plan", "second-empty-plan"):
            target = Path(self.tmp.name) / name
            result = release.export(self.root, target, report)
            raw = (target / relative).read_bytes()
            outputs.append(raw)
            self.assertEqual(json.loads(gzip.decompress(raw)), {
                "schema": "reviewed-source-context-splits", "records": [], "sourceSections": []})
            self.assertNotIn(b"SYNTHETIC_LOCAL_SOURCE_QUOTE", gzip.decompress(raw))
            self.assertNotIn(b"local-source-fixture.json", gzip.decompress(raw))
            self.assertEqual(raw, release.generated_files(result)[relative])
            row = next(row for row in result["generated_files"] if row["path"] == relative)
            self.assertEqual(row["sha256"], hashlib.sha256(raw).hexdigest())
            self.assertFalse(any(row.get("severity") == "error" for row in result["diagnostics"]))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(original.read_bytes(), before)

    def test_exported_empty_source_context_plan_supports_both_actual_producer_entries(self):
        project = Path(__file__).resolve().parents[3]
        helpers = tree_path("scripts", tsg="RAN", wg="common",
                            root=project).relative_to(project).as_posix()
        for name in ("ts_source_context_publication.py", "ts_source_context_split.py",
                     "ts_search_presentation.py"):
            self.put(f"{helpers}/{name}", (project / helpers / name).read_text())
        # Static import closure; the empty-plan route never calls the tokenizer.
        self.put("scripts/common/common/chunker.py", "def count_tokens(text):\n    return len(text)\n")
        relative, original, before = self.source_context_fixture()
        target = Path(self.tmp.name) / "fresh-producer"
        release.export(self.root, target, release.inventory(self.root))
        code = '''import pathlib, sys
root = pathlib.Path(sys.argv[1])
sys.path.insert(0, str(root / "scripts/tsg/RAN/formal/common"))
from ts_source_context_publication import qualify_producer_chunks, producer_source_context
from ts_source_context_split import SourceContextError
chunks = [{"chunkId": "fixture-001", "sectionId": "1", "text": "Fixture section.",
           "chunkIndex": 0, "totalChunks": 1}]
for wg in ("RAN1", "RAN2", "RAN3", "RAN4", "RAN5", "TSG_RAN"):
    assert qualify_producer_chunks(chunks, wg, "38.211", "Rel19", [], root) is chunks
    assert producer_source_context(wg, "38.211", "Rel19", [], root) is None
(root / "ontology/config/ts_source_context_splits.json.gz").unlink()
for call in (lambda: qualify_producer_chunks(chunks, "RAN1", "38.211", "Rel19", [], root),
             lambda: producer_source_context("RAN1", "38.211", "Rel19", [], root)):
    try:
        call()
    except SourceContextError:
        pass
    else:
        raise AssertionError("missing reviewed-plan contract was bypassed")
'''
        result = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(target)],
                                cwd=target, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(original.read_bytes(), before)
        self.assertFalse((target / relative).exists())

    def test_source_context_git_guard_accepts_only_generated_empty_plan(self):
        import check_source_only_git as guard
        relative, original, before = self.source_context_fixture()
        target = Path(self.tmp.name) / "indexed-plan"
        release.export(self.root, target, release.inventory(self.root))
        subprocess.run(["git", "-C", str(target), "add", "--all"], check=True, capture_output=True)
        self.assertEqual(guard.check(target, "tracked")["issues"], [])
        (target / relative).write_bytes(before)
        other = target / "ontology/config/unreviewed_fixture.json.gz"
        other.write_bytes(release.empty_source_context_plan_bytes())
        subprocess.run(["git", "-C", str(target), "add", "--all"], check=True, capture_output=True)
        issues = guard.check(target, "tracked")["issues"]
        self.assertIn({"path": relative, "kind": "source_context_plan_contains_local_content"}, issues)
        self.assertTrue(any(row["path"] == "ontology/config/unreviewed_fixture.json.gz" for row in issues))
        self.assertEqual(original.read_bytes(), before)

    def test_filled_source_context_plan_cannot_be_packaged_even_after_manifest_rehash(self):
        import hashlib
        relative, original, before = self.source_context_fixture()
        target = Path(self.tmp.name) / "filled-plan"
        result = release.export(self.root, target, release.inventory(self.root))
        (target / relative).write_bytes(before)
        row = next(row for row in result["generated_files"] if row["path"] == relative)
        row["sha256"] = hashlib.sha256(before).hexdigest()
        row["bytes"] = len(before)
        (target / "internal_release_manifest.json").write_text(json.dumps(result))
        with self.assertRaisesRegex(ValueError, "distribution_source_context_plan_contains_local_content"):
            release.refresh_distribution_dependencies(target, result)
        archive = Path(self.tmp.name) / "filled-plan.tar.gz"
        with self.assertRaisesRegex(ValueError, "distribution_source_context_plan_missing_or_filled"):
            release.package(target, archive)
        self.assertFalse(archive.exists())
        self.assertEqual(original.read_bytes(), before)

    def test_first_instruction_matches_workflow_and_generated_readme(self):
        repository = Path(__file__).resolve().parents[3]
        workflow = (repository / "docs/common/process/internal_agent_workflow.md").read_text()
        section = workflow.split("## 첫 지시\n", 1)[1].split("\n## ", 1)[0]
        prompt = re.search(r"```text\n(.*?)\n```", section, re.DOTALL).group(1)
        readme = release.generated_files({"files": []})["README.ko.md"]
        readme_prompt = re.search(r"```text\n(.*?)\n```", readme, re.DOTALL).group(1)
        self.assertEqual(prompt, release.FIRST_INSTRUCTION)
        self.assertEqual(readme_prompt, prompt)
        for choice in ("데이터 구축·갱신", "새 분석 기능 개발", "고정 TS·회의·TDoc·CR·TR·메일", "별도 빈 DB 환경"):
            self.assertIn(choice, prompt)

    def test_generated_onboarding_includes_bounded_meetings_and_safe_additions(self):
        generated = release.generated_files({"files": []})
        readme = generated['README.ko.md']
        rules = generated['AGENTS.md']
        self.assertIn('회의 TDoc 선택', readme)
        self.assertIn('정확한 회의 폴더 한 개', readme)
        self.assertIn('docs/common/process/internal_install_guide.md#bounded-examples', readme)
        self.assertIn('RAN1~5의 선택 회의 TDoc', rules)
        self.assertIn('초기 계약을 보존', rules)
        self.assertNotIn('현재 제한 업무 구축은 RAN1 TS와 한 Release를 지원하며', rules)
        for text in (readme, rules):
            self.assertIn('--document', text)
        self.assertIn('RAN1~5의 선택 TS/TR', rules)
        self.assertIn('Release 한 개', readme)
        self.assertIn('별도 실행', rules)
        self.assertIn('현재 대화의 에이전트가 로컬 설치·구축 명령과 검색·판단·작성·검토를 진행합니다', readme)
        self.assertIn('별도 CLI는 자동 위임을 선택할 때 연결합니다', readme)
        self.assertIn('현재 대화의 에이전트가 설치·구축·검색을 실행하고 판단·작성·검토를 주도합니다', rules)
        self.assertIn('작성·독립 검토도 각각의 산출물을 검증해 수용', rules)
        self.assertIn('사용자가 자동 위임을 선택할 때 명시적으로 연결하는 옵션', rules)

    def test_generated_readme_keeps_representative_and_meeting_handoffs(self):
        repository = Path(__file__).resolve().parents[3]
        readme = release.generated_files({'files': []})['README.ko.md']
        self.assertEqual(readme, (repository / 'README.ko.md').read_text())
        links = release.MARKDOWN_LINK.findall(readme)
        for target in (
                'internal_install_guide.md#51-대표-자료로-소량-구축을-검증한다',
                'internal_install_guide.md#smoke-phase-coverage',
                'internal_install_guide.md#bounded-tdocs',
                'internal_install_guide.md#bounded-reports',
                'internal_update_guide.md#14-회의tdoc-선택-구축에-다음-회의를-추가하기'):
            with self.subTest(target=target):
                self.assertIn('docs/common/process/' + target, links)

    def test_readme_examples_preview_one_ts_and_one_meeting_with_explicit_resource_limits(self):
        import preview_install

        repository = Path(__file__).resolve().parents[3]
        seed = 'scripts/common/bootstrap/seeds/meeting_list_ran1.txt'
        self.put(seed, (repository / seed).read_text())
        readme = release.generated_files({'files': []})['README.ko.md']
        blocks = readme_shell_blocks(readme)
        self.assertEqual(len(blocks), 3)
        for kind, block in zip(('TS', 'tdoc'), blocks[1:]):
            with self.subTest(kind=kind):
                self.assertEqual(block.count('\\\n'), 3)
                words = shlex.split(block.replace('\\\n', ''))
                self.assertEqual(words[:3], ['PYTHON=python3.10', 'bash', 'scripts/common/bootstrap/install.sh'])
                self.assertEqual(words.count('--preview'), 1)
                args, limits = preview_install.parser().parse_known_args([word for word in words[3:] if word != '--preview'])
                self.assertEqual(args.profile, 'cpu')
                self.assertEqual(limits[:2], ['--target', 'pc'])
                limits = limits[2:]
                self.assertEqual(len(limits), 6)
                resources = dict(zip(limits[::2], limits[1::2]))
                self.assertEqual(set(resources), {'--min-free-gb', '--max-new-gb', '--min-memory-gb'})
                self.assertTrue(all(float(value) > 0 for value in resources.values()))
                selection = preview_install.scope_preview(args, root=self.root)
                self.assertEqual(selection['mode'], 'bounded')
                self.assertEqual(selection['wgs'], ['RAN1'])
                self.assertEqual(selection['selection']['data_kinds'], [kind])
                if kind == 'TS':
                    self.assertEqual(selection['selection']['specs'], {'RAN1': ['38.214']})
                    self.assertEqual(selection['selection']['releases'], [18])
                    # 같은 규격도 --document와 --spec은 서로 다른 저장 범위를 만든다.
                    for directory in ('docs/common/process', 'docs/en/common/process'):
                        guide = (repository / directory / 'internal_install_guide.md').read_text()
                        example, = [block for block in readme_shell_blocks(guide)
                                    if block.startswith('SCOPE_ARGS=(') and '38.214' in block
                                    and '--preview' in block and 'RAN3' not in block]
                        flags = shlex.split(example.split('(', 1)[1].split(')', 1)[0])
                        args = preview_install.parser().parse_args(['--profile', 'cpu', *flags])
                        self.assertEqual(selection, preview_install.scope_preview(args, root=self.root))
                    self.assertEqual(selection['counts']['spec_release_pairs'], 1)
                    self.assertEqual(selection['counts']['meeting_folders'], 0)
                else:
                    self.assertEqual(args.min_company_tdocs, 1)
                    self.assertEqual(selection['meetings'], {'RAN1': {'count': 1, 'folders': ['TSGR1_121']}})
                    self.assertEqual(selection['counts']['meeting_folders'], 1)
                    self.assertEqual(selection['selection']['specs'], {})
                    self.assertEqual(selection['selection']['releases'], [])

    def test_export_records_an_authored_root_readme_only_as_generated(self):
        self.put("README.md", "# Previous English README\n")
        report = release.inventory(self.root)
        self.assertIn("README.md", {row["path"] for row in report["files"]})
        output = Path(self.tmp.name) / "readme-export"
        result = release.export(self.root, output, report)
        manifest_rows = result["files"] + result["generated_files"]
        self.assertEqual(len(manifest_rows), len({row["path"] for row in manifest_rows}))
        for name in release.REPOSITORY_READMES:
            raw = (output / name).read_bytes()
            row = next(item for item in result["generated_files"] if item["path"] == name)
            self.assertEqual((row["bytes"], row["sha256"]),
                             (len(raw), hashlib.sha256(raw).hexdigest()))

    def test_default_english_readme_links_to_korean_and_reuses_verified_examples(self):
        repository = Path(__file__).resolve().parents[3]
        generated = release.generated_files({'files': [{'path': 'docs/en/README.md'}]})
        english = generated['README.md']
        korean = generated['README.ko.md']
        self.assertEqual(english, (repository / 'README.md').read_text())
        self.assertIn('README.ko.md', release.MARKDOWN_LINK.findall(english))
        self.assertIn('README.md', release.MARKDOWN_LINK.findall(korean))
        self.assertIn('en/README.md', release.MARKDOWN_LINK.findall(generated['docs/README.md']))
        self.assertNotIn('[en/README.md](en/README.md)', generated['docs/README.md'])
        self.assertIn('Samsung Electronics’ System LSI Business', english)
        self.assertIn('삼성전자 System LSI 사업부', korean)
        self.assertTrue(all('https://github.com/shychoi10' in release.MARKDOWN_LINK.findall(page)
                            for page in (english, korean)))
        self.assertIn('Staff Engineer', english)
        self.assertIn('Staff Engineer', korean)
        self.assertIn('developed with support from Samsung Electronics', english)
        self.assertIn('삼성전자의 지원을 받아 개발', korean)
        english_blocks = readme_shell_blocks(english)
        self.assertEqual(english_blocks[0],
                         'PYTHON=python3.10 bash scripts/common/bootstrap/install.sh --target pc --smoke --profile cpu --preview')
        for readme in (english, korean):
            self.assertIn('--target server', readme)
            self.assertIn('internal_agent_workflow.md#after-smoke', readme)
        self.assertEqual(english_blocks, readme_shell_blocks(korean))
        self.assertIn(release.REPOSITORY_README_ASSET, release.MARKDOWN_LINK.findall(english))
        english_doc_links = [target for target in release.MARKDOWN_LINK.findall(english)
                             if target.startswith('docs/') and '/assets/' not in target]
        self.assertTrue(english_doc_links)
        self.assertTrue(all(target.startswith('docs/en/') for target in english_doc_links))

    def test_public_repository_and_project_roles_match_in_both_languages(self):
        repository = Path(__file__).resolve().parents[3]
        generated = release.generated_files({'files': []})
        organization = 'https://github.com/spectra-ontology'
        public_url = organization + '/spectra'
        for readme, docs, ownership, role in (
                ('README.md', 'docs/en/common/process', 'organization owns this GitHub repository',
                 'project owner and maintainer'),
                ('README.ko.md', 'docs/common/process', '조직이 소유합니다', '프로젝트 소유자이자 관리자')):
            with self.subTest(readme=readme):
                folder = repository / docs
                self.assertIn(public_url, release.MARKDOWN_LINK.findall(generated[readme]))
                self.assertIn(f'git clone {public_url}.git', (folder / 'internal_install_guide.md').read_text())
                for page in (generated[readme], (folder / 'internal_distribution_guide.md').read_text(),
                             (folder / 'internal_project_overview.md').read_text()):
                    self.assertIn(f'[spectra-ontology]({organization}) {ownership}', page)
                    self.assertTrue(any(role in line and 'https://github.com/shychoi10' in
                                        release.MARKDOWN_LINK.findall(line) for line in page.splitlines()))

    def test_regeneration_skill_links_to_shipped_case_contract(self):
        repository = Path(__file__).resolve().parents[3]
        relative = "skills/spectra-answer/SKILL.md"
        canonical = (repository / ".claude" / relative).read_text()
        source_cases = (repository / "docs/capability/answer/cases/README.md").read_text()
        self.assertIn('<a id="답변-재생성과-반례-보존"></a>', source_cases)
        self.put(f".claude/{relative}", canonical)
        out = Path(self.tmp.name) / "candidate"
        release.export(self.root, out, release.inventory(self.root))
        cases = (out / "docs/capability/answer/cases/README.md").read_text()
        self.assertIn("## 답변 재생성과 반례 보존", cases)
        self.assertIn("활성 케이스 밖", cases)
        self.assertIn("Git 제외", cases)
        self.assertIn("재생성 완료 후 별도의 회귀 테스트 입력", cases)
        for agent in (".claude", ".agents"):
            # Codex용 사본은 배포 후보를 만들 때 생성한다.
            skill = (out / agent / relative).read_text()
            self.assertEqual(skill, release.canonical_agent_rule_references(canonical))
            self.assertIn("cases/README.md#답변-재생성과-반례-보존", skill)
            self.assertNotIn("cases/README §3.4", skill)
            self.assertNotIn("01_answer_<결함클래스>_baseline.md", skill)

    def test_agent_import_and_skills_preserve_archive_manifest_closure(self):
        import hashlib
        out = Path(self.tmp.name) / "candidate"
        report = release.export(self.root, out, release.inventory(self.root))
        canonical = (out / "AGENTS.md").read_text()
        entry = (out / "CLAUDE.md").read_text()
        self.assertEqual(entry.splitlines()[-1], "@AGENTS.md")
        self.assertNotIn("**0.0**", entry)
        self.assertIn("**0.0**", canonical)
        readme = (out / "README.ko.md").read_text()
        self.assertEqual(release.MARKDOWN_LINK.findall(readme).count(
            "docs/common/process/internal_agent_workflow.md"), 1)
        self.assertEqual(readme, release.generated_files({'files': []})['README.ko.md'])
        self.assertEqual(len(readme_shell_blocks(readme)), 3)
        for block in readme_shell_blocks(readme)[1:]:
            words = shlex.split(block.replace('\\\n', ''))
            self.assertIn('--preview', words)
            for flag, value in (('--target', 'pc'), ('--profile', 'cpu'), ('--build-mode', 'bounded')):
                self.assertEqual(words[words.index(flag) + 1], value)
        index = (out / "docs/README.md").read_text()
        for name in ("internal_update_guide", "internal_backup_guide", "internal_embedding_guide"):
            self.assertIn(f"common/process/{name}.md", index)
            self.assertTrue((out / f"docs/common/process/{name}.md").is_file())
        for name in ("tr_source_evidence_contract", "data_collection_scope"):
            self.assertIn(f"tsg/build/standards/{name}.md", index)
        agent = (out / "AGENTS.md").read_text()
        # Legacy doctrine and skills address these clause identities directly.
        # Preserve their model, semantic-change and answer-acceptance contracts.
        self.assertEqual(re.findall(r"^\*\*([0-9][0-9.~]*)\*\*", agent, re.MULTILINE), [
            "0.0", "0.1", "0.2", "0.4", "0.5", "0.6", "0.7", "0.8", "1.1", "1.2", "1.3",
            "2.1", "2.2", "2.3", "3.1", "3.7", "4.1~4.8", "5.1", "5.2", "5.3", "5.4", "5.5", "5.6"])
        for contract in ("실제 Qdrant 의미검색", "감사·독립 검토·최종 본문 해시 기록", "재생성", "고정 `BAAI/bge-m3`",
                         "OpenRouter·외부 임베딩 API·자동 Gemini", "기술적 판단과",
                         "cardinality·class·property·relation", "반례·회귀 검사"):
            self.assertIn(contract, agent)
        self.assertLess(agent.index("온톨로지 구축·변경 작업에 진입할 때"),
                        agent.index("`docs/common/process/spectra_operations_rulebook.md`"))
        self.assertIn("설치 계획은 시작 안내와 설치 안내의 해당 절", agent)
        self.assertIn("docker stop -t 60", agent)
        self.assertIn("OOMKilled", agent)
        self.assertEqual(report["agent_skill_projection"]["missing"], [])
        self.assertEqual(len(report["agent_skill_projection"]["pairs"]), 2)
        generated = {row["path"]: row for row in report["generated_files"]}
        for row in report["agent_skill_projection"]["pairs"]:
            raw = (out / row["source"]).read_bytes()
            self.assertEqual((out / row["path"]).read_bytes(), raw)
            self.assertEqual(generated[row["path"]]["sha256"], hashlib.sha256(raw).hexdigest())
        archive = Path(self.tmp.name) / "candidate.tar.gz"
        release.package(out, archive)
        with tarfile.open(archive) as bundle:
            for row in report["agent_skill_projection"]["pairs"]:
                self.assertEqual(bundle.extractfile("spectra/" + row["path"]).read(),
                                 (out / row["source"]).read_bytes())

    def test_missing_agent_skill_blocks_packaging(self):
        (self.root / ".claude/skills/spectra-answer/SKILL.md").unlink()
        out = Path(self.tmp.name) / "candidate"
        report = release.export(self.root, out, release.inventory(self.root))
        self.assertEqual(report["agent_skill_projection"]["missing"],
                         [".claude/skills/spectra-answer/SKILL.md"])
        self.assertTrue(any(d["kind"] == "missing_agent_skill" and d["severity"] == "error"
                            for d in report["diagnostics"]))
        with self.assertRaisesRegex(ValueError, "candidate_has_errors"):
            release.package(out, Path(self.tmp.name) / "candidate.tar.gz")

    def test_agent_skill_projection_rejects_symlink_and_existing_target(self):
        out = self.root
        target = out / ".agents/skills/spectra-answer/SKILL.md"
        target.parent.mkdir(parents=True)
        target.write_text("preserve")
        with self.assertRaisesRegex(ValueError, "unsafe_or_existing_agent_skill_target"):
            release.project_distribution_agent_skills(out)
        self.assertEqual(target.read_text(), "preserve")
        target.unlink()
        target.symlink_to(out / ".claude/skills/spectra-answer/SKILL.md")
        with self.assertRaisesRegex(ValueError, "unsafe_or_existing_agent_skill_target"):
            release.project_distribution_agent_skills(out)
        target.unlink()
        source = out / ".claude/skills/spectra-answer/SKILL.md"
        source.unlink()
        source.symlink_to(out / ".claude/skills/flywheel-cycle/SKILL.md")
        with self.assertRaisesRegex(ValueError, "unsafe_agent_skill_source"):
            release.project_distribution_agent_skills(out)

    def test_new_export_has_independent_git_marker_and_matching_hashes(self):
        out = Path(self.tmp.name) / "candidate"
        report = release.export(self.root, out, release.inventory(self.root))
        self.assertEqual(report["export_validation"]["axis_root_import"], "pass")
        self.assertTrue((out / ".git").is_dir())
        git_root = subprocess.check_output(["git", "--git-dir", str(out / ".git"),
                                           "--work-tree", str(out), "rev-parse", "--show-toplevel"], text=True)
        self.assertEqual(Path(git_root.strip()), out)
        self.assertFalse((out / ".git/refs/heads/main").exists())
        self.assertTrue((out / "internal_release_diagnostics.json").is_file())
        for name in release.REPOSITORY_READMES:
            row = next(row for row in report["generated_files"] if row["path"] == name)
            raw = (out / name).read_bytes()
            self.assertEqual(raw.decode(), release.generated_files(report)[name])
            self.assertEqual((row["bytes"], row["sha256"]), (len(raw), hashlib.sha256(raw).hexdigest()))
        self.assertIn(release.REPOSITORY_README_ASSET, self.names(report))
        self.assertTrue((out / release.REPOSITORY_README_ASSET).is_file())
        for f in report["files"]:
            self.assertEqual((out / f["path"]).read_bytes(), (self.root / f["path"]).read_bytes())
        (out / "keep.txt").write_text("preserve")
        with self.assertRaisesRegex(ValueError, "output_exists"):
            release.export(self.root, out, release.inventory(self.root))
        self.assertEqual((out / "keep.txt").read_text(), "preserve")

    def test_archive_preserves_empty_git_directories_and_is_deterministic(self):
        out = Path(self.tmp.name) / "candidate"
        release.export(self.root, out, release.inventory(self.root))
        first, second = (Path(self.tmp.name) / name for name in ("first.tar.gz", "second.tar.gz"))
        result = release.package(out, first)
        release.package(out, second)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertTrue(result["empty_git_directories_preserved"])
        extracted = Path(self.tmp.name) / "extracted"
        extracted.mkdir()
        with tarfile.open(first) as bundle:
            self.assertIn("spectra/.git/objects", bundle.getnames())
            self.assertIn("spectra/.git/refs", bundle.getnames())
            self.assertTrue(all(m.uid == m.gid == m.mtime == 0 for m in bundle))
            bundle.extractall(extracted)
        restored = extracted / "spectra"
        git_root = subprocess.check_output(["git", "--git-dir", str(restored / ".git"),
                                           "--work-tree", str(restored), "rev-parse", "--show-toplevel"], text=True)
        self.assertEqual(Path(git_root.strip()), restored)
        self.assertFalse(any(p.is_file() for p in (restored / ".git/objects").rglob("*")))

    def test_archive_rejects_payload_mutation_unlisted_files_and_incomplete_git(self):
        out = Path(self.tmp.name) / "candidate"
        report = release.export(self.root, out, release.inventory(self.root))
        archive = Path(self.tmp.name) / "candidate.tar.gz"
        target = out / report["files"][0]["path"]
        original = target.read_bytes()
        target.write_bytes(original + b"changed")
        with self.assertRaisesRegex(ValueError, "hash_or_size"):
            release.package(out, archive)
        target.write_bytes(original)
        (out / ".env").write_text("private fixture\n")
        with self.assertRaisesRegex(ValueError, "file_set"):
            release.package(out, archive)
        (out / ".env").unlink()
        import shutil
        shutil.rmtree(out / ".git/refs")
        with self.assertRaisesRegex(ValueError, "git_directories_missing"):
            release.package(out, archive)
        self.assertFalse(archive.exists())

    def test_archive_existing_output_is_preserved_and_cli_can_package_without_inventory(self):
        out = Path(self.tmp.name) / "candidate"
        release.export(self.root, out, release.inventory(self.root))
        archive = Path(self.tmp.name) / "candidate.tar.gz"
        archive.write_bytes(b"preserve")
        with self.assertRaisesRegex(ValueError, "archive_exists"):
            release.package(out, archive)
        self.assertEqual(archive.read_bytes(), b"preserve")
        archive.unlink()
        with patch.object(release, "inventory", side_effect=AssertionError("inventory")), redirect_stdout(io.StringIO()):
            self.assertEqual(release.main(["--source", str(out), "--archive", str(archive)]), 0)
        self.assertTrue(archive.is_file())
        archive.unlink()
        original_open = Path.open
        def competing_writer(path, mode="r", *args, **kwargs):
            if path == archive and mode == "xb":
                with original_open(path, "wb") as stream:
                    stream.write(b"competing writer")
                raise FileExistsError("fixture")
            return original_open(path, mode, *args, **kwargs)
        with patch.object(Path, "open", competing_writer), self.assertRaises(FileExistsError):
            release.package(out, archive)
        self.assertEqual(archive.read_bytes(), b"competing writer")

    def test_archive_rejects_symlink_destination_parent(self):
        out = Path(self.tmp.name) / "candidate"
        release.export(self.root, out, release.inventory(self.root))
        real = Path(self.tmp.name) / "archive-directory"
        real.mkdir()
        linked = Path(self.tmp.name) / "linked-directory"
        linked.symlink_to(real, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "archive_symlink_parent"):
            release.package(out, linked / "candidate.tar.gz")
        self.assertEqual(list(real.iterdir()), [])

    def test_output_source_and_symlink_parent_are_rejected(self):
        report = release.inventory(self.root)
        for relative in ("scripts/new", "logs/common/new", "logs/publication/new",
                         "logs/publication/internal-release-other/new"):
            with self.subTest(relative=relative), self.assertRaisesRegex(ValueError, "output_inside_source_tree"):
                release.export(self.root, self.root / relative, report)
            self.assertFalse((self.root / relative).exists())
        parent = Path(self.tmp.name) / "link"
        parent.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            release.export(self.root, parent / "new", report)

    def test_legacy_and_publication_candidate_paths_are_supported(self):
        report = release.inventory(self.root)
        for relative in ("logs/common/bootstrap/candidate", "logs/publication/internal-release/candidate"):
            with self.subTest(relative=relative):
                output = self.root / relative
                result = release.export(self.root, output, report)
                self.assertEqual(result["export_validation"]["axis_root_import"], "pass")
                self.assertTrue((output / "internal_release_manifest.json").is_file())

    def test_nested_candidate_runs_real_flywheel_preparation_from_a_disjoint_frozen_donor(self):
        prefix = "docs/capability/feature-planning/flywheel/"
        gate = "scripts/capability/feature-planning/check_feature_flywheel_store.py"
        helper = "scripts/capability/feature-planning/prepare_flywheel_distribution.py"
        runner = "scripts/capability/feature-planning/runner_fixture.py"
        repository = Path(__file__).resolve().parents[3]
        for relative in (gate, helper, "scripts/capability/feature-planning/count_gate_rows.py"):
            self.put(relative, (repository / relative).read_text())
        self.put(runner, "# check_feature_flywheel_store.py\n")
        documents = {
            "taxonomy.yaml": {"categories": [{"id": "FP-R1"}], "total_categories": 1},
            "rule_registry.yaml": {"rules": [{"id": "FP-R1", "status": "enforced", "gate_path": gate,
                                               "enforcement_path": runner}]},
            "patterns.yaml": {"patterns": [{"id": "FP-P-001", "root_cause_category": "FP-R1",
                "fix_recipe": "FP-FR-001", "affected_components": [
                    "docs/capability/feature-planning/cases/PRIVATE/plan.md", runner]}],
                "total_patterns": 1},
            "fix_recipes.yaml": {"recipes": [{"id": "FP-FR-001", "status": "enforced",
                "applies_to_patterns": ["FP-P-001"], "layers": {"doctrine": {
                    "location": prefix + "cycles/fp-cycle-fixture/defect-fix-log.md"}}}], "total_recipes": 1},
            "antipatterns.yaml": {"antipatterns": [], "near_misses": [], "total_antipatterns": 0},
            "stats.yaml": {"cycles": [{"id": "fp-cycle-fixture", "status": "open"}],
                           "cumulative": {"total_cycles": 1}},
        }
        for name, document in documents.items():
            self.put(prefix + "lessons/" + name, json.dumps(document))
        self.put("docs/capability/feature-planning/cases/PRIVATE/plan.md", "private body\n")
        report = release.inventory(self.root)
        originals = {row["path"]: (self.root / row["path"]).read_bytes() for row in report["files"]}
        output = self.root / "logs/publication/internal-release/candidate"
        # The original helper still rejects nested source/staging; only the exporter adapts.
        guard = subprocess.run([sys.executable, "-B", str(self.root / helper), "--source-root", str(self.root),
                                "--target-root", str(output)], capture_output=True, text=True)
        self.assertNotEqual(guard.returncode, 0)
        self.assertIn("분리된 디렉터리", guard.stderr)
        create_temporary = tempfile.TemporaryDirectory
        donors = []
        def track_donor(*args, **kwargs):
            context = create_temporary(*args, **kwargs)
            donors.append(Path(context.name))
            return context
        with patch.object(release.tempfile, "TemporaryDirectory", side_effect=track_donor):
            result = release.export(self.root, output, report)
        self.assertEqual(result["export_validation"]["axis_root_import"], "pass")
        proof = result["feature_flywheel_projection"]
        self.assertEqual(proof["source_identity_kind"], "exporter_file_inventory")
        self.assertEqual(proof["initial_local_cycles"], 0)
        self.assertEqual(proof["historical_cycles"], ["fp-cycle-fixture"])
        self.assertEqual(len(proof["excluded_citations"]), 2)
        provenance = json.loads((output / prefix / "cycles/fp-cycle-fixture/historical-provenance.json").read_text())
        self.assertFalse(provenance["local_execution"])
        self.assertFalse(provenance["completion_claim"])
        self.assertTrue(all((self.root / path).read_bytes() == raw for path, raw in originals.items()))
        self.assertEqual((output / helper).read_bytes(), originals[helper])
        self.assertEqual((output / gate).read_bytes(), originals[gate])
        self.assertFalse((output / "docs/capability/feature-planning/cases").exists())
        self.assertTrue((output / "docs/capability/feature-planning/flywheel/distribution.json").is_file())
        self.assertEqual(len(donors), 1)
        self.assertFalse(donors[0].is_relative_to(self.root))
        self.assertFalse(donors[0].exists())

        # A source-only deployment omits old metadata from its next selected inventory.
        # Re-export must retain the original curation rather than hash its SHA again.
        historical_paths = set(proof["projected_files"]) | {prefix + "distribution.json"}
        historical_bytes = {name: (output / name).read_bytes() for name in historical_paths}
        selected = release.inventory(output)
        self.assertNotIn(prefix + "distribution.json", self.names(selected))
        second = Path(self.tmp.name) / "reexport-candidate"
        second_report = release.export(output, second, selected)
        self.assertEqual(second_report["feature_flywheel_projection"], proof)
        self.assertEqual(historical_bytes, {name: (second / name).read_bytes() for name in historical_paths})

    def test_source_changes_after_inventory_are_rejected(self):
        report = release.inventory(self.root)
        self.put("scripts/common/common/axis.py", "VALUE = 2\n")
        with self.assertRaisesRegex(ValueError, "source_changed_during_export"):
            release.export(self.root, Path(self.tmp.name) / "candidate", report)

    def test_default_plan_writes_nothing(self):
        before = sorted(p.relative_to(self.root) for p in self.root.rglob("*"))
        out = io.StringIO()
        with redirect_stdout(out):
            result = release.main(["--source", str(self.root)])
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(out.getvalue())["state"], "source_candidate_plan")
        self.assertEqual(before, sorted(p.relative_to(self.root) for p in self.root.rglob("*")))


if __name__ == "__main__":
    unittest.main()
