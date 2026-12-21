"""Build-time frontend asset command execution and filtered static bundle mounting."""

import fnmatch
import shutil
import subprocess
from pathlib import Path
from typing import Final

from vacpack.config import AssetConfig
from vacpack.exceptions import VacpackError, VacpackIntegrityError

__all__ = ("AssetStager", "run_asset_stage")

_DEFAULT_BUILD_TIMEOUT_SECS: Final[float] = 600.0


class AssetStager:
    """Run build-time asset commands and mount filtered static outputs into a staging directory."""

    __slots__ = ()

    @staticmethod
    def _is_excluded(rel_posix: str, patterns: tuple[str, ...]) -> bool:
        name = rel_posix.rsplit("/", 1)[-1]
        return any(fnmatch.fnmatch(rel_posix, pat) or fnmatch.fnmatch(name, pat) for pat in patterns)

    @staticmethod
    def _resolve_confined_dest(staging_root: Path, dest_rel: str) -> Path:
        normalized = dest_rel.replace("\\", "/")
        if not normalized or normalized.startswith("/") or "\x00" in normalized:
            msg = f"Invalid asset mount destination: {dest_rel!r}"
            raise VacpackIntegrityError(msg)
        parts = [part for part in normalized.split("/") if part not in {"", "."}]
        if not parts or any(part == ".." or ":" in part for part in parts):
            msg = f"Asset mount destination escapes staging directory: {dest_rel!r}"
            raise VacpackIntegrityError(msg)
        resolved = (staging_root / Path(*parts)).resolve()
        try:
            resolved.relative_to(staging_root)
        except ValueError as exc:
            msg = f"Asset mount destination escapes staging directory: {dest_rel!r}"
            raise VacpackIntegrityError(msg) from exc
        return resolved

    @staticmethod
    def _validate_confined_source(project_root: Path, src_path: Path) -> Path:
        candidate = src_path if src_path.is_absolute() else (project_root / src_path)
        resolved = candidate.resolve()
        try:
            resolved.relative_to(project_root)
        except ValueError as exc:
            msg = f"Asset mount source {src_path} escapes project root {project_root}"
            raise VacpackIntegrityError(msg) from exc
        if not resolved.exists():
            msg = f"Asset mount source does not exist: {resolved}"
            raise VacpackError(msg)
        return resolved

    @classmethod
    def _mount_entry(
        cls,
        src_path: Path,
        dest_rel: str,
        *,
        resolved_project: Path,
        resolved_staging: Path,
        exclude_patterns: tuple[str, ...],
    ) -> list[Path]:
        src_resolved = cls._validate_confined_source(resolved_project, src_path)
        dest_root = cls._resolve_confined_dest(resolved_staging, dest_rel)
        if src_resolved.is_file():
            if cls._is_excluded(src_resolved.name, exclude_patterns):
                return []
            dest_root.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_resolved, dest_root)
            return [dest_root]

        copied: list[Path] = []
        dest_root.mkdir(parents=True, exist_ok=True)
        for item in sorted(src_resolved.rglob("*")):
            if item.is_symlink():
                cls._validate_confined_source(resolved_project, item)
            if item.is_dir():
                continue
            rel_posix = item.relative_to(src_resolved).as_posix()
            if cls._is_excluded(rel_posix, exclude_patterns):
                continue
            dest_file = dest_root / Path(rel_posix)
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest_file)
            copied.append(dest_file)
        return copied

    @classmethod
    def run(cls, assets: AssetConfig, staging_dir: Path, *, project_root: Path) -> list[Path]:
        """Execute ``assets.build_commands`` and copy filtered ``assets.mounts`` into ``staging_dir``."""
        resolved_project = project_root.resolve()
        resolved_staging = staging_dir.resolve()
        resolved_staging.mkdir(parents=True, exist_ok=True)
        cwd = assets.cwd.resolve() if assets.cwd is not None else resolved_project

        for cmd in assets.build_commands:
            if not cmd:
                continue
            try:
                proc = subprocess.run(
                    list(cmd),
                    cwd=str(cwd),
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=_DEFAULT_BUILD_TIMEOUT_SECS,
                )
            except subprocess.TimeoutExpired as exc:
                msg = f"Asset build command timed out after {_DEFAULT_BUILD_TIMEOUT_SECS:.0f}s ({' '.join(cmd)})"
                raise VacpackError(msg) from exc
            if proc.returncode != 0:
                snippet = (proc.stderr or proc.stdout or "").strip()
                msg = f"Asset build command failed ({' '.join(cmd)}): {snippet}"
                raise VacpackError(msg)

        copied: list[Path] = []
        for src_path, dest_rel in assets.mounts:
            copied.extend(
                cls._mount_entry(
                    src_path,
                    dest_rel,
                    resolved_project=resolved_project,
                    resolved_staging=resolved_staging,
                    exclude_patterns=assets.exclude_patterns,
                )
            )
        return copied


def run_asset_stage(assets: AssetConfig, staging_dir: Path, *, project_root: Path) -> list[Path]:
    """Execute ``assets.build_commands`` and copy filtered ``assets.mounts`` into ``staging_dir``."""
    return AssetStager.run(assets, staging_dir, project_root=project_root)
