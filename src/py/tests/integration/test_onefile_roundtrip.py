"""Integration tests for compiling native launchers and assembling onefile binaries."""

import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

import pytest

from vacpack.bundler import OnefileBundler, archive_distribution, assemble_onefile, combine_universal
from vacpack.config import CompressionMode
from vacpack.exceptions import VacpackError
from vacpack.pe import PEBinary
from vacpack.signing import ArtifactSigner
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


def _compile_windows_python_stub(tmp_dir: Path, go_arch: str) -> Path:
    src = tmp_dir / "stub.go"
    src.write_text(
        'package main\nimport ("fmt"; "os"; "strings")\n'
        'func main() { fmt.Println("vacpack-roundtrip-ok"); fmt.Println("ARGS:" + strings.Join(os.Args[1:], " ")) }\n',
        encoding="utf-8",
    )
    out = tmp_dir / "python.exe"
    env = {**os.environ, "CGO_ENABLED": "0", "GOOS": "windows", "GOARCH": go_arch}
    res = subprocess.run(
        ["go", "build", "-o", str(out), str(src)], env=env, check=False, capture_output=True, text=True
    )
    assert res.returncode == 0, res.stderr
    return out


def _verify_windows_self_signed_roundtrip(binary_path: Path, archive_sha: str, tmp_path: Path) -> None:
    signtool = ArtifactSigner.find_signtool()
    pwsh = shutil.which("powershell") or shutil.which("pwsh")
    if signtool is None or pwsh is None:
        pytest.skip("signtool and PowerShell are required for the Windows self-signed round-trip")
    ps_env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    create_cmd = [
        pwsh,
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        (
            "Import-Module Microsoft.PowerShell.Security -ErrorAction Stop; "
            "(New-SelfSignedCertificate -Subject 'CN=vacpack-itest' -Type CodeSigningCert "
            "-CertStoreLocation 'Cert:\\CurrentUser\\My' -ErrorAction Stop).Thumbprint"
        ),
    ]
    created = subprocess.run(create_cmd, check=False, capture_output=True, text=True, env=ps_env)
    assert created.returncode == 0, created.stderr
    thumbprint = created.stdout.strip().splitlines()[-1].strip()
    assert re.fullmatch(r"[0-9A-Fa-f]{40}", thumbprint), thumbprint
    try:
        signed_bin = tmp_path / "vacpack-itest-signed.exe"
        shutil.copy2(binary_path, signed_bin)
        sign_res = subprocess.run(
            [signtool, "sign", "/fd", "SHA256", "/sha1", thumbprint, str(signed_bin)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert sign_res.returncode == 0, sign_res.stderr or sign_res.stdout
        assert PEBinary.has_signature(signed_bin) is True
        assert verify_onefile_trailer(signed_bin).sha256 == archive_sha
        env = {**os.environ, "VACPACK_ITEST_RUNTIME_HOME": str(tmp_path / "signed-runtime-home")}
        run_res = subprocess.run([str(signed_bin)], check=False, capture_output=True, text=True, env=env)
        assert run_res.returncode == 0, run_res.stderr
        assert "vacpack-roundtrip-ok" in run_res.stdout
    finally:
        subprocess.run(
            [
                pwsh,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                (
                    "Import-Module Microsoft.PowerShell.Security -ErrorAction SilentlyContinue; "
                    f"Remove-Item -Path 'Cert:\\CurrentUser\\My\\{thumbprint}' -DeleteKey -ErrorAction SilentlyContinue"
                ),
            ],
            check=False,
            capture_output=True,
            text=True,
            env=ps_env,
        )


def _verify_macos_codesign(binary_path: Path, archive_sha: str, tmp_path: Path, *, resign: bool) -> None:
    verify_cs = subprocess.run(
        ["codesign", "--verify", "--strict", str(binary_path)], check=False, capture_output=True, text=True
    )
    assert verify_cs.returncode == 0, verify_cs.stderr
    if not resign:
        return
    resigned = tmp_path / "vacpack-itest-resigned"
    shutil.copy2(binary_path, resigned)
    resign_cs = subprocess.run(
        ["codesign", "--force", "--options=runtime", "--sign", "-", str(resigned)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert resign_cs.returncode == 0, resign_cs.stderr
    reverify_cs = subprocess.run(
        ["codesign", "--verify", "--strict", str(resigned)], check=False, capture_output=True, text=True
    )
    assert reverify_cs.returncode == 0, reverify_cs.stderr
    assert verify_onefile_trailer(resigned).sha256 == archive_sha
    resign_env = {**os.environ, "VACPACK_ITEST_RUNTIME_HOME": str(tmp_path / "resigned-home")}
    resign_run = subprocess.run([str(resigned)], check=False, capture_output=True, text=True, env=resign_env)
    assert resign_run.returncode == 0, resign_run.stderr
    assert "vacpack-roundtrip-ok" in resign_run.stdout


def _verify_entry_point_roundtrip(tmp_path: Path, spec: TargetSpec, launcher_path: Path) -> None:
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
        shutil.copy2(_compile_windows_python_stub(tmp_path, spec.go_arch), py_bin)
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
        _verify_macos_codesign(binary_path, archive_sha, tmp_path, resign=(codec == "gzip"))

    host_os = platform.system().lower()
    if host_target is not None and host_os in {"linux", "darwin", "windows"}:
        runtime_home = tmp_path / "runtime-home"
        env = {**os.environ, "VACPACK_ITEST_RUNTIME_HOME": str(runtime_home)}
        result = subprocess.run([str(binary_path)], check=False, capture_output=True, text=True, env=env)
        assert result.returncode == 0, result.stderr
        assert "vacpack-roundtrip-ok" in result.stdout
        assert (runtime_home / archive_sha / ".complete").is_file()
        if codec == "gzip" and host_os != "windows":
            _verify_entry_point_roundtrip(tmp_path, spec, launcher_path)


@pytest.mark.integration
@pytest.mark.skipif(platform.system().lower() != "windows", reason="Windows-only Authenticode round-trip")
def test_windows_self_signed_onefile_roundtrip(
    tmp_path: Path, compiled_launcher: tuple[Optional[str], TargetSpec, Path]
) -> None:
    host_target, spec, launcher_path = compiled_launcher
    if host_target is None or spec.os_name != "windows":
        pytest.skip("Requires a native Windows host target")
    staging = tmp_path / "staging"
    py_bin = staging / "python" / "python.exe"
    py_bin.parent.mkdir(parents=True)
    shutil.copy2(_compile_windows_python_stub(tmp_path, spec.go_arch), py_bin)
    archive_path, archive_sha = archive_distribution(
        staging, tmp_path / "itest.tar.gz", root_name="vacpack-itest", target=spec
    )
    binary_path, _ = assemble_onefile(
        archive_path,
        tmp_path / "vacpack-itest-bin.exe",
        LaunchConfig(
            app_name="vacpack-itest",
            python_module="vacpack_itest",
            env_prefix="VACPACK_ITEST",
            python_relpath=spec.python_relpath,
        ),
        launcher_path=launcher_path,
        target=spec,
    )
    _verify_windows_self_signed_roundtrip(binary_path, archive_sha, tmp_path)


@pytest.mark.integration
def test_cross_compile_macos_universal_fat_roundtrip(tmp_path: Path) -> None:
    if shutil.which("go") is None:
        pytest.skip("go toolchain not installed")
    arm_launcher = _compile_go_launcher(_LAUNCHER_DIR, tmp_path / "launcher-darwin-arm64", "darwin", "arm64")
    x64_launcher = _compile_go_launcher(_LAUNCHER_DIR, tmp_path / "launcher-darwin-amd64", "darwin", "amd64")

    arm_stage = tmp_path / "arm-stage"
    x64_stage = tmp_path / "x64-stage"
    for stage, label in ((arm_stage, "arm64"), (x64_stage, "x86_64")):
        py = stage / "python" / "bin" / "python3"
        py.parent.mkdir(parents=True)
        py.write_text(f"#!/bin/sh\necho vacpack-universal-{label}\n", encoding="utf-8")
        py.chmod(0o755)

    arm_arc, arm_sha = archive_distribution(
        arm_stage, tmp_path / "arm.tar.gz", root_name="vacpack-u", target=resolve_target("macos-arm64")
    )
    x64_arc, x64_sha = archive_distribution(
        x64_stage, tmp_path / "x64.tar.gz", root_name="vacpack-u", target=resolve_target("macos-x64")
    )
    cfg = LaunchConfig(app_name="vacpack-u", python_module="vacpack_u", env_prefix="VACPACK_U")
    arm_bin, _ = assemble_onefile(arm_arc, tmp_path / "u-arm64", cfg, launcher_path=arm_launcher, target="macos-arm64")
    x64_bin, _ = assemble_onefile(x64_arc, tmp_path / "u-x64", cfg, launcher_path=x64_launcher, target="macos-x64")
    universal, _ = combine_universal([arm_bin, x64_bin], tmp_path / "u-universal")

    assert verify_onefile_trailer(universal, arch="arm64").sha256 == arm_sha
    assert verify_onefile_trailer(universal, arch="x86_64").sha256 == x64_sha

    if platform.system().lower() == "darwin" and shutil.which("codesign"):
        verify_cs = subprocess.run(
            ["codesign", "--verify", "--strict", str(universal)], check=False, capture_output=True, text=True
        )
        assert verify_cs.returncode == 0, verify_cs.stderr
        env = {**os.environ, "VACPACK_U_RUNTIME_HOME": str(tmp_path / "u-home")}
        run_res = subprocess.run([str(universal)], check=False, capture_output=True, text=True, env=env)
        assert run_res.returncode == 0, run_res.stderr
        assert "vacpack-universal-" in run_res.stdout
