"""Unit tests for the 8-target registry, aliases, and host detection."""

import pytest

from vacpack.exceptions import VacpackError
from vacpack.targets import TARGET_ALIASES, TARGET_SPECS, guess_target, resolve_target


@pytest.mark.parametrize(("triple", "spec"), list(TARGET_SPECS.items()), ids=list(TARGET_SPECS.keys()))
def test_target_specs_cover_all_eight_targets(triple: str, spec: object) -> None:
    assert len(TARGET_SPECS) == 8
    resolved = resolve_target(triple)
    assert resolved is spec
    assert resolved.target_triple == triple
    assert len(resolved.pbs_pin.sha256) == 64
    if resolved.os_name == "windows":
        assert resolved.exe_suffix == ".exe"
        assert resolved.launcher_filename.endswith(".exe")
        assert resolved.python_relpath == "python/python.exe"
        assert resolved.site_packages_relpath_for("3.14t") == "python/Lib/site-packages"
    else:
        assert resolved.exe_suffix == ""
        assert resolved.python_relpath == "python/bin/python3"
        assert resolved.site_packages_relpath_for("3.14t") == "python/lib/python3.14t/site-packages"
        assert resolved.site_packages_relpath_for("3.13.15") == "python/lib/python3.13/site-packages"


@pytest.mark.parametrize(
    ("alias", "expected"),
    [
        *TARGET_ALIASES.items(),
        ("darwin-aarch64", "aarch64-apple-darwin"),
        ("macos-aarch64", "aarch64-apple-darwin"),
        ("linux-aarch64-musl", "aarch64-unknown-linux-musl"),
        ("linux-amd64-musl", "x86_64-unknown-linux-musl"),
        ("macos-amd64", "x86_64-apple-darwin"),
        ("darwin-amd64", "x86_64-apple-darwin"),
        ("windows-arm64", "aarch64-pc-windows-msvc"),
    ],
)
def test_target_aliases(alias: str, expected: str) -> None:
    assert len(TARGET_ALIASES) == 25
    assert resolve_target(alias).target_triple == expected


def test_target_unknown_rejection() -> None:
    with pytest.raises(VacpackError, match="Unsupported target") as exc_info:
        resolve_target("freebsd-riscv64")
    message = str(exc_info.value)
    assert "linux-x64, linux-arm64, linux-x64-musl, linux-arm64-musl" in message
    assert "macos-x64, macos-arm64, windows-x64, windows-arm64" in message
    assert "full target triples also work" in message


@pytest.mark.parametrize(
    ("system_name", "machine_name", "expected"),
    [
        ("Linux", "x86_64", "x86_64-unknown-linux-gnu"),
        ("Linux", "aarch64", "aarch64-unknown-linux-gnu"),
        ("Darwin", "x86_64", "x86_64-apple-darwin"),
        ("Darwin", "arm64", "aarch64-apple-darwin"),
        ("Windows", "AMD64", "x86_64-pc-windows-msvc"),
        ("Windows", "ARM64", "aarch64-pc-windows-msvc"),
    ],
)
def test_guess_target_and_host_aliases(
    monkeypatch: pytest.MonkeyPatch, system_name: str, machine_name: str, expected: str
) -> None:
    monkeypatch.setattr("vacpack.targets.host_platform.system", lambda: system_name)
    monkeypatch.setattr("vacpack.targets.host_platform.machine", lambda: machine_name)
    assert guess_target() == expected
    assert resolve_target().target_triple == expected
    assert resolve_target("host").target_triple == expected
    assert resolve_target("native").target_triple == expected
    assert resolve_target("HOST").target_triple == expected
    assert resolve_target(" native ").target_triple == expected
