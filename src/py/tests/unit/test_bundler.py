"""Unit tests for staging archives, checksum verification, glibc checks, and launcher resolution."""

import gzip
import hashlib
import io
import os
import stat
import struct
import subprocess
import sys
import tarfile
import urllib.error
from email.message import Message
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from tests.conftest import build_synthetic_elf64_verneed
from tests.unit.test_macho import _build_minimal_macho64_launcher
from tests.unit.test_pe import _build_pe64_with_trailer
from vacpack.__metadata__ import __version__
from vacpack.bundler import (
    OnefileBundler,
    archive_distribution,
    assemble_onefile,
    check_staged_glibc,
    combine_universal,
    resolve_launcher_binary,
    verify_file_sha256,
)
from vacpack.exceptions import VacpackError, VacpackIntegrityError
from vacpack.pe import PEBinary
from vacpack.targets import resolve_target
from vacpack.trailer import LaunchConfig, verify_onefile_trailer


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


def _install_fake_opener(monkeypatch: pytest.MonkeyPatch, payloads: dict[str, object]) -> list[str]:
    seen_urls: list[str] = []

    class _FakeOpener:
        def open(self, req: object, timeout: float = 0) -> io.BytesIO:
            _ = timeout
            url = req.full_url if hasattr(req, "full_url") else str(req)
            seen_urls.append(url)
            value = payloads[url]
            if isinstance(value, Exception):
                raise value
            assert isinstance(value, bytes)
            return io.BytesIO(value)

    monkeypatch.setattr("vacpack._download.urllib.request.build_opener", _FakeOpener)
    return seen_urls


def test_resolve_launcher_cache_offline_and_manifest_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launchers_dir = tmp_path / "launchers"
    launchers_dir.mkdir()
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr("vacpack.bundler._LAUNCHER_DIR", launchers_dir)
    monkeypatch.setenv("VACPACK_LAUNCHER_URL", "https://mirror.example/launchers/")

    spec = resolve_target("darwin-arm64")
    raw = b"macho-launcher-bytes"
    raw_sha = hashlib.sha256(raw).hexdigest()
    gz = gzip.compress(raw, compresslevel=9, mtime=0)
    gz_sha = hashlib.sha256(gz).hexdigest()

    (launchers_dir / "SHA256SUMS").write_text("not-a-valid-line\n", encoding="utf-8")
    with pytest.raises(VacpackIntegrityError, match="Malformed launcher manifest"):
        OnefileBundler.load_launcher_manifest()

    (launchers_dir / "SHA256SUMS").write_text(f"{raw_sha}  {spec.launcher_filename}\n", encoding="utf-8")
    with pytest.raises(VacpackError, match=r"No prebuilt launcher found.*make build-launchers"):
        resolve_launcher_binary(resolve_target("windows-x64"), cache_dir=cache_dir)

    with pytest.raises(VacpackError, match=r"Offline mode is enabled.*vacpack download.*--custom-launcher"):
        resolve_launcher_binary(spec, offline=True, cache_dir=cache_dir)

    (launchers_dir / "SHA256SUMS").write_text(
        f"{raw_sha}  {spec.launcher_filename}\n{gz_sha}  {spec.launcher_filename}.gz\n", encoding="utf-8"
    )
    cache_dir.mkdir()
    (cache_dir / spec.launcher_filename).write_bytes(b"corrupt-cache")
    status_before = {item.filename: item for item in OnefileBundler.launcher_status(cache_dir=cache_dir)}
    assert len(status_before) == 6
    assert status_before[spec.launcher_filename].status == "missing"
    assert (cache_dir / spec.launcher_filename).is_file()

    with pytest.raises(VacpackError, match="Offline mode is enabled"):
        resolve_launcher_binary(spec, offline=True, cache_dir=cache_dir)
    assert (cache_dir / spec.launcher_filename).read_bytes() == b"corrupt-cache"

    seen = _install_fake_opener(monkeypatch, {f"https://mirror.example/launchers/{spec.launcher_filename}.gz": gz})
    resolved = resolve_launcher_binary(spec, cache_dir=cache_dir)
    assert resolved == (cache_dir / spec.launcher_filename).resolve()
    assert resolved.read_bytes() == raw
    assert seen == [f"https://mirror.example/launchers/{spec.launcher_filename}.gz"]
    assert [p.name for p in cache_dir.iterdir()] == [spec.launcher_filename]
    if sys.platform != "win32":
        assert os.access(resolved, os.X_OK)

    assert resolve_launcher_binary(spec, offline=True, cache_dir=cache_dir) == resolved
    assert len(seen) == 1

    bundled_spec = resolve_target("linux-x64")
    bundled_file = launchers_dir / bundled_spec.launcher_filename
    bundled_file.write_bytes(b"bundled-linux")
    assert resolve_launcher_binary(bundled_spec, offline=True, cache_dir=cache_dir) == bundled_file

    status_after = {item.filename: item for item in OnefileBundler.launcher_status(cache_dir=cache_dir)}
    assert status_after[bundled_spec.launcher_filename].status == "bundled"
    assert status_after[spec.launcher_filename].status == "cached"
    assert status_after["vacpack-launcher-windows-amd64.exe"].status == "missing"


