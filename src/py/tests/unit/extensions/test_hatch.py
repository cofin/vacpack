"""Unit tests for the lazy Hatchling builder extension."""

import importlib.util
import shutil
import sys
from pathlib import Path
from types import ModuleType

import pluggy
import pytest

import vacpack
import vacpack.extensions.hatch as hatch_ext
from vacpack.exceptions import VacpackError
from vacpack.extensions.hatch import hatch_register_builder


def test_importing_vacpack_does_not_import_hatchling() -> None:
    assert vacpack.__project__ == "vacpack"
    assert "hatchling" not in sys.modules


def test_hatch_register_builder_has_pluggy_hookimpl_marker() -> None:
    assert hasattr(hatch_register_builder, "hatch_impl")

    hookspec = pluggy.HookspecMarker("hatch")

    class _HatchSpec:
        @hookspec
        def hatch_register_builder(self) -> list[type[object]]:
            return []

    pm = pluggy.PluginManager("hatch")
    pm.add_hookspecs(_HatchSpec)
    pm.register(hatch_ext)
    impls = pm.hook.hatch_register_builder.get_hookimpls()
    assert len(impls) == 1
    assert impls[0].function is hatch_register_builder


def test_hatch_register_builder_raises_helpful_error_when_hatchling_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "hatchling", None)
    monkeypatch.setitem(sys.modules, "hatchling.builders.config", None)
    with pytest.raises(VacpackError, match=r"vacpack\[hatch\]"):
        hatch_register_builder()


def test_hatch_builders_build_onefile_and_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeBuilderConfig:
        pass

    class _FakeBuilderInterface:
        def __init__(self, root: str, target_config: dict[str, object]) -> None:
            self.root = root
            self.target_config = target_config

    class _FakeConfigModule(ModuleType):
        BuilderConfig = _FakeBuilderConfig

    class _FakeIfaceModule(ModuleType):
        BuilderInterface = _FakeBuilderInterface

    fake_root = ModuleType("hatchling")
    fake_builders = ModuleType("hatchling.builders")
    fake_config = _FakeConfigModule("hatchling.builders.config")
    fake_plugin = ModuleType("hatchling.builders.plugin")
    fake_iface = _FakeIfaceModule("hatchling.builders.plugin.interface")

    monkeypatch.setitem(sys.modules, "hatchling", fake_root)
    monkeypatch.setitem(sys.modules, "hatchling.builders", fake_builders)
    monkeypatch.setitem(sys.modules, "hatchling.builders.config", fake_config)
    monkeypatch.setitem(sys.modules, "hatchling.builders.plugin", fake_plugin)
    monkeypatch.setitem(sys.modules, "hatchling.builders.plugin.interface", fake_iface)

    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    launcher = tmp_path / "launcher"
    launcher.write_bytes(b"\x7fELF" + b"\x00" * 64)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "hatch-demo"\n'
        '[tool.vacpack]\nmodule = "hatch_demo.cli"\ntarget = "linux-x64"\n'
        'bundle_dir = "staging"\ncustom_launcher = "launcher"\ndiscover_plugins = false\n',
        encoding="utf-8",
    )

    builders = hatch_register_builder()
    names = {cls.PLUGIN_NAME: cls for cls in builders}
    assert set(names) == {"vacpack", "onefile"}

    dist_dir = tmp_path / "dist"
    vac_builder = names["vacpack"](str(tmp_path), {"directory": "dist", "include": ["src/**"]})
    archive_out = Path(vac_builder.get_version_api()["archive"](str(dist_dir)))
    assert archive_out.is_file()
    assert archive_out.name == "hatch-demo-x86_64-unknown-linux-gnu.tar.gz"

    onefile_builder = names["onefile"](str(tmp_path), {})
    onefile_out = Path(onefile_builder.get_version_api()["standard"](str(dist_dir)))
    assert onefile_out.is_file()
    assert onefile_out.name == "hatch-demo-x86_64-unknown-linux-gnu"

    bad_builder = names["onefile"](str(tmp_path), {"bogus_vacpack_key": True})
    with pytest.raises(VacpackError, match="bogus_vacpack_key"):
        bad_builder.get_version_api()["standard"](str(dist_dir))

    has_zstd = (
        (
            importlib.util.find_spec("compression") is not None
            and importlib.util.find_spec("compression.zstd") is not None
        )
        or (
            importlib.util.find_spec("backports") is not None and importlib.util.find_spec("backports.zstd") is not None
        )
        or shutil.which("zstd") is not None
    )
    if has_zstd:
        zstd_builder = names["vacpack"](str(tmp_path), {"compression": "zstd", "compression_level": 3})
        zstd_out = Path(zstd_builder.get_version_api()["archive"](str(dist_dir)))
        assert zstd_out.is_file()
        assert zstd_out.name == "hatch-demo-x86_64-unknown-linux-gnu.tar.zst"
