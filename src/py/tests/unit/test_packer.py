"""Unit tests for Packer orchestration, plugin lifecycle order, guardrails, and outputs."""

import shutil
import sys
from pathlib import Path

import pytest

from tests.conftest import build_synthetic_elf64_dynamic, build_synthetic_elf64_verneed
from tests.unit.test_macho import _build_minimal_macho64_launcher
from vacpack.bundler import OnefileBundler
from vacpack.config import PackConfig, PackResult, PythonConfig, SignConfig, TargetOverride
from vacpack.distro import ArchiveExtractor
from vacpack.exceptions import VacpackError
from vacpack.macho import MachOBinary
from vacpack.packer import pack
from vacpack.plugins import BaseVacpackPlugin, PackContext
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
            python=PythonConfig(prune="minimal"),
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
            python=PythonConfig(version="3.13", path=py_dist, prune="standard"),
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
            python=PythonConfig(version="3.13", path=py_dist, prune="minimal"),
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
