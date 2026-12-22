"""Unit tests for base Python distribution staging, confined extraction, and uv installation."""

import hashlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tarfile
import zipfile
from collections.abc import Sequence
from pathlib import Path, PureWindowsPath
from types import ModuleType

import pytest

from tests.conftest import build_synthetic_elf64_dynamic
from vacpack._markers import (
    evaluate_marker,
    filter_requirements_for_target,
    pip_platform_tags,
    target_marker_env,
    version_matches_specifiers,
)
from vacpack._tooling import classify_lockfile, expand_dependency_groups, is_non_package_project
from vacpack.config import BuilderMode, InstallerMode, PackConfig, PythonConfig, PythonSize
from vacpack.distro import (
    PBS_SUPPORTED_VERSIONS,
    ArchiveExtractor,
    DistributionStager,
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

    monkeypatch.setattr("vacpack._download.urllib.request.build_opener", _forbid_network)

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
    wheel_file, _ = _write_test_wheel(tmp_path, "demo", "1.0.0")

    recorded: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        if len(cmd) >= 2 and cmd[1] == "build":
            out_dir = Path(cmd[cmd.index("--out-dir") + 1])
            _write_test_wheel(out_dir, "demo", "1.0.0")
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
    assert len(recorded) == 2
    req_cmd, local_cmd = recorded
    assert "--python-platform" in req_cmd
    assert "x86_64-manylinux_2_34" in req_cmd
    assert "--only-binary=:all:" in req_cmd
    assert "--offline" in req_cmd
    assert "--no-index" in req_cmd
    assert "--require-hashes" in req_cmd
    assert "--find-links" in req_cmd
    assert "pyfiglet>=1.0" in req_cmd
    assert str(wheel_file) not in req_cmd
    assert "--no-deps" in local_cmd
    assert "--no-index" in local_cmd
    assert "--require-hashes" not in local_cmd
    assert "-r" not in local_cmd
    assert str(wheel_file) in local_cmd

    recorded.clear()
    proj_spec = spec.with_overrides(project=tmp_path, wheel=None)
    install_dependencies(site_packages, target, proj_spec, uv_platform="x86_64-manylinux_2_34")
    assert len(recorded) == 3
    build_cmd = recorded[0]
    assert build_cmd[1] == "build"
    assert "--offline" in build_cmd
    assert "--no-index" in build_cmd
    assert "--find-links" in build_cmd
    assert "--require-hashes" in recorded[1]
    assert "--no-deps" in recorded[2]
    assert "--require-hashes" not in recorded[2]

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
            _write_test_wheel(out_dir, "demo", "1.0.0")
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
    monkeypatch.setitem(sys.modules, "backports.zstd", None)
    zst_archive = tmp_path / "py.tar.zst"
    zst_archive.write_bytes(b"fake")
    with pytest.raises(VacpackError, match="zstd decompression timed out"):
        safe_extract_archive(zst_archive, tmp_path / "out")

    assert seen_timeouts == [600.0, 600.0, 600.0]


def test_install_dependencies_uses_python_flag_for_freethreaded_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site_packages = tmp_path / "site-packages"
    site_packages.mkdir()
    recorded: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)
    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "aarch64-apple-darwin")

    cross_spec = PackConfig(
        name="demo", module="demo.cli", python=PythonConfig(version="3.14t"), packages=("demo-pkg",)
    )
    install_dependencies(site_packages, TargetSpec.resolve("linux-x64"), cross_spec)
    assert len(recorded) == 1
    assert "--python-version" not in recorded[0]
    assert recorded[0][recorded[0].index("--python") + 1] == "3.14t"

    recorded.clear()
    fake_py = tmp_path / "python3.15t"
    fake_py.write_text("#!/bin/sh\n", encoding="utf-8")
    native_spec = PackConfig(
        name="demo", module="demo.cli", python=PythonConfig(version="3.15t"), packages=("demo-pkg",)
    )
    install_dependencies(site_packages, TargetSpec.resolve("darwin-arm64"), native_spec, python_executable=fake_py)
    assert len(recorded) == 1
    assert "--python-version" not in recorded[0]
    assert recorded[0][recorded[0].index("--python") + 1] == str(fake_py.resolve())


