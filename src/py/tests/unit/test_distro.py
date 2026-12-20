"""Unit tests for base Python distribution staging, confined extraction, and uv installation."""

import hashlib
import io
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

from vacpack.config import PackSpec, PythonDistSpec
from vacpack.distro import (
    PBS_SUPPORTED_VERSIONS,
    ArchiveExtractor,
    DistributionStager,
    find_site_packages,
    install_dependencies,
    resolve_pbs_pin,
    safe_extract_archive,
    stage_python_distribution,
)
from vacpack.exceptions import VacpackError, VacpackIntegrityError
from vacpack.targets import TARGET_SPECS, TargetSpec


def _make_python_tar_gz(archive_path: Path, *, windows: bool = False) -> str:
    with tarfile.open(archive_path, "w:gz") as tar:
        rel = "python/python.exe" if windows else "python/bin/python3"
        data = b"MZfake" if windows else b"#!/bin/sh\n"
        info = tarfile.TarInfo(name=rel)
        info.size = len(data)
        info.mode = 0o755
        tar.addfile(info, io.BytesIO(data))
        sp = "python/Lib/site-packages/.keep" if windows else "python/lib/python3.13/site-packages/.keep"
        sp_info = tarfile.TarInfo(name=sp)
        sp_info.size = 0
        tar.addfile(sp_info, io.BytesIO(b""))
    return hashlib.sha256(archive_path.read_bytes()).hexdigest()


def test_resolve_pbs_pin_covers_all_supported_versions_and_targets() -> None:
    for version in PBS_SUPPORTED_VERSIONS:
        for target in TARGET_SPECS.values():
            pin = resolve_pbs_pin(target, version)
            assert len(pin.sha256) == 64
            assert target.target_triple in pin.url
            if version.endswith("t"):
                assert "-freethreaded-" in pin.filename

    with pytest.raises(VacpackError, match="No pinned python-build-standalone"):
        resolve_pbs_pin(TargetSpec.resolve("linux-x64"), "3.8")


def test_safe_extract_archive_rejects_traversal_and_escaping_symlinks(tmp_path: Path) -> None:
    bad_tar = tmp_path / "escape.tar.gz"
    with tarfile.open(bad_tar, "w:gz") as tar:
        info = tarfile.TarInfo(name="../outside.txt")
        info.size = 3
        tar.addfile(info, io.BytesIO(b"bad"))
    with pytest.raises(VacpackIntegrityError, match="escapes extraction root"):
        safe_extract_archive(bad_tar, tmp_path / "out1")

    bad_sym = tmp_path / "symlink.tar.gz"
    with tarfile.open(bad_sym, "w:gz") as tar:
        info = tarfile.TarInfo(name="python/link")
        info.type = tarfile.SYMTYPE
        info.linkname = "../../etc/passwd"
        tar.addfile(info)
    with pytest.raises(VacpackIntegrityError, match="escapes extraction root"):
        safe_extract_archive(bad_sym, tmp_path / "out2")

    bad_zip = tmp_path / "escape.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../evil.txt", b"bad")
    with pytest.raises(VacpackIntegrityError, match="escapes extraction root"):
        safe_extract_archive(bad_zip, tmp_path / "out3")


def test_stage_python_distribution_from_local_dir_tar_and_zip(tmp_path: Path) -> None:
    linux_target = TargetSpec.resolve("linux-x64")
    win_target = TargetSpec.resolve("windows-x64")

    tar_path = tmp_path / "py-linux.tar.gz"
    digest = _make_python_tar_gz(tar_path, windows=False)
    py_root, sp = stage_python_distribution(
        PythonDistSpec(version="3.13", local_path=tar_path, sha256=digest), linux_target, tmp_path / "stage1"
    )
    assert (py_root / "bin" / "python3").is_file()
    assert sp == find_site_packages(py_root, linux_target, "3.13")

    with pytest.raises(VacpackIntegrityError, match="SHA-256 mismatch"):
        stage_python_distribution(
            PythonDistSpec(version="3.13", local_path=tar_path, sha256="0" * 64), linux_target, tmp_path / "stage_bad"
        )

    zip_path = tmp_path / "py-win.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("python/python.exe", b"MZfake")
        zf.writestr("python/Lib/site-packages/.keep", b"")
    py_root_win, sp_win = stage_python_distribution(
        PythonDistSpec(version="3.13", local_path=zip_path), win_target, tmp_path / "stage_win"
    )
    assert (py_root_win / "python.exe").is_file()
    assert sp_win.as_posix().endswith("python/Lib/site-packages")

    py_root_dir, _ = stage_python_distribution(
        PythonDistSpec(version="3.13", local_path=py_root), linux_target, tmp_path / "stage_dir"
    )
    assert (py_root_dir / "bin" / "python3").is_file()


def test_install_dependencies_constructs_uv_command_and_checks_cross_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = TargetSpec.resolve("linux-x64")
    site_packages = tmp_path / "site-packages"
    site_packages.mkdir()
    req_file = tmp_path / "requirements.txt"
    req_file.write_text("demo==1.0.0\n", encoding="utf-8")
    wheel_file = tmp_path / "demo-1.0.0-py3-none-any.whl"
    wheel_file.write_bytes(b"PK\x03\x04")

    recorded: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)
    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "aarch64-apple-darwin")

    spec = PackSpec(
        app_name="demo",
        module="demo.cli",
        requirements=req_file,
        wheel=wheel_file,
        find_links=(tmp_path / "wheelhouse",),
        offline=True,
        no_index=True,
        require_hashes=True,
    )
    install_dependencies(site_packages, target, spec, uv_platform="x86_64-manylinux_2_34")
    assert len(recorded) == 1
    cmd = recorded[0]
    assert "--python-platform" in cmd
    assert "x86_64-manylinux_2_34" in cmd
    assert "--only-binary=:all:" in cmd
    assert "--offline" in cmd
    assert "--no-index" in cmd
    assert "--require-hashes" in cmd
    assert "--find-links" in cmd

    with pytest.raises(VacpackError, match="allow_source=True is not supported when cross-targeting"):
        install_dependencies(site_packages, target, spec.with_overrides(allow_source=True))

    wrong_wheel = tmp_path / "native-1.0.0-cp313-cp313-macosx_14_0_arm64.whl"
    wrong_wheel.write_bytes(b"PK\x03\x04")
    with pytest.raises(VacpackError, match="not compatible with target"):
        install_dependencies(site_packages, target, spec.with_overrides(wheel=wrong_wheel))

    assert ArchiveExtractor is not None
    assert DistributionStager is not None
