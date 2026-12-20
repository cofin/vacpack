"""Tests for offline runtime cache inspection and pruning."""

from pathlib import Path

import pytest

from vacpack.runtime_cache import RuntimeCache, default_runtime_base, inspect_runtime_environment, prune_runtime_cache

_ACTIVE = "a" * 64
_STALE = "b" * 64


def test_inspect_and_prune_runtime_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = tmp_path / "runtime"
    (base / _ACTIVE).mkdir(parents=True)
    (base / _ACTIVE / "keep.txt").write_text("active", encoding="utf-8")
    (base / _STALE).mkdir(parents=True)
    (base / _STALE / "drop.txt").write_text("stale-data", encoding="utf-8")
    (base / f"{_STALE}.lock").write_text("", encoding="utf-8")
    (base / ".extract-orphan").mkdir()

    monkeypatch.setenv("DEMO_RUNTIME_MODE", "onefile")
    monkeypatch.setenv("DEMO_RUNTIME_HASH", _ACTIVE)

    report = inspect_runtime_environment("demo", runtime_base=base)
    assert report.runtime_mode == "onefile"
    assert report.active_hash == _ACTIVE
    assert len(report.cache_entries) == 4

    dry = prune_runtime_cache("demo", runtime_base=base, dry_run=True)
    assert dry.dry_run is True
    assert (base / _STALE).exists()
    assert len(dry.pruned_paths) == 3

    real = prune_runtime_cache("demo", runtime_base=base, dry_run=False)
    assert real.dry_run is False
    assert (base / _ACTIVE).exists()
    assert not (base / _STALE).exists()
    assert not (base / f"{_STALE}.lock").exists()
    assert not (base / ".extract-orphan").exists()


def test_default_runtime_base_os_parity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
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