def test_install_dependencies_require_hashes_with_local_wheel_real_uv(tmp_path: Path) -> None:
    if shutil.which("uv") is None:
        pytest.skip("uv is required for real wheel install test")
    wheelhouse = tmp_path / "wheels"
    wheelhouse.mkdir()

    def _build_wheel(name: str, body: bytes) -> Path:
        whl = wheelhouse / f"{name}-1.0.0-py3-none-any.whl"
        dist_info = f"{name}-1.0.0.dist-info"
        with zipfile.ZipFile(whl, "w") as zf:
            zf.writestr(f"{name}.py", body)
            zf.writestr(f"{dist_info}/METADATA", f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0.0\n\n")
            zf.writestr(f"{dist_info}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
            zf.writestr(f"{dist_info}/RECORD", "")
        return whl

    dep_whl = _build_wheel("depmod", b"VALUE = 7\n")
    app_whl = _build_wheel("appmod", b"import depmod\nANSWER = depmod.VALUE\n")
    dep_hash = hashlib.sha256(dep_whl.read_bytes()).hexdigest()
    req_file = tmp_path / "requirements.lock"
    req_file.write_text(f"depmod==1.0.0 --hash=sha256:{dep_hash}\n", encoding="utf-8")

    site_packages = tmp_path / "site-packages"
    site_packages.mkdir()
    target = TargetSpec.resolve()
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
    spec = PackConfig(
        name="demo",
        module="appmod",
        python=PythonConfig(version=py_ver),
        requirements=req_file,
        wheel=app_whl,
        wheels_dir=(wheelhouse,),
        offline=True,
        require_hashes=True,
    )
    install_dependencies(site_packages, target, spec, python_executable=Path(sys.executable))
    assert (site_packages / "depmod.py").is_file()
    assert (site_packages / "appmod.py").is_file()


def test_stage_python_distribution_detects_python_install_layout(tmp_path: Path) -> None:
    linux_tar = tmp_path / "full-pbs-linux.tar.gz"
    with tarfile.open(linux_tar, "w:gz") as tar:
        data = b"#!/bin/sh\n"
        info = tarfile.TarInfo(name="python/install/bin/python3")
        info.size = len(data)
        info.mode = 0o755
        tar.addfile(info, io.BytesIO(data))
        sp = tarfile.TarInfo(name="python/install/lib/python3.13/site-packages/.keep")
        sp.size = 0
        tar.addfile(sp, io.BytesIO(b""))
    py_root, sp_dir = stage_python_distribution(
        PythonConfig(version="3.13", path=linux_tar), TargetSpec.resolve("linux-x64"), tmp_path / "stage_linux"
    )
    assert (py_root / "bin" / "python3").is_file()
    assert sp_dir.is_dir()

    win_zip = tmp_path / "full-pbs-win.zip"
    with zipfile.ZipFile(win_zip, "w") as zf:
        zf.writestr("python/install/python.exe", b"MZfake")
        zf.writestr("python/install/Lib/site-packages/.keep", b"")
    py_root_win, _ = stage_python_distribution(
        PythonConfig(version="3.13", path=win_zip), TargetSpec.resolve("windows-x64"), tmp_path / "stage_win"
    )
    assert (py_root_win / "python.exe").is_file()


def test_compile_staged_bytecode_strips_staging_prefix_and_handles_fixtures(tmp_path: Path) -> None:
    def _build_stage(name: str, *, break_app: bool = False) -> Path:
        stage = tmp_path / name
        (stage / "python" / "lib" / "python3.13" / "test").mkdir(parents=True)
        (stage / "python" / "lib" / "python3.13" / "site-packages").mkdir(parents=True)
        (stage / "app").mkdir(parents=True)
        (stage / "python" / "lib" / "python3.13" / "test" / "badsyntax.py").write_text(
            "def broken(:\n", encoding="utf-8"
        )
        (stage / "python" / "lib" / "python3.13" / "site-packages" / "good_dep.py").write_text(
            "X = 1\n", encoding="utf-8"
        )
        (stage / "python" / "lib" / "python3.13" / "site-packages" / "fixture_bad.py").write_text(
            "def syntax_fixture(:\n", encoding="utf-8"
        )
        (stage / "app" / "main.py").write_text(
            "def broken(:\n" if break_app else "def main() -> int:\n    return 0\n", encoding="utf-8"
        )
        return stage

    stage_a = _build_stage("stage_alpha_dir")
    stage_b = _build_stage("stage_beta_dir_longer")
    compile_staged_bytecode(Path(sys.executable), stage_a, mode="checked-hash")
    compile_staged_bytecode(Path(sys.executable), stage_b, mode="checked-hash")

    tag = sys.implementation.cache_tag
    app_pyc_a = stage_a / "app" / "__pycache__" / f"main.{tag}.pyc"
    app_pyc_b = stage_b / "app" / "__pycache__" / f"main.{tag}.pyc"
    dep_pyc_a = stage_a / "python" / "lib" / "python3.13" / "site-packages" / "__pycache__" / f"good_dep.{tag}.pyc"
    assert app_pyc_a.is_file()
    assert dep_pyc_a.is_file()
    assert not (stage_a / "python" / "lib" / "python3.13" / "test" / "__pycache__").exists()
    pyc_bytes = app_pyc_a.read_bytes()
    assert pyc_bytes == app_pyc_b.read_bytes()
    assert str(tmp_path).encode("utf-8") not in pyc_bytes
    assert b"app/main.py" in pyc_bytes or b"app\\main.py" in pyc_bytes

    broken_stage = _build_stage("stage_broken_app", break_app=True)
    with pytest.raises(VacpackError, match="Bytecode compilation failed"):
        compile_staged_bytecode(Path(sys.executable), broken_stage, mode="checked-hash")


def _touch(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.mark.parametrize("mode", ["full", "standard", "minimal"])
def test_prune_python_posix_modes_and_vacpack_launchers(tmp_path: Path, mode: PythonSize) -> None:
    target = TargetSpec.resolve("linux-x64")
    py_root = tmp_path / "python"
    stdlib = py_root / "lib" / "python3.14t"
    sp = stdlib / "site-packages"
    for rel in (
        "bin/python3",
        "bin/pip",
        "bin/pip3",
        "bin/pip3.14",
        "bin/pipx",
        "bin/idle3",
        "bin/python3-config",
        "include/python3.14t/Python.h",
        "share/man/man1/python3.1",
        "share/terminfo/x/xterm-256color",
        "lib/pkgconfig/python3.pc",
        "lib/libpython3.14t.a",
        "lib/tcl8.6/init.tcl",
        "lib/tk8.6/tk.tcl",
        "lib/libtcl8.6.so",
        "lib/libtk8.6.so",
        "lib/python3.14t/os.py",
        "lib/python3.14t/__pycache__/os.cpython-314.pyc",
        "lib/python3.14t/test/test_os.py",
        "lib/python3.14t/idlelib/idle.py",
        "lib/python3.14t/turtledemo/clock.py",
        "lib/python3.14t/ensurepip/__init__.py",
        "lib/python3.14t/config-3.14t-x86_64/Makefile",
        "lib/python3.14t/lib2to3/tests/test_main.py",
        "lib/python3.14t/lib-dynload/_testcapi.so",
        "lib/python3.14t/lib-dynload/_xxtestfuzz.so",
        "lib/python3.14t/lib-dynload/_ssl.so",
        "lib/python3.14t/lib-dynload/_tkinter.so",
        "lib/python3.14t/tkinter/__init__.py",
        "lib/python3.14t/turtle.py",
        "lib/python3.14t/site-packages/pip/__init__.py",
        "lib/python3.14t/site-packages/pip-25.0.dist-info/METADATA",
        "lib/python3.14t/site-packages/vacpack/_launchers/vacpack-launcher-linux-amd64",
        "lib/python3.14t/site-packages/vacpack/_launchers/SHA256SUMS",
    ):
        _touch(py_root / rel)

    if mode != "full":
        DistributionStager.prune_preinstalled_pip(py_root, sp, target)
    DistributionStager.prune_python(py_root, sp, target, mode=mode)

    keep_std = mode == "full"
    keep_min = mode in {"full", "standard"}
    assert (py_root / "bin" / "python3").is_file()
    assert (stdlib / "os.py").is_file()
    assert (stdlib / "lib-dynload" / "_ssl.so").is_file()
    assert (sp / "vacpack" / "_launchers" / "SHA256SUMS").is_file()
    assert (sp / "pip").exists() is keep_std
    assert (py_root / "bin" / "pip3").exists() is keep_std
    assert (py_root / "bin" / "pip3.14").exists() is keep_std
    assert (py_root / "bin" / "pipx").is_file()
    assert (py_root / "include").exists() is keep_std
    assert (py_root / "share" / "man").exists() is keep_std
    assert (py_root / "lib" / "libpython3.14t.a").exists() is keep_std
    assert (stdlib / "test").exists() is keep_std
    assert (stdlib / "idlelib").exists() is keep_std
    assert (stdlib / "ensurepip").exists() is keep_std
    assert (stdlib / "config-3.14t-x86_64").exists() is keep_std
    assert (stdlib / "lib-dynload" / "_testcapi.so").exists() is keep_std
    assert (stdlib / "__pycache__").exists() is keep_std
    assert (sp / "vacpack" / "_launchers" / "vacpack-launcher-linux-amd64").exists() is keep_std
    assert (stdlib / "tkinter").exists() is keep_min
    assert (stdlib / "turtle.py").exists() is keep_min
    assert (stdlib / "lib-dynload" / "_tkinter.so").exists() is keep_min
    assert (py_root / "lib" / "tcl8.6").exists() is keep_min
    assert (py_root / "share" / "terminfo").exists() is keep_min


def test_prune_python_windows_keeps_zlib_and_respects_keep_vacpack_launchers(tmp_path: Path) -> None:
    target = TargetSpec.resolve("windows-x64")
    py_root = tmp_path / "python"
    sp = py_root / "Lib" / "site-packages"
    for rel in (
        "python.exe",
        "Scripts/pip.exe",
        "Scripts/idle.pyw",
        "libs/python313.lib",
        "tcl/tcl8.6/init.tcl",
        "DLLs/_tkinter.pyd",
        "DLLs/tcl86t.dll",
        "DLLs/tk86t.dll",
        "DLLs/tix84.dll",
        "DLLs/_testcapi.pyd",
        "DLLs/zlib1.dll",
        "Lib/tkinter/__init__.py",
        "Lib/site-packages/pip/__init__.py",
        "Lib/site-packages/vacpack/_launchers/vacpack-launcher-windows-amd64.exe",
        "Lib/site-packages/vacpack/_launchers/SHA256SUMS",
    ):
        _touch(py_root / rel)

    DistributionStager.prune_preinstalled_pip(py_root, sp, target)
    DistributionStager.prune_python(py_root, sp, target, mode="minimal", keep_vacpack_launchers=True)

    assert not (py_root / "Scripts" / "pip.exe").exists()
    assert not (py_root / "Scripts" / "idle.pyw").exists()
    assert not (py_root / "libs").exists()
    assert not (py_root / "tcl").exists()
    assert not (py_root / "DLLs" / "_tkinter.pyd").exists()
    assert not (py_root / "DLLs" / "tcl86t.dll").exists()
    assert not (py_root / "DLLs" / "_testcapi.pyd").exists()
    assert (py_root / "DLLs" / "zlib1.dll").is_file()
    assert (sp / "vacpack" / "_launchers" / "vacpack-launcher-windows-amd64.exe").is_file()
    assert (sp / "vacpack" / "_launchers" / "SHA256SUMS").is_file()


@pytest.mark.parametrize(
    ("case", "expect_kept"),
    [
        ("unreferenced", False),
        ("python_links", True),
        ("embedder_links", True),
        ("missing_shdrs", True),
        ("non_elf_python", True),
    ],
)
def test_prune_unused_libpython(tmp_path: Path, case: str, *, expect_kept: bool) -> None:
    staging = tmp_path / "staging"
    py_root = staging / "python"
    lib_dir = py_root / "lib"
    _touch(lib_dir / "libpython3.13.so.1.0", build_synthetic_elf64_dynamic(["libc.so.6"]))
    _touch(lib_dir / "libpython3.so", build_synthetic_elf64_dynamic(["$ORIGIN/../lib/libpython3.13.so.1.0"]))
    (lib_dir / "libpython3.13.so").symlink_to("libpython3.13.so.1.0")

    if case == "non_elf_python":
        _touch(py_root / "bin" / "python3", b"#!/bin/sh\n")
    elif case == "python_links":
        _touch(py_root / "bin" / "python3", build_synthetic_elf64_dynamic(["libpython3.13.so.1.0", "libc.so.6"]))
    else:
        _touch(py_root / "bin" / "python3.13", build_synthetic_elf64_dynamic(["libc.so.6"]))
        (py_root / "bin" / "python3").symlink_to("python3.13")

    if case == "embedder_links":
        _touch(staging / "bin" / "embedder", build_synthetic_elf64_dynamic(["libpython3.13.so.1.0"]))
    elif case == "missing_shdrs":
        _touch(
            staging / "bin" / "stripped",
            build_synthetic_elf64_dynamic(with_section_headers=False, interp="/lib64/ld-linux-x86-64.so.2"),
        )

    DistributionStager.prune_unused_libpython(staging, py_root, TargetSpec.resolve("linux-x64"))
    assert (lib_dir / "libpython3.13.so.1.0").exists() is expect_kept
    assert (lib_dir / "libpython3.so").exists() is expect_kept
    assert (lib_dir / "libpython3.13.so").is_symlink() is expect_kept


@pytest.mark.parametrize("magic", [b"\x28\xb5\x2f\xfd", b"\x50\x2a\x4d\x18"])
def test_extract_zstd_backports_fallback_and_magic_detection_without_read_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, magic: bytes
) -> None:
    raw_buf = io.BytesIO()
    with tarfile.open(fileobj=raw_buf, mode="w") as tar:
        data = b"hello-zstd"
        info = tarfile.TarInfo(name="app/hello.txt")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    raw_tar = raw_buf.getvalue()

    opened: list[Path] = []

    class _FakeZstdModule(ModuleType):
        @staticmethod
        def open(path: Path, mode: str) -> io.BytesIO:
            assert mode == "rb"
            opened.append(Path(path))
            return io.BytesIO(raw_tar)

    fake_zstd = _FakeZstdModule("backports.zstd")
    monkeypatch.setitem(sys.modules, "compression.zstd", None)
    monkeypatch.setitem(sys.modules, "backports.zstd", fake_zstd)

    disguised = tmp_path / "payload.tar.gz"
    disguised.write_bytes(magic + b"fake-frame")

    def _forbid_read_bytes(_self: Path) -> bytes:
        msg = "Path.read_bytes should not be called during extraction"
        raise AssertionError(msg)

    monkeypatch.setattr(Path, "read_bytes", _forbid_read_bytes)
    out_dir = tmp_path / "out"
    ArchiveExtractor.extract(disguised, out_dir)
    assert opened == [disguised]
    assert (out_dir / "app" / "hello.txt").read_text(encoding="utf-8") == "hello-zstd"


@pytest.mark.parametrize(
    ("raw_target", "expected"),
    [
        (r"..\hop\..", ["..", "hop", ".."]),
        (r"\\server\share", None),
        (r"\rooted\path", None),
        (r"C:\Windows\System32", None),
    ],
)
def test_read_safe_symlink_normalizes_windows_separators(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw_target: str, expected: object
) -> None:
    monkeypatch.setattr(Path, "readlink", lambda _self: PureWindowsPath(raw_target))
    if expected is None:
        with pytest.raises(VacpackIntegrityError, match="Unsafe archive link target"):
            ArchiveExtractor._read_safe_symlink(tmp_path / "link")
    else:
        assert ArchiveExtractor._read_safe_symlink(tmp_path / "link") == expected


def _write_test_wheel(
    directory: Path,
    name: str,
    version: str = "1.0.0",
    *,
    tag: str = "py3-none-any",
    requires: Sequence[str] = (),
    extras: Sequence[str] = (),
) -> tuple[Path, str]:
    directory.mkdir(parents=True, exist_ok=True)
    dist_name = name.replace("-", "_")
    whl = directory / f"{dist_name}-{version}-{tag}.whl"
    dist_info = f"{dist_name}-{version}.dist-info"
    meta_lines = ["Metadata-Version: 2.1", f"Name: {name}", f"Version: {version}"]
    meta_lines.extend(f"Provides-Extra: {item}" for item in extras)
    meta_lines.extend(f"Requires-Dist: {item}" for item in requires)
    pure = "true" if tag.endswith("-any") else "false"
    with zipfile.ZipFile(whl, "w") as zf:
        zf.writestr(f"{dist_name}.py", f"VERSION = {version!r}\n")
        zf.writestr(f"{dist_info}/METADATA", "\n".join(meta_lines) + "\n\n")
        zf.writestr(f"{dist_info}/WHEEL", f"Wheel-Version: 1.0\nRoot-Is-Purelib: {pure}\nTag: {tag}\n")
        zf.writestr(f"{dist_info}/RECORD", "")
    return whl, hashlib.sha256(whl.read_bytes()).hexdigest()


def _has_real_pip() -> bool:
    return (
        importlib.util.find_spec("pip") is not None
        or shutil.which("pip") is not None
        or shutil.which("pip3") is not None
    )


@pytest.mark.parametrize(
    ("target_alias", "marker", "expected"),
    [
        ("windows-x64", "sys_platform == 'win32' and os.name == 'nt' and platform_machine == 'AMD64'", True),
        ("windows-arm64", "platform_machine == 'ARM64' and platform_system == 'Windows'", True),
        ("macos-arm64", "sys.platform == 'darwin' and platform_machine == 'arm64'", True),
        ("linux-arm64", "sys_platform == 'linux' and platform_machine == 'aarch64'", True),
        ("linux-x64", "python_full_version == '3.13.*' and '3.10' <= python_version", True),
        ("linux-x64", "'3.13.*' == python_full_version and python_full_version ~= '3.13.0'", True),
        ("linux-x64", "python_version === '3.13' and python_full_version != '3.12.*'", True),
        ("linux-x64", "'pg_sql' in extras and 'dev' not in dependency_groups", True),
        ("linux-x64", "'ops' in dependency_groups and extra == 'PG_SQL'", True),
        ("linux-x64", "sys_platform == 'win32' or (platform_machine == 'arm64' and os_name == 'posix')", False),
    ],
)
def test_evaluate_marker_pep508_and_pep751(target_alias: str, marker: str, *, expected: bool) -> None:
    env = target_marker_env(
        TargetSpec.resolve(target_alias),
        "3.13",
        full_version="3.13.15",
        extra="pg-sql",
        extras=frozenset({"pg-sql"}),
        dependency_groups=frozenset({"ops"}),
    )
    assert evaluate_marker(marker, env) is expected


@pytest.mark.parametrize(
    ("version", "spec", "expected"),
    [
        ("1.0.dev0", "<1.0a1", True),
        ("1.0a1", "<1.0", False),
        ("1.0.post1", ">1.0", False),
        ("1.0+local", "==1.0", True),
        ("1.0+local", "<=1.0", True),
        ("1.0+local", ">=1.0", True),
        ("1.0+local", "<1.0", False),
        ("1.0+local", ">1.0", False),
        ("1!0.1", ">9.9", True),
        ("1.4.5", "~=1.4.2", True),
        ("1.5.0", "~=1.4.2", False),
        ("3.15.1", "==3.15.*", True),
        ("3.15", "==3.15.0.*", True),
    ],
)
def test_version_matches_specifiers(version: str, spec: str, *, expected: bool) -> None:
    assert version_matches_specifiers(version, spec) is expected


def test_pip_platform_tags_and_filter_requirements() -> None:
    glibc_x64 = pip_platform_tags(TargetSpec.resolve("linux-x64"))
    assert glibc_x64[0] == "manylinux_2_28_x86_64"
    assert "manylinux2014_x86_64" in glibc_x64
    assert "manylinux2010_x86_64" in glibc_x64
    assert "manylinux1_x86_64" in glibc_x64

    glibc_arm = pip_platform_tags(TargetSpec.resolve("linux-arm64"), wheel_platform="aarch64-manylinux_2_34")
    assert glibc_arm[0] == "manylinux_2_34_aarch64"
    assert "manylinux2014_aarch64" in glibc_arm
    assert "manylinux2010_aarch64" not in glibc_arm

    assert pip_platform_tags(TargetSpec.resolve("linux-x64-musl")) == (
        "musllinux_1_2_x86_64",
        "musllinux_1_1_x86_64",
        "musllinux_1_0_x86_64",
    )
    mac_arm = pip_platform_tags(TargetSpec.resolve("macos-arm64"), min_macos_version=(15, 0))
    assert mac_arm[:2] == ("macosx_15_0_arm64", "macosx_15_0_universal2")
    assert "macosx_10_9_universal2" in mac_arm
    assert "macosx_10_9_x86_64" not in mac_arm
    assert pip_platform_tags(TargetSpec.resolve("windows-x64")) == ("win_amd64",)
    assert pip_platform_tags(TargetSpec.resolve("windows-arm64")) == ("win_arm64",)

    raw = (
        "# header\n"
        "-i https://idx.example/simple\n"
        "-e .\n"
        "./\n"
        "winpkg==1.0.0 ; sys_platform == 'win32' \\\n"
        "    --hash=sha256:aaa # keep hash\n"
        "linpkg==2.0.0 ; sys_platform == 'linux' --hash=sha256:bbb\n"
    )
    win_env = target_marker_env(TargetSpec.resolve("windows-x64"), "3.13")
    info = filter_requirements_for_target(raw, win_env, strip_self=True, strip_markers=True)
    assert info.has_requirements is True
    assert info.all_pinned is True
    assert info.all_hashed is True
    assert info.requirement_lines == ("winpkg==1.0.0 --hash=sha256:aaa",)
    assert info.option_lines == ("-i https://idx.example/simple",)


def test_detect_lockfile_priority_workspace_and_git_boundary(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    member = ws / "packages" / "app"
    member.mkdir(parents=True)
    (ws / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (ws / "pyproject.toml").write_text('[project]\nname = "root"\n', encoding="utf-8")
    assert DistributionStager.detect_lockfile(member) is None

    (ws / "pyproject.toml").write_text('[tool.uv.workspace]\nmembers = ["packages/*"]\n', encoding="utf-8")
    assert DistributionStager.detect_lockfile(member) == (ws / "uv.lock").resolve()

    (member / ".git").mkdir()
    assert DistributionStager.detect_lockfile(member) is None

    (member / "requirements.txt").write_text("a==1.0\n", encoding="utf-8")
    (member / "pylock.toml").write_text('lock-version = "1.0"\n', encoding="utf-8")
    assert DistributionStager.detect_lockfile(member) == (member / "pylock.toml").resolve()
    assert classify_lockfile(Path("pylock.prod.toml")) == "pylock"


@pytest.mark.parametrize(
    ("lock_name", "groups", "expect_flag", "forbid_flag"),
    [
        ("pdm.lock", (), "--prod", None),
        ("pdm.lock", ("dev",), "-G", "--prod"),
        ("poetry.lock", ("ops",), "main,ops", "--with"),
        ("Pipfile.lock", ("ops",), "default,ops", None),
    ],
)
def test_exporter_commands_and_cwd_forwarding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lock_name: str,
    groups: tuple[str, ...],
    expect_flag: str,
    forbid_flag: object,
) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text(
        '[project]\nname = "demo"\n[project.optional-dependencies]\npg = ["psycopg"]\n'
        '[dependency-groups]\ndev = ["pytest"]\n[tool.uv]\npackage = false\n',
        encoding="utf-8",
    )
    (proj / lock_name).write_text("{}\n", encoding="utf-8")
    recorded: list[tuple[list[str], object, object]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append((cmd, kwargs.get("cwd"), kwargs.get("env")))
        for flag in ("-o", "--output"):
            if flag in cmd:
                Path(cmd[cmd.index(flag) + 1]).write_text("dep==1.0.0 --hash=sha256:abc\n", encoding="utf-8")
        stdout = "dep==1.0.0 --hash=sha256:abc\n" if "pipenv" in cmd[0] else ""
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    monkeypatch.setenv("UV_COMPILE_BYTECODE", "1")
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)

    sp = tmp_path / "sp"
    sp.mkdir()
    extras = () if lock_name == "Pipfile.lock" else ("pg",)
    install_dependencies(
        sp,
        TargetSpec.resolve("linux-x64"),
        PackConfig(name="demo", module="demo", project=proj, extras=extras, groups=groups, packages=("extra-pkg",)),
    )
    export_cmd, export_cwd, _ = recorded[0]
    assert export_cwd == str(proj.resolve())
    assert expect_flag in export_cmd
    if isinstance(forbid_flag, str):
        assert forbid_flag not in export_cmd
    assert len(recorded) == 3
    dep_cmd, _, dep_env = recorded[1]
    pkg_cmd, _, _ = recorded[2]
    assert "--require-hashes" in dep_cmd
    assert "--no-compile-bytecode" in dep_cmd
    assert isinstance(dep_env, dict)
    assert "UV_COMPILE_BYTECODE" not in dep_env
    assert "extra-pkg" not in dep_cmd
    assert "extra-pkg" in pkg_cmd
    assert "--require-hashes" not in pkg_cmd


def test_uv_workspace_export_and_zero_matching_deps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = tmp_path / "ws"
    member = ws / "app"
    member.mkdir(parents=True)
    (ws / "pyproject.toml").write_text('[tool.uv.workspace]\nmembers = ["app"]\n', encoding="utf-8")
    (ws / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (member / "pyproject.toml").write_text('[project]\nname = "member-app"\n', encoding="utf-8")
    whl, _ = _write_test_wheel(tmp_path, "member-app", "1.0.0")

    recorded: list[tuple[list[str], object]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append((cmd, kwargs.get("cwd")))
        if cmd[1] == "export":
            Path(cmd[cmd.index("-o") + 1]).write_text("winonly==1.0.0 ; sys_platform == 'win32'\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)
    sp = tmp_path / "sp"
    sp.mkdir()
    install_dependencies(
        sp,
        TargetSpec.resolve("linux-x64"),
        PackConfig(name="member-app", module="member_app", project=member, wheel=whl, cache_dir=tmp_path / "cache"),
    )
    assert len(recorded) == 2
    export_cmd, export_cwd = recorded[0]
    assert export_cwd == str(ws.resolve())
    assert export_cmd[export_cmd.index("--package") + 1] == "member-app"
    assert "--cache-dir" in export_cmd
    local_cmd, _ = recorded[1]
    assert "--no-deps" in local_cmd
    assert str(whl.resolve()) in local_cmd


@pytest.mark.parametrize("lock_name", ["requirements.txt", "requirements.lock", "Pipfile.lock"])
def test_extras_rejected_on_plain_requirements_and_pipfile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lock_name: str
) -> None:
    lock = tmp_path / lock_name
    lock.write_text("{}\n" if lock_name == "Pipfile.lock" else "a==1.0.0\n", encoding="utf-8")
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    with pytest.raises(VacpackError, match="not supported with"):
        install_dependencies(
            tmp_path / "sp",
            TargetSpec.resolve("linux-x64"),
            PackConfig(name="demo", module="demo", lockfile=lock, extras=("pg",)),
        )


def test_pure_python_lockfile_readers_and_poetry_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    captured_reqs: list[str] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "poetry" in cmd[0]:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr='The command "export" is not defined.')
        env = kwargs.get("env")
        assert isinstance(env, dict)
        assert "PIP_REQUIRE_VIRTUALENV" not in env
        assert "PIP_COMPILE" not in env
        if "-r" in cmd and "download" in cmd:
            captured_reqs.append(Path(cmd[cmd.index("-r") + 1]).read_text(encoding="utf-8"))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setenv("PIP_REQUIRE_VIRTUALENV", "1")
    monkeypatch.setenv("PIP_COMPILE", "1")
    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr(
        "vacpack.distro.shutil.which", lambda name: f"/usr/bin/{name}" if name in {"pip", "poetry"} else None
    )
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)
    target = TargetSpec.resolve("windows-x64")

    uv_dir = tmp_path / "uv"
    uv_dir.mkdir()
    (uv_dir / "pyproject.toml").write_text('[project]\nname = "app"\n[tool.uv]\npackage = false\n', encoding="utf-8")
    (uv_dir / "uv.lock").write_text(
        "version = 1\n"
        '[[package]]\nname = "app"\nversion = "0.1.0"\nsource = { editable = "." }\n'
        'dependencies = [{ name = "core" }]\n'
        "[package.optional-dependencies]\n"
        'all = [{ name = "app", extra = ["pg", "all"] }]\n'
        'pg = [{ name = "pgmod", marker = "sys_platform == \'win32\'" }]\n'
        '[[package]]\nname = "core"\nversion = "1.0.0"\nsource = { registry = "https://idx.example" }\n'
        'wheels = [{ url = "https://idx.example/core.whl", hash = "sha256:111" }]\n'
        '[[package]]\nname = "pgmod"\nversion = "2.0.0"\nsource = { registry = "https://idx.example" }\n'
        'wheels = [{ url = "https://idx.example/pg.whl", hash = "sha256:222" }]\n',
        encoding="utf-8",
    )
    DistributionStager.download_dependencies(
        target, PackConfig(name="app", module="app", project=uv_dir, extras=("all",), cache_dir=tmp_path / "c1")
    )
    assert "core==1.0.0 --hash=sha256:111" in captured_reqs[-1]
    assert "pgmod==2.0.0 --hash=sha256:222" in captured_reqs[-1]

    with pytest.raises(VacpackError, match=r"Unknown extra 'nope'.*all, pg"):
        DistributionStager.download_dependencies(
            target, PackConfig(name="app", module="app", project=uv_dir, extras=("nope",), cache_dir=tmp_path / "c1")
        )

    pdm_dir = tmp_path / "pdm"
    pdm_dir.mkdir()
    (pdm_dir / "pyproject.toml").write_text(
        '[project]\nname = "app"\n[tool.pdm]\ndistribution = false\n', encoding="utf-8"
    )
    (pdm_dir / "pdm.lock").write_text(
        '[[package]]\nname = "alpha"\nversion = "1.0.0"\ngroups = ["default"]\n'
        'files = [{ file = "a.whl", hash = "sha256:aaa" }]\n'
        '[[package]]\nname = "beta"\nversion = "2.0.0"\ngroups = ["dev"]\n'
        'files = [{ file = "b.whl", hash = "sha256:bbb" }]\n',
        encoding="utf-8",
    )
    DistributionStager.download_dependencies(
        target, PackConfig(name="app", module="app", project=pdm_dir, cache_dir=tmp_path / "c2")
    )
    assert captured_reqs[-1].strip() == "alpha==1.0.0 --hash=sha256:aaa"

    poet_dir = tmp_path / "poetry"
    poet_dir.mkdir()
    (poet_dir / "pyproject.toml").write_text('[tool.poetry]\nname = "app"\npackage-mode = false\n', encoding="utf-8")
    (poet_dir / "poetry.lock").write_text(
        '[[package]]\nname = "gamma"\nversion = "3.0.0"\ngroups = ["main"]\noptional = false\n'
        "markers = { main = \"sys_platform == 'win32'\" }\n"
        'files = [{ file = "g.whl", hash = "sha256:ccc" }]\n'
        '[[package]]\nname = "delta"\nversion = "4.0.0"\ngroups = ["dev"]\noptional = false\n'
        'files = [{ file = "d.whl", hash = "sha256:ddd" }]\n',
        encoding="utf-8",
    )
    DistributionStager.download_dependencies(
        target, PackConfig(name="app", module="app", project=poet_dir, cache_dir=tmp_path / "c3")
    )
    assert captured_reqs[-1].strip() == "gamma==3.0.0 --hash=sha256:ccc"

    (poet_dir / "poetry.lock").write_text('[[package]]\nname = "old"\nversion = "1.0.0"\n', encoding="utf-8")
    with pytest.raises(VacpackError, match="poetry self add poetry-plugin-export"):
        DistributionStager.download_dependencies(
            target, PackConfig(name="app", module="app", project=poet_dir, cache_dir=tmp_path / "c3")
        )

    pf_dir = tmp_path / "pipenv"
    pf_dir.mkdir()
    (pf_dir / "pyproject.toml").write_text('[project]\nname = "app"\n[tool.uv]\npackage = false\n', encoding="utf-8")
    (pf_dir / "Pipfile.lock").write_text(
        json.dumps({
            "_meta": {},
            "default": {
                "eps": {"version": "==5.0.0", "hashes": ["sha256:eee"], "markers": "sys_platform == 'win32'"},
                "skip": {"version": "==1.0.0", "hashes": ["sha256:fff"], "markers": "sys_platform == 'linux'"},
            },
        }),
        encoding="utf-8",
    )
    DistributionStager.download_dependencies(
        target, PackConfig(name="app", module="app", project=pf_dir, cache_dir=tmp_path / "c4")
    )
    assert captured_reqs[-1].strip() == "eps==5.0.0 --hash=sha256:eee"


def test_macos_15_uv_deployment_target_builder_selection_and_groups(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded: list[list[str]] = []
    envs: list[object] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        envs.append(kwargs.get("env"))
        if "wheel" in cmd and "--wheel-dir" in cmd:
            out = Path(cmd[cmd.index("--wheel-dir") + 1])
            _write_test_wheel(out, "demo", "1.0.0")
        elif "hatch" in cmd[0]:
            _write_test_wheel(Path(cmd[-1]), "demo", "1.0.0")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "x86_64-unknown-linux-gnu")
    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr(
        "vacpack.distro.shutil.which", lambda name: f"/usr/bin/{name}" if name in {"uv", "pip", "hatch"} else None
    )
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)

    req = tmp_path / "requirements.lock"
    req.write_text("dep==1.0.0 --hash=sha256:aaa\n", encoding="utf-8")
    mac_spec = PackConfig(
        name="demo", module="demo", lockfile=req, min_macos_version=(15, 0), cache_dir=tmp_path / "cache"
    )
    res = DistributionStager.download_dependencies(TargetSpec.resolve("macos-arm64"), mac_spec)
    assert res.installer == "uv"
    assert recorded[0][recorded[0].index("--python-platform") + 1] == "aarch64-apple-darwin"
    assert isinstance(envs[0], dict)
    assert envs[0]["MACOSX_DEPLOYMENT_TARGET"] == "15.0"

    recorded.clear()
    envs.clear()
    with monkeypatch.context() as mp:
        mp.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "aarch64-apple-darwin")
        DistributionStager.download_dependencies(
            TargetSpec.resolve("macos-arm64"), mac_spec.with_overrides(min_macos_version=(14, 0))
        )
    assert recorded[0][recorded[0].index("--python-platform") + 1] == "aarch64-apple-darwin"
    assert isinstance(envs[0], dict)
    assert envs[0]["MACOSX_DEPLOYMENT_TARGET"] == "14.0"

    recorded.clear()
    pip_res = DistributionStager.download_dependencies(
        TargetSpec.resolve("macos-arm64"), mac_spec.with_overrides(installer="pip")
    )
    assert pip_res.installer == "pip"
    assert "macosx_15_0_arm64" in recorded[0]
    assert recorded[0][recorded[0].index("--abi") + 1] == "cp313"

    recorded.clear()
    proj = tmp_path / "hatch-proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n[project]\nname = "demo"\n',
        encoding="utf-8",
    )
    build_host = tmp_path / "c2" / "wheels" / "build-host"
    build_host.mkdir(parents=True)
    install_dependencies(
        tmp_path / "sp1",
        TargetSpec.resolve("linux-x64"),
        PackConfig(name="demo", module="demo", project=proj, installer="pip", no_pypi=True, cache_dir=tmp_path / "c2"),
    )
    assert recorded[0][0] == "/usr/bin/pip"
    assert str(build_host.resolve()) in recorded[0][recorded[0].index("--find-links") + 1]
    assert recorded[1][:2] == ["/usr/bin/pip", "wheel"]

    recorded.clear()
    install_dependencies(
        tmp_path / "sp2",
        TargetSpec.resolve("linux-x64"),
        PackConfig(name="demo", module="demo", project=proj, installer="pip", cache_dir=tmp_path / "c3"),
    )
    assert recorded[0][:2] == ["/usr/bin/hatch", "build"]


