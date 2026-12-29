#!/usr/bin/env python3
"""Keep bootstrap CPU/GPU package identities and the official CPU wheel pin together.

Spec: docs/common/process/internal_install_guide.md.
The CPU declaration follows PyTorch's published wheel index and core metadata.
This module reads local metadata only; its CLI never installs or downloads files.
"""
from __future__ import annotations

import argparse
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import sys

PROFILE_ENV = "SPECTRA_INSTALL_PROFILE"
PROFILE_MARKER = ".spectra-python-profile.json"
PROFILES = ("gpu", "cpu")
CPU_TORCH = {
    "name": "torch",
    "version": "2.11.0+cpu",
    "base_version": "2.11.0",
    "index_url": "https://download.pytorch.org/whl/cpu/torch/",
    "url": "https://download-r2.pytorch.org/whl/cpu/torch-2.11.0%2Bcpu-cp310-cp310-manylinux_2_28_x86_64.whl",
    "filename": "torch-2.11.0+cpu-cp310-cp310-manylinux_2_28_x86_64.whl",
    "sha256": "f378df648bf7fb94bbc820dfec37d3d346bd1703c692a2215edebf6edcef8b75",
    "bytes": 190202114,
    "metadata_sha256": "b194361876402328c2bd744f4341369f687290e2c8e26a7079e6c2aeb676a473",
}


def canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def exact_pins(requirements: Path | bytes) -> dict[str, str]:
    contents = requirements if isinstance(requirements, bytes) else requirements.read_bytes()
    pins = {}
    for line in contents.decode("utf-8").splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([^\s;]+)", line)
        if not match:
            raise ValueError("requirements_must_contain_exact_package_pins")
        name, version = match.groups()
        key = canonical_name(name)
        if key in pins:
            raise ValueError("duplicate_requirement_pin")
        pins[key] = version
    return pins


def valid_profile(profile: str) -> str:
    if profile not in PROFILES:
        raise ValueError("unsupported_python_install_profile")
    return profile


def profile_identity(profile: str) -> dict:
    return {"schema": 1, "profile": valid_profile(profile)}


def read_profile_identity(environment: Path) -> str | None:
    marker = environment / PROFILE_MARKER
    if marker.is_symlink():
        raise ValueError("python_profile_marker_symlink_refused")
    if not marker.exists():
        return None
    if not marker.is_file():
        raise ValueError("python_profile_marker_must_be_regular_file")
    try:
        identity = json.loads(marker.read_bytes())
    except (ValueError, UnicodeError) as exc:
        raise ValueError("python_profile_marker_invalid") from exc
    if not isinstance(identity, dict) or identity.get("schema") != 1:
        raise ValueError("python_profile_marker_invalid")
    return valid_profile(identity.get("profile"))


def environment_packages(environment: Path) -> dict[str, str]:
    """Read the chosen venv's distributions without importing torch or another venv."""
    paths = sorted({str(path.resolve()) for path in environment.glob("lib*/python*/site-packages")
                    if path.is_dir()})
    packages = {}
    for distribution in metadata.distributions(path=paths):
        name = canonical_name(distribution.metadata.get("Name", ""))
        if not name:
            continue
        if name in packages:
            raise ValueError("duplicate_distribution_in_python_environment:" + name)
        packages[name] = distribution.version
    return packages


def environment_profile(environment: Path) -> str | None:
    recorded = read_profile_identity(environment)
    if recorded:
        return recorded
    version = environment_packages(environment).get("torch")
    return ("cpu" if "+cpu" in version else "gpu") if version else None


