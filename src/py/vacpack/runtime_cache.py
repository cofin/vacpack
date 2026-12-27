"""Inspect active vacpack runtime environments and prune stale cache directories."""

import contextlib
import os
import platform
import re
import shutil
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, Optional

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

__all__ = (
    "RUNTIME_HASH_RE",
    "RuntimeCache",
    "RuntimeCacheEntry",
    "RuntimeEnvironmentReport",
    "RuntimeMode",
    "RuntimePruneReport",
    "default_runtime_base",
    "inspect_runtime_environment",
    "prune_runtime_cache",
)

RUNTIME_HASH_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")
RuntimeMode = Literal["onefile", "relocatable-archive", "venv-or-system"]
RuntimeEntryKind = Literal["runtime-cas", "lock", "other"]


@dataclass(frozen=True)
class RuntimeCacheEntry:
    """Single entry found under a vacpack runtime cache directory."""

    __slots__ = ("active", "kind", "name", "path", "size_bytes")

    name: str
    path: str
    kind: RuntimeEntryKind
    size_bytes: int
    active: bool


@dataclass(frozen=True)
class RuntimeEnvironmentReport:
    """Snapshot of the active runtime mode and cached extraction entries."""

    __slots__ = (
        "active_hash",
        "cache_entries",
        "python_executable",
        "python_version",
        "runtime_base",
        "runtime_binary",
        "runtime_mode",
        "total_bytes",
    )

    runtime_mode: RuntimeMode
    runtime_base: str
    runtime_binary: Optional[str]
    python_executable: str
    python_version: str
    active_hash: Optional[str]
    cache_entries: list[RuntimeCacheEntry]
    total_bytes: int


@dataclass(frozen=True)
class RuntimePruneReport:
    """Summary of removed and retained runtime cache entries."""

    __slots__ = ("active_hash", "dry_run", "kept_paths", "pruned_paths", "reclaimed_bytes", "runtime_base")

    runtime_base: str
    dry_run: bool
    active_hash: Optional[str]
    pruned_paths: list[str]
    kept_paths: list[str]
    reclaimed_bytes: int