def test_non_package_project_and_dependency_groups() -> None:
    assert is_non_package_project({"tool": {"uv": {"package": False}}}) is True
    assert is_non_package_project({"tool": {"poetry": {"package-mode": False}}}) is True
    assert is_non_package_project({"tool": {"pdm": {"distribution": False}}}) is True
    assert is_non_package_project({}) is False

    doc = {"dependency-groups": {"base": ["a>=1"], "all": [{"include-group": "base"}, "b>=2"]}}
    assert expand_dependency_groups(doc, ("all",)) == ("a>=1", "b>=2")
    with pytest.raises(VacpackError, match="Cyclic dependency group"):
        expand_dependency_groups({"dependency-groups": {"a": [{"include-group": "a"}]}}, ("a",))


@pytest.mark.parametrize("installer", ["uv", "pip"])
def test_real_cross_target_pylock_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installer: InstallerMode
) -> None:
    if installer == "uv" and shutil.which("uv") is None:
        pytest.skip("uv is required")
    if installer == "pip" and not _has_real_pip():
        pytest.skip("pip is required")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))
    monkeypatch.setenv("PIP_CACHE_DIR", str(tmp_path / "pip-cache"))

    target_alias = "linux-x64" if sys.platform == "win32" else "windows-x64"
    want_plat = "linux" if target_alias == "linux-x64" else "win32"
    skip_plat = "win32" if target_alias == "linux-x64" else "linux"
    target = TargetSpec.resolve(target_alias)

    wheels = tmp_path / "wheels"
    want_whl, want_sha = _write_test_wheel(wheels, "wantpkg")
    skip_whl, skip_sha = _write_test_wheel(wheels, "skippkg")
    opt_whl, opt_sha = _write_test_wheel(wheels, "optpkg")
    dev_whl, dev_sha = _write_test_wheel(wheels, "devpkg")
    app_whl, _ = _write_test_wheel(tmp_path / "app", "myapp", extras=("pg",))

    def _wheel_entry(whl: Path, sha: str) -> str:
        return f'wheels = [{{ name = "{whl.name}", path = "wheels/{whl.name}", hashes = {{ sha256 = "{sha}" }} }}]\n'

    pylock = tmp_path / "pylock.toml"
    pylock.write_text(
        'lock-version = "1.0"\n'
        'extras = ["pg"]\n'
        'dependency-groups = ["dev"]\n'
        'default-groups = ["dev"]\n'
        '[[packages]]\nname = "myapp"\nversion = "1.0.0"\ndirectory = { path = "." }\n'
        f'[[packages]]\nname = "wantpkg"\nversion = "1.0.0"\nmarker = "sys_platform == \'{want_plat}\'"\n'
        + _wheel_entry(want_whl, want_sha)
        + f'[[packages]]\nname = "skippkg"\nversion = "1.0.0"\nmarker = "sys_platform == \'{skip_plat}\'"\n'
        + _wheel_entry(skip_whl, skip_sha)
        + '[[packages]]\nname = "optpkg"\nversion = "1.0.0"\nmarker = "\'pg\' in extras"\n'
        + _wheel_entry(opt_whl, opt_sha)
        + '[[packages]]\nname = "devpkg"\nversion = "1.0.0"\nmarker = "\'dev\' in dependency_groups"\n'
        + _wheel_entry(dev_whl, dev_sha),
        encoding="utf-8",
    )
    sp = tmp_path / "sp"
    sp.mkdir()
    spec = PackConfig(
        name="myapp",
        module="myapp",
        wheel=app_whl,
        lockfile=pylock,
        extras=("pg",),
        no_pypi=True,
        installer=installer,
        cache_dir=tmp_path / "cache",
    )
    install_dependencies(sp, target, spec)
    assert (sp / "myapp.py").is_file()
    assert (sp / "wantpkg.py").is_file()
    assert (sp / "optpkg.py").is_file()
    assert not (sp / "skippkg.py").exists()
    assert not (sp / "devpkg.py").exists()


