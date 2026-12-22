"""Unit tests for class-based PackConfig, TomlReader, and [tool.vacpack] loading."""

import sys
from pathlib import Path
from typing import Any, cast

import pytest

from vacpack.config import (
    AssetConfig,
    PackConfig,
    PythonConfig,
    SignConfig,
    TargetOverride,
    TomlReader,
    format_tauri_sidecar_name,
    load_pack_config,
    parse_glibc_version,
    parse_macos_version,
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


@pytest.mark.parametrize("size", ["full", "standard", "minimal"])
def test_python_config_accepts_valid_sizes(tmp_path: Path, size: str) -> None:
    cfg = PackConfig.from_mapping({"name": "demo", "module": "demo", "python": {"size": size}}, base_dir=tmp_path)
    assert cfg.python.size == size


def test_python_config_defaults_and_rejects_invalid_size(tmp_path: Path) -> None:
    assert PythonConfig().size == "standard"
    with pytest.raises(VacpackError, match=r"Invalid python\.size"):
        PackConfig.from_mapping({"name": "demo", "module": "demo", "python": {"size": "none"}}, base_dir=tmp_path)
    with pytest.raises(VacpackError, match=r"Invalid python\.size"):
        PackConfig(name="demo", module="demo", python=PythonConfig(size=cast("Any", "bogus"))).validated()
    with pytest.raises(VacpackError, match="Unknown key"):
        PackConfig.from_mapping({"name": "demo", "module": "demo", "python": {"prune": "standard"}}, base_dir=tmp_path)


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


def test_pack_config_short_target_overrides_extras_macos_and_sign(tmp_path: Path) -> None:
    cfg = PackConfig.from_mapping(
        {
            "name": "demo",
            "module": "demo",
            "extras": ["postgres", "redis"],
            "groups": ["ops"],
            "min_macos_version": "14.0",
            "cache_dir": "cache",
            "installer": "pip",
            "builder": "hatch",
            "targets": {
                "linux-arm64": {"extras": ["postgres"], "max_glibc": "2.31"},
                "windows-x64": {
                    "extras": [],
                    "sign": {"mode": "sign", "sign_inner_pe": True, "command": ["jsign", "{file}"]},
                },
                "macos-arm64": {
                    "min_macos_version": "15.0",
                    "sign": {
                        "mode": "sign",
                        "identity": "Developer ID Application: Example",
                        "entitlements": "ent.plist",
                        "notary_keychain": "ci.keychain-db",
                    },
                },
            },
        },
        base_dir=tmp_path,
    )
    assert cfg.cache_dir == tmp_path / "cache"
    assert cfg.installer == "pip"
    assert cfg.builder == "hatch"
    assert cfg.groups == ("ops",)
    assert cfg.effective_extras(TargetSpec.resolve("linux-x64")) == ("postgres", "redis")
    assert cfg.effective_extras(TargetSpec.resolve("linux-arm64")) == ("postgres",)
    assert cfg.effective_extras(TargetSpec.resolve("windows-x64")) == ()
    assert cfg.effective_min_macos(TargetSpec.resolve("macos-x64")) == (14, 0)
    assert cfg.effective_min_macos(TargetSpec.resolve("macos-arm64")) == (15, 0)
    assert cfg.effective_sign(TargetSpec.resolve("linux-x64")).mode == "auto"
    win_sign = cfg.effective_sign(TargetSpec.resolve("windows-x64"))
    assert win_sign.sign_inner_pe is True
    assert win_sign.command == ("jsign", "{file}")
    mac_sign = cfg.effective_sign(TargetSpec.resolve("macos-arm64"))
    assert mac_sign.entitlements == tmp_path / "ent.plist"
    assert mac_sign.notary_keychain == tmp_path / "ci.keychain-db"

    all_cfg = PackConfig(
        name="demo", module="demo", all_extras=True, target_overrides=(("linux-arm64", TargetOverride(extras=())),)
    ).validated()
    assert all_cfg.target_overrides[0][0] == "aarch64-unknown-linux-gnu"
    assert all_cfg.effective_all_extras(TargetSpec.resolve("linux-x64")) is True
    assert all_cfg.effective_all_extras(TargetSpec.resolve("linux-arm64")) is False
    assert parse_macos_version("15.0") == (15, 0)
    with pytest.raises(VacpackError, match="Invalid min_macos_version"):
        parse_macos_version("15")


@pytest.mark.parametrize("bad_key", ["host", "native", "HOST", "linux-riscv64"])
def test_pack_config_rejects_invalid_target_override_keys(tmp_path: Path, bad_key: str) -> None:
    with pytest.raises(VacpackError):
        PackConfig.from_mapping({"name": "demo", "module": "demo", "targets": {bad_key: {}}}, base_dir=tmp_path)


def test_pack_config_rejects_duplicate_target_overrides_and_conflicts(tmp_path: Path) -> None:
    with pytest.raises(VacpackError, match="Duplicate target override"):
        PackConfig.from_mapping(
            {"name": "demo", "module": "demo", "targets": {"linux-arm64": {}, "aarch64-unknown-linux-gnu": {}}},
            base_dir=tmp_path,
        )
    with pytest.raises(VacpackError, match="lockfile cannot be combined with requirements"):
        PackConfig(
            name="demo", module="demo", lockfile=tmp_path / "uv.lock", requirements=tmp_path / "r.txt"
        ).validated()
    with pytest.raises(VacpackError, match="lockfile cannot be combined with no_lock"):
        PackConfig(name="demo", module="demo", lockfile=tmp_path / "uv.lock", no_lock=True).validated()
    with pytest.raises(VacpackError, match="extras cannot be combined with all_extras"):
        PackConfig(name="demo", module="demo", extras=("a",), all_extras=True).validated()
    assert PackConfig(name="demo", module="demo", lockfile=tmp_path / "uv.lock", require_hashes=True).validated()
    assert PackConfig(name="demo", module="demo", project=tmp_path, require_hashes=True).validated()

    with pytest.raises(VacpackError, match=r"\{file\}"):
        SignConfig(command=("jsign",)).validated()
    with pytest.raises(VacpackError, match=r"cannot be combined with sign\.tool"):
        SignConfig(command=("jsign", "{file}"), tool="signtool").validated()
    assert SignConfig.from_mapping({"command": "jsign --name app {file}"}, base_dir=tmp_path).command == (
        "jsign",
        "--name",
        "app",
        "{file}",
    )


@pytest.mark.parametrize(
    "kwargs", [{"lockfile": Path("uv.lock")}, {"extras": ("pg",)}, {"all_extras": True}, {"groups": ("dev",)}]
)
def test_pack_config_rejects_bundle_dir_with_new_inputs(tmp_path: Path, kwargs: dict[str, Any]) -> None:
    with pytest.raises(VacpackError, match="bundle_dir cannot be combined"):
        PackConfig(name="demo", module="demo", bundle_dir=tmp_path, **kwargs).validated()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("3.12", "3.12"),
        ("3.12.8", "3.12"),
        ("3.14t", "3.14t"),
        ("3.14.7t", "3.14t"),
        ("cpython-3.13.15", "3.13"),
        ("cpython@3.13", "3.13"),
        ("cpython-3.14.7+freethreaded", "3.14t"),
        ("cpython-3.15.0rc1+freethreaded-linux-x86_64-gnu", "3.15t"),
        ("pypy-3.10", None),
        ("system", None),
    ],
)
def test_python_version_normalization(raw: str, expected: object) -> None:
    assert PythonConfig.normalize_version(raw) == expected