def test_resolve_launcher_raw_fallback_integrity_and_url_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launchers_dir = tmp_path / "launchers"
    launchers_dir.mkdir()
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr("vacpack.bundler._LAUNCHER_DIR", launchers_dir)
    monkeypatch.setenv("VACPACK_LAUNCHER_URL", "https://mirror.example/v1")

    spec = resolve_target("windows-x64")
    raw = b"MZ-launcher"
    raw_sha = hashlib.sha256(raw).hexdigest()
    (launchers_dir / "SHA256SUMS").write_text(f"{raw_sha}  {spec.launcher_filename}\n", encoding="utf-8")
    seen = _install_fake_opener(monkeypatch, {f"https://mirror.example/v1/{spec.launcher_filename}": raw})
    assert resolve_launcher_binary(spec, cache_dir=cache_dir).read_bytes() == raw
    assert seen == [f"https://mirror.example/v1/{spec.launcher_filename}"]

    bad_raw_gz = gzip.compress(b"different-binary", mtime=0)
    bad_raw_gz_sha = hashlib.sha256(bad_raw_gz).hexdigest()
    (launchers_dir / "SHA256SUMS").write_text(
        f"{raw_sha}  {spec.launcher_filename}\n{bad_raw_gz_sha}  {spec.launcher_filename}.gz\n", encoding="utf-8"
    )
    bad_cache = tmp_path / "bad-cache"
    _install_fake_opener(monkeypatch, {f"https://mirror.example/v1/{spec.launcher_filename}.gz": bad_raw_gz})
    with pytest.raises(VacpackIntegrityError, match="SHA-256 mismatch"):
        resolve_launcher_binary(spec, cache_dir=bad_cache)
    assert list(bad_cache.iterdir()) == []

    _install_fake_opener(monkeypatch, {f"https://mirror.example/v1/{spec.launcher_filename}.gz": b"wrong-gz"})
    with pytest.raises(VacpackIntegrityError, match="SHA-256 mismatch"):
        resolve_launcher_binary(spec, cache_dir=bad_cache)

    corrupt_deflate = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03\xff\xff\xff\xff"
    corrupt_sha = hashlib.sha256(corrupt_deflate).hexdigest()
    (launchers_dir / "SHA256SUMS").write_text(
        f"{raw_sha}  {spec.launcher_filename}\n{corrupt_sha}  {spec.launcher_filename}.gz\n", encoding="utf-8"
    )
    _install_fake_opener(monkeypatch, {f"https://mirror.example/v1/{spec.launcher_filename}.gz": corrupt_deflate})
    with pytest.raises(VacpackIntegrityError, match="Failed to decompress"):
        resolve_launcher_binary(spec, cache_dir=bad_cache)

    _install_fake_opener(
        monkeypatch,
        {f"https://mirror.example/v1/{spec.launcher_filename}.gz": urllib.error.URLError("connection refused")},
    )
    with pytest.raises(VacpackError, match=r"Failed to download .*connection refused"):
        resolve_launcher_binary(spec, cache_dir=bad_cache)