def test_real_pip_unlocked_cross_target_download_then_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not _has_real_pip():
        pytest.skip("pip is required")
    monkeypatch.setenv("PIP_CACHE_DIR", str(tmp_path / "pip-cache"))

    target_alias = "linux-x64" if sys.platform == "win32" else "windows-x64"
    want_plat = "linux" if target_alias == "linux-x64" else "win32"
    skip_plat = "win32" if target_alias == "linux-x64" else "linux"
    target = TargetSpec.resolve(target_alias)

    repo = tmp_path / "repo"
    _write_test_wheel(repo, "shared", "1.0.0")
    _write_test_wheel(repo, "shared", "2.0.0")
    _write_test_wheel(repo, "midpkg", "1.0.0", requires=("shared<2.0", f"skipdep; sys_platform == '{skip_plat}'"))
    _write_test_wheel(repo, "skipdep", "1.0.0")
    _write_test_wheel(repo, "featdep", "1.0.0")
    app_whl, _ = _write_test_wheel(
        tmp_path / "app",
        "myapp",
        extras=("feat", "all"),
        requires=(
            "shared>=1.0",
            f"midpkg>=1.0; sys_platform == '{want_plat}'",
            "featdep>=1.0; extra == 'feat'",
            "myapp[feat,all]; extra == 'all'",
        ),
    )

    cache_dir = tmp_path / "cache"
    dl_spec = PackConfig(
        name="myapp",
        module="myapp",
        wheel=app_whl,
        extras=("all",),
        wheels_dir=(repo,),
        no_pypi=True,
        installer="pip",
        cache_dir=cache_dir,
    )
    DistributionStager.download_dependencies(target, dl_spec)

    sp = tmp_path / "sp"
    sp.mkdir()
    offline_spec = PackConfig(
        name="myapp", module="myapp", wheel=app_whl, extras=("all",), offline=True, installer="pip", cache_dir=cache_dir
    )
    install_dependencies(sp, target, offline_spec)
    assert (sp / "myapp.py").is_file()
    assert (sp / "midpkg.py").is_file()
    assert (sp / "featdep.py").is_file()
    assert (sp / "shared.py").read_text(encoding="utf-8") == "VERSION = '1.0.0'\n"
    assert not (sp / "skipdep.py").exists()


