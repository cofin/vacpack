"""Round-trip tests for VACPCK01 trailer framing, verification, and assembly."""

from pathlib import Path

import pytest

from vacpack.bundler import archive_distribution, assemble_onefile
from vacpack.exceptions import VacpackIntegrityError
from vacpack.trailer import LaunchConfig, extract_payload_archive, verify_onefile_trailer


def test_assemble_verify_and_extract_round_trip(tmp_path: Path) -> None:
    staging = tmp_path / "demo"
    py_bin = staging / "python" / "bin" / "python3"
    py_bin.parent.mkdir(parents=True)
    py_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    py_bin.chmod(0o755)

    archive_path = tmp_path / "demo.tar.gz"
    _, archive_sha = archive_distribution(staging, archive_path, root_name="demo")

    launcher = tmp_path / "launcher"
    launcher.write_bytes(b"\x7fELF-FAKE-LAUNCHER")

    cfg = LaunchConfig(app_name="demo", python_module="demo.cli", python_minor="3.13")
    binary = tmp_path / "demo-bin"
    assemble_onefile(archive_path, binary, cfg, launcher_path=launcher, target="x86_64-unknown-linux-gnu")

    info = verify_onefile_trailer(binary)
    assert info.sha256 == archive_sha
    assert info.launcher_size == launcher.stat().st_size
    assert info.payload_size == archive_path.stat().st_size
    assert info.config.app_name == "demo"
    assert info.config.env_prefix == "DEMO"
    assert info.config.python_module == "demo.cli"
    assert binary.with_name("demo-bin.sha256").is_file()

    extracted = tmp_path / "extracted.tar.gz"
    extract_payload_archive(binary, extracted)
    assert extracted.read_bytes() == archive_path.read_bytes()


def test_verify_rejects_corrupted_payload(tmp_path: Path) -> None:
    payload = tmp_path / "payload.tar.gz"
    payload.write_bytes(b"original-payload-bytes")
    launcher = tmp_path / "launcher"
    launcher.write_bytes(b"LNCH")
    binary = tmp_path / "app"
    assemble_onefile(
        payload,
        binary,
        LaunchConfig(app_name="app", python_module="app"),
        launcher_path=launcher,
        target="x86_64-unknown-linux-gnu",
    )
    data = bytearray(binary.read_bytes())
    data[4] ^= 0xFF
    binary.write_bytes(bytes(data))

    with pytest.raises(VacpackIntegrityError, match="SHA-256 mismatch"):
        verify_onefile_trailer(binary)


def test_verify_rejects_missing_magic(tmp_path: Path) -> None:
    bad = tmp_path / "bad"
    bad.write_bytes(b"\x00" * 128)
    with pytest.raises(VacpackIntegrityError, match="VACPCK01"):
        verify_onefile_trailer(bad)


@pytest.mark.parametrize(
    ("cfg", "match"),
    [
        (LaunchConfig(app_name="bad/name", python_module="app"), "Invalid app_name"),
        (LaunchConfig(app_name="bad:name", python_module="app"), "Invalid app_name"),
        (LaunchConfig(app_name="bad\x00name", python_module="app"), "Invalid app_name"),
        (LaunchConfig(app_name="app", python_module="app", entry_point="app:main"), "accepts only one"),
        (LaunchConfig(app_name="app", python_module="app", python_minor="../3.13"), "Invalid python_minor"),
        (LaunchConfig(app_name="app", python_module="app", python_minor="3.13/bin"), "Invalid python_minor"),
        (LaunchConfig(app_name="app", python_module="app", python_minor="3.13 1"), "Invalid python_minor"),
        (LaunchConfig(app_name="app", python_module="app", python_relpath="../python"), "python_relpath"),
        (LaunchConfig(app_name="app", python_module="app", extension_subdir="/abs/ext"), "extension_subdir"),
    ],
)
def test_launch_config_rejects_invalid_fields(cfg: LaunchConfig, match: str) -> None:
    with pytest.raises(VacpackIntegrityError, match=match):
        cfg.normalized()


def test_launch_config_v1_ext_fields_and_legacy_compat() -> None:
    legacy_json = (
        b'{"app_name":"demo","env_prefix":"DEMO","extension_subdir":"python/share/demo/extensions",'
        b'"python_minor":"3.13","python_module":"demo.cli","python_relpath":"python/bin/python3"}'
    )
    decoded = LaunchConfig.from_json_bytes(legacy_json)
    assert decoded.path_prepend == ()
    assert decoded.extra_env == ()
    assert decoded.to_json_bytes() == legacy_json

    extended = LaunchConfig(
        app_name="demo",
        entry_point="demo.cli:App.main",
        path_prepend=("runtimes/bun",),
        extra_env=(("APP_ENV", "prod"),),
        working_dir="app",
    )
    roundtripped = LaunchConfig.from_json_bytes(extended.to_json_bytes())
    assert roundtripped.entry_point == "demo.cli:App.main"
    assert roundtripped.path_prepend == ("runtimes/bun",)
    assert roundtripped.extra_env == (("APP_ENV", "prod"),)
    assert roundtripped.working_dir == "app"

    with pytest.raises(VacpackIntegrityError, match="Invalid entry_point"):
        LaunchConfig(app_name="demo", entry_point="demo.cli:main;import os").normalized()
    with pytest.raises(VacpackIntegrityError, match="escapes bundle root"):
        LaunchConfig(app_name="demo", python_module="demo.cli", path_prepend=("../bad",)).normalized()
    with pytest.raises(VacpackIntegrityError, match="non-empty relative POSIX"):
        LaunchConfig(app_name="demo", python_module="demo.cli", path_prepend=("",)).normalized()