def test_from_pyproject_poetry_fallback_and_python_version_file(tmp_path: Path) -> None:
    (tmp_path / ".python-version").write_text("# pinned\ncpython-3.14.7+freethreaded\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["poetry-core"]\nbuild-backend = "poetry.core.masonry.api"\n'
        '[tool.poetry]\nname = "poet-app"\n'
        '[tool.poetry.scripts]\npoet-app = { callable = "poet_app.cli:main", extras = ["cli"] }\n',
        encoding="utf-8",
    )
    cfg = PackConfig.from_pyproject(tmp_path)
    assert cfg.name == "poet-app"
    assert cfg.entry_point == "poet_app.cli:main"
    assert cfg.python.version == "3.14t"
    assert cfg.project == tmp_path.resolve()


@pytest.mark.parametrize("bad_cmd", ["", "   ", [], (), ["", "{file}"], ["   ", "{file}"]])
def test_sign_config_rejects_empty_command(tmp_path: Path, bad_cmd: object) -> None:
    with pytest.raises(VacpackError, match="must not be empty"):
        SignConfig.from_mapping({"command": bad_cmd}, base_dir=tmp_path)


def test_sign_config_windows_command_quote_stripping(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as mp:
        mp.setattr("vacpack.config.os.name", "nt")
        parsed = SignConfig.from_mapping(
            {"command": r'"C:\Program Files\signer.exe" --name="My App" {file}'}, base_dir=tmp_path
        )
    assert parsed.command == (r"C:\Program Files\signer.exe", "--name=My App", "{file}")