def test_poetry_real_error_does_not_fall_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text('[tool.poetry]\nname = "app"\npackage-mode = false\n', encoding="utf-8")
    (proj / "poetry.lock").write_text(
        '[[package]]\nname = "gamma"\nversion = "3.0.0"\ngroups = ["main"]\noptional = false\n'
        'files = [{ file = "g.whl", hash = "sha256:ccc" }]\n',
        encoding="utf-8",
    )

    def _fail_poetry(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="pyproject.toml changed significantly since lock.")

    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr(
        "vacpack.distro.shutil.which", lambda name: f"/usr/bin/{name}" if name in {"pip", "poetry"} else None
    )
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fail_poetry)
    with pytest.raises(VacpackError, match=r"poetry command failed.*changed significantly"):
        DistributionStager.download_dependencies(
            TargetSpec.resolve("windows-x64"),
            PackConfig(name="app", module="app", project=proj, cache_dir=tmp_path / "cache"),
        )


@pytest.mark.parametrize(
    ("lock_name", "content", "match"),
    [
        (
            "pylock.toml",
            (
                'lock-version = "1.0"\n[[packages]]\nname = "gitdep"\n'
                'vcs = { type = "git", url = "https://example.invalid/gitdep.git", commit-id = "abc" }\n'
            ),
            "Unsupported VCS dependency 'gitdep'",
        ),
        (
            "uv.lock",
            (
                "version = 1\n"
                '[[package]]\nname = "app"\nversion = "0.1.0"\nsource = { editable = "." }\n'
                'dependencies = [{ name = "gitdep" }]\n'
                '[[package]]\nname = "gitdep"\nversion = "0.1.0"\n'
                'source = { git = "https://example.invalid/gitdep.git?rev=abc" }\n'
            ),
            "Unsupported local or VCS dependency 'gitdep'",
        ),
    ],
)
def test_lockfile_readers_reject_vcs_dependencies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lock_name: str, content: str, match: str
) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text('[project]\nname = "app"\n[tool.uv]\npackage = false\n', encoding="utf-8")
    (proj / lock_name).write_text(content, encoding="utf-8")
    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/pip" if name == "pip" else None)
    with pytest.raises(VacpackError, match=match):
        DistributionStager.download_dependencies(
            TargetSpec.resolve("windows-x64"),
            PackConfig(name="app", module="app", project=proj, cache_dir=tmp_path / "cache"),
        )


