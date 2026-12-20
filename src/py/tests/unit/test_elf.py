"""Unit tests for pure-Python ELF64 GLIBC symbol version inspection."""

from pathlib import Path

import pytest

from tests.conftest import build_synthetic_elf64_verneed
from vacpack.elf import extract_elf_glibc_versions, verify_elf_glibc_ceiling
from vacpack.exceptions import VacpackError


def test_extract_elf_glibc_versions_ignores_non_elf(tmp_path: Path) -> None:
    plain = tmp_path / "readme.txt"
    plain.write_text("not an elf binary", encoding="utf-8")
    assert extract_elf_glibc_versions(plain) == set()


def test_extract_and_verify_compliant_elf64(tmp_path: Path) -> None:
    elf_file = tmp_path / "compliant.so"
    elf_file.write_bytes(build_synthetic_elf64_verneed(["GLIBC_2.2.5", "GLIBC_2.17", "GLIBC_2.28"]))

    versions = extract_elf_glibc_versions(elf_file)
    assert versions == {(2, 2), (2, 17), (2, 28)}
    assert verify_elf_glibc_ceiling(tmp_path, (2, 28)) == []


def test_verify_elf_glibc_ceiling_rejects_newer_symbol(tmp_path: Path) -> None:
    elf_file = tmp_path / "too_new.so"
    elf_file.write_bytes(build_synthetic_elf64_verneed(["GLIBC_2.17", "GLIBC_2.34"]))

    assert extract_elf_glibc_versions(elf_file) == {(2, 17), (2, 34)}
    with pytest.raises(VacpackError, match=r"too_new\.so: requires GLIBC 2\.34 \(max 2\.28\)"):
        verify_elf_glibc_ceiling(tmp_path, (2, 28))