def test_archive_distribution_passes_explicit_gzip_level(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "hello.txt").write_text("hello", encoding="utf-8")

    real_gzip = gzip.GzipFile
    seen_levels: list[object] = []

    def _recording_gzip(*args: Any, **kwargs: Any) -> gzip.GzipFile:
        seen_levels.append(kwargs.get("compresslevel"))
        return real_gzip(*args, **kwargs)

    monkeypatch.setattr("vacpack.bundler.gzip.GzipFile", _recording_gzip)
    archive_distribution(staging, tmp_path / "default.tar.gz")
    archive_distribution(staging, tmp_path / "fast.tar.gz", compression="gzip", compression_level=3)
    assert seen_levels == [9, 3]


def test_archive_distribution_zstd_module_and_cli_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "hello.txt").write_text("hello", encoding="utf-8")

    seen_options: list[dict[object, object]] = []

    class _FakeZstdModule(ModuleType):
        CompressionParameter = SimpleNamespace(compression_level="lvl", checksum_flag="chk")

        @staticmethod
        def open(path: Path, mode: str, *, options: dict[object, object]) -> Any:
            seen_options.append(options)
            return Path(path).open(mode)

    fake_zstd = _FakeZstdModule("backports.zstd")
    monkeypatch.setitem(sys.modules, "compression.zstd", None)
    monkeypatch.setitem(sys.modules, "backports.zstd", fake_zstd)
    out_mod, _ = archive_distribution(staging, tmp_path / "mod.tar.zst", compression="zstd")
    assert out_mod.is_file()
    assert seen_options == [{"lvl": 19, "chk": 1}]

    monkeypatch.setitem(sys.modules, "backports.zstd", None)
    recorded_cmds: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert kwargs.get("timeout") == 600.0
        recorded_cmds.append(cmd)
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"\x28\xb5\x2f\xfd\x20\x00")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.bundler.shutil.which", lambda name: "/usr/bin/zstd" if name == "zstd" else None)
    monkeypatch.setattr("vacpack.bundler.subprocess.run", _fake_run)
    out_cli, _ = archive_distribution(staging, tmp_path / "cli.tar.zst", compression="zstd", compression_level=12)
    assert out_cli.is_file()
    assert recorded_cmds[0][:7] == ["/usr/bin/zstd", "-12", "-T1", "--check", "-q", "-f", "-o"]

    monkeypatch.setattr("vacpack.bundler.shutil.which", lambda _name: None)
    with pytest.raises(VacpackError, match=r"vacpack\[zstd\]"):
        archive_distribution(staging, tmp_path / "none.tar.zst", compression="zstd")


@pytest.mark.parametrize(
    ("payload", "should_fail"),
    [
        (b"\x28\xb5\x2f\xfd\x00" + bytes([13 << 3]) + b"\x01\x00\x00", False),
        (b"\x28\xb5\x2f\xfd\x00" + bytes([(13 << 3) | 1]) + b"\x01\x00\x00", True),
        (b"\x28\xb5\x2f\xfd\x00" + bytes([14 << 3]) + b"\x01\x00\x00", True),
        (b"\x28\xb5\x2f\xfd\x20\x00\x01\x00\x00", False),
        (b"\x28\xb5\x2f\xfd\xa0" + struct.pack("<I", 8 * 1024 * 1024) + b"\x01\x00\x00", False),
        (b"\x28\xb5\x2f\xfd\xa0" + struct.pack("<I", 8 * 1024 * 1024 + 1) + b"\x01\x00\x00", True),
        (b"\x28\xb5\x2f\xfd\xa2\x34\x12" + struct.pack("<I", 9 * 1024 * 1024), True),
        (b"\x28\xb5\x2f\xfd\xa0\x00", True),
        (
            b"\x50\x2a\x4d\x18"
            + struct.pack("<I", 2)
            + b"ok"
            + b"\x28\xb5\x2f\xfd\x00"
            + bytes([(13 << 3) | 1])
            + b"\x01\x00\x00",
            True,
        ),
        (b"\x50\x2a\x4d\x18" + struct.pack("<I", 0), True),
        (b"\x50\x2a\x4d\x18" + struct.pack("<I", 0) + b"NOPE", True),
        (b"\x28\xb5\x2f\xfd\x00", True),
    ],
)
def test_assemble_validates_zstd_window_limit(tmp_path: Path, payload: bytes, *, should_fail: bool) -> None:
    archive = tmp_path / "payload.tar.zst"
    archive.write_bytes(payload)
    launcher = tmp_path / "launcher"
    launcher.write_bytes(b"\x7fELF-FAKE")
    cfg = LaunchConfig(app_name="demo", python_module="demo")
    if should_fail:
        with pytest.raises(VacpackError, match=r"8 MiB|Truncated zstd|Missing zstd|Invalid zstd"):
            assemble_onefile(archive, tmp_path / "out", cfg, launcher_path=launcher, target="linux-x64")
    else:
        out, _ = assemble_onefile(archive, tmp_path / "out", cfg, launcher_path=launcher, target="linux-x64")
        assert out.is_file()