def test_pip_cross_walker_reports_conflict_without_backtracking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not _has_real_pip():
        pytest.skip("pip is required")
    monkeypatch.setenv("PIP_CACHE_DIR", str(tmp_path / "pip-cache"))

    target_alias = "linux-x64" if sys.platform == "win32" else "windows-x64"
    repo = tmp_path / "repo"
    _write_test_wheel(repo, "shared", "1.0.0")
    _write_test_wheel(repo, "shared", "2.0.0")
    _write_test_wheel(repo, "left", "1.0.0", requires=("shared>=2.0",))
    _write_test_wheel(repo, "right", "1.0.0", requires=("shared<2.0",))
    app_whl, _ = _write_test_wheel(tmp_path / "app", "myapp", requires=("left>=1.0", "right>=1.0"))

    spec = PackConfig(
        name="myapp",
        module="myapp",
        wheel=app_whl,
        wheels_dir=(repo,),
        no_pypi=True,
        installer="pip",
        cache_dir=tmp_path / "cache",
    )
    with pytest.raises(VacpackError, match="without full backtracking"):
        DistributionStager.download_dependencies(TargetSpec.resolve(target_alias), spec)


def test_pip_unlocked_requirements_forwards_options_and_rejects_cross_include(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded: list[list[str]] = []
    captured_opts: list[str] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        if "-r" in cmd:
            captured_opts.append(Path(cmd[cmd.index("-r") + 1]).read_text(encoding="utf-8"))
        if "--dest" in cmd:
            _write_test_wheel(Path(cmd[cmd.index("--dest") + 1]), "alpha", "1.0.0")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "x86_64-unknown-linux-gnu")
    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/pip" if name == "pip" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)

    req_dir = tmp_path / "reqs"
    req_dir.mkdir()
    req = req_dir / "requirements.txt"
    req.write_text("--index-url=https://idx.example/simple\n-f ./local-wheels\nalpha>=1.0\n", encoding="utf-8")
    spec = PackConfig(name="demo", module="demo", requirements=req, installer="pip", cache_dir=tmp_path / "cache")
    DistributionStager.download_dependencies(TargetSpec.resolve("windows-x64"), spec)
    assert "https://idx.example/simple" in captured_opts[0]
    assert str((req_dir / "local-wheels").resolve()) in captured_opts[0]
    assert "https://idx.example/simple" not in recorded[0]

    recorded.clear()
    captured_opts.clear()
    DistributionStager.download_dependencies(TargetSpec.resolve("windows-x64"), spec.with_overrides(offline=True))
    assert "https://idx.example/simple" not in captured_opts[0]
    assert str((req_dir / "local-wheels").resolve()) in captured_opts[0]

    inc_req = req_dir / "nested.txt"
    inc_req.write_text("-r base.txt\n", encoding="utf-8")
    with pytest.raises(VacpackError, match=r"Unsupported option '-r base\.txt'"):
        DistributionStager.download_dependencies(
            TargetSpec.resolve("windows-x64"), spec.with_overrides(requirements=inc_req)
        )


