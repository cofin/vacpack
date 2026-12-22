"""Integration tests for compiling native launchers and assembling onefile binaries."""

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

import pytest

from vacpack.bundler import OnefileBundler, archive_distribution, assemble_onefile
from vacpack.config import CompressionMode
from vacpack.exceptions import VacpackError
from vacpack.targets import TargetSpec, resolve_target
from vacpack.trailer import LaunchConfig, verify_onefile_trailer

_REPO_ROOT = Path(__file__).resolve().parents[4]
_LAUNCHER_DIR = _REPO_ROOT / "src" / "go" / "launcher"
_MAX_LINUX_AMD64_LAUNCHER_BYTES = int(2.6 * 1024 * 1024)


def _compile_go_launcher(launcher_dir: Path, output_path: Path, go_os: str, go_arch: str) -> Path:
    env = {**os.environ, "CGO_ENABLED": "0", "GOOS": go_os, "GOARCH": go_arch}
    cmd = ["go", "build", "-trimpath", "-buildvcs=false", "-ldflags=-s -w -buildid=", "-o", str(output_path), "."]
    result = subprocess.run(cmd, cwd=launcher_dir, env=env, check=False, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    output_path.chmod(0o755)
    return output_path


def _detect_host_target() -> Optional[str]:
    try:
        return TargetSpec.detect_host()
    except VacpackError:
        return None


def _has_zstd_module() -> bool:
    return OnefileBundler._load_zstd_module() is not None


@pytest.fixture(scope="module")
def compiled_launcher(tmp_path_factory: pytest.TempPathFactory) -> tuple[Optional[str], TargetSpec, Path]:
    if shutil.which("go") is None:
        pytest.skip("go toolchain not installed")
    host_target = _detect_host_target()
    spec = resolve_target(host_target or "x86_64-unknown-linux-gnu")
    out_dir = tmp_path_factory.mktemp("launcher")
    launcher_path = _compile_go_launcher(
        _LAUNCHER_DIR, out_dir / f"vacpack-launcher{spec.exe_suffix}", spec.go_os, spec.go_arch
    )
    assert launcher_path.is_file()
    if spec.go_os == "linux" and spec.go_arch == "amd64":
        assert launcher_path.stat().st_size < _MAX_LINUX_AMD64_LAUNCHER_BYTES
    return host_target, spec, launcher_path


def _configure_codec(codec: str, monkeypatch: pytest.MonkeyPatch) -> tuple[CompressionMode, Optional[int], str]:
    if codec == "zstd-module":
        if not _has_zstd_module():
            pytest.skip("compression.zstd and backports.zstd are not installed")
        return "zstd", 3, ".tar.zst"
    if codec == "zstd-cli":
        if shutil.which("zstd") is None:
            pytest.skip("zstd CLI not installed")
        monkeypatch.setitem(sys.modules, "compression.zstd", None)
        monkeypatch.setitem(sys.modules, "backports.zstd", None)
        return "zstd", 3, ".tar.zst"
    return "gzip", None, ".tar.gz"


@pytest.mark.integration
@pytest.mark.parametrize("codec", ["gzip", "zstd-module", "zstd-cli"])
def test_compile_go_launcher_and_verify_onefile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    compiled_launcher: tuple[Optional[str], TargetSpec, Path],
    codec: str,
) -> None:
    host_target, spec, launcher_path = compiled_launcher
    compression, level, suffix = _configure_codec(codec, monkeypatch)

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
        staging,
        tmp_path / f"itest{suffix}",
        root_name="vacpack-itest",
        target=spec,
        compression=compression,
        compression_level=level,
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

        if codec == "gzip":
            ep_staging = tmp_path / "ep-staging"
            ep_py = ep_staging / "python" / "bin" / "python3"
            ep_py.parent.mkdir(parents=True)
            ep_py.write_text('#!/bin/sh\necho "ARGS:$*"\n', encoding="utf-8")
            ep_py.chmod(0o755)
            ep_archive, _ = archive_distribution(
                ep_staging, tmp_path / "ep.tar.gz", root_name="vacpack-ep", target=spec
            )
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
