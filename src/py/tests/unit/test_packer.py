"""Unit tests for Packer orchestration, plugin lifecycle order, guardrails, and outputs."""

import hashlib
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import build_synthetic_elf64_dynamic, build_synthetic_elf64_verneed
from tests.unit.test_compat import _build_synthetic_macho64
from tests.unit.test_macho import _build_minimal_macho64_launcher
from tests.unit.test_pe import _build_pe64_with_trailer
from vacpack.__metadata__ import __version__
from vacpack.bundler import OnefileBundler
from vacpack.config import (
    DownloadResult,
    PackConfig,
    PackResult,
    PythonConfig,
    RuntimeConfig,
    SignConfig,
    TargetOverride,
)
from vacpack.distro import ArchiveExtractor, DependencyRunResult
from vacpack.exceptions import VacpackError
from vacpack.macho import MachOBinary, is_fat_macho
from vacpack.packer import Packer, download, pack
from vacpack.plugins import BaseVacpackPlugin, PackContext
from vacpack.signing import SignatureReport
from vacpack.targets import TargetSpec
from vacpack.trailer import verify_onefile_trailer


class _RecordingPlugin(BaseVacpackPlugin):
    name = "recorder"

    def __init__(self, events: list[str]) -> None:
        self.events = events

    def configure(self, spec: PackConfig) -> PackConfig:
        self.events.append("configure")
        return spec

    def before_stage(self, ctx: PackContext) -> None:
        self.events.append("before_stage")
        (ctx.staging_dir / "marker.txt").write_text("before", encoding="utf-8")

    def after_stage(self, ctx: PackContext) -> None:
        self.events.append("after_stage")
        (ctx.staging_dir / "extra.txt").write_text("after", encoding="utf-8")

    def after_pack(self, ctx: PackContext, result: PackResult) -> None:
        _ = ctx
        self.events.append(f"after_pack:{result.name}")