def test_builder_cache_alignment_and_relative_wheels_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[list[str]] = []
    captured_reqs: list[str] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        if "-r" in cmd and "download" in cmd:
            captured_reqs.append(Path(cmd[cmd.index("-r") + 1]).read_text(encoding="utf-8"))
        if cmd[:2] == ["/usr/bin/uv", "build"]:
            _write_test_wheel(Path(cmd[cmd.index("--out-dir") + 1]), "demo", "1.0.0")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "x86_64-unknown-linux-gnu")
    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr(
        "vacpack.distro.shutil.which", lambda name: f"/usr/bin/{name}" if name in {"uv", "pip", "hatch"} else None
    )
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n[project]\nname = "demo"\n',
        encoding="utf-8",
    )
    (proj / "requirements.lock").write_text("dep==1.0.0 --hash=sha256:aaa\n-e .\n", encoding="utf-8")

    caller = tmp_path / "caller"
    (caller / "rel-wheels").mkdir(parents=True)
    monkeypatch.chdir(caller)

    DistributionStager.download_dependencies(
        TargetSpec.resolve("macos-arm64"),
        PackConfig(
            name="demo",
            module="demo",
            project=proj,
            installer="pip",
            min_macos_version=(15, 0),
            wheels_dir=(Path("rel-wheels"),),
            cache_dir=tmp_path / "c1",
        ),
    )
    assert all(cmd[0] == "/usr/bin/pip" for cmd in recorded)
    assert str((caller / "rel-wheels").resolve()) in recorded[0]
    assert "rel-wheels" not in recorded[0]
    assert captured_reqs[0].strip() == "dep==1.0.0 --hash=sha256:aaa"

    recorded.clear()
    DistributionStager.download_dependencies(
        TargetSpec.resolve("macos-arm64"),
        PackConfig(
            name="demo", module="demo", project=proj, min_macos_version=(15, 0), builder="uv", cache_dir=tmp_path / "c2"
        ),
    )
    assert recorded[0][:2] == ["/usr/bin/uv", "build"]

    recorded.clear()
    DistributionStager.download_dependencies(
        TargetSpec.resolve("linux-x64"), PackConfig(name="demo", module="demo", project=proj, cache_dir=tmp_path / "c3")
    )
    assert recorded[0][:2] == ["/usr/bin/uv", "build"]


def test_lockfile_edge_cases_workspace_exclude_and_unc_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[str] = []
    recorded: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        if "-r" in cmd and "download" in cmd:
            captured.append(Path(cmd[cmd.index("-r") + 1]).read_text(encoding="utf-8"))
        if cmd[0].endswith("pipenv"):
            return subprocess.CompletedProcess(cmd, 0, stdout="dep==1.0.0 --hash=sha256:aaa\n", stderr="")
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="pip 26.3 from /x (python 3.11)\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "x86_64-unknown-linux-gnu")
    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr(
        "vacpack.distro.shutil.which", lambda name: f"/usr/bin/{name}" if name in {"pip", "poetry", "pipenv"} else None
    )
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)
    win = TargetSpec.resolve("windows-x64")

    ws = tmp_path / "ws"
    sub = ws / "packages" / "excluded"
    sub.mkdir(parents=True)
    (ws / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (ws / "pyproject.toml").write_text(
        '[tool.uv.workspace]\nmembers = ["packages/*"]\nexclude = ["packages/excluded"]\n', encoding="utf-8"
    )
    (sub / "pylock.toml").write_text('lock-version = "1.0"\n', encoding="utf-8")
    assert DistributionStager.detect_lockfile(sub) == (sub / "pylock.toml").resolve()

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text(
        '[project]\nname = "app"\ndependencies = ["core>=1"]\n'
        '[project.optional-dependencies]\npg = ["pgmod"]\n[tool.uv]\npackage = false\n',
        encoding="utf-8",
    )
    pylock = proj / "pylock.toml"
    pylock.write_text(
        'lock-version = "1.0"\nextras = []\n'
        '[[packages]]\nname = "direct"\nversion = "1.0.0"\n'
        'archive = { url = "https://example.invalid/direct-1.0.0-py3-none-any.whl", hashes = { sha256 = "111" } }\n',
        encoding="utf-8",
    )
    with pytest.raises(VacpackError, match="Unknown extra 'pg'"):
        DistributionStager.download_dependencies(
            win, PackConfig(name="app", module="app", project=proj, lockfile=pylock, extras=("pg",))
        )
    DistributionStager.download_dependencies(
        win, PackConfig(name="app", module="app", project=proj, lockfile=pylock, cache_dir=tmp_path / "c1")
    )
    assert captured[-1].strip() == "direct @ https://example.invalid/direct-1.0.0-py3-none-any.whl --hash=sha256:111"
    with pytest.raises(VacpackError, match="direct URL dependency"):
        DistributionStager.download_dependencies(
            win, PackConfig(name="app", module="app", project=proj, lockfile=pylock, offline=True)
        )

    other = tmp_path / "other"
    other.mkdir()
    ext_pf = other / "Pipfile.lock"
    ext_pf.write_text(
        json.dumps({
            "_meta": {},
            "default": {
                "selfpkg": {"editable": True, "path": "."},
                "app": {"version": "==0.1.0", "hashes": ["sha256:000"]},
                "ok": {"version": "==1.0.0", "editable": False, "hashes": ["sha256:111"]},
            },
        }),
        encoding="utf-8",
    )
    DistributionStager.download_dependencies(
        win, PackConfig(name="app", module="app", project=proj, lockfile=ext_pf, cache_dir=tmp_path / "c2")
    )
    assert captured[-1].strip() == "ok==1.0.0 --hash=sha256:111"
    assert not any(cmd[0].endswith("pipenv") for cmd in recorded)

    (proj / "Pipfile.lock").write_text("{}\n", encoding="utf-8")
    DistributionStager.download_dependencies(
        win,
        PackConfig(
            name="app",
            module="app",
            project=proj,
            lockfile=proj / "Pipfile.lock",
            groups=("my_ops",),
            cache_dir=tmp_path / "c3",
        ),
    )
    pipenv_cmd = next(cmd for cmd in recorded if cmd[0].endswith("pipenv"))
    assert "default,my_ops" in pipenv_cmd

    pdm_lock = other / "pdm.lock"
    pdm_lock.write_text(
        '[[package]]\nname = "self"\nversion = "0.1.0"\ngroups = ["default"]\neditable = true\npath = "."\n'
        '[[package]]\nname = "ok"\nversion = "1.0.0"\ngroups = ["default"]\neditable = false\n'
        'files = [{ file = "ok.whl", hash = "sha256:222" }]\n',
        encoding="utf-8",
    )
    DistributionStager.download_dependencies(
        win, PackConfig(name="app", module="app", project=proj, lockfile=pdm_lock, cache_dir=tmp_path / "c4")
    )
    assert captured[-1].strip() == "ok==1.0.0 --hash=sha256:222"

    with pytest.raises(VacpackError, match="allow_source=True with pip requires"):
        DistributionStager.download_dependencies(
            TargetSpec.resolve("linux-x64"),
            PackConfig(name="app", module="app", packages=("core",), allow_source=True, installer="pip"),
        )


@pytest.mark.parametrize(
    ("bad_url", "expected"),
    [
        ("file:////server/share/x.tar.gz", "Unsupported UNC path"),
        ("file:///%2fserver/share/x.tar.gz", "Unsupported UNC path"),
        ("file:%2f%2fserver/share/x.tar.gz", "Unsupported UNC path"),
        ("file://example.invalid/x.tar.gz", "Unsupported remote host"),
    ],
)
def test_download_verified_rejects_remote_and_unc_file_urls(tmp_path: Path, bad_url: str, expected: str) -> None:
    dest = tmp_path / "nested" / "x.tar.gz"
    with pytest.raises(VacpackError, match=expected):
        ArchiveExtractor.download_verified(bad_url, dest, "0" * 64)
    assert not dest.parent.exists()


def test_download_verified_accepts_file_localhost(tmp_path: Path) -> None:
    src = tmp_path / "src.bin"
    src.write_bytes(b"hello-local")
    digest = hashlib.sha256(b"hello-local").hexdigest()
    url = src.as_uri().replace("file:///", "file://localhost/", 1)
    dest = tmp_path / "out" / "src.bin"
    assert ArchiveExtractor.download_verified(url, dest, digest) == dest.resolve()
    assert dest.read_bytes() == b"hello-local"


def test_corrupt_wheel_raises_vacpack_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bad = tmp_path / "demo-1.0.0-py3-none-any.whl"
    bad.write_bytes(b"PK\x03\x04")
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    with pytest.raises(VacpackError, match="Failed to read metadata from wheel"):
        install_dependencies(
            tmp_path / "sp", TargetSpec.resolve("linux-x64"), PackConfig(name="demo", module="demo", wheel=bad)
        )


@pytest.mark.parametrize("builder", ["pdm", "poetry", "hatch", "build"])
@pytest.mark.parametrize("flag", ["offline", "no_pypi"])
def test_explicit_non_uv_pip_builder_rejected_offline_or_no_pypi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, builder: BuilderMode, flag: str
) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: f"/usr/bin/{name}")
    spec = PackConfig(
        name="demo",
        module="demo",
        project=proj,
        builder=builder,
        offline=(flag == "offline"),
        no_pypi=(flag == "no_pypi"),
    )
    with pytest.raises(VacpackError, match="does not support --offline or --no-pypi"):
        DistributionStager.download_dependencies(TargetSpec.resolve("linux-x64"), spec)


