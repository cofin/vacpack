"""Unit tests for staging archives, checksum verification, glibc checks, and launcher resolution."""

import tarfile
from pathlib import Path

import pytest

from tests.conftest import build_synthetic_elf64_verneed
from vacpack.bundler import archive_distribution, check_staged_glibc, resolve_launcher_binary, verify_file_sha256
from vacpack.exceptions import VacpackError, VacpackIntegrityError
from vacpack.targets import resolve_target


def test_archive_distribution_is_deterministic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    staging = tmp_path / "staging"
    (staging / "bin").mkdir(parents=True)
    (staging / "bin" / "hello.txt").write_text("hello vacpack\n", encoding="utf-8")

    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1700000000")
    out_a, sha_a = archive_distribution(staging, tmp_path / "a.tar.gz", root_name="app")
    out_b, sha_b = archive_distribution(staging, tmp_path / "b.tar.gz", root_name="app")

    assert out_a.is_file()
    assert out_b.is_file()
    assert sha_a == sha_b
    assert out_a.read_bytes() == out_b.read_bytes()


def test_archive_distribution_missing_staging_dir_fails(tmp_path: Path) -> None:
    with pytest.raises(VacpackError, match="Staging directory not found"):
        archive_distribution(tmp_path / "missing", tmp_path / "out.tar.gz")


def test_verify_file_sha256_match_mismatch_and_missing(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    sample = staging / "sample.bin"
    sample.write_bytes(b"vacpack-checksum-test")
    archive_path, digest = archive_distribution(staging, tmp_path / "pack.tar.gz")

    assert verify_file_sha256(archive_path, digest) == digest
    assert verify_file_sha256(archive_path, digest.upper()) == digest

    with pytest.raises(VacpackIntegrityError, match="SHA-256 mismatch"):
        verify_file_sha256(archive_path, "0" * 64)

    with pytest.raises(VacpackIntegrityError, match="Artifact not found"):
        verify_file_sha256(tmp_path / "does-not-exist", "0" * 64)


def test_check_staged_glibc_compliant_and_violating(tmp_path: Path) -> None:
    compliant_dir = tmp_path / "compliant"
    compliant_dir.mkdir()
    (compliant_dir / "libok.so").write_bytes(build_synthetic_elf64_verneed(["GLIBC_2.17", "GLIBC_2.28"]))
    check_staged_glibc(compliant_dir, "x86_64-unknown-linux-gnu")

    violating_dir = tmp_path / "violating"
    violating_dir.mkdir()
    (violating_dir / "libnew.so").write_bytes(build_synthetic_elf64_verneed(["GLIBC_2.17", "GLIBC_2.34"]))
    with pytest.raises(VacpackError, match=r"GLIBC 2\.34"):
        check_staged_glibc(violating_dir, "x86_64-unknown-linux-gnu")


def test_resolve_launcher_binary_explicit_and_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spec = resolve_target("x86_64-unknown-linux-gnu")
    explicit = tmp_path / "custom-launcher"
    explicit.write_bytes(b"\x7fELF-LAUNCHER")

    assert resolve_launcher_binary(spec, explicit_launcher=explicit) == explicit

    with pytest.raises(VacpackError, match="Launcher binary not found"):
        resolve_launcher_binary(spec, explicit_launcher=tmp_path / "missing-launcher")

    monkeypatch.setattr("vacpack.bundler._LAUNCHER_DIR", tmp_path / "empty_launchers")
    with pytest.raises(VacpackError, match=r"No prebuilt launcher found.*--custom-launcher"):
        resolve_launcher_binary(spec)


def test_archive_distribution_rejects_windows_symlinks_and_preserves_posix_exec_bits(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    py_bin = staging / "python" / "bin" / "python3"
    py_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    py_bin.chmod(0o644)
    (staging / "runtimes" / "bun").mkdir(parents=True)
    bun_bin = staging / "runtimes" / "bun" / "bun"
    bun_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    bun_bin.chmod(0o644)

    archive_path, _ = archive_distribution(
        staging, tmp_path / "posix.tar.gz", root_name="demo", target=resolve_target("linux-x64")
    )
    with tarfile.open(archive_path, "r:gz") as tar:
        assert tar.getmember("demo/python/bin/python3").mode & 0o777 == 0o755
        assert tar.getmember("demo/runtimes/bun/bun").mode & 0o777 == 0o755

    (staging / "link").symlink_to(py_bin)
    with pytest.raises(VacpackError, match="Symlinks are not supported when targeting Windows"):
        archive_distribution(staging, tmp_path / "win.tar.gz", root_name="demo", target=resolve_target("windows-x64"))