def test_packer_runs_plugin_lifecycle_and_emits_dir_archive_onefile(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")

    launcher = tmp_path / "fake-launcher"
    launcher.write_bytes(b"\x7fELF" + b"\x00" * 64)

    events: list[str] = []
    plugin = _RecordingPlugin(events)
    spec = PackConfig(
        name="demo",
        entry_point="demo.cli:main",
        target="linux-x64",
        bundle_dir=staging,
        custom_launcher=launcher,
        directory=tmp_path / "out" / "standalone",
        archive=tmp_path / "out" / "demo.tar.gz",
        output=tmp_path / "out" / "demo",
        discover_plugins=False,
    )

    result = pack(spec, plugins=[plugin])
    assert events == ["configure", "before_stage", "after_stage", "after_pack:demo"]
    assert result.directory_path is not None
    assert (result.directory_path / "extra.txt").is_file()
    assert not (staging / "marker.txt").exists()
    assert not (staging / "extra.txt").exists()
    assert result.archive_path is not None
    assert result.archive_path.is_file()
    archive_sidecar = result.archive_path.with_name(f"{result.archive_path.name}.sha256")
    assert archive_sidecar.read_text(encoding="utf-8") == f"{result.archive_sha256}  {result.archive_path.name}\n"
    assert result.output_path is not None
    assert result.output_path.is_file()
    assert result.warnings == ()
    info = verify_onefile_trailer(result.output_path)
    assert info.config.app_name == "demo"
    assert info.config.entry_point == "demo.cli:main"
    assert info.sha256 == result.archive_sha256


def test_packer_honors_max_glibc_overrides_and_rejects_symlink_dir_output(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    (staging / "ext.so").write_bytes(build_synthetic_elf64_verneed(["GLIBC_2.17", "GLIBC_2.34"]))

    launcher = tmp_path / "fake-launcher"
    launcher.write_bytes(b"\x7fELF" + b"\x00" * 64)

    default_spec = PackConfig(
        name="demo",
        module="demo.cli",
        target="linux-x64",
        bundle_dir=staging,
        custom_launcher=launcher,
        output=tmp_path / "out" / "demo-default",
        discover_plugins=False,
    )
    with pytest.raises(VacpackError, match=r"GLIBC 2\.34"):
        pack(default_spec)

    top_level_override = default_spec.with_overrides(max_glibc=(2, 34), output=tmp_path / "out" / "demo-top")
    assert pack(top_level_override).output_path is not None

    per_target_override = default_spec.with_overrides(
        target_overrides=(("x86_64-unknown-linux-gnu", TargetOverride(max_glibc=(2, 34))),),
        output=tmp_path / "out" / "demo-per-target",
    )
    assert pack(per_target_override).output_path is not None

    real_target = tmp_path / "real-out"
    real_target.mkdir()
    symlink_dest = tmp_path / "link-out"
    symlink_dest.symlink_to(real_target)
    symlink_spec = top_level_override.with_overrides(directory=symlink_dest)
    with pytest.raises(VacpackError, match="symlink directory"):
        pack(symlink_spec)


def test_packer_guardrails_and_warnings(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    (staging / "python" / "python.exe").write_bytes(b"MZfake")
    launcher = tmp_path / "fake-launcher"
    launcher.write_bytes(b"\x7fELF" + b"\x00" * 64)

    with pytest.raises(VacpackError, match=r"Configured script 'missing\.py'"):
        pack(
            PackConfig(
                name="demo",
                script="missing.py",
                target="linux-x64",
                bundle_dir=staging,
                custom_launcher=launcher,
                output=tmp_path / "demo",
                discover_plugins=False,
            )
        )

    with pytest.raises(VacpackError, match="Configured command 'bin/missing'"):
        pack(
            PackConfig(
                name="demo",
                command="bin/missing",
                target="linux-x64",
                bundle_dir=staging,
                custom_launcher=launcher,
                output=tmp_path / "demo",
                discover_plugins=False,
            )
        )

    skip_res = pack(
        PackConfig(
            name="demo",
            module="demo.cli",
            target="linux-x64",
            bundle_dir=staging,
            custom_launcher=launcher,
            output=tmp_path / "demo-skip",
            verify_compat=False,
            discover_plugins=False,
        )
    )
    assert any("Compatibility checks were skipped" in w for w in skip_res.warnings)

    win_res = pack(
        PackConfig(
            name="demo",
            module="demo.cli",
            target="windows-x64",
            bundle_dir=staging,
            custom_launcher=launcher,
            output=tmp_path / "demo-no-exe",
            verify_compat=False,
            sign=SignConfig(mode="none"),
            discover_plugins=False,
        )
    )
    assert any("does not end with '.exe'" in w for w in win_res.warnings)

    mac_launcher = tmp_path / "mac-launcher"
    mac_launcher.write_bytes(_build_minimal_macho64_launcher())
    mac_res = pack(
        PackConfig(
            name="demo",
            module="demo.cli",
            target="darwin-arm64",
            bundle_dir=staging,
            custom_launcher=mac_launcher,
            output=tmp_path / "demo-mac",
            verify_compat=False,
            sign=SignConfig(mode="none"),
            discover_plugins=False,
        )
    )
    assert mac_res.output_path is not None
    assert mac_res.signed is False
    assert MachOBinary.has_code_signature(mac_res.output_path) is False

    missing_spec = PackConfig(
        name="demo",
        module="demo.cli",
        target="linux-x64",
        bundle_dir=tmp_path / "does-not-exist",
        custom_launcher=launcher,
        output=tmp_path / "demo-missing",
        discover_plugins=False,
    )
    with pytest.raises(VacpackError, match="Staging directory not found"):
        pack(missing_spec, plugins=[_RecordingPlugin([])])

    file_bundle = tmp_path / "not-a-dir"
    file_bundle.write_text("file", encoding="utf-8")
    with pytest.raises(VacpackError, match="Staging directory not found"):
        pack(missing_spec.with_overrides(bundle_dir=file_bundle), plugins=[_RecordingPlugin([])])


class _AppStagingPlugin(BaseVacpackPlugin):
    name = "app-stager"

    def after_stage(self, ctx: PackContext) -> None:
        app_dir = ctx.staging_dir / "app"
        app_dir.mkdir(parents=True, exist_ok=True)
        (app_dir / "hello.py").write_text("VALUE = 42\n", encoding="utf-8")


def test_packer_compiles_bytecode_after_plugin_after_stage(tmp_path: Path) -> None:
    target = TargetSpec.resolve()
    staging = tmp_path / "staging"
    py_exe = staging / target.python_relpath
    py_exe.parent.mkdir(parents=True, exist_ok=True)
    py_exe.symlink_to(sys.executable)

    out_dir = tmp_path / "out_dir"
    spec = PackConfig(
        name="demo",
        module="app.hello",
        target=target,
        bundle_dir=staging,
        directory=out_dir,
        compile_bytecode="checked-hash",
        verify_compat=False,
        sign=SignConfig(mode="none"),
        discover_plugins=False,
    )
    result = pack(spec, plugins=[_AppStagingPlugin()])
    assert result.directory_path is not None
    tag = sys.implementation.cache_tag
    pyc = result.directory_path / "app" / "__pycache__" / f"hello.{tag}.pyc"
    assert pyc.is_file()
    assert b"vacpack-" not in pyc.read_bytes()
    assert b"app/hello.py" in pyc.read_bytes() or b"app\\hello.py" in pyc.read_bytes()


def test_packer_does_not_mutate_bundle_dir_when_compiling_bytecode_or_pruning(tmp_path: Path) -> None:
    target = TargetSpec.resolve()
    staging = tmp_path / "staging"
    py_exe = staging / target.python_relpath
    py_exe.parent.mkdir(parents=True, exist_ok=True)
    py_exe.symlink_to(sys.executable)
    (staging / "python" / "include").mkdir(parents=True)
    (staging / "python" / "include" / "Python.h").write_text("/* keep */\n", encoding="utf-8")
    (staging / "app").mkdir()
    (staging / "app" / "mod.py").write_text("VALUE = 1\n", encoding="utf-8")

    out_dir = tmp_path / "out"
    result = pack(
        PackConfig(
            name="demo",
            module="app.mod",
            target=target,
            bundle_dir=staging,
            python=PythonConfig(size="minimal"),
            directory=out_dir,
            compile_bytecode="checked-hash",
            verify_compat=False,
            sign=SignConfig(mode="none"),
            discover_plugins=False,
        )
    )
    assert result.directory_path is not None
    assert not (staging / "app" / "__pycache__").exists()
    assert (result.directory_path / "app" / "__pycache__").is_dir()
    assert (result.directory_path / "python" / "include" / "Python.h").is_file()


def test_packer_prunes_preinstalled_pip_before_install_and_keeps_reinstalled_pip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    py_dist = tmp_path / "py-dist"
    (py_dist / "bin").mkdir(parents=True)
    (py_dist / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    sp_src = py_dist / "lib" / "python3.13" / "site-packages"
    (sp_src / "pip").mkdir(parents=True)
    (sp_src / "pip" / "__init__.py").write_text("OLD = True\n", encoding="utf-8")
    (py_dist / "include").mkdir()
    (py_dist / "include" / "Python.h").write_text("header\n", encoding="utf-8")

    saw_old_pip: list[bool] = []
    saw_headers: list[bool] = []

    def _fake_install(site_packages: Path, *_args: object, **_kwargs: object) -> None:
        saw_old_pip.append((site_packages / "pip").exists())
        saw_headers.append((site_packages.parents[2] / "include" / "Python.h").is_file())
        (site_packages / "pip").mkdir(parents=True)
        (site_packages / "pip" / "__init__.py").write_text("NEW = True\n", encoding="utf-8")
        (site_packages / "demo.py").write_text("if __name__ == '__main__': pass\n", encoding="utf-8")

    monkeypatch.setattr("vacpack.packer.DistributionStager.install_dependencies", _fake_install)
    out_dir = tmp_path / "out"
    pack(
        PackConfig(
            name="demo",
            module="demo",
            target="linux-x64",
            python=PythonConfig(version="3.13", path=py_dist, size="standard"),
            packages=("pip",),
            directory=out_dir,
            verify_compat=False,
            discover_plugins=False,
        )
    )
    assert saw_old_pip == [False]
    assert saw_headers == [True]
    assert (out_dir / "python" / "lib" / "python3.13" / "site-packages" / "pip" / "__init__.py").read_text(
        encoding="utf-8"
    ) == "NEW = True\n"
    assert not (out_dir / "python" / "include").exists()


def test_packer_minimal_prune_keeps_libpython_for_plugin_embedder(tmp_path: Path) -> None:
    py_dist = tmp_path / "py-dist"
    (py_dist / "bin").mkdir(parents=True)
    (py_dist / "bin" / "python3").write_bytes(build_synthetic_elf64_dynamic(["libc.so.6"]))
    (py_dist / "lib" / "python3.13" / "site-packages").mkdir(parents=True)
    (py_dist / "lib" / "libpython3.13.so.1.0").write_bytes(build_synthetic_elf64_dynamic(["libc.so.6"]))

    class _EmbedderPlugin(BaseVacpackPlugin):
        name = "embedder"

        def after_stage(self, ctx: PackContext) -> None:
            bin_dir = ctx.staging_dir / "bin"
            bin_dir.mkdir(parents=True, exist_ok=True)
            (bin_dir / "host").write_bytes(build_synthetic_elf64_dynamic(["libpython3.13.so.1.0"]))

    out_dir = tmp_path / "out"
    pack(
        PackConfig(
            name="demo",
            command="bin/host",
            target="linux-x64",
            python=PythonConfig(version="3.13", path=py_dist, size="minimal"),
            directory=out_dir,
            discover_plugins=False,
        ),
        plugins=[_EmbedderPlugin()],
    )
    assert (out_dir / "python" / "lib" / "libpython3.13.so.1.0").is_file()


def test_packer_resolves_launcher_before_staging_and_emits_zstd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _forbid_stage(*_args: object, **_kwargs: object) -> object:
        msg = "stage_python should not run when launcher is missing"
        raise AssertionError(msg)

    monkeypatch.setattr("vacpack.packer.DistributionStager.stage_python", _forbid_stage)
    with pytest.raises(VacpackError, match="Launcher binary not found"):
        pack(
            PackConfig(
                name="demo",
                module="demo",
                target="linux-x64",
                python=PythonConfig(path=tmp_path / "py"),
                custom_launcher=tmp_path / "missing-launcher",
                output=tmp_path / "demo",
                discover_plugins=False,
            )
        )

    if OnefileBundler._load_zstd_module() is None and shutil.which("zstd") is None:
        pytest.skip("zstd encoder not available")

    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    launcher = tmp_path / "launcher"
    launcher.write_bytes(b"\x7fELF" + b"\x00" * 64)
    result = pack(
        PackConfig(
            name="demo",
            module="demo",
            target="linux-x64",
            bundle_dir=staging,
            custom_launcher=launcher,
            archive=tmp_path / "demo.tar.zst",
            output=tmp_path / "demo",
            compression="zstd",
            compression_level=3,
            discover_plugins=False,
        )
    )
    assert result.archive_path is not None
    assert result.archive_path.name == "demo.tar.zst"
    assert result.archive_path.read_bytes()[:4] == b"\x28\xb5\x2f\xfd"
    assert result.output_path is not None
    extracted = tmp_path / "extracted"
    ArchiveExtractor.extract(result.archive_path, extracted)
    assert (extracted / "demo" / "python" / "bin" / "python3").read_text(encoding="utf-8") == "#!/bin/sh\n"


def test_packer_download_wires_cache_dir_and_copy_bundled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    cache_dir = tmp_path / "cache"
    seen: dict[str, object] = {}
    fake_launcher = cache_dir / "launcher.exe"
    fake_python = cache_dir / "python" / "cpython.tar.gz"
    fake_runtime = cache_dir / "runtimes" / "bun.zip"
    fake_lock = proj / "uv.lock"
    fake_wheels = cache_dir / "wheels" / "win"

    def _fake_resolve(self: OnefileBundler, *, copy_bundled: bool = False) -> Path:
        seen["launcher_cache"] = self._launcher_cache_dir
        seen["copy_bundled"] = copy_bundled
        return fake_launcher

    def _fake_dl_python(*_args: object, **kwargs: object) -> Path:
        seen["python_cache"] = kwargs.get("cache_dir")
        return fake_python

    def _fake_dl_deps(*_args: object, **_kwargs: object) -> DependencyRunResult:
        return DependencyRunResult(installer="pip", lockfile=fake_lock, wheels_dir=fake_wheels)

    def _fake_dl_runtimes(*_args: object, **kwargs: object) -> list[Path]:
        seen["rt_cache"] = kwargs.get("cache_dir")
        return [fake_runtime]

    monkeypatch.setattr("vacpack.packer.OnefileBundler.resolve_launcher", _fake_resolve)
    monkeypatch.setattr("vacpack.packer.DistributionStager.download_python", _fake_dl_python)
    monkeypatch.setattr("vacpack.packer.DistributionStager.download_dependencies", _fake_dl_deps)
    monkeypatch.setattr("vacpack.packer.RuntimeStager.download_all", _fake_dl_runtimes)

    spec = PackConfig(
        name="demo",
        module="demo",
        target="windows-x64",
        project=proj,
        runtimes=(RuntimeConfig(name="bun"),),
        cache_dir=cache_dir,
        discover_plugins=False,
    )
    res = download(spec)
    resolved_root = cache_dir.resolve()
    assert seen["launcher_cache"] == resolved_root / "launchers" / __version__
    assert seen["copy_bundled"] is True
    assert seen["python_cache"] == resolved_root / "python"
    assert seen["rt_cache"] == resolved_root / "runtimes"
    assert res == DownloadResult(
        name="demo",
        target=TargetSpec.resolve("windows-x64"),
        cache_dir=resolved_root,
        launcher=fake_launcher,
        python=fake_python,
        runtimes=(fake_runtime,),
        lockfile=fake_lock,
        installer="pip",
        wheels_dir=fake_wheels,
        warnings=(),
    )

    download(spec.with_overrides(offline=True))
    assert seen["copy_bundled"] is False

    monkeypatch.delenv("VACPACK_CACHE_DIR", raising=False)
    download(spec.with_overrides(cache_dir=None))
    assert seen["copy_bundled"] is False

    monkeypatch.setenv("VACPACK_CACHE_DIR", str(tmp_path / "env-cache"))
    download(spec.with_overrides(cache_dir=None))
    assert seen["copy_bundled"] is True

    bare = PackConfig(name="download", module="download", target="windows-x64", discover_plugins=False)
    assert Packer(bare).download().python is None
    assert Packer(bare).download(include_python=True).python == fake_python


def test_packer_download_real_file_mirror(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = TargetSpec.resolve("windows-x64")
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    launcher_bytes = _build_pe64_with_trailer(b"STUB")
    launcher_sha = hashlib.sha256(launcher_bytes).hexdigest()
    (mirror / target.launcher_filename).write_bytes(launcher_bytes)
    py_archive = mirror / "cpython-3.13.tar.gz"
    py_archive.write_bytes(b"fake-python-archive")
    py_sha = hashlib.sha256(py_archive.read_bytes()).hexdigest()
    rt_archive = mirror / "bun.zip"
    rt_archive.write_bytes(b"fake-runtime-archive")
    rt_sha = hashlib.sha256(rt_archive.read_bytes()).hexdigest()

    empty_launchers = tmp_path / "no-bundled"
    empty_launchers.mkdir()
    (empty_launchers / "SHA256SUMS").write_text(f"{launcher_sha}  {target.launcher_filename}\n", encoding="utf-8")
    monkeypatch.setattr("vacpack.bundler._LAUNCHER_DIR", empty_launchers)
    monkeypatch.setenv("VACPACK_LAUNCHER_URL", mirror.as_uri())

    cache_dir = tmp_path / "cache"
    spec = PackConfig(
        name="demo",
        module="demo",
        target="windows-x64",
        python=PythonConfig(version="3.13", url=py_archive.as_uri(), sha256=py_sha),
        runtimes=(RuntimeConfig(name="bun", url=rt_archive.as_uri(), sha256=rt_sha),),
        cache_dir=cache_dir,
        discover_plugins=False,
    )
    res = download(spec)
    assert res.launcher == cache_dir.resolve() / "launchers" / __version__ / target.launcher_filename
    assert res.launcher.read_bytes() == launcher_bytes
    assert res.python is not None
    assert res.python.read_bytes() == b"fake-python-archive"
    assert len(res.runtimes) == 1
    assert res.runtimes[0].read_bytes() == b"fake-runtime-archive"

    offline_res = download(spec.with_overrides(offline=True))
    assert offline_res == res


def test_packer_min_macos_and_offline_warnings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mac_launcher = tmp_path / "mac-launcher"
    mac_launcher.write_bytes(_build_minimal_macho64_launcher())

    mac14 = tmp_path / "mac14"
    (mac14 / "python" / "bin").mkdir(parents=True)
    (mac14 / "python" / "bin" / "python3").write_bytes(_build_synthetic_macho64(0x0100000C, min_macos=(14, 0)))
    base_mac = PackConfig(
        name="demo",
        module="demo",
        target="macos-arm64",
        bundle_dir=mac14,
        custom_launcher=mac_launcher,
        output=tmp_path / "demo-mac14",
        sign=SignConfig(mode="none"),
        discover_plugins=False,
    )
    with pytest.raises(VacpackError, match=r"requires macOS 14\.0"):
        pack(base_mac)
    assert pack(base_mac.with_overrides(min_macos_version=(15, 0))).output_path is not None

    mac11 = tmp_path / "mac11"
    (mac11 / "python" / "bin").mkdir(parents=True)
    (mac11 / "python" / "bin" / "python3").write_bytes(_build_synthetic_macho64(0x0100000C, min_macos=(11, 0)))
    low_res = pack(base_mac.with_overrides(bundle_dir=mac11, min_macos_version=(12, 0), output=tmp_path / "demo-mac12"))
    assert any("below 13.0" in w for w in low_res.warnings)

    py_dist = tmp_path / "py-dist"
    (py_dist / "bin").mkdir(parents=True)
    (py_dist / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    (py_dist / "lib" / "python3.13" / "site-packages").mkdir(parents=True)

    def _fake_install(site_packages: Path, *_args: object, **_kwargs: object) -> None:
        (site_packages / "demo.py").write_text("if __name__ == '__main__': pass\n", encoding="utf-8")

    monkeypatch.setattr("vacpack.packer.DistributionStager.install_dependencies", _fake_install)
    off_spec = PackConfig(
        name="demo",
        module="demo",
        target="linux-x64",
        python=PythonConfig(version="3.13", path=py_dist),
        packages=("demo",),
        directory=tmp_path / "off-1",
        offline=True,
        verify_compat=False,
        discover_plugins=False,
    )
    off_res = pack(off_spec)
    assert "Building offline from your local cache." in off_res.warnings
    cached_res = pack(off_spec.with_overrides(cache_dir=tmp_path / "cache", directory=tmp_path / "off-2"))
    assert "Building offline from your local cache." not in cached_res.warnings


def test_packer_inner_signing_copies_bundle_and_rehashes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mac_bundle = tmp_path / "mac-bundle"
    (mac_bundle / "python" / "bin").mkdir(parents=True)
    (mac_bundle / "python" / "bin" / "python3").write_bytes(_build_synthetic_macho64(0x0100000C, min_macos=(13, 0)))
    mac_launcher = tmp_path / "mac-launcher"
    mac_launcher.write_bytes(_build_minimal_macho64_launcher())

    signed_dirs: list[Path] = []
    seen_extra: list[list[str]] = []

    def _fake_sign_inner(staging_dir: Path, _cfg: SignConfig) -> int:
        signed_dirs.append(staging_dir)
        (staging_dir / "touched.txt").write_text("signed", encoding="utf-8")
        return 1

    def _fake_sign(
        path: Path, target: TargetSpec, cfg: SignConfig, *, extra_notarize_paths: object = ()
    ) -> SignatureReport:
        assert isinstance(extra_notarize_paths, (list, tuple))
        seen_extra.append([rel for _src, rel in extra_notarize_paths])
        st = path.stat()
        raw = bytearray(path.read_bytes())
        raw[-1] ^= 0x01
        path.write_bytes(bytes(raw))
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        tool = "command" if cfg.command else ("codesign" if target.os_name == "darwin" else "signtool")
        return SignatureReport(
            target_os=target.os_name, signed=True, tool=tool, details="Signed.", signature_path=None, verified=False
        )

    monkeypatch.setattr("vacpack.packer.ArtifactSigner.sign_staged_macho", _fake_sign_inner)
    monkeypatch.setattr("vacpack.packer.ArtifactSigner.sign_staged_pe", _fake_sign_inner)
    monkeypatch.setattr("vacpack.packer.ArtifactSigner.sign", _fake_sign)

    mac_sign = SignConfig(
        mode="sign",
        identity="Developer ID Application: Example (TEAM123456)",
        sign_inner_macho=True,
        notarize=True,
        notary_profile="prof",
    )
    mac_res = pack(
        PackConfig(
            name="demo",
            module="demo",
            target="macos-arm64",
            bundle_dir=mac_bundle,
            custom_launcher=mac_launcher,
            output=tmp_path / "demo-mac",
            target_overrides=(("macos-arm64", TargetOverride(sign=mac_sign)),),
            discover_plugins=False,
        )
    )
    assert signed_dirs[0] != mac_bundle.resolve()
    assert not (mac_bundle / "touched.txt").exists()
    assert seen_extra[0] == ["python/bin/python3"]
    assert mac_res.output_path is not None
    expected_sha = hashlib.sha256(mac_res.output_path.read_bytes()).hexdigest()
    assert mac_res.output_sha256 == expected_sha
    sidecar = mac_res.output_path.with_name(f"{mac_res.output_path.name}.sha256")
    assert sidecar.read_text(encoding="utf-8") == f"{expected_sha}  {mac_res.output_path.name}\n"
    assert any("without entitlements" in w for w in mac_res.warnings)

    outer_only = pack(
        PackConfig(
            name="demo",
            module="demo",
            target="macos-arm64",
            bundle_dir=mac_bundle,
            custom_launcher=mac_launcher,
            output=tmp_path / "demo-mac-outer",
            sign=SignConfig(
                mode="sign",
                identity="Developer ID Application: Example (TEAM123456)",
                notarize=True,
                notary_profile="prof",
            ),
            discover_plugins=False,
        )
    )
    assert any("without sign_inner_macho" in w for w in outer_only.warnings)
    assert seen_extra[1] == []

    win_bundle = tmp_path / "win-bundle"
    (win_bundle / "python").mkdir(parents=True)
    (win_bundle / "python" / "python.exe").write_bytes(_build_pe64_with_trailer(b"CODE"))
    win_launcher = tmp_path / "win-launcher.exe"
    win_launcher.write_bytes(_build_pe64_with_trailer(b"STUB"))
    win_res = pack(
        PackConfig(
            name="demo",
            module="demo",
            target="windows-x64",
            bundle_dir=win_bundle,
            custom_launcher=win_launcher,
            output=tmp_path / "demo.exe",
            sign=SignConfig(mode="sign", command=("my-signer", "{file}"), sign_inner_pe=True),
            discover_plugins=False,
        )
    )
    assert signed_dirs[1] != win_bundle.resolve()
    assert not (win_bundle / "touched.txt").exists()
    assert win_res.output_path is not None
    win_sha = hashlib.sha256(win_res.output_path.read_bytes()).hexdigest()
    assert win_res.output_sha256 == win_sha
    assert win_res.output_path.with_name("demo.exe.sha256").read_text(encoding="utf-8") == f"{win_sha}  demo.exe\n"


@pytest.mark.parametrize("bad_field", ["archive", "directory", "custom_launcher"])
def test_packer_universal_darwin_rejects_unsupported_outputs(tmp_path: Path, bad_field: str) -> None:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    bad_value = (
        tmp_path / "out.tar.gz"
        if bad_field == "archive"
        else (tmp_path / "out-dir" if bad_field == "directory" else tmp_path / "launcher")
    )
    if bad_field == "custom_launcher":
        bad_value.write_bytes(_build_minimal_macho64_launcher(0x0100000C))
    spec = PackConfig(
        name="demo",
        module="demo",
        target="macos-universal",
        bundle_dir=bundle,
        verify_compat=False,
        discover_plugins=False,
    ).with_overrides(**{bad_field: bad_value})
    with pytest.raises(VacpackError, match="macOS universal target does not support"):
        pack(spec)


def test_packer_universal_darwin_build_notarize_and_guards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    launchers = tmp_path / "launchers"
    launchers.mkdir()
    (launchers / "vacpack-launcher-darwin-arm64").write_bytes(_build_minimal_macho64_launcher(0x0100000C))
    (launchers / "vacpack-launcher-darwin-amd64").write_bytes(_build_minimal_macho64_launcher(0x01000007))
    monkeypatch.setattr("vacpack.bundler._LAUNCHER_DIR", launchers)

    bundle = tmp_path / "bundle"
    (bundle / "python" / "bin").mkdir(parents=True)
    (bundle / "python" / "bin" / "python3").write_bytes(_build_minimal_macho64_launcher(0x0100000C))

    with pytest.raises(VacpackError, match="Conflicting per-target"):
        pack(
            PackConfig(
                name="demo",
                module="demo",
                target="macos-universal",
                bundle_dir=bundle,
                verify_compat=False,
                discover_plugins=False,
                target_overrides=(
                    ("macos-arm64", TargetOverride(sign=SignConfig(mode="none"))),
                    ("macos-x64", TargetOverride(sign=SignConfig(mode="adhoc"))),
                ),
            )
        )

    with pytest.raises(VacpackError, match="does not accept universal target"):
        PackConfig(
            name="demo", module="demo", target_overrides=(("macos-universal", TargetOverride(extras=("web",))),)
        ).validated()

    with pytest.raises(VacpackError, match="one architecture at a time"):
        download(PackConfig(name="demo", module="demo", target="macos-universal", discover_plugins=False))

    seen_extra: list[list[str]] = []
    files_existed_during_sign: list[bool] = []
    monkeypatch.setattr("vacpack.packer.ArtifactSigner.sign_staged_macho", lambda _d, _c: 1)

    def _fake_sign(
        _path: Path, target: TargetSpec, _cfg: SignConfig, *, extra_notarize_paths: object = ()
    ) -> SignatureReport:
        assert isinstance(extra_notarize_paths, (list, tuple))
        seen_extra.append([rel for _src, rel in extra_notarize_paths])
        files_existed_during_sign.extend(src.is_file() for src, _rel in extra_notarize_paths)
        return SignatureReport(
            target_os=target.os_name,
            signed=True,
            tool="codesign",
            details="Signed.",
            signature_path=None,
            verified=True,
        )

    monkeypatch.setattr("vacpack.packer.ArtifactSigner.sign", _fake_sign)
    events: list[str] = []
    entitlements = tmp_path / "ent.plist"
    entitlements.write_text("<plist/>", encoding="utf-8")
    res = pack(
        PackConfig(
            name="demo",
            module="demo",
            target="macos-universal",
            bundle_dir=bundle,
            output=tmp_path / "demo-univ",
            sign=SignConfig(
                mode="sign",
                identity="Developer ID Application: Example (TEAM123456)",
                sign_inner_macho=True,
                notarize=True,
                notary_profile="prof",
                entitlements=entitlements,
            ),
            verify_compat=False,
            discover_plugins=False,
        ),
        plugins=[_RecordingPlugin(events)],
    )
    assert res.target.target_triple == "universal-apple-darwin"
    assert res.output_path is not None
    assert is_fat_macho(res.output_path)
    assert events.count("configure") == 1
    assert events.count("before_stage") == 2
    assert events.count("after_stage") == 2
    assert events.count("after_pack:demo") == 1
    assert seen_extra == [["aarch64/python/bin/python3", "x86_64/python/bin/python3"]]
    assert files_existed_during_sign == [True, True]
    assert verify_onefile_trailer(res.output_path, arch="arm64").config.app_name == "demo"
    assert verify_onefile_trailer(res.output_path, arch="x86_64").config.app_name == "demo"


@pytest.mark.parametrize(
    ("runtime_kind", "sign_inner", "has_entitlements", "expected"),
    [
        ("bun", True, False, (True, False)),
        ("node", False, False, (True, True)),
        ("wasmtime", True, False, (True, False)),
        ("bun", True, True, (False, False)),
    ],
)
def test_packer_warns_on_macos_jit_runtimes_without_entitlements(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    runtime_kind: str,
    *,
    sign_inner: bool,
    has_entitlements: bool,
    expected: tuple[bool, bool],
) -> None:
    expect_warning, expect_lib_val = expected
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    if runtime_kind in {"bun", "node"}:
        rt_bin = bundle / "runtimes" / runtime_kind / runtime_kind
        rt_bin.parent.mkdir(parents=True)
        rt_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    else:
        wt = bundle / "python" / "lib" / "python3.13" / "site-packages" / "wasmtime-1.0.0.dist-info"
        wt.mkdir(parents=True)
    launcher = tmp_path / "mac-launcher"
    launcher.write_bytes(_build_minimal_macho64_launcher(0x0100000C))
    monkeypatch.setattr("vacpack.packer.ArtifactSigner.sign_staged_macho", lambda _d, _c: 0)
    monkeypatch.setattr(
        "vacpack.packer.ArtifactSigner.sign",
        lambda _p, target, _c, **_kw: SignatureReport(
            target_os=target.os_name,
            signed=True,
            tool="codesign",
            details="Signed.",
            signature_path=None,
            verified=True,
        ),
    )
    ent = tmp_path / "ent.plist"
    if has_entitlements:
        ent.write_text("<plist/>", encoding="utf-8")
    res = pack(
        PackConfig(
            name="demo",
            module="demo",
            target="macos-arm64",
            bundle_dir=bundle,
            custom_launcher=launcher,
            output=tmp_path / "demo",
            sign=SignConfig(
                mode="sign",
                identity="Developer ID Application: Example (TEAM123456)",
                sign_inner_macho=sign_inner,
                entitlements=ent if has_entitlements else None,
            ),
            verify_compat=False,
            discover_plugins=False,
        )
    )
    jit_warnings = [w for w in res.warnings if "allow-jit" in w]
    assert bool(jit_warnings) is expect_warning
    if expect_warning:
        assert runtime_kind in jit_warnings[0]
        assert "[tool.vacpack.sign].entitlements" in jit_warnings[0]
        assert ("disable-library-validation" in jit_warnings[0]) is expect_lib_val
        assert sum("without entitlements" in w for w in res.warnings) == 1


def test_packer_verify_only_skips_launcher_and_outputs_and_runs_compat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "bad.so").write_bytes(build_synthetic_elf64_verneed(["GLIBC_2.39"], e_machine=0x3E))

    def _forbid_launcher(*_args: object, **_kwargs: object) -> Path:
        msg = "resolve_launcher must not run in verify_only mode"
        raise AssertionError(msg)

    monkeypatch.setattr("vacpack.packer.OnefileBundler.resolve_launcher", _forbid_launcher)
    events: list[str] = []
    out_file = tmp_path / "should-not-exist"
    with pytest.raises(VacpackError, match=r"GLIBC 2\.39"):
        pack(
            PackConfig(
                name="demo",
                module="demo",
                target="linux-x64",
                bundle_dir=bundle,
                output=out_file,
                verify_only=True,
                discover_plugins=False,
            ),
            plugins=[_RecordingPlugin(events)],
        )
    assert not out_file.exists()

    (bundle / "bad.so").unlink()
    events.clear()
    res = pack(
        PackConfig(
            name="demo",
            module="demo",
            target="linux-x64",
            bundle_dir=bundle,
            output=out_file,
            verify_only=True,
            discover_plugins=False,
        ),
        plugins=[_RecordingPlugin(events)],
    )
    assert res.output_path is None
    assert res.archive_path is None
    assert res.directory_path is None
    assert not out_file.exists()
    assert "after_stage" in events
    assert "after_pack:demo" not in events


@pytest.mark.skipif(sys.platform == "win32", reason="Executes POSIX /bin/sh wrapper script")
def test_packer_emits_relocatable_shim_and_runs_isolated_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
    site_rel = f"python/lib/python{py_ver}/site-packages"

    def _fake_stage_python(
        _py_cfg: PythonConfig, _target: TargetSpec, staging: Path, **_kw: object
    ) -> tuple[Path, Path]:
        py_root = staging / "python"
        py_bin = py_root / "bin" / "python3"
        py_bin.parent.mkdir(parents=True)
        py_bin.symlink_to(sys.executable)
        sp = staging / site_rel
        sp.mkdir(parents=True)
        (sp / "demo.py").write_text(
            "import json, os, sys\n"
            "print(json.dumps({"
            "'mode': os.environ.get('DEMO_RUNTIME_MODE'), "
            "'base': os.environ.get('DEMO_RUNTIME_BASE'), "
            "'dir': os.environ.get('DEMO_RUNTIME_DIR'), "
            "'hash': os.environ.get('DEMO_RUNTIME_HASH'), "
            "'pypath': os.environ.get('PYTHONPATH'), "
            "'inspect': os.environ.get('PYTHONINSPECT'), "
            "'ld': os.environ.get('LD_LIBRARY_PATH'), "
            "'pydbc': os.environ.get('PYTHONDONTWRITEBYTECODE'), "
            "'ssl': os.environ.get('SSL_CERT_FILE'), "
            "'argv': sys.argv[1:]"
            "}))\n",
            encoding="utf-8",
        )
        return py_root, sp

    monkeypatch.setattr("vacpack.packer.DistributionStager.stage_python", _fake_stage_python)
    monkeypatch.setattr("vacpack.packer.DistributionStager.prune_preinstalled_pip", lambda *_a, **_kw: None)
    monkeypatch.setattr("vacpack.packer.DistributionStager.install_dependencies", lambda *_a, **_kw: None)
    monkeypatch.setattr("vacpack.packer.DistributionStager.prune_python", lambda *_a, **_kw: None)

    out_dir = tmp_path / "reloc"
    res = pack(
        PackConfig(
            name="demo",
            module="demo",
            target="linux-x64",
            python=PythonConfig(version=py_ver),
            packages=("demo",),
            python_path=(site_rel,),
            directory=out_dir,
            verify_compat=False,
            discover_plugins=False,
        )
    )
    assert res.directory_path == out_dir.resolve()
    shim = out_dir / "bin" / "demo"
    assert shim.is_file()
    assert stat.S_IMODE(shim.stat().st_mode) == 0o755

    all_paths = [out_dir, *sorted(out_dir.rglob("*"), reverse=True)]
    try:
        for item in all_paths:
            if not item.is_symlink():
                item.chmod(0o555 if item.is_dir() or os.access(item, os.X_OK) else 0o444)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "PYTHONPATH": "/poison",
            "PYTHONINSPECT": "1",
            "LD_LIBRARY_PATH": "/poison-lib",
            "DEMO_RUNTIME_HASH": "f" * 64,
        }
        proc = subprocess.run([str(shim), "hello"], env=env, capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr
        assert '"mode": "relocatable-archive"' in proc.stdout
        assert f'"base": "{out_dir.resolve()}"' in proc.stdout
        assert '"hash": null' in proc.stdout
        assert '"inspect": null' in proc.stdout
        assert '"ld": null' in proc.stdout
        assert '"pydbc": "1"' in proc.stdout
        assert f'"pypath": "{out_dir.resolve()}/{site_rel}"' in proc.stdout
        assert '"argv": ["hello"]' in proc.stdout
    finally:
        for item in sorted(all_paths, key=lambda p: len(p.parts)):
            if not item.is_symlink():
                item.chmod(0o755 if item.is_dir() else 0o644)
