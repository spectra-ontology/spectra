#!/usr/bin/env python3
"""Fresh local Ubuntu/Docker test environment; dry-run unless --execute is present.

Spec: docs/common/process/internal_deployment_readiness.md.
Cycle: empty daemon proof → fresh Ubuntu/packages → isolated acceptance.
Only new labelled containers, volumes and images are created. The outer daemon's
Unix socket, source .env, original databases and model cache are never mounted.
The inner runner uses only the new DIND socket and its network namespace.
LLM calls: 0. Public OS/package downloads are explicit steps.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from atomic_io import write_json_atomic  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bounded_download import validate_transfer_mode  # noqa: E402

DIND_IMAGE = "docker:29.9.2-dind"
UBUNTU_IMAGE = "ubuntu:22.04"
PURPOSE = "spectra.internal-smoke"
BOOTSTRAP_PIP = "26.2.2"
INNER_BRIDGE = "10.253.0.1/24"
INNER_ADDRESS_POOL = "base=10.252.0.0/16,size=24"
CA_LIMIT_BYTES = 1024 * 1024
CA_POLICY_SCHEMA = 1
PYTHON_BOOTSTRAP_FILES = (
    "requirements.txt", "bootstrap_runtime.py", "install_python_packages.py",
    "bounded_download.py", "prefetch_python_wheels.py", "collect_python_inventory.py",
    "process_stream.py", "python_profiles.py", "resource_budget.py",
)
PYTHON_SOURCE_PATHS = tuple("scripts/common/bootstrap/" + name for name in PYTHON_BOOTSTRAP_FILES) + (
    "scripts/common/common/__init__.py", "scripts/common/common/atomic_io.py",
)


def validate_public_ca(path: Path) -> tuple[bytes, dict]:
    before = path.stat()
    if before.st_size > CA_LIMIT_BYTES:
        raise ValueError("public_ca_file_too_large")
    content = path.read_bytes()
    after = path.stat()
    if len(content) > CA_LIMIT_BYTES or (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
        raise ValueError("public_ca_changed_or_too_large")
    certificates = re.findall(rb"-----BEGIN CERTIFICATE-----\s+.+?\s+-----END CERTIFICATE-----", content, re.S)
    remainder = content
    for certificate in certificates:
        ssl.PEM_cert_to_DER_cert(certificate.decode("ascii"))
        remainder = remainder.replace(certificate, b"", 1)
    if not certificates or remainder.strip():
        raise ValueError("only_public_pem_certificates_are_accepted")
    for certificate in certificates:
        result = subprocess.run(["openssl", "x509", "-noout", "-checkend", "0"], input=certificate,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode:
            raise ValueError("public_ca_expired_or_invalid")
    return content, {"sha256": hashlib.sha256(content).hexdigest(), "certificates": len(certificates)}


def trusted_daemon_script(expected_sha256: str) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("public_ca_hash_required")
    return ("""#!/bin/sh
set -eu
cat > /tmp/spectra-public-ca.sha256 <<'SPECTRA_PUBLIC_CA_HASH'
""" + expected_sha256 + "  /usr/local/share/ca-certificates/approved-network-ca.crt\n" + """SPECTRA_PUBLIC_CA_HASH
sha256sum -c /tmp/spectra-public-ca.sha256
rm /tmp/spectra-public-ca.sha256
update-ca-certificates
for registry in registry-1.docker.io docker.io index.docker.io auth.docker.io
do
  mkdir -p "/etc/docker/certs.d/$registry"
  cp /usr/local/share/ca-certificates/approved-network-ca.crt "/etc/docker/certs.d/$registry/ca.crt"
