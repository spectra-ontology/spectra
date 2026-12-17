#!/usr/bin/env python3
"""Keep native Word's system Python bridge scoped and checked before bootstrap.

Spec: internal_install_guide.md OS dependencies; native Word source receipt.
Cycle: temporary import fixtures and subprocess stubs; no DB or network access.
사용: python3 -B -m unittest discover -s scripts/common/bootstrap -p test_system_python_bridges.py
LLM 호출: 없음.
"""
from contextlib import redirect_stdout
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_stage_graph as stage_check
import doctor
import prepare_internal_release as release


class SystemPythonBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.native = self.put(release.NATIVE_WORD_SOURCE,
                               "def recover():\n import uno\n from com.sun.star.beans import PropertyValue\n")

    def put(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def diagnose(self, *paths):
        return release.dependency_diagnostics(self.root, list(paths),
                                              {path: path.read_text() for path in paths})

    def third_party(self, path):
        with patch.object(stage_check, "ROOT", self.root), \
             patch.object(stage_check, "module_index", return_value={}):
            return stage_check.third_party_imports(path)

    def test_isolated_ubuntu_installs_the_doctor_bridge_packages(self):
        dockerfile = Path(__file__).resolve().parent / "isolation/ubuntu2204.Dockerfile.txt"
        packages = dockerfile.read_text().split("apt-get install", 1)[1].split("&&", 1)[0].split()
        for bridge in release.SYSTEM_PYTHON_BRIDGES.values():
            for package in bridge["os_packages"]:
                self.assertIn(package, packages)

    def test_exact_native_imports_record_an_os_contract_instead_of_pip(self):
        diagnostics, dependencies = self.diagnose(self.native)
        self.assertEqual(diagnostics, [])
        self.assertEqual(dependencies["checked"]["declared_system_imports"], 2)
        self.assertEqual(dependencies["system_python_bridges"], [{
            "source": release.NATIVE_WORD_SOURCE,
            "interpreter": "/usr/bin/python3", "os_packages": ("python3-uno",),
            "imports": ("uno", "com.sun.star.beans"),
            "probe": ("import uno; from com.sun.star.beans import PropertyValue; "
                      "assert uno.getComponentContext() is not None; PropertyValue()"),
        }])
        self.assertEqual(self.third_party(self.native), {})

    def test_same_imports_in_other_sources_still_require_a_declaration(self):
        outside = self.put("scripts/common/common/other.py", self.native.read_text())
        diagnostics, _ = self.diagnose(outside)
        self.assertEqual({d["dependency"] for d in diagnostics}, {"uno", "com.sun.star.beans"})
        self.assertTrue(all(d["kind"] == "unresolved_import" for d in diagnostics))
        self.assertEqual(self.third_party(outside), {"uno": False, "com": False})

    def test_declared_source_does_not_allow_other_com_modules(self):
        self.native.write_text("import com.sun.star.unrelated\n")
        diagnostics, _ = self.diagnose(self.native)
        self.assertEqual([d["dependency"] for d in diagnostics], ["com.sun.star.unrelated"])
        self.assertEqual(self.third_party(self.native), {"com": True})

    def test_relative_import_is_not_a_system_bridge(self):
        self.native.write_text("from .uno import local_symbol\n")
        diagnostics, _ = self.diagnose(self.native)
        self.assertEqual([d["dependency"] for d in diagnostics], ["uno"])
        self.assertEqual(diagnostics[0]["kind"], "unresolved_import")

    def test_missing_contract_restores_static_errors_and_fails_doctor(self):
        with patch.dict(release.SYSTEM_PYTHON_BRIDGES, {}, clear=True), \
             patch.object(doctor.subprocess, "run") as run:
            diagnostics, _ = self.diagnose(self.native)
            self.assertEqual({d["dependency"] for d in diagnostics}, {"uno", "com.sun.star.beans"})
            self.assertEqual(self.third_party(self.native), {"uno": False, "com": False})
            report = doctor.Report()
            doctor.check_system_python_bridges(report)
        self.assertEqual(report.count("FAIL"), 1)
        run.assert_not_called()

    def test_empty_bridge_imports_fail_before_launch(self):
        for changed in ({"imports": ()}, {"probe": ""}):
            with self.subTest(changed=changed):
                invalid = dict(release.SYSTEM_PYTHON_BRIDGES[release.NATIVE_WORD_SOURCE], **changed)
                with patch.dict(release.SYSTEM_PYTHON_BRIDGES, {release.NATIVE_WORD_SOURCE: invalid}), \
                     patch.object(doctor.subprocess, "run") as run:
                    report = doctor.Report()
                    doctor.check_system_python_bridges(report)
                self.assertEqual(report.count("FAIL"), 1)
                run.assert_not_called()

    def test_doctor_checks_system_python_in_isolation_instead_of_venv(self):
        with patch.object(doctor.subprocess, "run", return_value=Mock(returncode=0)) as run:
            report = doctor.Report()
            doctor.check_system_python_bridges(report)
        command = run.call_args.args[0]
        self.assertEqual(command[:4], ["/usr/bin/python3", "-I", "-B", "-c"])
        self.assertIn("import uno; from com.sun.star.beans import PropertyValue", command[4])
        self.assertIn("PropertyValue()", command[4])
        self.assertEqual(report.count("OK"), 1)

    def test_doctor_reports_import_failure_missing_interpreter_and_timeout(self):
        for outcome in (Mock(returncode=1), FileNotFoundError(), subprocess.TimeoutExpired('python', 15)):
            with self.subTest(outcome=outcome):
                kwargs = {"side_effect": outcome} if isinstance(outcome, Exception) else {"return_value": outcome}
                with patch.object(doctor.subprocess, "run", **kwargs):
                    report = doctor.Report()
                    doctor.check_system_python_bridges(report)
                self.assertEqual(report.count("FAIL"), 1)

    def test_failed_bridge_produces_a_nonzero_doctor_exit(self):
        with patch.object(sys, "argv", ["doctor.py", "--no-network"]), \
             patch.object(doctor, "check_agent"), patch.object(doctor, "check_python"), \
             patch.object(doctor, "check_tools", side_effect=doctor.check_system_python_bridges), \
             patch.object(doctor, "check_gpu"), patch.object(doctor, "check_disk"), \
             patch.object(doctor, "check_ports"), patch.object(doctor, "check_env"), \
             patch.object(doctor, "check_model"), \
             patch.object(doctor.subprocess, "run", return_value=Mock(returncode=1)), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(doctor.main(), 1)


if __name__ == "__main__":
    unittest.main()
