"""Tests for offline runtime cache inspection and pruning."""

from pathlib import Path

import pytest

from vacpack.runtime_cache import inspect_runtime_environment, prune_runtime_cache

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

    monkeypatch.setenv("DEMO_RUNTIME_MODE", "go-onefile")
    monkeypatch.setenv("DEMO_RUNTIME_HASH", _ACTIVE)

    report = inspect_runtime_environment("demo", runtime_base=base)
    assert report.runtime_mode == "go-onefile"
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
