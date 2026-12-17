#!/usr/bin/env python3
"""Isolated smoke boundary tests; no Docker resources are created by these tests.

Spec: docs/common/process/internal_deployment_readiness.md.
Cycle: valid fixture → host resource injection → refusal checks.
LLM calls: 0. Network and DB changes: 0.
"""
from __future__ import annotations

import importlib.util
import contextlib
import io
import hashlib
import json
from pathlib import Path
import tempfile
import os
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("isolated_smoke", Path(__file__).with_name("isolated_smoke.py"))
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)


class IsolationBoundaryTests(unittest.TestCase):
    certificate = b"-----BEGIN CERTIFICATE-----\nYQ==\n-----END CERTIFICATE-----\n"

    def environment(self, root):
        return smoke.Environment(root, "spectra-fixture", root / "receipt.json")

    def outer(self):
        return {"HostConfig": {"NetworkMode": "none", "PortBindings": {}, "Privileged": True},
                "Config": {"Labels": {"org.spectra.purpose": smoke.PURPOSE}},
                "Mounts": [{"Type": "volume", "Name": "new-graph", "Destination": "/var/lib/docker"},
                           {"Type": "volume", "Name": "new-repo", "Destination": "/work"}]}

    def runner(self):
        return {"HostConfig": {"NetworkMode": "host", "PortBindings": {}, "Privileged": False},
                "Config": {"Image": "new-ubuntu", "Labels": {"org.spectra.purpose": smoke.PURPOSE}},
                "Mounts": [{"Type": "bind", "Source": "/work", "Destination": "/workspace"},
                           {"Type": "bind", "Source": "/var/run/docker.sock", "Destination": "/var/run/docker.sock"}]}

    def test_owned_fresh_volume_contract_passes(self):
        self.assertFalse(smoke.check_outer(self.outer(), "new-graph", "new-repo")["host_socket_mounted"])

    def test_host_network_and_container_namespace_are_refused(self):
        for mode in ("host", "container:existing-db"):
            item = self.outer()
            item["HostConfig"]["NetworkMode"] = mode
            with self.assertRaisesRegex(ValueError, "outer_host_network"):
                smoke.check_outer(item, "new-graph", "new-repo")

    def test_host_socket_or_extra_mount_is_refused(self):
        item = self.outer()
        item["Mounts"].append({"Type": "bind", "Source": "/var/run/docker.sock", "Destination": "/var/run/docker.sock"})
        with self.assertRaisesRegex(ValueError, "outer_mount_contract"):
            smoke.check_outer(item, "new-graph", "new-repo")

    def test_named_existing_database_volume_is_refused(self):
        item = self.outer()
        item["Mounts"][0]["Name"] = "existing-db-data"
        with self.assertRaisesRegex(ValueError, "outer_mount_contract"):
            smoke.check_outer(item, "new-graph", "new-repo")

    def test_published_port_is_refused(self):
        item = self.outer()
        item["HostConfig"]["PortBindings"] = {"7687/tcp": [{"HostPort": "7687"}]}
        with self.assertRaisesRegex(ValueError, "outer_host_network_port"):
            smoke.check_outer(item, "new-graph", "new-repo")

    def test_foreign_resource_label_is_refused(self):
        item = self.outer()
        item["Config"]["Labels"] = {}
        with self.assertRaisesRegex(ValueError, "unowned_outer_container"):
            smoke.check_outer(item, "new-graph", "new-repo")

    def test_inner_socket_is_scoped_to_verified_dind_daemon(self):
        self.assertEqual(smoke.check_runner(self.runner(), "new-ubuntu")["network_mode"], "host within DIND namespace")
        item = self.runner()
        item["Mounts"][0]["Source"] = "/host/root"
        with self.assertRaisesRegex(ValueError, "inner_runner_mount_mismatch"):
            smoke.check_runner(item, "new-ubuntu")

    def test_privileged_or_wrong_image_runner_is_refused(self):
        item = self.runner()
        item["HostConfig"]["Privileged"] = True
        with self.assertRaisesRegex(ValueError, "inner_runner_contract"):
            smoke.check_runner(item, "new-ubuntu")
        item = self.runner()
        item["Config"]["Image"] = "foreign-image"
        with self.assertRaisesRegex(ValueError, "unowned_inner_runner"):
            smoke.check_runner(item, "new-ubuntu")

    def test_default_plan_never_calls_docker(self):
        output = io.StringIO()
        with patch("sys.argv", ["isolated_smoke.py"]), patch.object(smoke.subprocess, "run", side_effect=AssertionError("mutation")), \
                patch.object(smoke.subprocess, "check_output", side_effect=AssertionError("daemon access")), contextlib.redirect_stdout(output):
            self.assertEqual(smoke.main(), 0)
        self.assertEqual(json.loads(output.getvalue())["state"], "dry_run")

    def test_non_certificate_or_private_key_is_refused_before_daemon_access(self):
        for contents in ("not a certificate", "-----BEGIN " + "PRIVATE KEY-----\nfixture\n"):
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                certificate = root / "input.pem"
                certificate.write_text(contents)
                environment = smoke.Environment(root, "spectra-fixture", root / "receipt.json")
                with patch.object(environment, "status", side_effect=AssertionError("daemon access")):
                    with self.assertRaisesRegex(ValueError, "only_public_pem_certificates"):
                        environment.trust_ca(certificate)
                self.assertFalse(environment.receipt.exists())

    def test_prepare_rejects_private_key_and_oversize_before_docker(self):
        for contents, reason in ((b"-----BEGIN " + b"PRIVATE KEY-----\nfixture\n", "only_public_pem"),
                                 (b"x" * (smoke.CA_LIMIT_BYTES + 1), "too_large")):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                path = root / "input.pem"
                path.write_bytes(contents)
                environment = self.environment(root)
                with patch.object(environment, "recorded", side_effect=AssertionError("Docker accessed")), patch.object(smoke, "json_run", side_effect=AssertionError("Docker accessed")):
                    with self.assertRaisesRegex(ValueError, reason):
                        environment.prepare(path)
                self.assertFalse(environment.receipt.exists())

    def test_expired_public_pem_is_refused_before_docker_create(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "input.pem"
            path.write_bytes(self.certificate)
            environment = self.environment(root)
            with patch.object(smoke.subprocess, "run", return_value=SimpleNamespace(returncode=1)) as check, patch.object(environment, "recorded", side_effect=AssertionError("Docker create")):
                with self.assertRaisesRegex(ValueError, "public_ca_expired_or_invalid"):
                    environment.prepare(path)
            self.assertEqual(check.call_args.args[0][0], "openssl")

    def test_online_daemon_create_copy_trust_start_sequence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, calls, copied = Path(temporary), [], {}
            environment = self.environment(root)
            digest = hashlib.sha256(self.certificate).hexdigest()
            def recorded(key, argv, **kwargs):
                calls.append((key, argv))
                if argv[:2] == ["docker", "cp"]:
                    copied[argv[-1]] = Path(argv[2]).read_bytes()
            with patch.object(environment, "recorded", side_effect=recorded), patch.object(smoke.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
                environment.start_outer("bridge", "online", (self.certificate, {"sha256":digest,"certificates":1}))
            self.assertEqual([key for key, argv in calls], ["online-create", "online-copy-public-ca", "online-copy-entrypoint", "online", "online-workspace-alias"])
            create = calls[0][1]
            self.assertEqual(create[:2], ["docker", "create"])
            self.assertNotIn("--publish", create)
            self.assertEqual(create.count("--mount"), 2)
            self.assertEqual(copied[environment.outer+":/usr/local/share/ca-certificates/approved-network-ca.crt"], self.certificate)
            entry = copied[environment.outer+":/usr/local/bin/spectra-start-trusted-daemon.sh"].decode()
            self.assertLess(entry.index("update-ca-certificates"), entry.index("exec /usr/local/bin/dockerd-entrypoint.sh"))
            self.assertLess(entry.index("/etc/docker/certs.d/"), entry.index("exec /usr/local/bin/dockerd-entrypoint.sh"))
            self.assertIn(digest, entry)
            self.assertEqual(environment.document["online_daemon_ca"]["order"], "before_online_dockerd")

    def test_without_ca_original_run_path_is_retained(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, calls = Path(temporary), []
            environment = self.environment(root)
            with patch.object(environment, "recorded", side_effect=lambda key, argv: calls.append(argv)), patch.object(smoke.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
                environment.start_outer("none", "offline")
            self.assertEqual(calls[0][:3], ["docker", "run", "-d"])
            self.assertFalse(any("create" in argv or "cp" in argv for argv in calls))

    def test_ca_policy_resumes_same_bytes_and_rejects_changed_input_before_daemon(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "input.pem"
            path.write_bytes(self.certificate)
            environment = self.environment(root)
            with patch.object(smoke.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
                environment.seal_prepare_ca(path)
                resumed = self.environment(root)
                self.assertEqual(resumed.prepared_ca()[0], self.certificate)
                path.write_bytes(self.certificate + b"\n")
                with patch.object(smoke, "json_run", side_effect=AssertionError("Docker accessed")), self.assertRaisesRegex(ValueError, "contract_mismatch"):
                    resumed.finish_prepare(path)
                self.assertEqual(resumed.document["prepare_ca_policy"], environment.document["prepare_ca_policy"])

    def test_resume_cannot_add_ca_to_legacy_or_no_ca_profile(self):
        for sealed in (False, True):
            with self.subTest(sealed=sealed), tempfile.TemporaryDirectory() as temporary:
                environment = self.environment(Path(temporary))
                if sealed:
                    environment.seal_prepare_ca(None)
                with self.assertRaisesRegex(ValueError, "unsealed_ca|policy_change"):
                    environment.prepared_ca(Path(temporary)/"any.pem")

    def test_resume_rejects_changed_installation_order_before_daemon_access(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "input.pem"
            path.write_bytes(self.certificate)
            environment = self.environment(root)
            with patch.object(smoke.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
                environment.seal_prepare_ca(path)
            environment.document["prepare_ca_policy"]["order"] = "after_running_dockerd"
            with patch.object(smoke, "json_run", side_effect=AssertionError("Docker accessed")), self.assertRaisesRegex(ValueError, "policy_invalid"):
                environment.finish_prepare()

    def test_staged_ca_symlink_or_tamper_cannot_resume(self):
        for symlink in (False, True):
            with self.subTest(symlink=symlink), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                path = root / "input.pem"
                path.write_bytes(self.certificate)
                environment = self.environment(root)
                with patch.object(smoke.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
                    environment.seal_prepare_ca(path)
                    staged = environment.logs / environment.document["prepare_ca_policy"]["staged_name"]
                    if symlink:
                        staged.unlink()
                        staged.symlink_to(path)
                    else:
                        staged.write_bytes(self.certificate + b"\n")
                    with self.assertRaisesRegex(ValueError, "symlink_refused|contract_mismatch"):
                        environment.prepared_ca()

    def test_runner_ca_uses_same_public_bytes_and_trust_bundle(self):
        with tempfile.TemporaryDirectory() as temporary:
            environment = self.environment(Path(temporary))
            metadata = {"sha256":hashlib.sha256(self.certificate).hexdigest(),"certificates":1}
            with patch.object(environment, "copy_public_ca") as copied, patch.object(environment, "recorded"):
                environment.install_runner_ca(self.certificate, metadata, "before_online_dockerd")
            self.assertEqual(copied.call_args.args[-1], self.certificate)
            self.assertIn("SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt", environment.runner_command("python3"))

    def python_sources(self, root):
        here = root / "scripts/common/bootstrap"
        here.mkdir(parents=True)
        for name in smoke.PYTHON_SOURCE_PATHS:
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("requests==2.32.5\nfilelock==4.1.0\ntorch==2.11.0\n"
                              if target.name == "requirements.txt" else "# public fixture source\n")
        return here

    def test_python_install_copies_only_declared_source_and_verifies_before_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, calls, copied = Path(temporary), [], {}
            self.python_sources(root)
            (root / ".env").write_text("fixture-private-environment")
            (root / "existing-cache").mkdir()
            environment = self.environment(root)
            def recorded(key, argv):
                calls.append((key, argv))
                if key == "copy-python-bootstrap-source":
                    stage = Path(argv[2])
                    copied.update({str(p.relative_to(stage)):p.read_bytes() for p in stage.rglob("*") if p.is_file()})
            with patch.object(environment, "status"), patch.object(environment, "recorded", side_effect=recorded), patch.dict(os.environ, {"SPECTRA_PYTHON_DOWNLOAD_MODE":"auto"}):
                environment.install_python()
            expected = set(smoke.PYTHON_SOURCE_PATHS)
            self.assertEqual(set(copied), expected | {"source.sha256"})
            contract = environment.document["python_bootstrap_source"]
            self.assertEqual(contract["files"], {name:hashlib.sha256(copied[name]).hexdigest() for name in expected})
            keys = [key for key, argv in calls]
            self.assertLess(keys.index("verify-python-bootstrap-source"), keys.index("create-fresh-venv"))
            self.assertLess(keys.index("bootstrap-pip-pinned"), keys.index("pip-install-fresh"))
            self.assertLess(keys.index("pip-install-fresh"), keys.index("pip-check"))
            self.assertLess(keys.index("pip-check"), keys.index("python-package-inventory"))
            commands = dict(calls)
            self.assertTrue(any(arg.endswith("install_python_packages.py") for arg in commands["pip-install-fresh"]))
            self.assertIn("--execute", commands["pip-install-fresh"])
            self.assertNotIn("-r", commands["pip-install-fresh"])
            self.assertIn("pip==" + smoke.BOOTSTRAP_PIP, commands["bootstrap-pip-pinned"])
            self.assertFalse(contract["original_env_venv_cache_or_data_copied"])
            self.assertEqual((root / ".env").read_text(), "fixture-private-environment")

    def test_declared_sources_run_in_an_empty_directory_without_project_imports(self):
        project = Path(__file__).resolve().parents[3]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in smoke.PYTHON_SOURCE_PATHS:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((project / name).read_bytes())
            for tool in ("install_python_packages.py", "prefetch_python_wheels.py", "collect_python_inventory.py"):
                with self.subTest(tool=tool):
                    completed = subprocess.run(
                        [sys.executable, "-E", "-s", "-B", str(root / "scripts/common/bootstrap" / tool), "--help"],
                        cwd=root, capture_output=True, text=True, timeout=15,
                    )
                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    self.assertIn("usage:", completed.stdout)

            # Check the staged CPU pin and wheel plan without installing or downloading.
            def plan(tool, *options):
                run = subprocess.run(
                    [sys.executable, "-E", "-s", "-B", str(root / "scripts/common/bootstrap" / tool),
                     "--profile", "cpu", *options],
                    cwd=root, capture_output=True, text=True, timeout=15,
                    env={"SPECTRA_INSTALL_PROFILE": "gpu", "PYTHONDONTWRITEBYTECODE": "1"},
                )
                self.assertEqual(run.returncode, 0, run.stderr or run.stdout)
                return json.loads(run.stdout)

            installation = plan("install_python_packages.py")
            self.assertEqual(installation["profile"], "cpu")
            self.assertGreater(installation["cpu_torch_bytes"], 0)
            wheels = plan("prefetch_python_wheels.py", "--cpu-torch-only", "--wheelhouse", str(root / "wheels"))
            torch, = wheels["packages"]
            self.assertEqual(torch["name"], "torch")
            self.assertTrue(torch["version"].endswith("+cpu"))
            self.assertFalse((root / "wheels").exists())

    def test_python_install_forwards_package_and_wheel_transfer_modes(self):
        for mode in ("auto", "bounded", "pip"):
            for transfer_mode in ("auto", "range", "full"):
                with self.subTest(mode=mode, transfer_mode=transfer_mode), tempfile.TemporaryDirectory() as temporary:
                    root, calls = Path(temporary), {}
                    self.python_sources(root)
                    environment = self.environment(root)
                    with patch.object(environment, "status"), \
                         patch.object(environment, "recorded", side_effect=lambda key, argv: calls.update({key: argv})), \
                         patch.dict(os.environ, {"SPECTRA_PYTHON_DOWNLOAD_MODE": mode,
                                                 "SPECTRA_INSTALL_PROFILE": "gpu",
                                                 "SPECTRA_WHEEL_DOWNLOAD_MODE": transfer_mode}):
                        environment.install_python()
                    for step in ("pip-install-fresh", "python-package-inventory"):
                        self.assertIn("--profile", calls[step])
                        self.assertEqual(calls[step][calls[step].index("--profile") + 1], "cpu")
                    self.assertEqual(environment.document["python_bootstrap_source"]["profile"], "cpu")
                    argv = calls["pip-install-fresh"]
                    self.assertEqual(argv[argv.index("--mode") + 1], mode)
                    self.assertEqual(argv[argv.index("--transfer-mode") + 1], transfer_mode)
                    self.assertEqual(environment.document["python_bootstrap_source"]["download_mode"], mode)
                    self.assertEqual(environment.document["python_bootstrap_source"]["wheel_transfer_mode"], transfer_mode)

    def test_python_install_source_hash_failure_stops_before_venv_or_pip(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, calls = Path(temporary), []
            self.python_sources(root)
            environment = self.environment(root)
            def recorded(key, argv):
                calls.append(key)
                if key == "verify-python-bootstrap-source":
                    raise ValueError("command_failed:source_hash")
            with patch.object(environment, "status"), patch.object(environment, "recorded", side_effect=recorded):
                with self.assertRaisesRegex(ValueError, "source_hash"):
                    environment.install_python()
            self.assertNotIn("create-fresh-venv", calls)
            self.assertNotIn("pip-install-fresh", calls)
            self.assertNotEqual(environment.document["state"], "fresh_python_packages_installed")

    def test_python_install_missing_helper_refuses_before_source_copy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            here = self.python_sources(root)
            (here / "bounded_download.py").unlink()
            environment = self.environment(root)
            with patch.object(environment, "status"), patch.object(environment, "recorded", side_effect=AssertionError("copy before closure check")):
                with self.assertRaises(FileNotFoundError):
                    environment.install_python()

    def test_python_install_invalid_mode_has_no_daemon_access(self):
        with tempfile.TemporaryDirectory() as temporary:
            environment = self.environment(Path(temporary))
            with patch.dict(os.environ, {"SPECTRA_PYTHON_DOWNLOAD_MODE":"invalid"}), patch.object(environment, "status", side_effect=AssertionError("daemon access")):
                with self.assertRaisesRegex(ValueError, "unsupported_package_download_mode"):
                    environment.install_python()

    def test_python_install_invalid_wheel_mode_stops_before_daemon_and_receipt(self):
        for mode in ("auto", "bounded", "pip"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                environment = self.environment(root)
                before = json.dumps(environment.document, sort_keys=True)
                with patch.dict(os.environ, {"SPECTRA_PYTHON_DOWNLOAD_MODE": mode,
                                             "SPECTRA_WHEEL_DOWNLOAD_MODE": "invalid"}), \
                     patch.object(environment, "status", side_effect=AssertionError("daemon access")), \
                     patch.object(environment, "save", side_effect=AssertionError("receipt write")), \
                     patch.object(environment, "recorded", side_effect=AssertionError("Docker command")), \
                     self.assertRaisesRegex(ValueError, "invalid_wheel_transfer_mode"):
                    environment.install_python()
                self.assertEqual(json.dumps(environment.document, sort_keys=True), before)
                self.assertEqual(list(root.iterdir()), [])

    def test_failed_receipt_replace_preserves_previous_bytes_and_cleans_temporary(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            environment = self.environment(root)
            environment.save()
            before = environment.receipt.read_bytes()
            environment.document["state"] = "changed"
            with patch.object(smoke.os, "replace", side_effect=OSError("fixture replace failure")), \
                 self.assertRaises(OSError):
                environment.save()
            self.assertEqual(environment.receipt.read_bytes(), before)
            self.assertEqual(list(root.iterdir()), [environment.receipt])
            self.assertEqual(environment.receipt.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