done
printf 'SPECTRA_PUBLIC_CA_REGISTERED_BEFORE_DOCKERD\\n'
exec /usr/local/bin/dockerd-entrypoint.sh dockerd --host=unix:///var/run/docker.sock --storage-driver=overlay2 \\
""" + "  --bip=" + INNER_BRIDGE + " --default-address-pool=" + INNER_ADDRESS_POOL + "\n").encode()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def json_run(argv: list[str]):
    return json.loads(subprocess.check_output(argv, text=True))


def check_outer(info: dict, graph: str, repo: str) -> dict:
    host = info["HostConfig"]
    mounts = info.get("Mounts", [])
    expected = {"/var/lib/docker": graph, "/work": repo}
    actual = {m["Destination"]: m.get("Name") for m in mounts if m.get("Type") == "volume"}
    if host.get("NetworkMode") not in {"none", "bridge", "default"} or host.get("PortBindings") or host.get("Binds"):
        raise ValueError("outer_host_network_port_or_bind_refused")
    if actual != expected or len(mounts) != 2 or any(m.get("Type") != "volume" for m in mounts):
        raise ValueError("outer_mount_contract_mismatch")
    if info["Config"].get("Labels", {}).get("org.spectra.purpose") != PURPOSE:
        raise ValueError("unowned_outer_container")
    return {"network_mode": host["NetworkMode"], "published_ports": host.get("PortBindings") or {},
            "mounts": [{"type": m["Type"], "name": m["Name"], "destination": m["Destination"]} for m in mounts],
            "privileged_for_nested_daemon": host.get("Privileged", False), "host_socket_mounted": False}


def check_runner(info: dict, image: str) -> dict:
    mounts = info.get("Mounts", [])
    expected = {"/workspace": "/work", "/var/run/docker.sock": "/var/run/docker.sock"}
    actual = {m["Destination"]: m.get("Source") for m in mounts if m.get("Type") == "bind"}
    host = info["HostConfig"]
    if host.get("NetworkMode") != "host" or host.get("PortBindings") or host.get("Privileged"):
        raise ValueError("inner_runner_contract_mismatch")
    if len(mounts) != 2 or actual != expected:
        raise ValueError("inner_runner_mount_mismatch")
    if info["Config"].get("Image") != image or info["Config"].get("Labels", {}).get("org.spectra.purpose") != PURPOSE:
        raise ValueError("unowned_inner_runner")
    return {"image": image, "network_mode": "host within DIND namespace",
            "mounts": [{"source": m["Source"], "destination": m["Destination"]} for m in mounts]}


class Environment:
    def __init__(self, root: Path, prefix: str, receipt: Path):
        self.root, self.prefix, self.receipt = root, prefix, receipt
        self.outer, self.runner = prefix + "-dind", prefix + "-runner"
        self.graph, self.repo = prefix + "-docker", prefix + "-repo"
        self.image = prefix + "-ubuntu:22.04"
        self.logs = receipt.parent
        self.document = json.loads(receipt.read_text()) if receipt.exists() else {"state": "preparing", "prefix": prefix, "steps": {}}
        if self.document.get("prefix") != prefix:
            raise ValueError("receipt_prefix_mismatch")

    def save(self):
        self.logs.mkdir(parents=True, exist_ok=True)
        self.document["updated_at"] = datetime.now(timezone.utc).isoformat()
        write_json_atomic(self.receipt, self.document, mode=0o600)

    def recorded(self, key: str, argv: list[str], *, stdin: bytes | None = None):
        self.logs.mkdir(parents=True, exist_ok=True)
        log = self.logs / (key + ".log")
        print(json.dumps({"step": key, "state": "running", "log": str(log.relative_to(self.root))}), flush=True)
        with log.open("ab") as output:
            done = subprocess.run(argv, input=stdin, stdout=output, stderr=subprocess.STDOUT)
        self.document["steps"][key] = {"exit_code": done.returncode, "log": str(log.relative_to(self.root))}
        self.save()
        if done.returncode:
            raise ValueError("command_failed:" + key)

    def inner(self, *argv: str) -> list[str]:
        return ["docker", "exec", self.outer, "docker", *argv]

    def runner_command(self, *argv: str) -> list[str]:
        trust = ["-e", "PIP_CERT=/etc/ssl/certs/ca-certificates.crt",
                 "-e", "REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt",
                 "-e", "SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt"] if self.document.get("network_ca") else []
        return self.inner("exec", "-e", "PIP_DEFAULT_TIMEOUT=120", "-e", "PIP_RESUME_RETRIES=10",
                          "-e", "HF_HOME=/workspace/hf-home", *trust, self.runner, *argv)

    def stage_public_ca(self, content: bytes, digest: str) -> str:
        name = "approved-network-ca-" + digest + ".crt"
        path = self.logs / name
        self.logs.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise ValueError("staged_public_ca_symlink_refused")
        if path.exists():
            if path.read_bytes() != content:
                raise ValueError("staged_public_ca_content_mismatch")
        else:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        return name

    def seal_prepare_ca(self, path: Path | None):
        if path is None:
            policy = {"schema": CA_POLICY_SCHEMA, "sha256": None, "order": "no_custom_ca"}
        else:
            content, metadata = validate_public_ca(path)
            policy = {"schema": CA_POLICY_SCHEMA, **metadata, "order": "before_online_dockerd",
                      "staged_name": "approved-network-ca-" + metadata["sha256"] + ".crt"}
        existing = self.document.get("prepare_ca_policy")
        if existing is not None and existing != policy:
            raise ValueError("prepare_ca_policy_change_refused")
        if path is not None:
            self.stage_public_ca(content, metadata["sha256"])
        self.document["prepare_ca_policy"] = policy
        self.save()

    def prepared_ca(self, path: Path | None = None) -> tuple[bytes, dict] | None:
        policy = self.document.get("prepare_ca_policy")
        if policy is None:  # Existing receipts retain their original no-CA preparation mode.
            if path is not None:
                raise ValueError("unsealed_ca_cannot_be_added_during_resume")
            return None
        if not isinstance(policy, dict):
            raise ValueError("prepare_ca_policy_invalid")
        if policy == {"schema": CA_POLICY_SCHEMA, "sha256": None, "order": "no_custom_ca"}:
            if path is not None:
                raise ValueError("prepare_ca_policy_change_refused")
            return None
        digest = policy.get("sha256", "")
        if (policy.get("schema") != CA_POLICY_SCHEMA or policy.get("order") != "before_online_dockerd"
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or policy.get("staged_name") != "approved-network-ca-" + digest + ".crt"):
            raise ValueError("prepare_ca_policy_invalid")
        staged = self.logs / policy["staged_name"]
        if staged.is_symlink():
            raise ValueError("staged_public_ca_symlink_refused")
        content, metadata = validate_public_ca(path if path is not None else staged)
        if metadata != {"sha256": digest, "certificates": policy.get("certificates")}:
            raise ValueError("prepared_public_ca_contract_mismatch")
        self.stage_public_ca(content, digest)
        return content, metadata

    def copy_public_ca(self, key: str, destination: str, content: bytes):
        with tempfile.TemporaryDirectory(prefix="spectra-public-ca-") as directory:
            path = Path(directory) / "approved-network-ca.crt"
            path.write_bytes(content)
            self.recorded(key, ["docker", "cp", str(path), self.outer + ":" + destination])

    def install_runner_ca(self, content: bytes, metadata: dict, order: str):
        self.copy_public_ca("copy-public-network-ca", "/work/approved-network-ca.crt", content)
        self.recorded("install-public-network-ca", self.runner_command("install", "-m", "0644",
                      "/workspace/approved-network-ca.crt", "/usr/local/share/ca-certificates/approved-network-ca.crt"))
        self.recorded("update-public-trust", self.runner_command("update-ca-certificates"))
        self.document["network_ca"] = {**metadata, "trust_bundle": "/etc/ssl/certs/ca-certificates.crt",
                                        "verification_disabled": False, "daemon_installation_order": order,
                                        "daemon_registry_direct_pull": "requires separate successful exact-reference pull evidence"}
        self.save()

    def trust_ca(self, path: Path):
        content, metadata = validate_public_ca(path)
        sealed = self.document.get("prepare_ca_policy", {})
        if sealed.get("sha256") and metadata["sha256"] != sealed["sha256"]:
            raise ValueError("prepared_public_ca_contract_mismatch")
        self.status()
        self.copy_public_ca("copy-public-network-ca", "/work/approved-network-ca.crt", content)
        daemon_trust = ("set -eu; mkdir -p /usr/local/share/ca-certificates; "
                        "cp /work/approved-network-ca.crt /usr/local/share/ca-certificates/approved-network-ca.crt; "
                        "update-ca-certificates; for registry in registry-1.docker.io docker.io index.docker.io auth.docker.io; "
                        "do mkdir -p /etc/docker/certs.d/$registry; "
                        "cp /work/approved-network-ca.crt /etc/docker/certs.d/$registry/ca.crt; done")
        self.recorded("update-dind-public-trust", ["docker", "exec", self.outer, "sh", "-c", daemon_trust])
        self.install_runner_ca(content, metadata, "before_online_dockerd" if sealed.get("sha256") else "after_running_dockerd")
        self.document["state"] = "approved_public_ca_installed"
        self.save()

    def start_outer(self, network: str, key: str, ca: tuple[bytes, dict] | None = None):
        common = ["--name", self.outer, "--privileged", "--network", network,
                      "--label", "org.spectra.purpose=" + PURPOSE,
                      "--mount", "type=volume,source=" + self.graph + ",target=/var/lib/docker",
                      "--mount", "type=volume,source=" + self.repo + ",target=/work"]
        if ca is None:
            self.recorded(key, ["docker", "run", "-d", *common, DIND_IMAGE,
                          "dockerd", "--host=unix:///var/run/docker.sock", "--storage-driver=overlay2",
                          "--bip=" + INNER_BRIDGE, "--default-address-pool=" + INNER_ADDRESS_POOL])
        else:
            if network != "bridge":
                raise ValueError("prestart_ca_requires_online_bridge_profile")
            content, metadata = ca
            if hashlib.sha256(content).hexdigest() != metadata.get("sha256"):
                raise ValueError("prepared_public_ca_contract_mismatch")
            self.recorded(key + "-create", ["docker", "create", *common, "-e", "DOCKER_TLS_CERTDIR=",
                          "--entrypoint", "/bin/sh", DIND_IMAGE, "/usr/local/bin/spectra-start-trusted-daemon.sh"])
            self.copy_public_ca(key + "-copy-public-ca", "/usr/local/share/ca-certificates/approved-network-ca.crt", content)
            with tempfile.TemporaryDirectory(prefix="spectra-trusted-entrypoint-") as directory:
                entrypoint = Path(directory) / "spectra-start-trusted-daemon.sh"
                entrypoint.write_bytes(trusted_daemon_script(metadata["sha256"]))
                self.recorded(key + "-copy-entrypoint", ["docker", "cp", str(entrypoint),
                              self.outer + ":/usr/local/bin/spectra-start-trusted-daemon.sh"])
            self.recorded(key, ["docker", "start", self.outer])
        for _ in range(60):
            if subprocess.run(self.inner("info"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                # Compose resolves bind sources in the daemon's filesystem. Keep
                # the runner's absolute /workspace path identical in that daemon.
                self.recorded(key + "-workspace-alias", ["docker", "exec", self.outer, "ln", "-s", "/work", "/workspace"])
                if ca is not None:
                    self.document["online_daemon_ca"] = {**ca[1], "order": "before_online_dockerd",
                                                           "entrypoint_sha256": hashlib.sha256(trusted_daemon_script(ca[1]["sha256"])).hexdigest()}
                    self.save()
                return
            time.sleep(1)
        raise ValueError("inner_daemon_not_ready")

    def prepare(self, ca_cert: Path | None = None):
        # Certificate parsing, expiry, size and intent are checked before any
        # Docker pull/create, including the initial offline daemon proof.
        self.seal_prepare_ca(ca_cert)
        for name, image in (("pull-dind", DIND_IMAGE), ("pull-ubuntu", UBUNTU_IMAGE)):
            for attempt in range(1, 4):
                try:
                    self.recorded(name + "-attempt" + str(attempt), ["docker", "pull", image])
                    break
                except ValueError:
                    if attempt == 3:
                        raise
                    time.sleep(1)
        self.document["base_images"] = {}
        for image in (DIND_IMAGE, UBUNTU_IMAGE):
            item = json_run(["docker", "image", "inspect", image])[0]
            self.document["base_images"][image] = {"id": item["Id"], "repo_digests": item["RepoDigests"]}
        self.document["host_net_namespace"] = os.readlink("/proc/self/ns/net")
        self.document["host_container_baseline"] = subprocess.check_output(["docker", "ps", "-q"], text=True).splitlines()
        self.save()
        for volume in (self.graph, self.repo):
            if subprocess.run(["docker", "volume", "inspect", volume], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                raise ValueError("fresh_volume_already_exists:" + volume)
            self.recorded("create-" + volume, ["docker", "volume", "create", "--label", "org.spectra.purpose=" + PURPOSE, volume])
        self.start_outer("none", "start-dind-offline")
        outer = json_run(["docker", "inspect", self.outer])[0]
        initial = check_outer(outer, self.graph, self.repo)
        initial["net_namespace"] = subprocess.check_output(["docker", "exec", self.outer, "readlink", "/proc/1/ns/net"], text=True).strip()
        initial["inner_containers"] = subprocess.check_output(self.inner("ps", "-aq"), text=True).splitlines()
        initial["inner_images"] = subprocess.check_output(self.inner("images", "-q"), text=True).splitlines()
        initial["inner_volumes"] = subprocess.check_output(self.inner("volume", "ls", "-q"), text=True).splitlines()
        initial["repo_entries"] = subprocess.check_output(["docker", "exec", self.outer, "find", "/work", "-mindepth", "1", "-maxdepth", "1"], text=True).splitlines()
        if initial["net_namespace"] == self.document["host_net_namespace"] or any(initial[k] for k in ("inner_containers", "inner_images", "inner_volumes", "repo_entries")):
            raise ValueError("fresh_daemon_or_namespace_contract_failed")
        self.document["initial_empty_daemon_isolation"] = initial
        self.save()
        self.finish_prepare()

    def finish_prepare(self, ca_cert: Path | None = None):
        ca = self.prepared_ca(ca_cert)
        # Docker's 'none' network mode cannot be connected to a bridge in place.
        # Recreate only this owned, still-empty outer container; keep both volumes.
        check_outer(json_run(["docker", "inspect", self.outer])[0], self.graph, self.repo)
        initial = self.document.get("initial_empty_daemon_isolation", {})
        keys = ("inner_containers", "inner_images", "inner_volumes", "repo_entries")
        if not initial or any(initial.get(k) for k in keys):
            raise ValueError("recorded_empty_daemon_proof_required")
        for argv in (self.inner("ps", "-aq"), self.inner("images", "-q"), self.inner("volume", "ls", "-q"),
                     ["docker", "exec", self.outer, "find", "/work", "-mindepth", "1", "-maxdepth", "1"]):
            if subprocess.check_output(argv, text=True).strip():
                raise ValueError("outer_no_longer_empty_refuse_recreate")
        self.recorded("stop-empty-dind-offline", ["docker", "stop", self.outer])
        self.recorded("remove-empty-dind-offline", ["docker", "rm", self.outer])
        self.start_outer("bridge", "start-dind-online", ca)
        dockerfile = self.root / "scripts/common/bootstrap/isolation/ubuntu2204.Dockerfile.txt"
        self.document["runner_dockerfile_sha256"] = sha(dockerfile)
        with tempfile.TemporaryDirectory(prefix="spectra-empty-build-") as context:
            self.recorded("build-fresh-ubuntu", ["docker", "build", "--pull=false", "--label", "org.spectra.purpose=" + PURPOSE,
                          "--tag", self.image, "--file", "-", context], stdin=dockerfile.read_bytes())
        with (self.logs / "load-runner.log").open("ab") as output:
            saving = subprocess.Popen(["docker", "save", self.image], stdout=subprocess.PIPE, stderr=output)
            loaded = subprocess.run(["docker", "exec", "-i", self.outer, "docker", "load"], stdin=saving.stdout, stdout=output, stderr=output)
            saving.stdout.close()
            saved = saving.wait()
        if saved or loaded.returncode:
            raise ValueError("runner_image_transfer_failed")
        self.recorded("start-runner", self.inner("run", "-d", "--name", self.runner, "--network", "host",
                      "--label", "org.spectra.purpose=" + PURPOSE,
                      "--mount", "type=bind,source=/work,target=/workspace",
                      "--mount", "type=bind,source=/var/run/docker.sock,target=/var/run/docker.sock", self.image))
        if ca is not None:
            self.install_runner_ca(*ca, "before_online_dockerd")
        self.status()
        self.document["state"] = "fresh_ubuntu_ready"
        self.save()

    def install_python(self):
        # A fresh venv has no profile marker. Keep installation and inventory on CPU.
        profile = "cpu"
        mode = os.environ.get("SPECTRA_PYTHON_DOWNLOAD_MODE", "auto")
        if mode not in {"auto", "bounded", "pip"}:
            raise ValueError("unsupported_package_download_mode")
        transfer_mode = validate_transfer_mode(os.environ.get("SPECTRA_WHEEL_DOWNLOAD_MODE", "auto"))
        self.status()
        contents = {}
        for name in PYTHON_SOURCE_PATHS:
            source = self.root / name
            before = source.stat()
            data = source.read_bytes()
            after = source.stat()
            if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
                raise ValueError("python_bootstrap_source_changed_during_snapshot")
            contents[name] = data
        manifest = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(contents.items())}
        contract_sha = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        outer_tools = "/work/python-bootstrap-tools/" + contract_sha
        runner_tools = "/workspace/python-bootstrap-tools/" + contract_sha
        runner_here = runner_tools + "/scripts/common/bootstrap/"
        self.document["requirements_sha256"] = manifest["scripts/common/bootstrap/requirements.txt"]
        self.document["python_bootstrap_source"] = {"contract_sha256": contract_sha, "files": manifest,
                                                     "runner_root": runner_tools, "profile": profile, "download_mode": mode,
                                                     "wheel_transfer_mode": transfer_mode,
                                                     "original_env_venv_cache_or_data_copied": False}
        self.save()
        with tempfile.TemporaryDirectory(prefix="spectra-python-bootstrap-source-") as directory:
            stage = Path(directory)
            for name, data in contents.items():
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            (stage / "source.sha256").write_text("".join(digest + "  " + outer_tools + "/" + name + "\n"
                                                         for name, digest in manifest.items()))
            self.recorded("create-python-bootstrap-tools", ["docker", "exec", self.outer, "mkdir", "-p", outer_tools])
            self.recorded("copy-python-bootstrap-source", ["docker", "cp", str(stage) + "/.", self.outer + ":" + outer_tools])
            self.recorded("verify-python-bootstrap-source", ["docker", "exec", self.outer, "sha256sum", "-c", outer_tools + "/source.sha256"])
        self.recorded("create-fresh-venv", self.runner_command("python3", "-m", "venv", "/workspace/preflight-venv"))
        self.recorded("bootstrap-pip-pinned", self.runner_command("/workspace/preflight-venv/bin/python", "-m", "pip", "install", "pip==" + BOOTSTRAP_PIP))
        self.document["pip_profile"] = {"version": BOOTSTRAP_PIP, "timeout_seconds": 120, "resume_retries": 10}
        package_args = ["--profile", profile, "--requirements", runner_here + "requirements.txt"]
        self.recorded("pip-install-fresh", self.runner_command("/workspace/preflight-venv/bin/python", "-B",
                      runner_here + "install_python_packages.py", *package_args, "--execute", "--mode", mode,
                      "--transfer-mode", transfer_mode, "--cache-root", "/workspace/python-downloads"))
        self.recorded("pip-check", self.runner_command("/workspace/preflight-venv/bin/python", "-m", "pip", "check"))
        self.recorded("python-package-inventory", self.runner_command("/workspace/preflight-venv/bin/python", "-B",
                      runner_here + "collect_python_inventory.py", *package_args,
                      "--output", "/workspace/python-package-inventory.json"))
        self.document["python_package_inventory"] = "/workspace/python-package-inventory.json"
        self.document["state"] = "fresh_python_packages_installed"
        self.save()

    def status(self):
        outer = json_run(["docker", "inspect", self.outer])[0]
        isolated = check_outer(outer, self.graph, self.repo)
        isolated["net_namespace"] = subprocess.check_output(["docker", "exec", self.outer, "readlink", "/proc/1/ns/net"], text=True).strip()
        if isolated["net_namespace"] == os.readlink("/proc/self/ns/net"):
            raise ValueError("host_network_namespace_shared")
        alias = subprocess.check_output(["docker", "exec", self.outer, "readlink", "-f", "/workspace"], text=True).strip()
        if alias != "/work":
            raise ValueError("compose_bind_source_alias_mismatch")
        isolated["compose_bind_source_alias"] = {"/workspace": alias}
        self.document["outer_contract"] = isolated
        inner = json_run(self.inner("inspect", self.runner))[0]
        self.document["runner"] = {"name": self.runner, **check_runner(inner, self.image)}
        self.document["gpu_profile"] = {"outer_gpu_requested": bool(outer["HostConfig"].get("DeviceRequests")),
                                        "inner_gpu_requested": bool(inner["HostConfig"].get("DeviceRequests")),
                                        "status": "cpu_smoke; GPU support requires a separate measured profile"}
        self.recorded("ubuntu-package-versions", self.runner_command("sh", "-c", "python3 --version; docker --version; docker compose version; soffice --version; dpkg-query -W python3 libarchive13"))
        self.save()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--step", choices=("prepare", "finish-prepare", "trust-ca", "install-python", "status"), default="prepare")
    ap.add_argument("--ca-cert", type=Path, help="approved public PEM; prepare installs it before online dockerd starts")
    ap.add_argument("--prefix", default="spectra-internal-smoke-20261026")
    ap.add_argument("--receipt", type=Path, default=Path("logs/common/bootstrap/deployment-prep/isolation/receipt.json"))
    args = ap.parse_args()
    if not re.fullmatch(r"spectra-[a-z0-9][a-z0-9-]{1,48}", args.prefix):
        ap.error("--prefix must be a distinct spectra-* lowercase resource prefix")
    root = next(p for p in Path(__file__).resolve().parents if (p / ".git").exists())
    receipt = args.receipt if args.receipt.is_absolute() else root / args.receipt
    if not receipt.resolve().is_relative_to(root / "logs/common/bootstrap"):
        ap.error("--receipt must remain below logs/common/bootstrap")
    if not args.execute:
        print(json.dumps({"state": "dry_run", "step": args.step, "prefix": args.prefix, "dind_image": DIND_IMAGE,
                          "ubuntu_image": UBUNTU_IMAGE, "new_volumes": [args.prefix + "-docker", args.prefix + "-repo"],
                          "outer_network": "none proof then bridge for public downloads", "published_ports": [],
                          "prepare_ca": "public PEM validated before Docker; trust installed before online dockerd" if args.ca_cert else "no custom CA",
                          "host_bind_mounts": [], "inner_socket": "new DIND Unix socket only", "gpu_profile": "cpu_initial",
                          "receipt": str(receipt.relative_to(root))}, indent=2))
        return 0
    environment = Environment(root, args.prefix, receipt)
    if "error" in environment.document:
        environment.document.setdefault("previous_errors", []).append(environment.document.pop("error"))
    if args.step != "status":
        environment.document["state"] = "running_" + args.step
    environment.save()
    try:
        if args.step == "trust-ca" and args.ca_cert is None:
            raise ValueError("trust-ca_requires_public_ca_cert")
        {"prepare": lambda: environment.prepare(args.ca_cert), "finish-prepare": lambda: environment.finish_prepare(args.ca_cert),
         "trust-ca": lambda: environment.trust_ca(args.ca_cert),
         "install-python": environment.install_python, "status": environment.status}[args.step]()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        environment.document["state"] = "failed"
        environment.document["error"] = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        environment.save()
        print(json.dumps({"state": "failed", "reason": environment.document["error"]}))
        return 1
    print(json.dumps({"state": environment.document["state"], "receipt": str(receipt.relative_to(root))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