def test_uv_requirements_lockfile_and_external_uv_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    uv_lock_text = (
        "version = 1\n"
        '[[package]]\nname = "app"\nversion = "0.1.0"\nsource = { editable = "." }\n'
        'dependencies = [{ name = "dep" }]\n'
        '[[package]]\nname = "dep"\nversion = "1.0.0"\nsource = { registry = "https://pypi.org/simple" }\n'
        'wheels = [{ url = "https://example.invalid/dep-1.0.0-py3-none-any.whl", hash = "sha256:aaa" }]\n'
    )
    other = tmp_path / "other"
    other.mkdir()
    ext_lock = other / "uv.lock"
    ext_lock.write_text(uv_lock_text, encoding="utf-8")

    recorded: list[list[str]] = []
    seen_req: list[tuple[str, str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        if "-r" in cmd:
            req_path = Path(cmd[cmd.index("-r") + 1])
            seen_req.append((str(req_path), req_path.read_text(encoding="utf-8")))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)

    DistributionStager.download_dependencies(
        TargetSpec.resolve("linux-x64"), PackConfig(name="app", module="app", requirements=ext_lock)
    )
    assert not any(cmd[1] == "export" for cmd in recorded)
    assert seen_req[0][0] != str(ext_lock.resolve())
    assert seen_req[0][1].strip() == "dep==1.0.0 --hash=sha256:aaa"


def test_uv_workspace_glob_is_segment_scoped(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    direct = ws / "packages" / "app"
    nested = direct / "examples" / "demo"
    excl_sub = ws / "packages" / "excluded" / "sub"
    for folder in (direct, nested, excl_sub):
        folder.mkdir(parents=True)
    (ws / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (ws / "pyproject.toml").write_text(
        '[tool.uv.workspace]\nmembers = ["packages/*"]\nexclude = ["packages/excluded"]\n', encoding="utf-8"
    )
    (nested / "requirements.txt").write_text("x==1\n", encoding="utf-8")
    (excl_sub / "requirements.txt").write_text("y==1\n", encoding="utf-8")
    assert DistributionStager.detect_lockfile(direct) == (ws / "uv.lock").resolve()
    assert DistributionStager.detect_lockfile(nested) == (nested / "requirements.txt").resolve()

    (ws / "pyproject.toml").write_text(
        '[tool.uv.workspace]\nmembers = ["packages/**"]\nexclude = ["packages/excluded"]\n', encoding="utf-8"
    )
    assert DistributionStager.detect_lockfile(nested) == (ws / "uv.lock").resolve()
    assert DistributionStager.detect_lockfile(excl_sub) == (excl_sub / "requirements.txt").resolve()


@pytest.mark.parametrize(
    "bad_line", ["--target /tmp/other", "--pre --dest /tmp/other", "--python /bin/py", "-rbase.txt", "-cbase.txt"]
)
def test_pip_requirements_rejects_disallowed_and_attached_include_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_line: str
) -> None:
    req = tmp_path / "requirements.txt"
    req.write_text(f"{bad_line}\nalpha>=1.0\n", encoding="utf-8")
    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "x86_64-unknown-linux-gnu")
    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/pip" if name == "pip" else None)
    with pytest.raises(VacpackError, match="Unsupported option"):
        DistributionStager.download_dependencies(
            TargetSpec.resolve("windows-x64"), PackConfig(name="demo", module="demo", requirements=req, installer="pip")
        )


def test_pip_locked_strips_remote_find_links_on_local_install_and_attached_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    req = tmp_path / "requirements.lock"
    req.write_text(
        "-ihttps://idx.example/simple\n-fhttps://links.example/whls\ndep==1.0.0 --hash=sha256:aaa\n", encoding="utf-8"
    )
    seen: dict[str, str] = {}

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if "-r" in cmd:
            seen[cmd[1]] = Path(cmd[cmd.index("-r") + 1]).read_text(encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "x86_64-unknown-linux-gnu")
    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/pip" if name == "pip" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)
    install_dependencies(
        tmp_path / "sp",
        TargetSpec.resolve("windows-x64"),
        PackConfig(name="demo", module="demo", lockfile=req, installer="pip", cache_dir=tmp_path / "c"),
    )
    assert "https://idx.example/simple" in seen["download"]
    assert "https://links.example/whls" in seen["download"]
    assert "https://idx.example/simple" not in seen["install"]
    assert "https://links.example/whls" not in seen["install"]


@pytest.mark.parametrize(
    "line",
    [
        "pkg@https://example.invalid/pkg-1.0-py3-none-any.whl",
        "https://example.invalid/pkg-1.0-py3-none-any.whl",
        "git+https://user:secret-tok@example.invalid/repo.git",
        "-e git+https://example.invalid/repo.git",
        "-egit+https://example.invalid/repo.git",
        "--editable=https://example.invalid/pkg-1.0-py3-none-any.whl",
        "-r https://example.invalid/base.txt",
        "-chttps://user:secret-tok@example.invalid/c.txt",
    ],
)
def test_pip_offline_rejects_remote_direct_and_include_urls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str
) -> None:
    req = tmp_path / "requirements.lock"
    req.write_text(f"{line}\n", encoding="utf-8")

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="pip 26.3 from /x (python 3.12)\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "x86_64-unknown-linux-gnu")
    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/pip" if name == "pip" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)
    with pytest.raises(VacpackError, match="offline mode") as exc_info:
        DistributionStager.download_dependencies(
            TargetSpec.resolve("linux-x64"),
            PackConfig(
                name="demo",
                module="demo",
                lockfile=req,
                python=PythonConfig(version="3.12"),
                installer="pip",
                offline=True,
            ),
        )
    assert "secret-tok" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("target_py", "tag_line", "should_match"),
    [
        ("3.14", "  cp314-cp314t-linux_x86_64\n", False),
        ("3.14t", "  cp314-cp314t-linux_x86_64\n", True),
        ("3.14", "  cp314-cp314-linux_x86_64\n", True),
        ("3.14t", "  cp314-cp314-linux_x86_64\n", False),
    ],
)
def test_external_pip_freethreaded_abi_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target_py: str, tag_line: str, *, should_match: bool
) -> None:
    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="pip 26.3 from /x (python 3.14)\n", stderr="")
        if "debug" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=f"Compatible tags:\n{tag_line}", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "x86_64-unknown-linux-gnu")
    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/pip" if name == "pip" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)
    spec = PackConfig(
        name="demo",
        module="demo",
        packages=("core",),
        python=PythonConfig(version=target_py),
        allow_source=True,
        installer="pip",
        cache_dir=tmp_path / "c",
    )
    if should_match:
        DistributionStager.download_dependencies(TargetSpec.resolve("linux-x64"), spec)
    else:
        with pytest.raises(VacpackError, match="allow_source=True with pip requires"):
            DistributionStager.download_dependencies(TargetSpec.resolve("linux-x64"), spec)


@pytest.mark.parametrize("mode", ["fail", "timeout"])
def test_tool_errors_redact_index_url_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if mode == "timeout":
            raise subprocess.TimeoutExpired(cmd, timeout=600)
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")

    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)
    spec = PackConfig(
        name="demo",
        module="demo",
        packages=("core",),
        index_url="https://alice:super-secret@index.example/simple",
        cache_dir=tmp_path / "c",
    )
    with pytest.raises(VacpackError, match=r"https://\*\*\*@index\.example/simple") as exc_info:
        DistributionStager.download_dependencies(TargetSpec.resolve("linux-x64"), spec)
    assert "super-secret" not in str(exc_info.value)
    assert "alice" not in str(exc_info.value)
    assert exc_info.value.__cause__ is None
    assert exc_info.value.__context__ is None


def test_pip_cross_walker_checks_direct_url_version_and_no_pypi_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        if "--dest" in cmd:
            _write_test_wheel(Path(cmd[cmd.index("--dest") + 1]), "alpha", "1.0.0")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.distro.TargetSpec.detect_host", lambda: "x86_64-unknown-linux-gnu")
    monkeypatch.setattr("vacpack.distro.DistributionStager._has_module", lambda _name: False)
    monkeypatch.setattr("vacpack.distro.shutil.which", lambda name: "/usr/bin/pip" if name == "pip" else None)
    monkeypatch.setattr("vacpack.distro.subprocess.run", _fake_run)

    cache_dir = tmp_path / "c"
    win = TargetSpec.resolve("windows-x64")
    wheel_cache = cache_dir / "wheels" / f"{win.target_triple}-py3.13"
    wheel_cache.mkdir(parents=True)
    DistributionStager.download_dependencies(
        win,
        PackConfig(
            name="demo", module="demo", packages=("alpha>=1.0",), installer="pip", no_pypi=True, cache_dir=cache_dir
        ),
    )
    assert str(wheel_cache.resolve()) in recorded[0]

    with pytest.raises(VacpackError, match=r"does not satisfy 'alpha>=2\.0'"):
        DistributionStager.download_dependencies(
            win,
            PackConfig(
                name="demo",
                module="demo",
                packages=("alpha @ https://example.invalid/alpha-1.0.0-py3-none-any.whl", "alpha>=2.0"),
                installer="pip",
                cache_dir=tmp_path / "c2",
            ),
        )
