"""Unit tests for base Python distribution staging, confined extraction, and uv installation."""

import hashlib
import io
import shutil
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
