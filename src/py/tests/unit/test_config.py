"""Unit tests for class-based PackConfig, TomlReader, and [tool.vacpack] loading."""

import sys
from pathlib import Path
from typing import Any, cast

import pytest

from vacpack.config import (
    AssetConfig,
    PackConfig,
    PythonConfig,
    TargetOverride,
    TomlReader,
    format_tauri_sidecar_name,
    load_pack_config,
    parse_glibc_version,
)
from vacpack.exceptions import VacpackError
from vacpack.targets import TargetSpec

_SAMPLE_TOML = """
[project]
name = "acme-app"

[project.scripts]
acme-app = "acme_app.cli:main"

[tool.vacpack]
target = "linux-x64"
wheel_platform = "x86_64-manylinux_2_34"
max_glibc = "2.34"
compile_bytecode = "checked-hash"
offline = true
wheels_dir = ["wheels"]
path_prepend = ["runtimes/bun/bin"]
extra_env = { APP_ENV = "prod" }

[tool.vacpack.python]
version = "3.14t"

[tool.vacpack.assets]
build_commands = [["bun", "run", "build"]]
mounts = { "static/dist" = "app/static" }

[[tool.vacpack.runtimes]]
name = "bun"

[tool.vacpack.sign]
mode = "adhoc"

[tool.vacpack.targets."aarch64-unknown-linux-gnu"]
wheel_platform = "aarch64-manylinux_2_28"
max_glibc = "2.28"
"""


def test_pack_spec_from_pyproject_and_with_overrides(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(_SAMPLE_TOML, encoding="utf-8")

    spec = PackConfig.from_pyproject(tmp_path)
    assert spec == load_pack_config(tmp_path)
    assert spec.name == "acme-app"
    assert spec.entry_point == "acme_app.cli:main"
    assert spec.module == ""
    assert spec.python.version == "3.14t"
    assert spec.compile_bytecode == "checked-hash"
    assert spec.offline is True
    assert spec.wheels_dir == (tmp_path / "wheels",)
    assert spec.effective_no_pypi is True
    assert spec.assets is not None
    assert spec.assets.build_commands == (("bun", "run", "build"),)
    assert spec.assets.mounts == ((tmp_path / "static/dist", "app/static"),)
    assert len(spec.runtimes) == 1
    assert spec.runtimes[0].name == "bun"
    assert spec.sign.mode == "adhoc"
    assert spec.effective_target_settings(TargetSpec.resolve("linux-x64")) == ("x86_64-manylinux_2_34", (2, 34))
    assert spec.effective_target_settings(TargetSpec.resolve("linux-arm64")) == ("aarch64-manylinux_2_28", (2, 28))

    updated = spec.with_overrides(tauri_sidecar=True, target="darwin-arm64")
    assert updated.tauri_sidecar is True
    assert updated.sidecar_filename(TargetSpec.resolve("darwin-arm64")) == "acme-app-aarch64-apple-darwin"


def test_from_pyproject_auto_defaults_local_project_when_build_system_present(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "local-webapp"\n'
        '[project.scripts]\nlocal-webapp = "webapp.cli:run"\n',
        encoding="utf-8",
    )
    cfg = PackConfig.from_pyproject(tmp_path)
    assert cfg.name == "local-webapp"
    assert cfg.entry_point == "webapp.cli:run"
    assert cfg.project == tmp_path.resolve()


def test_pack_spec_validation_and_tauri_reserved_names(tmp_path: Path) -> None:
    with pytest.raises(VacpackError, match="entry_point, module, script, or command"):
        PackConfig(name="demo").validated()

    with pytest.raises(VacpackError, match="accepts only one"):
        PackConfig(name="demo", module="demo.cli", entry_point="demo.cli:main").validated()

    with pytest.raises(VacpackError, match="Invalid entry_point"):
        PackConfig(name="demo", entry_point="demo.cli:main;import os").validated()

    with pytest.raises(VacpackError, match="bundle_dir cannot be combined"):
        PackConfig(
            name="demo", module="demo.cli", bundle_dir=tmp_path, python=PythonConfig(path=tmp_path / "py")
        ).validated()

    with pytest.raises(VacpackError, match="bundle_dir cannot be combined"):
        PackConfig(name="demo", module="demo.cli", bundle_dir=tmp_path, project=tmp_path).validated()

    with pytest.raises(VacpackError, match="require_hashes requires"):
        PackConfig(name="demo", module="demo.cli", require_hashes=True).validated()

    assets = AssetConfig.from_mapping({"mounts": ["C:\\app\\dist:static"]}, base_dir=tmp_path)
    assert len(assets.mounts) == 1
    assert assets.mounts[0][1] == "static"
    assert str(assets.mounts[0][0]).endswith("C:\\app\\dist")

    direct = PackConfig(
        name="demo",
        module="demo.cli",
        target_overrides=(
            ("x86_64-unknown-linux-gnu", TargetOverride(wheel_platform="x86_64-manylinux_2_17", max_glibc=(2, 17))),
        ),
    ).validated()
    assert direct.effective_target_settings(TargetSpec.resolve("linux-x64")) == ("x86_64-manylinux_2_17", (2, 17))

    pkg_cfg = PackConfig.from_mapping(
        {"name": "demo", "module": "demo", "packages": ["pyfiglet>=1.0", "rich"], "wheels_dir": "local-wheels"},
        base_dir=tmp_path,
    )
    assert pkg_cfg.packages == ("pyfiglet>=1.0", "rich")
    assert pkg_cfg.wheels_dir == (tmp_path / "local-wheels",)


@pytest.mark.parametrize("bad", ["CON", "nul", "COM1.app", "bad/name", "trailing."])
def test_format_tauri_sidecar_name_rejects_invalid_basenames(bad: str) -> None:
    with pytest.raises(VacpackError):
        format_tauri_sidecar_name(bad, TargetSpec.resolve("windows-x64"))


@pytest.mark.parametrize("bad_name", [".", "..", "bad:name", "bad\x00name"])
def test_pack_config_rejects_invalid_names(bad_name: str) -> None:
    with pytest.raises(VacpackError, match="Invalid name"):
        PackConfig(name=bad_name, module="demo.cli").validated()


@pytest.mark.parametrize(
    "cfg",
    [
        PackConfig(name="demo", script="../escape.py"),
        PackConfig(name="demo", command="/abs/bin"),
        PackConfig(name="demo", module="demo", working_dir="../dir"),
        PackConfig(name="demo", module="demo", path_prepend=("../bin",)),
        PackConfig(name="demo", module="demo", python_path=("",)),
    ],
)
def test_pack_config_rejects_unsafe_relative_paths(cfg: PackConfig) -> None:
    with pytest.raises(VacpackError):
        cfg.validated()


def test_toml_reader_errors_and_unknown_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\n[tool.vacpack]\nbogus_flag = true\n', encoding="utf-8"
    )
    with pytest.raises(VacpackError, match="bogus_flag"):
        PackConfig.from_pyproject(tmp_path)

    with pytest.raises(VacpackError, match="Invalid max_glibc"):
        parse_glibc_version("not-a-version")
    with pytest.raises(VacpackError, match="Invalid max_glibc"):
        parse_glibc_version([True, False])
    with pytest.raises(VacpackError, match="Invalid max_glibc"):
        parse_glibc_version([-1, 28])

    with pytest.raises(VacpackError, match="Invalid mounts value"):
        PackConfig.from_mapping({"name": "demo", "module": "demo.cli", "assets": {"mounts": 123}}, base_dir=tmp_path)

    with pytest.raises(VacpackError, match="Invalid extra_env"):
        PackConfig.from_mapping({"name": "demo", "module": "demo.cli", "extra_env": ["bad"]}, base_dir=tmp_path)

    monkeypatch.setitem(sys.modules, "tomllib", None)
    monkeypatch.setitem(sys.modules, "tomli", None)
    with pytest.raises(VacpackError, match=r"vacpack\[toml\]"):
        TomlReader.loads('a = "b"')


