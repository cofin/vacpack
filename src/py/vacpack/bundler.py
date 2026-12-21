"""Staging, archiving, launcher resolution, and onefile assembly."""

import contextlib
import gzip
import hashlib
import os
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Final, Optional, Union

from vacpack.elf import ElfInspector
from vacpack.exceptions import VacpackError, VacpackIntegrityError
from vacpack.macho import MachOBinary
from vacpack.targets import TargetSpec
from vacpack.trailer import LaunchConfig, TrailerCodec

__all__ = (
    "OnefileBundler",
    "archive_distribution",
    "assemble_onefile",
    "check_staged_glibc",
    "resolve_launcher_binary",
    "verify_file_sha256",
)

_LAUNCHER_DIR: Final[Path] = Path(__file__).with_name("_launchers")
_HASH_CHUNK_SIZE: Final[int] = 1024 * 1024
_BIN_PARTS: Final[int] = 2
_PYTHON_BIN_PARTS: Final[int] = 3
_RUNTIME_BIN_PARTS: Final[int] = 4


class OnefileBundler:
    """Archive staged distributions, resolve native launchers, and assemble onefile binaries."""

    __slots__ = ("_launcher_path", "_target")

    def __init__(
        self, target: Optional[Union[str, TargetSpec]] = None, *, launcher_path: Optional[Path] = None
    ) -> None:
        self._target = target if isinstance(target, TargetSpec) else TargetSpec.resolve(target)
        self._launcher_path = launcher_path

    @property
    def target(self) -> TargetSpec:
        """Return the resolved target platform spec."""
        return self._target

    @staticmethod
    def sha256_bytes(path: Path) -> bytes:
        """Return the raw 32-byte SHA-256 digest of ``path``."""
        hasher = hashlib.sha256()
        with path.open("rb") as stream:
            while chunk := stream.read(_HASH_CHUNK_SIZE):
                hasher.update(chunk)
        return hasher.digest()

    @classmethod
    def verify_sha256(cls, path: Path, expected_sha256: str) -> str:
        """Compute and verify ``path`` against ``expected_sha256``."""
        if not path.is_file():
            msg = f"Artifact not found: {path}"
            raise VacpackIntegrityError(msg)
        digest = cls.sha256_bytes(path).hex()
        expected = expected_sha256.strip().lower()
        if digest != expected:
            msg = f"SHA-256 mismatch for {path}: expected {expected}, got {digest}"
            raise VacpackIntegrityError(msg)
        return digest

    @staticmethod
    def _normalize_tarinfo(info: tarfile.TarInfo) -> tarfile.TarInfo:
        raw_epoch = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
        info.uid = 0
        info.gid = 0
        info.uname = ""
        info.gname = ""
        info.mtime = int(raw_epoch) if raw_epoch.isdigit() else 0
        return info

    @staticmethod
    def _is_posix_exec_relpath(rel_posix: str) -> bool:
        parts = rel_posix.split("/")
        if len(parts) == _BIN_PARTS and parts[0] == "bin":
            return True
        if len(parts) == _PYTHON_BIN_PARTS and parts[0] == "python" and parts[1] == "bin":
            return True
        if len(parts) == _PYTHON_BIN_PARTS and parts[0] == "runtimes" and parts[2] == parts[1]:
            return True
        return len(parts) == _RUNTIME_BIN_PARTS and parts[0] == "runtimes" and parts[2] == "bin"

    @classmethod
    def archive(
        cls,
        staging_dir: Path,
        archive_path: Path,
        *,
        root_name: Optional[str] = None,
        target: Optional[TargetSpec] = None,
    ) -> tuple[Path, str]:
        """Pack ``staging_dir`` into a reproducible gzip-compressed tarball and return its SHA-256."""
        if not staging_dir.is_dir():
            msg = f"Staging directory not found: {staging_dir}"
            raise VacpackError(msg)
        resolved_staging = staging_dir.resolve()
        out = archive_path.resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        arc_root = (root_name or resolved_staging.name).replace("\\", "/")
        is_windows_target = target is not None and target.os_name == "windows"
        is_posix_target = target is None or target.os_name != "windows"

        entries = sorted(resolved_staging.rglob("*"), key=lambda p: p.relative_to(resolved_staging).as_posix())
        if is_windows_target:
            for item in entries:
                if item.is_symlink():
                    rel = item.relative_to(resolved_staging).as_posix()
                    msg = f"Symlinks are not supported when targeting Windows: {rel}"
                    raise VacpackError(msg)

        with contextlib.ExitStack() as stack:
            raw_out = stack.enter_context(out.open("wb"))
            gz_out = stack.enter_context(gzip.GzipFile(filename="", mode="wb", fileobj=raw_out, mtime=0))
            tar = stack.enter_context(tarfile.open(fileobj=gz_out, mode="w"))
            root_info = tar.gettarinfo(str(resolved_staging), arcname=arc_root)
            tar.addfile(cls._normalize_tarinfo(root_info))
            for item in entries:
                rel_posix = item.relative_to(resolved_staging).as_posix()
                arcname = f"{arc_root}/{rel_posix}"
                info = cls._normalize_tarinfo(tar.gettarinfo(str(item), arcname=arcname))
                if is_posix_target and info.isfile() and cls._is_posix_exec_relpath(rel_posix):
                    info.mode = 0o755
                if info.isfile():
                    with item.open("rb") as src_file:
                        tar.addfile(info, src_file)
                else:
                    tar.addfile(info)
        return out, cls.sha256_bytes(out).hex()

    def resolve_launcher(self, explicit_launcher: Optional[Path] = None) -> Path:
        """Locate the prebuilt native launcher binary for ``self.target``."""
        candidate = explicit_launcher if explicit_launcher is not None else self._launcher_path
        if candidate is not None:
            if not candidate.is_file():
                msg = f"Launcher binary not found: {candidate}"
                raise VacpackError(msg)
            return candidate
        bundled = _LAUNCHER_DIR / self._target.launcher_filename
        if bundled.is_file():
            return bundled
        msg = (
            f"No prebuilt launcher found for {self._target.target_triple} at {bundled}. "
            "Pass --custom-launcher explicitly or build launchers from source."
        )
        raise VacpackError(msg)

    def check_glibc(self, staging_dir: Path, *, max_glibc: Optional[tuple[int, int]] = None) -> None:
        """Verify staged ELF64 binaries do not exceed ``max_glibc`` or ``self.target.max_glibc``."""
        ceiling = max_glibc if max_glibc is not None else self._target.max_glibc
        if ceiling is not None:
            ElfInspector.verify_glibc_ceiling(staging_dir, ceiling)

    def assemble(
        self,
        archive_path: Path,
        output_path: Path,
        launch_config: LaunchConfig,
        *,
        launcher_path: Optional[Path] = None,
        write_sha256_sidecar: bool = True,
        adhoc_sign: bool = True,
    ) -> tuple[Path, str]:
        """Append ``archive_path``, launch config JSON, and the VACPCK01 trailer to a prebuilt native launcher."""
        if not archive_path.is_file():
            msg = f"Payload archive not found: {archive_path}"
            raise VacpackError(msg)
        launcher = self.resolve_launcher(explicit_launcher=launcher_path)
        normalized = launch_config.normalized()
        payload_size = archive_path.stat().st_size
        payload_digest = self.sha256_bytes(archive_path)
        trailer_bytes = TrailerCodec.encode(payload_size, payload_digest, normalized)

        out = output_path.resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        if MachOBinary.is_macho64(launcher):
            section_payload = archive_path.read_bytes() + trailer_bytes
            MachOBinary.inject_payload(
                launcher, section_payload, out, identifier=normalized.app_name, adhoc_sign=adhoc_sign
            )
        else:
            with tempfile.NamedTemporaryFile(
                dir=str(out.parent), prefix=f".{out.name}.", suffix=".tmp", delete=False
            ) as sink:
                tmp = Path(sink.name)
                try:
                    with launcher.open("rb") as launcher_src:
                        shutil.copyfileobj(launcher_src, sink)
                    with archive_path.open("rb") as archive_src:
                        shutil.copyfileobj(archive_src, sink)
                    sink.write(trailer_bytes)
                except BaseException:
                    sink.close()
                    tmp.unlink(missing_ok=True)
                    raise
            try:
                tmp.chmod(0o755)
                tmp.replace(out)
            except BaseException:
                tmp.unlink(missing_ok=True)
                raise

        exe_digest = self.sha256_bytes(out).hex()
        if write_sha256_sidecar:
            out.with_name(f"{out.name}.sha256").write_text(f"{exe_digest}  {out.name}\n", encoding="utf-8")
        return out, exe_digest


