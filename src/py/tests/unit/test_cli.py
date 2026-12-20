"""Unit tests for the vacpack CLI, module entrypoint, metadata, and clean-break exceptions."""

import importlib
import importlib.resources
import json
import subprocess
import sys
from pathlib import Path

import pytest

import vacpack
from vacpack import __metadata__
from vacpack.cli import CliApp, main


def test_metadata_and_py_typed_exports() -> None:
    assert __metadata__.__project__ == "vacpack"
    assert __metadata__.__version__ == vacpack.__version__
    assert vacpack.__project__ == "vacpack"
    assert "__project__" in vacpack.__all__
    assert "__version__" in vacpack.__all__
    assert importlib.resources.files("vacpack").joinpath("py.typed").is_file()


def test_vacpack_errors_module_removed() -> None:
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("vacpack.errors")


def test_python_m_vacpack_help() -> None:
    result = subprocess.run([sys.executable, "-m", "vacpack", "--help"], check=False, capture_output=True, text=True)
    assert result.returncode == 0
    assert "Build standalone Python executables and relocatable archives" in result.stdout
    assert "build-stub" not in result.stdout


def test_cli_pack_verify_and_extract_roundtrip(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    stub = tmp_path / "stub"
    stub.write_bytes(b"\x7fELF-FAKE-STUB")
    archive_out = tmp_path / "dist" / "demo.tar.gz"
    binary_out = tmp_path / "dist" / "demo"

    rc = main([
        "pack",
        "--bundle-dir",
        str(staging),
        "--name",
        "demo",
        "--module",
        "demo.cli",
        "--target",
        "x86_64-unknown-linux-gnu",
        "--custom-launcher",
        str(stub),
        "--archive",
        str(archive_out),
        "--output",
        str(binary_out),
    ])
    assert rc == 0
    assert "Packed demo ->" in capsys.readouterr().out
    assert archive_out.is_file()
    assert binary_out.is_file()

    assert main(["verify", str(binary_out)]) == 0
    verify_payload = json.loads(capsys.readouterr().out)
    assert verify_payload["config"]["app_name"] == "demo"
    assert verify_payload["config"]["python_module"] == "demo.cli"

    extracted = tmp_path / "extracted.tar.gz"
    assert main(["verify", str(binary_out), "--extract-archive", str(extracted)]) == 0
    capsys.readouterr()
    assert extracted.read_bytes() == archive_out.read_bytes()


def test_cli_runtime_status_and_prune(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cache_dir = tmp_path / "cache"
    stale_hash = "c" * 64
    (cache_dir / stale_hash).mkdir(parents=True)
    (cache_dir / stale_hash / "data.txt").write_text("stale", encoding="utf-8")
    monkeypatch.setenv("DEMO_RUNTIME_HOME", str(cache_dir))

    assert main(["runtime", "status", "--name", "demo"]) == 0
    status_data = json.loads(capsys.readouterr().out)
    assert status_data["runtime_base"] == str(cache_dir.resolve())
    assert len(status_data["cache_entries"]) == 1

    assert main(["runtime", "prune", "--name", "demo", "--dry-run"]) == 0
    prune_data = json.loads(capsys.readouterr().out)
    assert prune_data["dry_run"] is True
    assert len(prune_data["pruned_paths"]) == 1
    assert (cache_dir / stale_hash).exists()


def test_cli_invalid_verify_and_missing_launcher_return_exit_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    rc_pack = main([
        "pack",
        "--bundle-dir",
        str(staging),
        "--name",
        "demo",
        "--module",
        "demo.cli",
        "--target",
        "x86_64-unknown-linux-gnu",
        "--custom-launcher",
        str(tmp_path / "missing-launcher"),
        "--archive",
        str(tmp_path / "demo.tar.gz"),
        "--output",
        str(tmp_path / "demo"),
    ])
    assert rc_pack == 1
    assert "vacpack error:" in capsys.readouterr().err

    rc_verify = main(["verify", str(tmp_path / "missing-binary")])
    assert rc_verify == 1
    assert "vacpack error:" in capsys.readouterr().err


def test_cli_pack_from_pyproject_config_and_local_python_dist(tmp_path: Path) -> None:
    py_dist = tmp_path / "py-dist"
    (py_dist / "bin").mkdir(parents=True)
    (py_dist / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    launcher = tmp_path / "launcher"
    launcher.write_bytes(b"\x7fELF" + b"\x00" * 64)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "cfg-demo"\n'
        '[tool.vacpack]\nentry_point = "cfg_demo.cli:main"\ntarget = "linux-x64"\n'
        'custom_launcher = "launcher"\ndiscover_plugins = false\n'
        '[tool.vacpack.python]\npath = "py-dist"\n',
        encoding="utf-8",
    )
    onefile_out = tmp_path / "dist" / "cfg-demo"
    rc = main(["pack", "--config", str(tmp_path), "--output", str(onefile_out)])
    assert rc == 0
    assert onefile_out.is_file()


def test_cli_infers_name_and_entry_point_for_local_projects_and_packages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pkg_args = CliApp.build_parser().parse_args([
        "pack",
        "--package",
        "pyfiglet>=1.0",
        "--output",
        str(tmp_path / "pf"),
    ])
    pkg_cfg = CliApp._spec_from_pack_args(pkg_args)
    assert pkg_cfg.name == "pyfiglet"
    assert pkg_cfg.module == "pyfiglet"
    assert pkg_cfg.packages == ("pyfiglet>=1.0",)

    proj_dir = tmp_path / "myproj"
    proj_dir.mkdir()
    (proj_dir / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "cool-app"\n'
        '[project.scripts]\ncool-app = "cool_app.cli:main"\n'
        '[tool.vacpack.assets]\nmounts = { "dist" = "static" }\n',
        encoding="utf-8",
    )
    proj_args = CliApp.build_parser().parse_args(["pack", "--project", str(proj_dir)])
    proj_cfg = CliApp._spec_from_pack_args(proj_args)
    assert proj_cfg.name == "cool-app"
    assert proj_cfg.entry_point == "cool_app.cli:main"
    assert proj_cfg.assets is not None

    monkeypatch.chdir(proj_dir)
    zero_args = CliApp.build_parser().parse_args(["pack"])
    zero_cfg = CliApp._spec_from_pack_args(zero_args)
    assert zero_cfg.name == "cool-app"
    assert zero_cfg.entry_point == "cool_app.cli:main"
    assert zero_cfg.project == proj_dir.resolve()


def test_cli_tty_formatting_warnings_no_color_and_json_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    stub = tmp_path / "stub"
    stub.write_bytes(b"\x7fELF-FAKE-STUB")
    binary_out = tmp_path / "dist" / "tty-demo"

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    assert CliApp._display_path(binary_out) == "./dist/tty-demo"
    assert CliApp._display_path(tmp_path) == "."
    assert CliApp._display_path(None) == ""

    rc = main([
        "pack",
        "--bundle-dir",
        str(staging),
        "--name",
        "tty-demo",
        "--entry-point",
        "tty_demo.cli:main",
        "--target",
        "x86_64-unknown-linux-gnu",
        "--custom-launcher",
        str(stub),
        "--skip-compat-check",
        "--output",
        str(binary_out),
    ])
    assert rc == 0
    captured = capsys.readouterr()
    assert "Sealed tty-demo" in captured.out
    assert "./dist/tty-demo" in captured.out
    assert "x86_64-unknown-linux-gnu" in captured.out
    assert "Compatibility checks were skipped" in captured.err

    assert main(["verify", "--check-signature", str(binary_out)]) == 0
    tty_verify_out = capsys.readouterr().out
    assert "Verified ./dist/tty-demo" in tty_verify_out
    assert "tty_demo.cli:main" in tty_verify_out
    assert "signed" in tty_verify_out

    assert main(["verify", "--json", "--check-signature", str(binary_out)]) == 0
    json_payload = json.loads(capsys.readouterr().out)
    assert json_payload["config"]["app_name"] == "tty-demo"
    assert json_payload["config"]["entry_point"] == "tty_demo.cli:main"
    assert "signature" in json_payload

    monkeypatch.setenv("NO_COLOR", "1")
    assert main(["verify", str(binary_out)]) == 0
    no_color_payload = json.loads(capsys.readouterr().out)
    assert no_color_payload["config"]["app_name"] == "tty-demo"
