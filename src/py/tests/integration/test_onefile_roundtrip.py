"""Integration tests for compiling native launchers and assembling onefile binaries."""

import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import pytest

from vacpack.bundler import archive_distribution, assemble_onefile
from vacpack.exceptions import VacpackError
from vacpack.targets import TargetSpec, resolve_target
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


def _detect_host_target() -> Optional[str]:
    try:
        return TargetSpec.detect_host()
    except VacpackError:
        return None


@pytest.mark.integration
def test_compile_go_launcher_and_verify_onefile(tmp_path: Path) -> None:
    if shutil.which("go") is None:
        pytest.skip("go toolchain not installed")

    host_target = _detect_host_target()
    target_triple = host_target or "x86_64-unknown-linux-gnu"
    spec = resolve_target(target_triple)

    launcher_name = f"vacpack-launcher{spec.exe_suffix}"
    launcher_path = _compile_go_launcher(_LAUNCHER_DIR, tmp_path / launcher_name, spec.go_os, spec.go_arch)
    assert launcher_path.is_file()

    staging = tmp_path / "staging"
    if spec.os_name == "windows":
        py_bin = staging / "python" / "python.exe"
        py_bin.parent.mkdir(parents=True)
        py_bin.write_bytes(b"MZplaceholder")
    else:
        py_bin = staging / "python" / "bin" / "python3"
        py_bin.parent.mkdir(parents=True)
        py_bin.write_text("#!/bin/sh\necho vacpack-roundtrip-ok\n", encoding="utf-8")
        py_bin.chmod(0o755)

    archive_path, archive_sha = archive_distribution(
        staging, tmp_path / "itest.tar.gz", root_name="vacpack-itest", target=spec
    )
    launch_cfg = LaunchConfig(
        app_name="vacpack-itest",
        python_module="vacpack_itest",
        env_prefix="VACPACK_ITEST",
        python_relpath=spec.python_relpath,
    )
    binary_path, _ = assemble_onefile(
        archive_path,
        tmp_path / f"vacpack-itest-bin{spec.exe_suffix}",
        launch_cfg,
        launcher_path=launcher_path,
        target=spec,
    )

    info = verify_onefile_trailer(binary_path)
    assert info.sha256 == archive_sha
    assert info.config.app_name == "vacpack-itest"
    assert info.config.env_prefix == "VACPACK_ITEST"

    if host_target is not None and spec.os_name == "darwin" and shutil.which("codesign"):
        verify_cs = subprocess.run(
            ["codesign", "--verify", "--strict", str(binary_path)], check=False, capture_output=True, text=True
        )
        assert verify_cs.returncode == 0, verify_cs.stderr

    if host_target is not None and platform.system().lower() in {"linux", "darwin"}:
        runtime_home = tmp_path / "runtime-home"
        env = {**os.environ, "VACPACK_ITEST_RUNTIME_HOME": str(runtime_home)}
        result = subprocess.run([str(binary_path)], check=False, capture_output=True, text=True, env=env)
        assert result.returncode == 0, result.stderr
        assert "vacpack-roundtrip-ok" in result.stdout
        assert (runtime_home / archive_sha / ".complete").is_file()

        ep_staging = tmp_path / "ep-staging"
        ep_py = ep_staging / "python" / "bin" / "python3"
        ep_py.parent.mkdir(parents=True)
        ep_py.write_text('#!/bin/sh\necho "ARGS:$*"\n', encoding="utf-8")
        ep_py.chmod(0o755)
        ep_archive, _ = archive_distribution(ep_staging, tmp_path / "ep.tar.gz", root_name="vacpack-ep", target=spec)
        ep_bin, _ = assemble_onefile(
            ep_archive,
            tmp_path / f"vacpack-ep-bin{spec.exe_suffix}",
            LaunchConfig(
                app_name="vacpack-ep",
                entry_point="demo.cli:main",
                env_prefix="VACPACK_EP",
                python_relpath=spec.python_relpath,
            ),
            launcher_path=launcher_path,
            target=spec,
        )
        ep_env = {**os.environ, "VACPACK_EP_RUNTIME_HOME": str(tmp_path / "ep-cache")}
        ep_res = subprocess.run([str(ep_bin), "--hello"], check=False, capture_output=True, text=True, env=ep_env)
        assert ep_res.returncode == 0, ep_res.stderr
        assert "importlib.import_module" in ep_res.stdout
        assert "--hello" in ep_res.stdout