def test_resolve_launcher_404_fallback_file_mirror_copy_bundled_and_cache_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launchers_dir = tmp_path / "launchers"
    launchers_dir.mkdir()
    monkeypatch.setattr("vacpack.bundler._LAUNCHER_DIR", launchers_dir)

    spec = resolve_target("windows-x64")
    raw = b"MZ-raw-launcher"
    raw_sha = hashlib.sha256(raw).hexdigest()
    gz_sha = hashlib.sha256(gzip.compress(raw, mtime=0)).hexdigest()
    bundled_spec = resolve_target("linux-x64")
    bundled_raw = b"ELF-bundled"
    bundled_sha = hashlib.sha256(bundled_raw).hexdigest()
    (launchers_dir / bundled_spec.launcher_filename).write_bytes(bundled_raw)
    (launchers_dir / "SHA256SUMS").write_text(
        f"{raw_sha}  {spec.launcher_filename}\n"
        f"{gz_sha}  {spec.launcher_filename}.gz\n"
        f"{bundled_sha}  {bundled_spec.launcher_filename}\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("VACPACK_LAUNCHER_URL", "https://mirror.example/v0.2.0")
    gz_url = f"https://mirror.example/v0.2.0/{spec.launcher_filename}.gz"
    raw_url = f"https://mirror.example/v0.2.0/{spec.launcher_filename}"
    seen = _install_fake_opener(
        monkeypatch, {gz_url: urllib.error.HTTPError(gz_url, 404, "Not Found", Message(), None), raw_url: raw}
    )
    http_cache = tmp_path / "http-cache"
    assert resolve_launcher_binary(spec, cache_dir=http_cache).read_bytes() == raw
    assert seen == [gz_url, raw_url]

    seen_500 = _install_fake_opener(
        monkeypatch, {gz_url: urllib.error.HTTPError(gz_url, 500, "Server Error", Message(), None), raw_url: raw}
    )
    with pytest.raises(VacpackError, match="HTTP 500"):
        resolve_launcher_binary(spec, cache_dir=tmp_path / "err-cache")
    assert seen_500 == [gz_url]

    mirror = tmp_path / "file-mirror"
    mirror.mkdir()
    (mirror / spec.launcher_filename).write_bytes(raw)
    monkeypatch.setenv("VACPACK_LAUNCHER_URL", mirror.as_uri())

    def _forbid_opener(*_args: object, **_kwargs: object) -> object:
        msg = "file:// must not call urllib build_opener"
        raise AssertionError(msg)

    monkeypatch.setattr("vacpack._download.urllib.request.build_opener", _forbid_opener)
    file_cache = tmp_path / "file-cache"
    assert resolve_launcher_binary(spec, cache_dir=file_cache).read_bytes() == raw

    copied = OnefileBundler(bundled_spec, launcher_cache_dir=file_cache).resolve_launcher(copy_bundled=True)
    assert copied == (file_cache / bundled_spec.launcher_filename).resolve()
    assert copied.read_bytes() == bundled_raw
    if sys.platform != "win32":
        assert os.access(copied, os.X_OK)

    monkeypatch.setenv("VACPACK_CACHE_DIR", str(tmp_path / "custom-dl"))
    monkeypatch.setenv("VACPACK_RUNTIME_HOME", str(tmp_path / "other-rt" / "runtime"))
    assert OnefileBundler.default_launcher_cache_dir() == (tmp_path / "custom-dl" / "launchers" / __version__).resolve()


def test_archive_zstd_cli_scales_timeout_and_assemble_strips_presigned_pe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "hello.txt").write_text("hello", encoding="utf-8")
    monkeypatch.setitem(sys.modules, "compression.zstd", None)
    monkeypatch.setitem(sys.modules, "backports.zstd", None)
    monkeypatch.setattr("vacpack.bundler.shutil.which", lambda name: "/usr/bin/zstd" if name == "zstd" else None)

    real_stat = Path.stat

    def _fake_stat(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self.name == "archive.tar":
            return SimpleNamespace(st_size=256 * 1024 * 1000)
        return real_stat(self, *args, **kwargs)

    seen_timeouts: list[object] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen_timeouts.append(kwargs.get("timeout"))
        assert "-T1" in cmd
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"\x28\xb5\x2f\xfd\x20\x00")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(Path, "stat", _fake_stat)
    monkeypatch.setattr("vacpack.bundler.subprocess.run", _fake_run)
    archive_distribution(staging, tmp_path / "big.tar.zst", compression="zstd")
    assert seen_timeouts == [1000.0]

    monkeypatch.setattr(Path, "stat", real_stat)
    signed_launcher = tmp_path / "signed-launcher.exe"
    signed_launcher.write_bytes(_build_pe64_with_trailer(b"STUB", cert_blob=b"OLD-CERT"))
    payload = tmp_path / "payload.tar.gz"
    payload.write_bytes(b"payload-data")
    out, _ = assemble_onefile(
        payload,
        tmp_path / "app.exe",
        LaunchConfig(app_name="demo", python_module="demo", python_relpath="python/python.exe"),
        launcher_path=signed_launcher,
        target="windows-x64",
    )
    assert PEBinary.has_signature(out) is False
    assert b"OLD-CERT" not in out.read_bytes()
    assert verify_onefile_trailer(out).config.app_name == "demo"


