"""Integration tests for compiling the Go launcher stub and assembling a onefile binary."""

import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import pytest

from vacpack.bundler import archive_distribution, assemble_onefile
from vacpack.targets import resolve_target
from vacpack.trailer import LaunchConfig, verify_onefile_trailer

_REPO_ROOT = Path(__file__).resolve().parents[4]
_LAUNCHER_DIR = _REPO_ROOT / "src" / "go" / "launcher"


def _compile_go_launcher(launcher_dir: Path, output_path: Path, go_os: str, go_arch: str) -> Path:
    env = {**os.environ, "CGO_ENABLED": "0", "GOOS": go_os, "GOARCH": go_arch}
    cmd = ["go", "build", "-trimpath", "-ldflags=-s -w", "-o", str(output_path), "."]
    result = subprocess.run(cmd, cwd=launcher_dir, env=env, check=False, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    output_path.chmod(0o755)
    return output_path


def _matching_linux_target() -> Optional[str]:
    if platform.system().lower() != "linux":
        return None
    machine = platform.machine().lower()
    if machine in {"x86_64", "amd64"}:
        return "x86_64-unknown-linux-gnu"
    if machine in {"aarch64", "arm64"}:
        return "aarch64-unknown-linux-gnu"
    return None


@pytest.mark.integration
def test_compile_go_stub_and_verify_onefile(tmp_path: Path) -> None:
    if shutil.which("go") is None:
        pytest.skip("go toolchain not installed")

    host_target = _matching_linux_target()
    target_triple = host_target or "x86_64-unknown-linux-gnu"
    spec = resolve_target(target_triple)

    launcher_path = _compile_go_launcher(_LAUNCHER_DIR, tmp_path / "vacpack-launcher", spec.go_os, spec.go_arch)
    assert launcher_path.is_file()

    staging = tmp_path / "staging"
    py_bin = staging / "python" / "bin" / "python3"
    py_bin.parent.mkdir(parents=True)
    py_bin.write_text("#!/bin/sh\necho vacpack-roundtrip-ok\n", encoding="utf-8")
    py_bin.chmod(0o755)

    archive_path, archive_sha = archive_distribution(staging, tmp_path / "itest.tar.gz", root_name="vacpack-itest")
    launch_cfg = LaunchConfig(app_name="vacpack-itest", python_module="vacpack_itest", env_prefix="VACPACK_ITEST")
    binary_path, _ = assemble_onefile(
        archive_path, tmp_path / "vacpack-itest-bin", launch_cfg, launcher_path=launcher_path, target=spec
    )

    info = verify_onefile_trailer(binary_path)
    assert info.sha256 == archive_sha
    assert info.config.app_name == "vacpack-itest"
    assert info.config.env_prefix == "VACPACK_ITEST"

    if host_target is not None:
        runtime_home = tmp_path / "runtime-home"
        env = {**os.environ, "VACPACK_ITEST_RUNTIME_HOME": str(runtime_home)}
        result = subprocess.run([str(binary_path)], check=False, capture_output=True, text=True, env=env)
        assert result.returncode == 0
        assert "vacpack-roundtrip-ok" in result.stdout
        assert (runtime_home / archive_sha / ".complete").is_file()
