"""Optional companion runtime staging (``bun``, ``node``, or custom local archives)."""

import shutil
import tempfile
import urllib.parse
from collections.abc import Sequence
from pathlib import Path
from typing import Final, Optional

from vacpack.bundler import OnefileBundler
from vacpack.config import RuntimeConfig
from vacpack.distro import ArchiveExtractor
from vacpack.exceptions import VacpackError, VacpackIntegrityError
from vacpack.runtime_cache import RuntimeCache
from vacpack.targets import ArtifactPin, TargetSpec

__all__ = (
    "BUN_DEFAULT_VERSION",
    "NODE_DEFAULT_VERSION",
    "SUPPORTED_JS_RUNTIMES",
    "RuntimeStager",
    "resolve_runtime_pin",
    "stage_companion_runtimes",
)

SUPPORTED_JS_RUNTIMES: Final[tuple[str, ...]] = ("bun", "node")
BUN_DEFAULT_VERSION: Final[str] = "1.5.0"
NODE_DEFAULT_VERSION: Final[str] = "26.15.1"

_BUN_PINS: Final[dict[str, tuple[str, str]]] = {
    "x86_64-unknown-linux-gnu": (
        "bun-linux-x64.zip",
        "a88270d43012c3dd0bf41f1977af753851c383b179c889ae1dba822c43533b8e",
    ),
    "aarch64-unknown-linux-gnu": (
        "bun-linux-aarch64.zip",
        "24f0230bcb70747cf48920197a22ba4e057d67636381a3a764b6a77f7062f159",
    ),
    "x86_64-unknown-linux-musl": (
        "bun-linux-x64-musl.zip",
        "f8fbc2b0bdb495733e70306a627e4ea86d82ae6d4193b7f0a1c941a7c33f7d71",
    ),
    "aarch64-unknown-linux-musl": (
        "bun-linux-aarch64-musl.zip",
        "b5f0ded586b0df8b01e6ed6747c7e34fe3deed2f3e2a5600c5c43172b2af2d43",
    ),
    "x86_64-apple-darwin": ("bun-darwin-x64.zip", "02fc11bf84ae4fc0ff8b63e744f4e25599a277109e144f65b0e2f491bc9e29d5"),
    "aarch64-apple-darwin": (
        "bun-darwin-aarch64.zip",
        "f194c2c97c18cf3b1e55b5be86bcc6f31d8fb614e196da266986df44027e6e67",
    ),
    "x86_64-pc-windows-msvc": (
        "bun-windows-x64.zip",
        "a0d14cdac6a3b97cb232fa0786fd371f2634241067e3e6b7f0ed73dcb3054511",
    ),
    "aarch64-pc-windows-msvc": (
        "bun-windows-aarch64.zip",
        "57487677cf4310a3770b6eab8758611cb267a40b50df5f13eefd0bcdff2e42c5",
    ),
}

_NODE_PINS: Final[dict[str, tuple[str, str]]] = {
    "x86_64-unknown-linux-gnu": (
        "node-v26.15.1-linux-x64.tar.gz",
        "1866b4e5a0116e006cdffd40c32980429760613406df18fa5e8900efd0a662cd",
    ),
    "aarch64-unknown-linux-gnu": (
        "node-v26.15.1-linux-arm64.tar.gz",
        "445cbe20f8dd106dabd470c81bcb0f7758684dac81dc2b68dffcb8af6de927b5",
    ),
    "x86_64-unknown-linux-musl": (
        "node-v26.15.1-linux-x64-musl.tar.gz",
        "c73d3bc92ade871b5d7a1f325deb7ea411503b3b7094b71833f7562a5b7bf0dd",
    ),
    "x86_64-apple-darwin": (
        "node-v26.15.1-darwin-x64.tar.gz",
        "e03baed9ebdf74d98987bff133984d3546458ace517fe6669c6e995ff0c61a32",
    ),
    "aarch64-apple-darwin": (
        "node-v26.15.1-darwin-arm64.tar.gz",
        "61736b6519adcc3142aba5a7cffe0763cd750f96b58a27ea4c95f109d9fe6515",
    ),
    "x86_64-pc-windows-msvc": (
        "node-v26.15.1-win-x64.zip",
        "d2547f11d5f9b9d227c73ae32ce7c47ea9acfdf1fe77421268909c5e0c37de1e",
    ),
    "aarch64-pc-windows-msvc": (
        "node-v26.15.1-win-arm64.zip",
        "41319cc1ed09ff2ec785fcc23343867d03e9479c5ebed3546a7fa50fb220729a",
    ),
}