class RuntimeCache:
    """Inspect and prune content-addressed runtime extraction caches."""

    __slots__ = ("_app_name", "_env_prefix", "_runtime_base")

    def __init__(self, app_name: str, *, env_prefix: Optional[str] = None, runtime_base: Optional[Path] = None) -> None:
        self._app_name = app_name
        self._env_prefix = env_prefix or app_name.replace("-", "_").upper()
        self._runtime_base = runtime_base.resolve() if runtime_base is not None else None

    @property
    def base_dir(self) -> Path:
        """Return the resolved cache base directory."""
        if self._runtime_base is not None:
            return self._runtime_base
        return self.default_base(self._app_name, env_prefix=self._env_prefix)

    @staticmethod
    def _expand_home_override(raw: str) -> Path:
        if raw == "~":
            return Path.home().resolve()
        if raw.startswith(("~/", "~\\")):
            return (Path.home() / raw[2:]).resolve()
        return Path(raw).expanduser().resolve()

    @classmethod
    def default_base(
        cls, app_name: str, *, env_prefix: Optional[str] = None, platform_name: Optional[str] = None
    ) -> Path:
        """Resolve the OS-standard runtime cache directory matching Go ``os.UserCacheDir()``."""
        prefix = env_prefix or app_name.replace("-", "_").upper()
        raw_mode = os.environ.get(f"{prefix}_RUNTIME_MODE", "").strip()
        if raw_mode == "relocatable-archive":
            raw_base = os.environ.get(f"{prefix}_RUNTIME_BASE", "").strip()
            if raw_base:
                return cls._expand_home_override(raw_base)
        raw = os.environ.get(f"{prefix}_RUNTIME_HOME", "").strip()
        if raw:
            return cls._expand_home_override(raw)
        return (cls._os_cache_dir(platform_name) / app_name / "runtime").resolve()

    @classmethod
    def default_download_root(cls, *, platform_name: Optional[str] = None) -> Path:
        """Resolve the root folder for downloaded launchers, Python builds, runtimes, and wheels."""
        raw = os.environ.get("VACPACK_CACHE_DIR", "").strip()
        if raw:
            return cls._expand_home_override(raw)
        return (cls._os_cache_dir(platform_name) / "vacpack" / "downloads").resolve()

    @staticmethod
    def _os_cache_dir(platform_name: Optional[str] = None) -> Path:
        plat = (platform_name or sys.platform).lower()
        if plat == "darwin":
            return Path.home() / "Library" / "Caches"
        if plat.startswith("win"):
            local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
            if local_app_data:
                return Path(local_app_data)
            return Path.home() / "AppData" / "Local"
        xdg_cache = os.environ.get("XDG_CACHE_HOME", "").strip()
        if xdg_cache and Path(xdg_cache).is_absolute():
            return Path(xdg_cache)
        return Path.home() / ".cache"

    @staticmethod
    def _directory_size(path: Path) -> int:
        if path.is_file() or path.is_symlink():
            return path.lstat().st_size
        total = 0
        for child in path.rglob("*"):
            if child.is_file() and not child.is_symlink():
                total += child.stat().st_size
        return total

    @classmethod
    def _classify_entry(cls, path: Path, active_hash: Optional[str]) -> RuntimeCacheEntry:
        name = path.name
        if path.is_dir() and RUNTIME_HASH_RE.fullmatch(name):
            kind: RuntimeEntryKind = "runtime-cas"
            active = active_hash == name
        elif name.endswith(".lock") and RUNTIME_HASH_RE.fullmatch(name.removesuffix(".lock")):
            kind = "lock"
            active = active_hash == name.removesuffix(".lock")
        else:
            kind = "other"
            active = False
        return RuntimeCacheEntry(
            name=name, path=str(path), kind=kind, size_bytes=cls._directory_size(path), active=active
        )

    def inspect(self) -> RuntimeEnvironmentReport:
        """Inspect the active runtime mode and cached extraction directories."""
        base = self.base_dir
        raw_mode = os.environ.get(f"{self._env_prefix}_RUNTIME_MODE", "")
        active_hash = os.environ.get(f"{self._env_prefix}_RUNTIME_HASH") or None
        runtime_binary = os.environ.get(f"{self._env_prefix}_RUNTIME_BINARY") or None
        if raw_mode == "relocatable-archive":
            mode: RuntimeMode = "relocatable-archive"
            active_hash = None
            runtime_binary = None
        elif raw_mode == "onefile" or (active_hash is not None and RUNTIME_HASH_RE.fullmatch(active_hash)):
            mode = "onefile"
        else:
            mode = "venv-or-system"

        entries = (
            [self._classify_entry(child, active_hash) for child in sorted(base.iterdir(), key=lambda p: p.name)]
            if base.is_dir() and not base.is_symlink()
            else []
        )
        return RuntimeEnvironmentReport(
            runtime_mode=mode,
            runtime_base=str(base),
            runtime_binary=runtime_binary,
            python_executable=sys.executable,
            python_version=platform.python_version(),
            active_hash=active_hash,
            cache_entries=entries,
            total_bytes=sum(entry.size_bytes for entry in entries),
        )

    @staticmethod
    @contextlib.contextmanager
    def _try_exclusive_lock(lock_path: Path, *, create: bool) -> Iterator[bool]:
        if not create and not lock_path.exists():
            yield True
            return
        flags = os.O_RDWR | (os.O_CREAT if create else 0)
        try:
            fd = os.open(str(lock_path), flags, 0o600)
        except OSError:
            yield False
            return
        locked = False
        try:
            if sys.platform == "win32":
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
        except OSError:
            locked = False
        try:
            yield locked
        finally:
            if locked:
                with contextlib.suppress(OSError):
                    if sys.platform == "win32":
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    @staticmethod
    def _lock_hash_for_entry(entry: RuntimeCacheEntry, active_hash: Optional[str]) -> tuple[bool, Optional[str]]:
        if entry.kind == "runtime-cas":
            return (not entry.active), entry.name
        if entry.name.startswith(".extract-"):
            candidate = entry.name.removeprefix(".extract-").split("-", 1)[0]
            if RUNTIME_HASH_RE.fullmatch(candidate):
                return (candidate != active_hash), candidate
            return True, None
        return False, None

    def prune(self, *, dry_run: bool = False) -> RuntimePruneReport:
        """Remove unlocked inactive SHA-256 runtime cache directories and stale staging folders."""
        report = self.inspect()
        if report.runtime_mode == "relocatable-archive" and self._runtime_base is None:
            return RuntimePruneReport(
                runtime_base=report.runtime_base,
                dry_run=dry_run,
                active_hash=report.active_hash,
                pruned_paths=[],
                kept_paths=[],
                reclaimed_bytes=0,
            )
        base = Path(report.runtime_base)
        pruned: list[str] = []
        kept: list[str] = []
        reclaimed = 0

        for entry in report.cache_entries:
            entry_path = Path(entry.path)
            removable, lock_hash = self._lock_hash_for_entry(entry, report.active_hash)
            if not removable:
                kept.append(entry.path)
                continue
            if lock_hash is None:
                pruned.append(entry.path)
                reclaimed += entry.size_bytes
                if not dry_run:
                    self._remove_path(entry_path)
                continue
            with self._try_exclusive_lock(base / f"{lock_hash}.lock", create=not dry_run) as acquired:
                if not acquired:
                    kept.append(entry.path)
                    continue
                pruned.append(entry.path)
                reclaimed += entry.size_bytes
                if not dry_run:
                    self._remove_path(entry_path)

        return RuntimePruneReport(
            runtime_base=report.runtime_base,
            dry_run=dry_run,
            active_hash=report.active_hash,
            pruned_paths=pruned,
            kept_paths=kept,
            reclaimed_bytes=reclaimed,
        )

    @staticmethod
    def _remove_path(entry_path: Path) -> None:
        if entry_path.is_dir() and not entry_path.is_symlink():
            shutil.rmtree(entry_path)
        elif entry_path.exists() or entry_path.is_symlink():
            entry_path.unlink()


def default_runtime_base(
    app_name: str, *, env_prefix: Optional[str] = None, platform_name: Optional[str] = None
) -> Path:
    """Resolve the OS-standard runtime cache directory for ``app_name``."""
    return RuntimeCache.default_base(app_name, env_prefix=env_prefix, platform_name=platform_name)


def inspect_runtime_environment(
    app_name: str, *, env_prefix: Optional[str] = None, runtime_base: Optional[Path] = None
) -> RuntimeEnvironmentReport:
    """Inspect the active runtime mode and cached extraction directories."""
    return RuntimeCache(app_name, env_prefix=env_prefix, runtime_base=runtime_base).inspect()


def prune_runtime_cache(
    app_name: str, *, env_prefix: Optional[str] = None, runtime_base: Optional[Path] = None, dry_run: bool = False
) -> RuntimePruneReport:
    """Remove inactive SHA-256-keyed runtime cache directories and stale staging folders."""
    return RuntimeCache(app_name, env_prefix=env_prefix, runtime_base=runtime_base).prune(dry_run=dry_run)
