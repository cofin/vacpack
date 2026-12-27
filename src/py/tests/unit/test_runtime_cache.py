"""Tests for offline runtime cache inspection and pruning."""

import os
import sys
from pathlib import Path

import pytest

if sys.platform != "win32":
    import fcntl

from vacpack.runtime_cache import RuntimeCache, default_runtime_base, inspect_runtime_environment, prune_runtime_cache

_ACTIVE = "a" * 64
_STALE = "b" * 64
_LOCKED = "c" * 64


def test_inspect_and_prune_runtime_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = tmp_path / "runtime"
    (base / _ACTIVE).mkdir(parents=True)
    (base / _ACTIVE / "keep.txt").write_text("active", encoding="utf-8")
    (base / _STALE).mkdir(parents=True)
    (base / _STALE / "drop.txt").write_text("stale-data", encoding="utf-8")
    (base / f"{_STALE}.lock").write_text("", encoding="utf-8")
    (base / f".extract-{_ACTIVE}-1234").mkdir()
    (base / ".extract-orphan").mkdir()

    monkeypatch.setenv("DEMO_RUNTIME_MODE", "onefile")
    monkeypatch.setenv("DEMO_RUNTIME_HASH", _ACTIVE)

    report = inspect_runtime_environment("demo", runtime_base=base)
    assert report.runtime_mode == "onefile"
    assert report.active_hash == _ACTIVE
    assert len(report.cache_entries) == 5

    dry = prune_runtime_cache("demo", runtime_base=base, dry_run=True)
    assert dry.dry_run is True
    assert (base / _STALE).exists()
    assert len(dry.pruned_paths) == 2

    real = prune_runtime_cache("demo", runtime_base=base, dry_run=False)
    assert real.dry_run is False
    assert (base / _ACTIVE).exists()
    assert (base / f".extract-{_ACTIVE}-1234").exists()
    assert (base / f"{_STALE}.lock").exists()
    assert not (base / _STALE).exists()
    assert not (base / ".extract-orphan").exists()


def test_prune_dry_run_does_not_create_lock_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = tmp_path / "runtime"
    (base / _STALE).mkdir(parents=True)
    monkeypatch.delenv("DEMO_RUNTIME_HASH", raising=False)

    dry = prune_runtime_cache("demo", runtime_base=base, dry_run=True)
    assert str(base / _STALE) in dry.pruned_paths
    assert not (base / f"{_STALE}.lock").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Uses POSIX fcntl.flock")
def test_prune_skips_locked_cache_and_staging_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = tmp_path / "runtime"
    (base / _LOCKED).mkdir(parents=True)
    (base / f".extract-{_LOCKED}-999").mkdir()
    lock_path = base / f"{_LOCKED}.lock"
    monkeypatch.delenv("DEMO_RUNTIME_HASH", raising=False)

    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        report = prune_runtime_cache("demo", runtime_base=base, dry_run=False)
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    assert report.pruned_paths == []
    assert (base / _LOCKED).exists()
    assert (base / f".extract-{_LOCKED}-999").exists()


def test_default_runtime_base_os_parity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("DEMO_RUNTIME_HOME", raising=False)
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    assert default_runtime_base("demo", platform_name="linux") == (tmp_path / ".cache" / "demo" / "runtime").resolve()
    assert (
        default_runtime_base("demo", platform_name="darwin")
        == (tmp_path / "Library" / "Caches" / "demo" / "runtime").resolve()
    )
    assert (
        default_runtime_base("demo", platform_name="win32")
        == (tmp_path / "AppData" / "Local" / "demo" / "runtime").resolve()
    )

    xdg_dir = tmp_path / "xdg-cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(xdg_dir))
    assert default_runtime_base("demo", platform_name="linux") == (xdg_dir / "demo" / "runtime").resolve()

    monkeypatch.setenv("XDG_CACHE_HOME", "relative/cache")
    assert default_runtime_base("demo", platform_name="linux") == (tmp_path / ".cache" / "demo" / "runtime").resolve()

    win_local = tmp_path / "LocalAppData"
    monkeypatch.setenv("LOCALAPPDATA", str(win_local))
    assert default_runtime_base("demo", platform_name="win32") == (win_local / "demo" / "runtime").resolve()

    monkeypatch.setenv("DEMO_RUNTIME_HOME", "~/custom-rt")
    assert default_runtime_base("demo", platform_name="linux") == (tmp_path / "custom-rt").resolve()
    assert RuntimeCache("demo").base_dir == (tmp_path / "custom-rt").resolve()


@pytest.mark.parametrize(
    ("platform_name", "expected_rel"),
    [
        ("linux", Path(".cache") / "vacpack" / "downloads"),
        ("darwin", Path("Library") / "Caches" / "vacpack" / "downloads"),
        ("win32", Path("AppData") / "Local" / "vacpack" / "downloads"),
    ],
)
def test_default_download_root_ignores_runtime_home_and_honors_cache_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform_name: str, expected_rel: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("VACPACK_RUNTIME_HOME", str(tmp_path / "isolated-runtime" / "rt"))
    monkeypatch.delenv("VACPACK_CACHE_DIR", raising=False)
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    assert RuntimeCache.default_download_root(platform_name=platform_name) == (tmp_path / expected_rel).resolve()

    monkeypatch.setenv("VACPACK_CACHE_DIR", "~/shared-cache")
    assert RuntimeCache.default_download_root(platform_name=platform_name) == (tmp_path / "shared-cache").resolve()


def test_relocatable_archive_mode_honors_runtime_base_and_skips_prune(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = tmp_path / "bundle"
    (bundle / _STALE).mkdir(parents=True)
    (bundle / "python").mkdir()
    monkeypatch.setenv("DEMO_RUNTIME_MODE", "relocatable-archive")
    monkeypatch.setenv("DEMO_RUNTIME_BASE", str(bundle))
    monkeypatch.setenv("DEMO_RUNTIME_HASH", _ACTIVE)
    monkeypatch.setenv("DEMO_RUNTIME_BINARY", str(tmp_path / "old-onefile"))

    assert default_runtime_base("demo") == bundle.resolve()
    report = inspect_runtime_environment("demo")
    assert report.runtime_mode == "relocatable-archive"
    assert report.runtime_base == str(bundle.resolve())
    assert report.active_hash is None
    assert report.runtime_binary is None

    prune_report = prune_runtime_cache("demo")
    assert prune_report.pruned_paths == []
    assert prune_report.kept_paths == []
    assert prune_report.reclaimed_bytes == 0
    assert (bundle / _STALE).is_dir()
