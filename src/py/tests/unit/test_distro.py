"""Unit tests for base Python distribution staging, confined extraction, and uv installation."""

import hashlib
import io
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

from vacpack.config import PackConfig, PythonConfig
from vacpack.distro import (
    PBS_SUPPORTED_VERSIONS,
    ArchiveExtractor,
    compile_staged_bytecode,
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


@pytest.mark.parametrize("version", PBS_SUPPORTED_VERSIONS)
@pytest.mark.parametrize("target", list(TARGET_SPECS.values()), ids=list(TARGET_SPECS.keys()))
def test_resolve_pbs_pin_covers_all_supported_versions_and_targets(version: str, target: TargetSpec) -> None:
    pin = resolve_pbs_pin(target, version)
    assert len(pin.sha256) == 64
    assert target.target_triple in pin.url
    if version.endswith("t"):
        assert "-freethreaded-" in pin.filename


def test_resolve_pbs_pin_rejects_unsupported_version() -> None:
    with pytest.raises(VacpackError, match=r"No pinned python-build-standalone.*--python-build"):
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

    chain_tar = tmp_path / "chain.tar.gz"
    with tarfile.open(chain_tar, "w:gz") as tar:
        first = tarfile.TarInfo(name="sub/deep/link")
        first.type = tarfile.SYMTYPE
        first.linkname = "../hop/.."
        tar.addfile(first)
        second = tarfile.TarInfo(name="sub/hop")
        second.type = tarfile.SYMTYPE
        second.linkname = ".."
        tar.addfile(second)
    chain_out = tmp_path / "out_chain"
    with pytest.raises(VacpackIntegrityError, match="escapes extraction root"):
        safe_extract_archive(chain_tar, chain_out)
    assert list(chain_out.rglob("*")) == []

    loop_tar = tmp_path / "loop.tar.gz"
    with tarfile.open(loop_tar, "w:gz") as tar:
        link_a = tarfile.TarInfo(name="a")
        link_a.type = tarfile.SYMTYPE
        link_a.linkname = "b"
        tar.addfile(link_a)
        link_b = tarfile.TarInfo(name="b")
        link_b.type = tarfile.SYMTYPE
        link_b.linkname = "a"
        tar.addfile(link_b)
    with pytest.raises(VacpackIntegrityError, match="exceeds 40 hops"):
        safe_extract_archive(loop_tar, tmp_path / "out_loop")


def test_download_verified_enforces_offline_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbid_network(*_args: object, **_kwargs: object) -> object:
        msg = "network call should not occur in offline mode"
        raise AssertionError(msg)

    monkeypatch.setattr("vacpack.distro.urllib.request.build_opener", _forbid_network)

    cached = tmp_path / "cpython.tar.gz"
    digest = _make_python_tar_gz(cached)
    got = ArchiveExtractor.download_verified("https://example.invalid/cpython.tar.gz", cached, digest, offline=True)
    assert got == cached.resolve()

    missing = tmp_path / "missing.tar.gz"
    with pytest.raises(VacpackError, match="Offline mode is enabled"):
        ArchiveExtractor.download_verified("https://example.invalid/missing.tar.gz", missing, digest, offline=True)

    with pytest.raises(VacpackError, match="pass --runtime-path"):
        ArchiveExtractor.download_verified(
            "https://example.invalid/missing.tar.gz", missing, digest, offline=True, offline_hint="pass --runtime-path"
        )


def test_stage_python_distribution_from_local_dir_tar_and_zip(tmp_path: Path) -> None:
    linux_target = TargetSpec.resolve("linux-x64")
    win_target = TargetSpec.resolve("windows-x64")

    tar_path = tmp_path / "py-linux.tar.gz"
    digest = _make_python_tar_gz(tar_path, windows=False)
    py_root, sp = stage_python_distribution(
        PythonConfig(version="3.13", path=tar_path, sha256=digest), linux_target, tmp_path / "stage1"
    )
    assert (py_root / "bin" / "python3").is_file()
    assert sp == find_site_packages(py_root, linux_target, "3.13")

    with pytest.raises(VacpackIntegrityError, match="SHA-256 mismatch"):
        stage_python_distribution(
            PythonConfig(version="3.13", path=tar_path, sha256="0" * 64), linux_target, tmp_path / "stage_bad"
        )

    zip_path = tmp_path / "py-win.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("python/python.exe", b"MZfake")
        zf.writestr("python/Lib/site-packages/.keep", b"")
    py_root_win, sp_win = stage_python_distribution(
        PythonConfig(version="3.13", path=zip_path), win_target, tmp_path / "stage_win"
    )
    assert (py_root_win / "python.exe").is_file()
    assert sp_win.as_posix().endswith("python/Lib/site-packages")

    py_root_dir, _ = stage_python_distribution(
        PythonConfig(version="3.13", path=py_root), linux_target, tmp_path / "stage_dir"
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
        if len(cmd) >= 2 and cmd[1] == "build":
            out_dir = Path(cmd[cmd.index("--out-dir") + 1])
            (out_dir / "demo-1.0.0-py3-none-any.whl").write_bytes(b"PK\x03\x04")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)
    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "aarch64-apple-darwin")

    spec = PackConfig(
        name="demo",
        module="demo.cli",
        requirements=req_file,
        wheel=wheel_file,
        packages=("pyfiglet>=1.0",),
        wheels_dir=(tmp_path / "wheels",),
        offline=True,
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
    assert "pyfiglet>=1.0" in cmd

    recorded.clear()
    proj_spec = spec.with_overrides(project=tmp_path, wheel=None)
    install_dependencies(site_packages, target, proj_spec, uv_platform="x86_64-manylinux_2_34")
    assert len(recorded) == 2
    build_cmd = recorded[0]
    assert build_cmd[1] == "build"
    assert "--offline" in build_cmd
    assert "--no-index" in build_cmd
    assert "--find-links" in build_cmd

    with pytest.raises(VacpackError, match="allow_source=True is not supported when cross-targeting"):
        install_dependencies(site_packages, target, spec.with_overrides(allow_source=True))


def test_build_project_wheel_forwards_index_urls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    site_packages = tmp_path / "site-packages"
    site_packages.mkdir()
    recorded: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        if len(cmd) >= 2 and cmd[1] == "build":
            out_dir = Path(cmd[cmd.index("--out-dir") + 1])
            (out_dir / "demo-1.0.0-py3-none-any.whl").write_bytes(b"PK\x03\x04")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)
    spec = PackConfig(
        name="demo",
        module="demo.cli",
        project=tmp_path,
        index_url="https://index.example/simple",
        extra_index_urls=("https://extra.example/simple",),
    )
    install_dependencies(site_packages, TargetSpec.resolve("linux-x64"), spec)
    build_cmd = recorded[0]
    assert "--index-url" in build_cmd
    assert "https://index.example/simple" in build_cmd
    assert "--extra-index-url" in build_cmd
    assert "https://extra.example/simple" in build_cmd


