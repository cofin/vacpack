"""Unit tests for the 8-target registry, aliases, and host detection."""

import pytest

from vacpack.exceptions import VacpackError
from vacpack.targets import TARGET_ALIASES, TARGET_SPECS, guess_target, resolve_target


def test_target_specs_cover_all_eight_targets() -> None:
    assert len(TARGET_SPECS) == 8
    for triple, spec in TARGET_SPECS.items():
        assert spec.target_triple == triple
        assert len(spec.pbs_pin.sha256) == 64
        if spec.os_name == "windows":
            assert spec.exe_suffix == ".exe"
            assert spec.launcher_filename.endswith(".exe")
            assert spec.python_relpath == "python/python.exe"
            assert spec.site_packages_relpath_for("3.14t") == "python/Lib/site-packages"
        else:
            assert spec.exe_suffix == ""
            assert spec.python_relpath == "python/bin/python3"
            assert spec.site_packages_relpath_for("3.14t") == "python/lib/python3.14t/site-packages"
            assert spec.site_packages_relpath_for("3.13.15") == "python/lib/python3.13/site-packages"


def test_target_aliases_and_unknown_rejection() -> None:
    for alias, expected in TARGET_ALIASES.items():
        assert resolve_target(alias).target_triple == expected
    assert resolve_target("darwin-aarch64").target_triple == "aarch64-apple-darwin"
    assert resolve_target("macos-aarch64").target_triple == "aarch64-apple-darwin"
    assert resolve_target("linux-aarch64-musl").target_triple == "aarch64-unknown-linux-musl"
    assert resolve_target("windows-arm64").target_triple == "aarch64-pc-windows-msvc"

    with pytest.raises(VacpackError, match="Unsupported target"):
        resolve_target("freebsd-riscv64")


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