class RuntimeStager:
    """Resolve and stage opt-in companion runtimes (``bun``, ``node``, or custom local builds)."""

    __slots__ = ()

    @staticmethod
    def resolve_pin(
        name: str, target: TargetSpec, *, version: Optional[str] = None, sha256: Optional[str] = None
    ) -> ArtifactPin:
        """Resolve a pinned HTTPS download for a built-in companion runtime."""
        normalized = name.strip().lower()
        if normalized == "deno":
            msg = (
                "Deno is not a built-in vacpack companion runtime. "
                "Use 'bun' or 'node', or supply a custom archive via RuntimeConfig(name='deno', path=...)."
            )
            raise VacpackError(msg)
        if normalized not in SUPPORTED_JS_RUNTIMES:
            supported = ", ".join(SUPPORTED_JS_RUNTIMES)
            msg = (
                f"Unsupported built-in companion runtime {name!r}. "
                f"Supported built-in runtimes: {supported}. Supply path or url+sha256 for custom runtimes."
            )
            raise VacpackError(msg)

        if normalized == "bun":
            entry = _BUN_PINS.get(target.target_triple)
            if entry is None:
                msg = f"No built-in bun pin for target {target.target_triple}"
                raise VacpackError(msg)
            filename, pinned_sha = entry
            chosen_version = (version or BUN_DEFAULT_VERSION).lstrip("v")
            if chosen_version != BUN_DEFAULT_VERSION and not sha256:
                msg = f"Custom bun version {chosen_version!r} requires an explicit sha256 or path."
                raise VacpackError(msg)
            url = f"https://github.com/oven-sh/bun/releases/download/bun-v{chosen_version}/{filename}"
            return ArtifactPin(url=url, sha256=sha256 or pinned_sha, filename=f"bun-v{chosen_version}-{filename}")

        entry = _NODE_PINS.get(target.target_triple)
        if entry is None:
            msg = (
                f"Official Node.js binaries are not published for {target.target_triple}. "
                "Use 'bun' for unsupported Linux musl targets, or pass a custom archive via "
                "--runtime-path or [[tool.vacpack.runtimes]]."
            )
            raise VacpackError(msg)
        filename, pinned_sha = entry
        chosen_version = (version or NODE_DEFAULT_VERSION).lstrip("v")
        if chosen_version != NODE_DEFAULT_VERSION and not sha256:
            msg = f"Custom node version {chosen_version!r} requires an explicit sha256 or path."
            raise VacpackError(msg)
        resolved_filename = filename.replace(NODE_DEFAULT_VERSION, chosen_version)
        url = f"https://nodejs.org/dist/v{chosen_version}/{resolved_filename}"
        return ArtifactPin(url=url, sha256=sha256 or pinned_sha, filename=resolved_filename)

    @staticmethod
    def _default_cache_dir(explicit: Optional[Path]) -> Path:
        if explicit is not None:
            return explicit.resolve()
        return RuntimeCache.default_download_root() / "runtimes"

    @staticmethod
    def _unwrap_single_root(extract_dir: Path) -> Path:
        children = sorted(extract_dir.iterdir())
        if len(children) == 1 and children[0].is_dir() and not children[0].is_symlink():
            return children[0]
        return extract_dir

    @staticmethod
    def _validate_runtime_name(name: str) -> str:
        if not name or name in {".", ".."} or any(ch in name for ch in "/\\:\x00"):
            msg = f"Invalid companion runtime name: {name!r}"
            raise VacpackIntegrityError(msg)
        return name

    @staticmethod
    def _find_runtime_bin_dir(runtime_root: Path, runtime: RuntimeConfig, target: TargetSpec) -> str:
        rel_root = f"runtimes/{runtime.name}"
        resolved_root = runtime_root.resolve()
        if runtime.executable:
            normalized = runtime.executable.replace("\\", "/")
            if normalized.startswith("/") or ":" in normalized or "\x00" in normalized:
                msg = f"Invalid companion runtime executable: {runtime.executable!r}"
                raise VacpackIntegrityError(msg)
            explicit = (resolved_root / normalized).resolve()
            try:
                explicit.relative_to(resolved_root)
            except ValueError as exc:
                msg = f"Companion runtime executable escapes runtime root: {runtime.executable!r}"
                raise VacpackIntegrityError(msg) from exc
            if not explicit.is_file():
                msg = f"Companion runtime {runtime.name!r} missing expected executable {runtime.executable!r}"
                raise VacpackError(msg)
            parent_rel = explicit.parent.relative_to(resolved_root).as_posix()
            return f"{rel_root}/{parent_rel}" if parent_rel != "." else rel_root

        exe_name = f"{runtime.name}{target.exe_suffix}"
        for candidate in (resolved_root / "bin" / exe_name, resolved_root / exe_name):
            if candidate.is_file():
                parent_rel = candidate.parent.relative_to(resolved_root).as_posix()
                return f"{rel_root}/{parent_rel}" if parent_rel != "." else rel_root

        msg = f"Companion runtime {runtime.name!r} staged without executable {exe_name!r} in {runtime_root}"
        raise VacpackError(msg)

    @classmethod
    def _stage_local_runtime(
        cls, local_path: Path, runtime: RuntimeConfig, target: TargetSpec, runtime_dest: Path
    ) -> None:
        local = local_path.resolve()
        if local.is_dir():
            shutil.copytree(local, runtime_dest, dirs_exist_ok=True, symlinks=(target.os_name != "windows"))
            return
        if not local.is_file():
            msg = f"Companion runtime path not found: {local}"
            raise VacpackError(msg)
        if runtime.sha256:
            OnefileBundler.verify_sha256(local, runtime.sha256)
        lower = local.name.lower()
        if lower.endswith((".zip", ".tar.gz", ".tgz", ".tar", ".tar.zst", ".tzst")):
            with tempfile.TemporaryDirectory(prefix=f"vacpack-rt-{runtime.name}-") as tmp:
                tmp_path = Path(tmp)
                ArchiveExtractor.extract(local, tmp_path)
                src_root = cls._unwrap_single_root(tmp_path)
                shutil.copytree(src_root, runtime_dest, dirs_exist_ok=True, symlinks=(target.os_name != "windows"))
            return
        bin_dir = runtime_dest / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        dest_exe = bin_dir / f"{runtime.name}{target.exe_suffix}"
        shutil.copy2(local, dest_exe)
        dest_exe.chmod(0o755)

    @classmethod
    def _download_remote_runtime(
        cls, runtime: RuntimeConfig, target: TargetSpec, resolved_cache: Path, *, offline: bool = False
    ) -> Path:
        if runtime.url is not None:
            if not runtime.sha256:
                msg = f"Custom runtime URL for {runtime.name!r} requires sha256."
                raise VacpackError(msg)
            fname = Path(urllib.parse.urlparse(runtime.url).path).name or f"{runtime.name}.tar.gz"
            pin = ArtifactPin(url=runtime.url, sha256=runtime.sha256, filename=fname)
        else:
            pin = cls.resolve_pin(runtime.name, target, version=runtime.version, sha256=runtime.sha256)
        return ArchiveExtractor.download_verified(
            pin.url,
            resolved_cache / pin.filename,
            pin.sha256,
            offline=offline,
            offline_hint="Run 'vacpack download' first or pass --runtime-path / runtimes[].path.",
        )

    @classmethod
    def _stage_remote_runtime(
        cls,
        runtime: RuntimeConfig,
        target: TargetSpec,
        runtime_dest: Path,
        resolved_cache: Path,
        *,
        offline: bool = False,
    ) -> None:
        archive = cls._download_remote_runtime(runtime, target, resolved_cache, offline=offline)
        with tempfile.TemporaryDirectory(prefix=f"vacpack-rt-{runtime.name}-") as tmp:
            tmp_path = Path(tmp)
            ArchiveExtractor.extract(archive, tmp_path)
            src_root = cls._unwrap_single_root(tmp_path)
            shutil.copytree(src_root, runtime_dest, dirs_exist_ok=True, symlinks=(target.os_name != "windows"))

    @classmethod
    def download_all(
        cls,
        runtimes: Sequence[RuntimeConfig],
        target: TargetSpec,
        *,
        cache_dir: Optional[Path] = None,
        offline: bool = False,
    ) -> list[Path]:
        """Download or verify companion runtime archives in the cache and return their paths."""
        resolved_cache = cls._default_cache_dir(cache_dir)
        paths: list[Path] = []
        for runtime in runtimes:
            cls._validate_runtime_name(runtime.name)
            if runtime.path is not None:
                local = runtime.path.resolve()
                if not local.exists():
                    msg = f"Companion runtime path not found: {local}"
                    raise VacpackError(msg)
                if local.is_file() and runtime.sha256:
                    OnefileBundler.verify_sha256(local, runtime.sha256)
                paths.append(local)
            else:
                paths.append(cls._download_remote_runtime(runtime, target, resolved_cache, offline=offline))
        return paths

    @classmethod
    def stage_all(
        cls,
        runtimes: Sequence[RuntimeConfig],
        target: TargetSpec,
        staging_dir: Path,
        *,
        cache_dir: Optional[Path] = None,
        offline: bool = False,
    ) -> list[str]:
        """Stage companion runtimes under ``staging_dir / 'runtimes'`` and return ``path_prepend`` dirs."""
        prepends: list[str] = []
        resolved_cache = cls._default_cache_dir(cache_dir)
        runtimes_root = (staging_dir / "runtimes").resolve()
        for runtime in runtimes:
            safe_name = cls._validate_runtime_name(runtime.name)
            runtime_dest = (runtimes_root / safe_name).resolve()
            try:
                runtime_dest.relative_to(runtimes_root)
            except ValueError as exc:
                msg = f"Companion runtime name escapes staging root: {runtime.name!r}"
                raise VacpackIntegrityError(msg) from exc
            if runtime_dest.exists():
                shutil.rmtree(runtime_dest)
            runtime_dest.mkdir(parents=True, exist_ok=True)
            if runtime.path is not None:
                cls._stage_local_runtime(runtime.path, runtime, target, runtime_dest)
            else:
                cls._stage_remote_runtime(runtime, target, runtime_dest, resolved_cache, offline=offline)
            prepends.append(cls._find_runtime_bin_dir(runtime_dest, runtime, target))
        return prepends


def resolve_runtime_pin(
    name: str, target: TargetSpec, *, version: Optional[str] = None, sha256: Optional[str] = None
) -> ArtifactPin:
    """Resolve a pinned HTTPS download for a built-in companion runtime."""
    return RuntimeStager.resolve_pin(name, target, version=version, sha256=sha256)


def stage_companion_runtimes(
    runtimes: Sequence[RuntimeConfig],
    target: TargetSpec,
    staging_dir: Path,
    *,
    cache_dir: Optional[Path] = None,
    offline: bool = False,
) -> list[str]:
    """Stage companion runtimes under ``staging_dir / 'runtimes'`` and return ``path_prepend`` dirs."""
    return RuntimeStager.stage_all(runtimes, target, staging_dir, cache_dir=cache_dir, offline=offline)