@pytest.mark.parametrize("prune", ["none", "standard", "minimal"])
def test_python_config_accepts_valid_prune_modes(tmp_path: Path, prune: str) -> None:
    cfg = PackConfig.from_mapping({"name": "demo", "module": "demo", "python": {"prune": prune}}, base_dir=tmp_path)
    assert cfg.python.prune == prune


def test_python_config_defaults_and_rejects_invalid_prune(tmp_path: Path) -> None:
    assert PythonConfig().prune == "standard"
    with pytest.raises(VacpackError, match=r"Invalid python\.prune"):
        PackConfig.from_mapping({"name": "demo", "module": "demo", "python": {"prune": "all"}}, base_dir=tmp_path)
    with pytest.raises(VacpackError, match=r"Invalid python\.prune"):
        PackConfig(name="demo", module="demo", python=PythonConfig(prune=cast("Any", "bogus"))).validated()


@pytest.mark.parametrize(
    ("compression", "level", "expected"),
    [("gzip", None, 9), ("gzip", 1, 1), ("gzip", 9, 9), ("zstd", None, 19), ("zstd", 1, 1), ("zstd", 19, 19)],
)
def test_pack_config_accepts_valid_compression_levels(compression: str, level: object, expected: int) -> None:
    assert PackConfig.resolve_compression(compression, level) == (compression, expected)


@pytest.mark.parametrize(
    ("compression", "level"),
    [
        ("bzip2", None),
        ("gzip", 0),
        ("gzip", 10),
        ("gzip", True),
        ("gzip", False),
        ("gzip", "5"),
        ("zstd", 0),
        ("zstd", 20),
        ("zstd", True),
    ],
)
def test_pack_config_rejects_invalid_compression(tmp_path: Path, compression: object, level: object) -> None:
    with pytest.raises(VacpackError, match="Invalid compression"):
        PackConfig.from_mapping(
            {"name": "demo", "module": "demo", "compression": compression, "compression_level": level},
            base_dir=tmp_path,
        )


@pytest.mark.parametrize(
    ("archive_name", "expected"),
    [("demo.tar.zst", "zstd"), ("demo.tzst", "zstd"), ("demo.tar.gz", "gzip"), ("demo.tgz", "gzip")],
)
def test_pack_config_infers_compression_from_archive_suffix(tmp_path: Path, archive_name: str, expected: str) -> None:
    cfg = PackConfig.from_mapping({"name": "demo", "module": "demo", "archive": archive_name}, base_dir=tmp_path)
    assert cfg.compression == expected


@pytest.mark.parametrize(
    ("archive_name", "compression"),
    [("demo.tar.gz", "zstd"), ("demo.tgz", "zstd"), ("demo.tar.zst", "gzip"), ("demo.tzst", "gzip")],
)
def test_pack_config_rejects_archive_suffix_mismatch(tmp_path: Path, archive_name: str, compression: str) -> None:
    with pytest.raises(VacpackError, match="conflicts with compression"):
        PackConfig.from_mapping(
            {"name": "demo", "module": "demo", "archive": archive_name, "compression": compression}, base_dir=tmp_path
        )
