"""Unit tests for base Python distribution staging, confined extraction, and uv installation."""

import hashlib
import io
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path, PureWindowsPath
from types import ModuleType

import pytest

from tests.conftest import build_synthetic_elf64_dynamic
from vacpack.config import PackConfig, PruneMode, PythonConfig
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
    assert recorded[0][recorded[0].index("--python") + 1] == str(fake_py)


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


@pytest.mark.parametrize("mode", ["none", "standard", "minimal"])
def test_prune_python_posix_modes_and_vacpack_launchers(tmp_path: Path, mode: PruneMode) -> None:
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

    if mode != "none":
        DistributionStager.prune_preinstalled_pip(py_root, sp, target)
    DistributionStager.prune_python(py_root, sp, target, mode=mode)

    keep_std = mode == "none"
    keep_min = mode in {"none", "standard"}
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