def test_archive_normalizes_modes_and_combine_universal(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    (staging / "data").mkdir(parents=True)
    secret = staging / "data" / "info.txt"
    secret.write_text("hi", encoding="utf-8")
    script = staging / "run.sh"
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    if sys.platform != "win32":
        (staging / "data").chmod(0o700)
        secret.chmod(0o600)
        script.chmod(0o700)

    out, _ = archive_distribution(staging, tmp_path / "bundle.tar.gz", root_name="app")
    if sys.platform != "win32":
        assert stat.S_IMODE(out.stat().st_mode) == 0o644
    with tarfile.open(out, "r:gz") as tar:
        modes = {m.name: m.mode for m in tar.getmembers()}
    assert modes["app/data"] == 0o755
    assert modes["app/data/info.txt"] == 0o644
    if sys.platform != "win32":
        assert modes["app/run.sh"] == 0o755

    win_shim = OnefileBundler.render_relocatable_shim(
        LaunchConfig(
            app_name="demo",
            entry_point="demo.cli:main",
            python_relpath="python/python.exe",
            extra_env=(("APP_DATA", "${BUNDLE_ROOT}\\share"), ("PCT", "100%")),
        ),
        resolve_target("windows-x64"),
    )
    assert 'set "DEMO_RUNTIME_MODE=relocatable-archive"' in win_shim
    assert 'set "APP_DATA=%BUNDLE_ROOT%\\share"' in win_shim
    assert 'set "PCT=100%%"' in win_shim

    arm_l = tmp_path / "arm-l"
    x64_l = tmp_path / "x64-l"
    arm_l.write_bytes(_build_minimal_macho64_launcher(0x0100000C))
    x64_l.write_bytes(_build_minimal_macho64_launcher(0x01000007))
    payload = tmp_path / "p.tar.gz"
    payload.write_bytes(b"payload")
    arm_bin, _ = assemble_onefile(
        payload,
        tmp_path / "arm",
        LaunchConfig(app_name="demo", python_module="demo"),
        launcher_path=arm_l,
        target="macos-arm64",
    )
    x64_bin, _ = assemble_onefile(
        payload,
        tmp_path / "x64",
        LaunchConfig(app_name="demo", python_module="demo"),
        launcher_path=x64_l,
        target="macos-x64",
    )
    with pytest.raises(VacpackError, match="at least two"):
        combine_universal([arm_bin], tmp_path / "one")
    combined, digest = combine_universal([arm_bin, x64_bin], tmp_path / "univ")
    assert combined.with_name("univ.sha256").read_text(encoding="utf-8") == f"{digest}  univ\n"