def select_profile(profile: str | None = None, *, bootstrap_directory: Path | None = None,
                   environment: Path | None = None, environ=None) -> str:
    environ = os.environ if environ is None else environ
    if profile is not None:
        return valid_profile(profile)
    if environ.get(PROFILE_ENV):
        return valid_profile(environ[PROFILE_ENV])
    environment = environment or Path(sys.prefix)
    if bootstrap_directory is None:
        return environment_profile(environment) or "gpu"
    candidates = [("gpu", bootstrap_directory / ".venv"), ("cpu", bootstrap_directory / ".venv-cpu")]
    active = Path(environ.get("VIRTUAL_ENV", str(environment))).resolve()
    for name, path in candidates:
        if path.resolve() == active and path.is_dir():
            return environment_profile(path) or name
    existing = [(name, path) for name, path in candidates if path.exists() or path.is_symlink()]
    if len(existing) > 1:
        raise ValueError("multiple_python_environments_choose_--profile_cpu_or_gpu")
    if existing:
        name, path = existing[0]
        return environment_profile(path) or name
    return "cpu" if environ.get("SPECTRA_INSTALL_TARGET") == "pc" else "gpu"


def check_cpu_compatibility() -> None:
    if (sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 10)
            or platform.system() != "Linux" or platform.machine().lower() != "x86_64"):
        raise ValueError("cpu_profile_requires_cpython_3.10_linux_x86_64")
    libc, version = platform.libc_ver()
    if libc != "glibc" or not re.fullmatch(r"\d+(?:\.\d+)+", version) or tuple(map(int, version.split("."))) < (2, 28):
        raise ValueError("cpu_profile_requires_glibc_2.28_or_newer")


def check_environment_profile(profile: str, environment: Path, *, require_venv: bool = False) -> None:
    valid_profile(profile)
    if environment.is_symlink():
        raise ValueError("python_environment_symlink_refused")
    if require_venv and not (environment / "pyvenv.cfg").is_file():
        raise ValueError("package_install_requires_virtual_environment")
    recorded = read_profile_identity(environment)
    if recorded is not None and recorded != profile:
        raise ValueError("python_environment_profile_mismatch_choose_a_separate_venv")
    packages = environment_packages(environment)
    torch = packages.get("torch")
    if torch and ("cpu" if "+cpu" in torch else "gpu") != profile:
        raise ValueError("installed_torch_profile_mismatch_choose_a_separate_venv")
    if profile == "cpu" and any(name.startswith("nvidia-") or name in {"triton", "pytorch-triton"} for name in packages):
        raise ValueError("cpu_profile_requires_environment_without_cuda_packages")


def profile_pins(requirements: bytes | Path, profile: str) -> dict[str, str]:
    pins = exact_pins(requirements)
    if valid_profile(profile) == "cpu":
        if pins.get("torch") != CPU_TORCH["base_version"]:
            raise ValueError("cpu_profile_and_common_torch_pin_disagree")
        pins["torch"] = CPU_TORCH["version"]
    return pins


def profile_requirements(requirements: bytes, profile: str, *, online: bool) -> bytes:
    pins = profile_pins(requirements, profile)
    if profile == "gpu":
        return requirements
    lines = []
    for name, version in pins.items():
        if name == "torch" and online:
            lines.append("torch @ " + CPU_TORCH["url"] + "#sha256=" + CPU_TORCH["sha256"])
        else:
            lines.append(name + "==" + version)
    return ("\n".join(lines) + "\n").encode()


def profile_contract_sha256(profile: str) -> str:
    contract = {**profile_identity(profile), "torch": CPU_TORCH if profile == "cpu" else "common_requirements"}
    return hashlib.sha256(json.dumps(contract, sort_keys=True).encode()).hexdigest()


def cpu_wheel_row() -> dict:
    return {**{key: CPU_TORCH[key] for key in ("name", "version", "url", "filename", "sha256")},
            "local": False, "origin": "pytorch-cpu"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES)
    parser.add_argument("--bootstrap-directory", type=Path)
    parser.add_argument("--environment", type=Path)
    parser.add_argument("--select", action="store_true")
    parser.add_argument("--check-environment", action="store_true")
    parser.add_argument("--check-compatibility", action="store_true")
    args = parser.parse_args()
    try:
        profile = select_profile(args.profile, bootstrap_directory=args.bootstrap_directory,
                                 environment=args.environment)
        if args.check_compatibility and profile == "cpu":
            check_cpu_compatibility()
        if args.check_environment:
            check_environment_profile(profile, args.environment or Path(sys.prefix), require_venv=True)
        print(profile)
        return 0
    except (OSError, ValueError) as exc:
        print("거절: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