def verify_file_sha256(path: Path, expected_sha256: str) -> str:
    """Compute and verify ``path`` against ``expected_sha256``."""
    return OnefileBundler.verify_sha256(path, expected_sha256)


def archive_distribution(
    staging_dir: Path, archive_path: Path, *, root_name: Optional[str] = None, target: Optional[TargetSpec] = None
) -> tuple[Path, str]:
    """Pack ``staging_dir`` into a reproducible gzip-compressed tarball and return its SHA-256."""
    return OnefileBundler.archive(staging_dir, archive_path, root_name=root_name, target=target)


def resolve_launcher_binary(target: TargetSpec, explicit_launcher: Optional[Path] = None) -> Path:
    """Locate a prebuilt native launcher binary for ``target``."""
    return OnefileBundler(target).resolve_launcher(explicit_launcher=explicit_launcher)


def assemble_onefile(
    archive_path: Path,
    output_path: Path,
    launch_config: LaunchConfig,
    *,
    launcher_path: Optional[Path] = None,
    target: Optional[Union[str, TargetSpec]] = None,
    write_sha256_sidecar: bool = True,
) -> tuple[Path, str]:
    """Append ``archive_path``, launch config JSON, and the VACPCK01 trailer to a prebuilt native launcher."""
    return OnefileBundler(target, launcher_path=launcher_path).assemble(
        archive_path, output_path, launch_config, launcher_path=launcher_path, write_sha256_sidecar=write_sha256_sidecar
    )


def check_staged_glibc(
    staging_dir: Path, target: Optional[Union[str, TargetSpec]] = None, *, max_glibc: Optional[tuple[int, int]] = None
) -> None:
    """Verify staged ELF64 binaries do not exceed the target glibc ceiling."""
    OnefileBundler(target).check_glibc(staging_dir, max_glibc=max_glibc)