@pytest.mark.parametrize(
    ("wheel_name", "target_alias"),
    [
        ("native-1.0.0-cp313-cp313-macosx_14_0_arm64.whl", "linux-x64"),
        ("native-1.0.0-cp313-cp313-musllinux_1_2_x86_64.whl", "linux-x64"),
        ("native-1.0.0-cp313-cp313-manylinux_2_17_x86_64.whl", "linux-x64-musl"),
    ],
)
def test_install_dependencies_rejects_incompatible_wheel_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wheel_name: str, target_alias: str
) -> None:
    site_packages = tmp_path / "site-packages"
    site_packages.mkdir()
    wheel_file = tmp_path / wheel_name
    wheel_file.write_bytes(b"PK\x03\x04")
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    spec = PackConfig(name="demo", module="demo.cli", wheel=wheel_file, offline=True)
    with pytest.raises(VacpackError, match="not compatible with target"):
        install_dependencies(site_packages, TargetSpec.resolve(target_alias), spec)


def test_distro_subprocess_timeouts_convert_to_vacpack_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen_timeouts: list[object] = []

    def _timeout_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen_timeouts.append(kwargs.get("timeout"))
        raise subprocess.TimeoutExpired(cmd, timeout=float(kwargs.get("timeout") or 0))

    monkeypatch.setattr("vacpack.distro.subprocess.run", _timeout_run)
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: f"/usr/bin/{name}")

    site_packages = tmp_path / "site-packages"
    site_packages.mkdir()
    with pytest.raises(VacpackError, match="uv command timed out"):
        install_dependencies(
            site_packages, TargetSpec.resolve("linux-x64"), PackConfig(name="demo", module="demo", packages=("rich",))
        )

    py_exe = tmp_path / "python3"
    py_exe.write_text("#!/bin/sh\n", encoding="utf-8")
    with pytest.raises(VacpackError, match="Bytecode compilation timed out"):
        compile_staged_bytecode(py_exe, tmp_path, mode="checked-hash")

    monkeypatch.setitem(sys.modules, "compression.zstd", None)
    zst_archive = tmp_path / "py.tar.zst"
    zst_archive.write_bytes(b"fake")
    with pytest.raises(VacpackError, match="zstd decompression timed out"):
        safe_extract_archive(zst_archive, tmp_path / "out")

    assert seen_timeouts == [600.0, 600.0, 600.0]
