"""Unit tests for the lazy Hatchling builder integration."""

import sys
from pathlib import Path
from types import ModuleType

import pytest

import vacpack
from vacpack.exceptions import VacpackError
from vacpack.integrations.hatch import hatch_register_builder


def test_importing_vacpack_does_not_import_hatchling() -> None:
    assert vacpack.__project__ == "vacpack"
    assert "hatchling" not in sys.modules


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

    fake_root = ModuleType("hatchling")
    fake_builders = ModuleType("hatchling.builders")
    fake_config = ModuleType("hatchling.builders.config")
    fake_plugin = ModuleType("hatchling.builders.plugin")
    fake_iface = ModuleType("hatchling.builders.plugin.interface")
    fake_config.BuilderConfig = _FakeBuilderConfig  # type: ignore[attr-defined]
    fake_iface.BuilderInterface = _FakeBuilderInterface  # type: ignore[attr-defined]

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
        'staging_dir = "staging"\nlauncher_path = "launcher"\ndiscover_plugins = false\n',
        encoding="utf-8",
    )

    builders = hatch_register_builder()
    names = {cls.PLUGIN_NAME: cls for cls in builders}
    assert set(names) == {"vacpack", "onefile"}

    dist_dir = tmp_path / "dist"
    vac_builder = names["vacpack"](str(tmp_path), {})
    archive_out = Path(vac_builder.get_version_api()["archive"](str(dist_dir)))
    assert archive_out.is_file()
    assert archive_out.name == "hatch-demo-x86_64-unknown-linux-gnu.tar.gz"

    onefile_builder = names["onefile"](str(tmp_path), {})
    onefile_out = Path(onefile_builder.get_version_api()["standard"](str(dist_dir)))
    assert onefile_out.is_file()
    assert onefile_out.name == "hatch-demo-x86_64-unknown-linux-gnu"
