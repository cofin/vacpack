"""Tests for target resolution and ELF glibc inspection."""

from pathlib import Path

import pytest

from vacpack.elf import extract_elf_glibc_versions
from vacpack.exceptions import VacpackError
from vacpack.targets import TARGET_SPECS, resolve_target


def test_resolve_known_targets() -> None:
    x64 = resolve_target("x86_64-unknown-linux-gnu")
    arm = resolve_target("aarch64-unknown-linux-gnu")
    assert x64.go_arch == "amd64"
    assert arm.go_arch == "arm64"
    assert set(TARGET_SPECS) == {"x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu"}


def test_resolve_unknown_target_fails() -> None:
    with pytest.raises(VacpackError, match="Unsupported target"):
        resolve_target("riscv64-unknown-linux-gnu")


def test_extract_elf_glibc_versions_ignores_non_elf(tmp_path: Path) -> None:
    plain = tmp_path / "hello.txt"
    plain.write_text("not an elf binary", encoding="utf-8")
    assert extract_elf_glibc_versions(plain) == set()
