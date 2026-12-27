"""Staging, archiving, launcher resolution, and onefile assembly."""

import contextlib
import gzip
import importlib
import os
import re
import shlex
import shutil
import struct
import subprocess
import tarfile
import tempfile
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from io import BufferedReader
from pathlib import Path
from types import ModuleType
from typing import Final, Literal, Optional, Union

from vacpack.__metadata__ import __version__
from vacpack._download import download_verified, replace_verified
from vacpack._download import sha256_bytes as _sha256_bytes
from vacpack._download import verify_sha256 as _verify_sha256
from vacpack.config import CompressionMode, PackConfig
from vacpack.elf import ElfInspector
from vacpack.exceptions import DownloadNotFoundError, VacpackError, VacpackIntegrityError
from vacpack.macho import MachOBinary
from vacpack.pe import PEBinary
from vacpack.runtime_cache import RuntimeCache
from vacpack.targets import TARGET_SPECS, TargetSpec
from vacpack.trailer import LaunchConfig, TrailerCodec

__all__ = (
    "LauncherState",
    "LauncherStatus",
    "OnefileBundler",
    "archive_distribution",
    "assemble_onefile",
    "check_staged_glibc",
    "combine_universal",
    "resolve_launcher_binary",
    "verify_file_sha256",
)

LauncherState = Literal["bundled", "cached", "missing"]

_LAUNCHER_DIR: Final[Path] = Path(__file__).with_name("_launchers")
_MANIFEST_NAME: Final[str] = "SHA256SUMS"
_DEFAULT_LAUNCHER_RELEASE_BASE: Final[str] = "https://github.com/cofin/vacpack/releases/download"
_SHA256_HEX_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")
_MANIFEST_PARTS: Final[int] = 2
_BIN_PARTS: Final[int] = 2
_PYTHON_BIN_PARTS: Final[int] = 3
_RUNTIME_BIN_PARTS: Final[int] = 4
_ZSTD_MAGIC: Final[bytes] = b"\x28\xb5\x2f\xfd"
_ZSTD_SKIPPABLE_MIN: Final[int] = 0x50
_ZSTD_SKIPPABLE_MAX: Final[int] = 0x5F
_ZSTD_SKIPPABLE_TAIL: Final[bytes] = b"\x2a\x4d\x18"
_ZSTD_MAGIC_LEN: Final[int] = 4
_ZSTD_SINGLE_SEGMENT_FLAG: Final[int] = 0x20
_ZSTD_FCS_TWO_BYTE_LEN: Final[int] = 2
_ZSTD_FCS_TWO_BYTE_OFFSET: Final[int] = 256
_ZSTD_MAX_WINDOW_BYTES: Final[int] = 8 * 1024 * 1024
_ZSTD_TIMEOUT_SECS: Final[float] = 600.0
_ZSTD_TIMEOUT_BYTES_PER_SEC: Final[int] = 256 * 1024
_MIN_COMBINE_INPUTS: Final[int] = 2
_MIN_SAFE_PATH_VERSION: Final[tuple[int, int]] = (3, 11)
_SHIM_ENV_KEY_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_BASE_SCRUBBED_ENV_KEYS: Final[tuple[str, ...]] = (
    "PYTHONPATH",
    "PYTHONHOME",
    "PYTHONSTARTUP",
    "PYTHONINSPECT",
    "PYTHONUSERBASE",
    "PYTHONEXECUTABLE",
    "PYTHONPLATLIBDIR",
    "PYTHONOPTIMIZE",
    "PYTHONBREAKPOINT",
    "VIRTUAL_ENV",
)
_SYSTEM_CA_BUNDLES: Final[tuple[str, ...]] = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
    "/etc/ssl/cert.pem",
)


@dataclass(frozen=True)
class LauncherStatus:
    """Availability status for one native launcher binary across its supported target triples."""

    __slots__ = ("filename", "path", "sha256", "status", "targets")

    filename: str
    targets: tuple[str, ...]
    status: LauncherState
    path: Optional[str]
    sha256: Optional[str]


class OnefileBundler:
    """Archive staged distributions, resolve native launchers, and assemble onefile binaries."""

    __slots__ = ("_launcher_cache_dir", "_launcher_path", "_offline", "_target")

    def __init__(
        self,
        target: Optional[Union[str, TargetSpec]] = None,
        *,
        launcher_path: Optional[Path] = None,
        offline: bool = False,
        launcher_cache_dir: Optional[Path] = None,
    ) -> None:
        self._target = target if isinstance(target, TargetSpec) else TargetSpec.resolve(target)
        self._launcher_path = launcher_path
        self._offline = offline
        self._launcher_cache_dir = launcher_cache_dir

    @property
    def target(self) -> TargetSpec:
        """Return the resolved target platform spec."""
        return self._target

    @staticmethod
    def sha256_bytes(path: Path) -> bytes:
        """Return the raw 32-byte SHA-256 digest of ``path``."""
        return _sha256_bytes(path)

    @staticmethod
    def verify_sha256(path: Path, expected_sha256: str) -> str:
        """Compute and verify ``path`` against ``expected_sha256``."""
        return _verify_sha256(path, expected_sha256)

    @staticmethod
    def default_launcher_cache_dir() -> Path:
        """Return the default version-scoped cache directory for downloaded launchers."""
        return RuntimeCache.default_download_root() / "launchers" / __version__

    @staticmethod
    def load_launcher_manifest() -> dict[str, str]:
        """Load pinned launcher SHA-256 digests from the bundled ``SHA256SUMS`` manifest."""
        manifest_path = _LAUNCHER_DIR / _MANIFEST_NAME
        if not manifest_path.is_file():
            return {}
        entries: dict[str, str] = {}
        for line_no, raw_line in enumerate(manifest_path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            parts = stripped.split(None, 1)
            if len(parts) != _MANIFEST_PARTS:
                msg = f"Malformed launcher manifest line {line_no} in {manifest_path}"
                raise VacpackIntegrityError(msg)
            digest = parts[0].lower()
            name = parts[1].lstrip("*").strip()
            if not _SHA256_HEX_RE.fullmatch(digest) or not name or "/" in name or "\\" in name:
                msg = f"Malformed launcher manifest entry on line {line_no} in {manifest_path}"
                raise VacpackIntegrityError(msg)
            if name in entries:
                msg = f"Duplicate launcher manifest entry {name!r} on line {line_no} in {manifest_path}"
                raise VacpackIntegrityError(msg)
            entries[name] = digest
        return entries

    @classmethod
    def launcher_status(cls, *, cache_dir: Optional[Path] = None) -> list[LauncherStatus]:
        """Return availability status for each of the six unique native launcher binaries."""
        manifest = cls.load_launcher_manifest()
        resolved_cache = (cache_dir if cache_dir is not None else cls.default_launcher_cache_dir()).resolve()
        grouped: dict[str, list[str]] = {}
        for spec in TARGET_SPECS.values():
            grouped.setdefault(spec.launcher_filename, []).append(spec.target_triple)

        statuses: list[LauncherStatus] = []
        for filename in sorted(grouped):
            targets = tuple(sorted(grouped[filename]))
            pinned = manifest.get(filename)
            bundled = _LAUNCHER_DIR / filename
            if bundled.is_file():
                statuses.append(LauncherStatus(filename, targets, "bundled", str(bundled), pinned))
                continue
            cached = resolved_cache / filename
            if pinned is not None and cached.is_file():
                try:
                    _verify_sha256(cached, pinned)
                except VacpackIntegrityError:
                    statuses.append(LauncherStatus(filename, targets, "missing", None, pinned))
                else:
                    statuses.append(LauncherStatus(filename, targets, "cached", str(cached), pinned))
                continue
            statuses.append(LauncherStatus(filename, targets, "missing", None, pinned))
        return statuses

    @classmethod
    def archive(
        cls,
        staging_dir: Path,
        archive_path: Path,
        *,
        root_name: Optional[str] = None,
        target: Optional[TargetSpec] = None,
        compression: CompressionMode = "gzip",
        compression_level: Optional[int] = None,
    ) -> tuple[Path, str]:
        """Pack ``staging_dir`` into a reproducible compressed tarball and return its SHA-256."""
        if not staging_dir.is_dir():
            msg = f"Staging directory not found: {staging_dir}"
            raise VacpackError(msg)
        mode, level = PackConfig.resolve_compression(compression, compression_level)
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

        with tempfile.NamedTemporaryFile(
            dir=str(out.parent), prefix=f".{out.name}.", suffix=".tmp", delete=False
        ) as handle:
            tmp_path = Path(handle.name)
        try:
            if mode == "gzip":
                with tmp_path.open("wb") as raw_out:
                    with contextlib.ExitStack() as stack:
                        gz_out = stack.enter_context(
                            gzip.GzipFile(filename="", mode="wb", compresslevel=level, fileobj=raw_out, mtime=0)
                        )
                        tar = stack.enter_context(tarfile.open(fileobj=gz_out, mode="w"))
                        cls._write_tar_entries(
                            tar, resolved_staging, entries, arc_root, is_posix_target=is_posix_target
                        )
                    raw_out.flush()
                    os.fsync(raw_out.fileno())
            else:
                cls._write_zstd_archive(
                    tmp_path, resolved_staging, entries, (arc_root, level), is_posix_target=is_posix_target
                )
            if os.name != "nt":
                tmp_path.chmod(0o644)
            tmp_path.replace(out)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
        return out, cls.sha256_bytes(out).hex()

    def resolve_launcher(
        self,
        explicit_launcher: Optional[Path] = None,
        *,
        offline: Optional[bool] = None,
        cache_dir: Optional[Path] = None,
        copy_bundled: bool = False,
    ) -> Path:
        """Locate, verify, or download the prebuilt native launcher binary for ``self.target``."""
        candidate = explicit_launcher if explicit_launcher is not None else self._launcher_path
        if candidate is not None:
            if not candidate.is_file():
                msg = f"Launcher binary not found: {candidate}"
                raise VacpackError(msg)
            return candidate

        filename = self._target.launcher_filename
        bundled = _LAUNCHER_DIR / filename
        if bundled.is_file():
            if copy_bundled:
                return self._copy_bundled_launcher(bundled, filename, cache_dir)
            return bundled

        manifest = self.load_launcher_manifest()
        expected_raw = manifest.get(filename)
        if expected_raw is None:
            msg = (
                f"No prebuilt launcher found for {self._target.target_triple} at {bundled}, "
                f"and no pinned digest exists in {_LAUNCHER_DIR / _MANIFEST_NAME}. "
                "Pass --custom-launcher explicitly or run 'make build-launchers' from source."
            )
            raise VacpackError(msg)

        base_cache = cache_dir if cache_dir is not None else self._launcher_cache_dir
        resolved_cache = (base_cache if base_cache is not None else self.default_launcher_cache_dir()).resolve()
        cached = resolved_cache / filename
        if cached.is_file():
            try:
                _verify_sha256(cached, expected_raw)
            except VacpackIntegrityError:
                pass
            else:
                return cached

        is_offline = self._offline if offline is None else offline
        if is_offline:
            msg = (
                f"Offline mode is enabled, but launcher {filename} is not cached at {cached}. "
                f"Run 'vacpack download --launchers --target {self._target.target_triple}' or pass --custom-launcher."
            )
            raise VacpackError(msg)

        return self._fetch_launcher(filename, expected_raw, manifest.get(f"{filename}.gz"), cached)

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
        self._validate_zstd_payload(archive_path)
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
                    if PEBinary.has_signature(launcher):
                        sink.write(PEBinary.strip_signature(launcher.read_bytes()))
                    else:
                        with launcher.open("rb") as launcher_src:
                            shutil.copyfileobj(launcher_src, sink)
                    with archive_path.open("rb") as archive_src:
                        shutil.copyfileobj(archive_src, sink)
                    sink.write(trailer_bytes)
                    sink.flush()
                    os.fsync(sink.fileno())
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

    @classmethod
    def combine_universal(
        cls, inputs: Sequence[Path], output_path: Path, *, write_sha256_sidecar: bool = True, verify: bool = True
    ) -> tuple[Path, str]:
        """Combine prebuilt thin 64-bit macOS executables into one universal FAT Mach-O executable."""
        if len(inputs) < _MIN_COMBINE_INPUTS:
            msg = "combine_universal requires at least two thin macOS executables."
            raise VacpackError(msg)
        for item in inputs:
            if not item.is_file():
                msg = f"Input executable not found: {item}"
                raise VacpackError(msg)
            if MachOBinary.is_fat_macho(item):
                msg = f"Input is already a universal (FAT Mach-O) executable: {item}"
                raise VacpackError(msg)
            if not MachOBinary.is_macho64(item):
                msg = f"Input is not a 64-bit Mach-O executable: {item}"
                raise VacpackError(msg)
            if verify:
                TrailerCodec.verify(item)
        out = MachOBinary.create_fat_binary(inputs, output_path)
        digest = cls.sha256_bytes(out).hex()
        if write_sha256_sidecar:
            out.with_name(f"{out.name}.sha256").write_text(f"{digest}  {out.name}\n", encoding="utf-8")
        return out, digest

    @classmethod
    def render_relocatable_shim(cls, config: LaunchConfig, target: TargetSpec) -> str:
        """Render the entrypoint wrapper script for a relocatable archive or directory."""
        norm = config.normalized()
        if not _SHIM_ENV_KEY_RE.fullmatch(norm.env_prefix):
            msg = (
                f"Invalid env_prefix {norm.env_prefix!r} for relocatable wrapper script; "
                "use ASCII letters, digits, and '_'."
            )
            raise VacpackError(msg)
        if target.os_name == "windows":
            return cls._render_windows_shim(norm, target)
        return cls._render_posix_shim(norm, target)

    @staticmethod
    def _supports_safe_path(python_minor: str) -> bool:
        cleaned = python_minor.strip().removesuffix("t")
        parts = cleaned.split(".")
        if len(parts) < _BIN_PARTS or not (parts[0].isdigit() and parts[1].isdigit()):
            return True
        return (int(parts[0]), int(parts[1])) >= _MIN_SAFE_PATH_VERSION

    @staticmethod
    def _quote_posix_relpath(rel: str) -> str:
        return f'"$BUNDLE_ROOT"/{shlex.quote(rel)}'

    @staticmethod
    def _quote_posix_bundle_value(value: str) -> str:
        if not value:
            return "''"
        parts = value.split("${BUNDLE_ROOT}")
        rendered: list[str] = []
        for idx, part in enumerate(parts):
            if idx > 0:
                rendered.append('"$BUNDLE_ROOT"')
            if part:
                rendered.append(shlex.quote(part))
        return "".join(rendered)

    @classmethod
    def _render_posix_shim(cls, norm: LaunchConfig, target: TargetSpec) -> str:
        prefix = norm.env_prefix
        owned = (
            f"{prefix}_RUNTIME_MODE",
            f"{prefix}_RUNTIME_HASH",
            f"{prefix}_RUNTIME_BASE",
            f"{prefix}_RUNTIME_DIR",
            f"{prefix}_RUNTIME_BINARY",
        )
        ext_key = f"{prefix}_EXTENSION_PATH"
        lines = [
            "#!/bin/sh",
            "set -eu",
            "",
            '_vacpack_self="$0"',
            "if command -v readlink >/dev/null 2>&1; then",
            '  while [ -L "$_vacpack_self" ]; do',
            '    _vacpack_dir="$(CDPATH= cd -- "$(dirname -- "$_vacpack_self")" && pwd)"',
            '    _vacpack_link="$(readlink "$_vacpack_self")"',
            '    case "$_vacpack_link" in',
            '      /*) _vacpack_self="$_vacpack_link" ;;',
            '      *) _vacpack_self="$_vacpack_dir/$_vacpack_link" ;;',
            "    esac",
            "  done",
            "fi",
            'BUNDLE_ROOT="$(CDPATH= cd -- "$(dirname -- "$_vacpack_self")/.." && pwd)"',
            "unset _vacpack_self _vacpack_dir _vacpack_link",
            "",
            f"unset {' '.join((*_BASE_SCRUBBED_ENV_KEYS, *owned))}",
            (
                "for _vacpack_var in $(env | sed -n "
                "-e 's/^\\(LD_[A-Za-z0-9_]*\\)=.*/\\1/p' "
                "-e 's/^\\(DYLD_[A-Za-z0-9_]*\\)=.*/\\1/p'); do"
            ),
            '  unset "$_vacpack_var"',
            "done",
            "unset _vacpack_var",
        ]
        if norm.path_prepend:
            joined = ":".join(cls._quote_posix_relpath(rel) for rel in norm.path_prepend)
            lines.extend([
                f"_vacpack_prepend={joined}",
                'if [ -n "${PATH:-}" ]; then',
                '  PATH="$_vacpack_prepend:$PATH"',
                "else",
                '  PATH="$_vacpack_prepend"',
                "fi",
                "export PATH",
                "unset _vacpack_prepend",
            ])
        if norm.python_path:
            joined_py = ":".join(cls._quote_posix_relpath(rel) for rel in norm.python_path)
            lines.extend([f"PYTHONPATH={joined_py}", "export PYTHONPATH"])
        owned_set = set(owned)
        for key, val in norm.extra_env:
            if key in owned_set:
                continue
            if not _SHIM_ENV_KEY_RE.fullmatch(key):
                msg = f"Invalid extra_env key {key!r} for relocatable wrapper script."
                raise VacpackError(msg)
            check = f'"${{{key}:-}}"' if key in {"SSL_CERT_FILE", ext_key} else f'"${{{key}+x}}"'
            lines.extend([f"if [ -z {check} ]; then", f"  export {key}={cls._quote_posix_bundle_value(val)}", "fi"])
        certifi_rel = f"{target.site_packages_relpath_for(norm.python_minor)}/certifi/cacert.pem"
        ca_items = [*_SYSTEM_CA_BUNDLES, cls._quote_posix_relpath(certifi_rel)]
        lines.extend([
            'if [ -z "${SSL_CERT_FILE:-}" ]; then',
            "  for _vacpack_ca in \\",
            *(f"    {item} \\" for item in ca_items[:-1]),
            f"    {ca_items[-1]}; do",
            '    if [ -f "$_vacpack_ca" ]; then',
            '      export SSL_CERT_FILE="$_vacpack_ca"',
            "      break",
            "    fi",
            "  done",
            "  unset _vacpack_ca",
            "fi",
            f'if [ -z "${{{ext_key}:-}}" ] && [ -d {cls._quote_posix_relpath(norm.extension_subdir)} ]; then',
            f"  export {ext_key}={cls._quote_posix_relpath(norm.extension_subdir)}",
            "fi",
            'if [ -z "${PYTHONDONTWRITEBYTECODE+x}" ]; then',
            "  export PYTHONDONTWRITEBYTECODE=1",
            "fi",
            f"export {prefix}_RUNTIME_MODE=relocatable-archive",
            f'export {prefix}_RUNTIME_BASE="$BUNDLE_ROOT"',
            f'export {prefix}_RUNTIME_DIR="$BUNDLE_ROOT"',
        ])
        if norm.working_dir:
            lines.append(f"cd -- {cls._quote_posix_relpath(norm.working_dir)}")
        lines.append(cls._render_posix_exec(norm))
        return "\n".join(lines) + "\n"

    @classmethod
    def _render_posix_exec(cls, norm: LaunchConfig) -> str:
        if norm.exec_relpath:
            return f'exec {cls._quote_posix_relpath(norm.exec_relpath)} "$@"'
        py_bin = cls._quote_posix_relpath(norm.python_relpath)
        flags = "-P -s" if cls._supports_safe_path(norm.python_minor) else "-s"
        if norm.python_script:
            return f'exec {py_bin} {flags} {cls._quote_posix_relpath(norm.python_script)} "$@"'
        if norm.entry_point:
            mod_name, attr_path = norm.entry_point.split(":", 1)
            bootstrap = (
                "import importlib, sys\n"
                "sys.argv = sys.argv[1:]\n"
                f"obj = importlib.import_module({mod_name!r})\n"
                f"for _a in {attr_path!r}.split('.'):\n"
                "    obj = getattr(obj, _a)\n"
                "sys.exit(obj())\n"
            )
            return f'exec {py_bin} {flags} -c {shlex.quote(bootstrap)} "$0" "$@"'
        return f'exec {py_bin} {flags} -m {shlex.quote(norm.python_module)} "$@"'

    @staticmethod
    def _format_windows_bundle_value(key: str, value: str) -> str:
        if any(ch in value for ch in '\r\n"'):
            msg = f"Unsupported character in extra_env[{key!r}] for Windows .cmd wrapper script."
            raise VacpackError(msg)
        return value.replace("%", "%%").replace("${BUNDLE_ROOT}", "%BUNDLE_ROOT%")

    @classmethod
    def _render_windows_shim(cls, norm: LaunchConfig, target: TargetSpec) -> str:
        prefix = norm.env_prefix
        owned = (
            f"{prefix}_RUNTIME_MODE",
            f"{prefix}_RUNTIME_HASH",
            f"{prefix}_RUNTIME_BASE",
            f"{prefix}_RUNTIME_DIR",
            f"{prefix}_RUNTIME_BINARY",
        )
        ext_key = f"{prefix}_EXTENSION_PATH"
        lines = [
            "@echo off",
            "setlocal EnableExtensions",
            "",
            'for %%I in ("%~dp0..") do set "BUNDLE_ROOT=%%~fI"',
            "",
            *(f'set "{key}="' for key in (*_BASE_SCRUBBED_ENV_KEYS, *owned)),
        ]
        if norm.path_prepend:
            joined = ";".join("%BUNDLE_ROOT%\\" + rel.replace("/", "\\") for rel in norm.path_prepend)
            lines.extend([f'if defined PATH (set "PATH={joined};%PATH%") else (set "PATH={joined}")'])
        if norm.python_path:
            joined_py = ";".join("%BUNDLE_ROOT%\\" + rel.replace("/", "\\") for rel in norm.python_path)
            lines.append(f'set "PYTHONPATH={joined_py}"')
        owned_upper = {key.upper() for key in owned}
        for key, val in norm.extra_env:
            if key.upper() in owned_upper:
                continue
            if not _SHIM_ENV_KEY_RE.fullmatch(key):
                msg = f"Invalid extra_env key {key!r} for relocatable wrapper script."
                raise VacpackError(msg)
            formatted = cls._format_windows_bundle_value(key, val)
            lines.append(f'if not defined {key} set "{key}={formatted}"')
        certifi_win = f"{target.site_packages_relpath_for(norm.python_minor)}/certifi/cacert.pem".replace("/", "\\")
        ext_win = norm.extension_subdir.replace("/", "\\")
        certifi_ref = f'"%BUNDLE_ROOT%\\{certifi_win}"'
        ext_ref = f'"%BUNDLE_ROOT%\\{ext_win}"'
        lines.extend([
            f'if not defined SSL_CERT_FILE if exist {certifi_ref} set "SSL_CERT_FILE=%BUNDLE_ROOT%\\{certifi_win}"',
            f'if not defined {ext_key} if exist {ext_ref} set "{ext_key}=%BUNDLE_ROOT%\\{ext_win}"',
            'if not defined PYTHONDONTWRITEBYTECODE set "PYTHONDONTWRITEBYTECODE=1"',
            f'set "{prefix}_RUNTIME_MODE=relocatable-archive"',
            f'set "{prefix}_RUNTIME_BASE=%BUNDLE_ROOT%"',
            f'set "{prefix}_RUNTIME_DIR=%BUNDLE_ROOT%"',
        ])
        if norm.working_dir:
            work_win = norm.working_dir.replace("/", "\\")
            lines.append(f'cd /d "%BUNDLE_ROOT%\\{work_win}" || exit /b %ERRORLEVEL%')
        if norm.exec_relpath:
            exec_win = norm.exec_relpath.replace("/", "\\")
            lines.append(f'"%BUNDLE_ROOT%\\{exec_win}" %*')
        else:
            py_win = norm.python_relpath.replace("/", "\\")
            flags = "-P -s" if cls._supports_safe_path(norm.python_minor) else "-s"
            if norm.python_script:
                script_win = norm.python_script.replace("/", "\\")
                lines.append(f'"%BUNDLE_ROOT%\\{py_win}" {flags} "%BUNDLE_ROOT%\\{script_win}" %*')
            elif norm.entry_point:
                mod_name, attr_path = norm.entry_point.split(":", 1)
                bootstrap = (
                    "import functools, importlib, sys; sys.argv = sys.argv[1:]; "
                    f"sys.exit(functools.reduce(getattr, '{attr_path}'.split('.'), "
                    f"importlib.import_module('{mod_name}'))())"
                )
                lines.append(f'"%BUNDLE_ROOT%\\{py_win}" {flags} -c "{bootstrap}" "%~f0" %*')
            else:
                lines.append(f'"%BUNDLE_ROOT%\\{py_win}" {flags} -m {norm.python_module} %*')
        lines.append("exit /b %ERRORLEVEL%")
        return "\n".join(lines) + "\n"

    def _copy_bundled_launcher(self, bundled: Path, filename: str, cache_dir: Optional[Path]) -> Path:
        manifest = self.load_launcher_manifest()
        pinned = manifest.get(filename)
        expected = _verify_sha256(bundled, pinned) if pinned is not None else _sha256_bytes(bundled).hex()
        base_cache = cache_dir if cache_dir is not None else self._launcher_cache_dir
        resolved_cache = (base_cache if base_cache is not None else self.default_launcher_cache_dir()).resolve()
        cached = resolved_cache / filename
        if cached.is_file():
            try:
                _verify_sha256(cached, expected)
            except VacpackIntegrityError:
                pass
            else:
                return cached
        resolved_cache.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=str(resolved_cache), prefix=f".{filename}.", suffix=".tmp", delete=False
        ) as sink:
            tmp_path = Path(sink.name)
            try:
                with bundled.open("rb") as src:
                    shutil.copyfileobj(src, sink)
            except BaseException:
                sink.close()
                tmp_path.unlink(missing_ok=True)
                raise
        try:
            tmp_path.chmod(0o755)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
        replace_verified(tmp_path, cached, expected)
        return cached

    @staticmethod
    def _fetch_launcher(filename: str, expected_raw: str, expected_gz: Optional[str], cached: Path) -> Path:
        override = os.environ.get("VACPACK_LAUNCHER_URL", "").strip().rstrip("/")
        base_url = override or f"{_DEFAULT_LAUNCHER_RELEASE_BASE}/v{__version__}"
        cached.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(cached.parent), prefix=f".{filename}.fetch-") as tmp_str:
            tmp_dir = Path(tmp_str)
            tmp_raw = tmp_dir / filename
            fetched_gz = False
            if expected_gz is not None:
                gz_name = f"{filename}.gz"
                tmp_gz = tmp_dir / gz_name
                try:
                    download_verified(f"{base_url}/{gz_name}", tmp_gz, expected_gz, refresh=True)
                except DownloadNotFoundError:
                    fetched_gz = False
                else:
                    fetched_gz = True
                    try:
                        with gzip.open(tmp_gz, "rb") as gz_in, tmp_raw.open("wb") as raw_out:
                            shutil.copyfileobj(gz_in, raw_out)
                    except (OSError, EOFError, zlib.error) as exc:
                        msg = f"Failed to decompress downloaded launcher {gz_name}: {exc}"
                        raise VacpackIntegrityError(msg) from exc
                    _verify_sha256(tmp_raw, expected_raw)
            if not fetched_gz:
                download_verified(f"{base_url}/{filename}", tmp_raw, expected_raw, refresh=True)
            tmp_raw.chmod(0o755)
            replace_verified(tmp_raw, cached, expected_raw)
        return cached

    @staticmethod
    def _load_zstd_module() -> Optional[ModuleType]:
        with contextlib.suppress(ModuleNotFoundError):
            return importlib.import_module("compression.zstd")
        with contextlib.suppress(ModuleNotFoundError):
            return importlib.import_module("backports.zstd")
        return None

    @classmethod
    def _write_zstd_archive(
        cls, out: Path, resolved_staging: Path, entries: Sequence[Path], opts: tuple[str, int], *, is_posix_target: bool
    ) -> None:
        arc_root, level = opts
        zstd_mod = cls._load_zstd_module()
        if zstd_mod is not None:
            options = {
                zstd_mod.CompressionParameter.compression_level: level,
                zstd_mod.CompressionParameter.checksum_flag: 1,
            }
            with zstd_mod.open(out, "wb", options=options) as zst_out, tarfile.open(fileobj=zst_out, mode="w|") as tar:
                cls._write_tar_entries(tar, resolved_staging, entries, arc_root, is_posix_target=is_posix_target)
            return

        zstd_bin = shutil.which("zstd")
        if zstd_bin is None:
            msg = (
                "Creating .tar.zst archives requires Python 3.14+, the optional 'vacpack[zstd]' extra "
                "(Python 3.10-3.13), or the 'zstd' CLI on PATH."
            )
            raise VacpackError(msg)
        with tempfile.TemporaryDirectory(prefix="vacpack-zst-out-") as tmp_str:
            raw_tar = Path(tmp_str) / "archive.tar"
            with tarfile.open(raw_tar, mode="w") as tar:
                cls._write_tar_entries(tar, resolved_staging, entries, arc_root, is_posix_target=is_posix_target)
            timeout_secs = max(_ZSTD_TIMEOUT_SECS, raw_tar.stat().st_size / _ZSTD_TIMEOUT_BYTES_PER_SEC)
            cmd = [zstd_bin, f"-{level}", "-T1", "--check", "-q", "-f", "-o", str(out), str(raw_tar)]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout_secs)
            except subprocess.TimeoutExpired as exc:
                msg = f"zstd compression timed out after {timeout_secs:.0f}s for {out}"
                raise VacpackError(msg) from exc
            if proc.returncode != 0:
                msg = f"zstd compression failed for {out}: {proc.stderr.strip()}"
                raise VacpackError(msg)

    @classmethod
    def _write_tar_entries(
        cls,
        tar: tarfile.TarFile,
        resolved_staging: Path,
        entries: Sequence[Path],
        arc_root: str,
        *,
        is_posix_target: bool,
    ) -> None:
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

    @staticmethod
    def _read_first_zstd_magic(stream: BufferedReader, archive_path: Path, file_size: int) -> bytes:
        saw_skippable = False
        while True:
            magic = stream.read(_ZSTD_MAGIC_LEN)
            if len(magic) < _ZSTD_MAGIC_LEN:
                if saw_skippable:
                    msg = f"Missing zstd frame after skippable frame in {archive_path}"
                    raise VacpackError(msg)
                return b""
            if not (_ZSTD_SKIPPABLE_MIN <= magic[0] <= _ZSTD_SKIPPABLE_MAX and magic[1:] == _ZSTD_SKIPPABLE_TAIL):
                if saw_skippable and magic != _ZSTD_MAGIC:
                    msg = f"Invalid zstd frame magic after skippable frame in {archive_path}"
                    raise VacpackError(msg)
                return magic
            saw_skippable = True
            size_bytes = stream.read(_ZSTD_MAGIC_LEN)
            if len(size_bytes) < _ZSTD_MAGIC_LEN:
                msg = f"Truncated zstd skippable frame header in {archive_path}"
                raise VacpackError(msg)
            skip_size: int = struct.unpack("<I", size_bytes)[0]
            next_pos = stream.tell() + skip_size
            if next_pos > file_size:
                msg = f"Truncated zstd skippable frame in {archive_path}"
                raise VacpackError(msg)
            stream.seek(next_pos)

    @staticmethod
    def _read_zstd_window_size(stream: BufferedReader, fhd: int, archive_path: Path) -> int:
        if fhd & _ZSTD_SINGLE_SEGMENT_FLAG:
            did_flag = fhd & 0x03
            dict_id_size = 0 if did_flag == 0 else 1 << (did_flag - 1)
            fcs_size = 1 << (fhd >> 6)
            raw = stream.read(dict_id_size + fcs_size)
            if len(raw) < dict_id_size + fcs_size:
                msg = f"Truncated zstd frame content size in {archive_path}"
                raise VacpackError(msg)
            fcs = int.from_bytes(raw[dict_id_size:], "little")
            return fcs + _ZSTD_FCS_TWO_BYTE_OFFSET if fcs_size == _ZSTD_FCS_TWO_BYTE_LEN else fcs
        wd_bytes = stream.read(1)
        if not wd_bytes:
            msg = f"Truncated zstd window descriptor in {archive_path}"
            raise VacpackError(msg)
        exponent = wd_bytes[0] >> 3
        mantissa = wd_bytes[0] & 0x07
        window_base = 1 << (10 + exponent)
        return int(window_base + (window_base >> 3) * mantissa)

    @classmethod
    def _validate_zstd_payload(cls, archive_path: Path) -> None:
        file_size = archive_path.stat().st_size
        with archive_path.open("rb") as stream:
            if cls._read_first_zstd_magic(stream, archive_path, file_size) != _ZSTD_MAGIC:
                return
            fhd_bytes = stream.read(1)
            if not fhd_bytes:
                msg = f"Truncated zstd frame header in {archive_path}"
                raise VacpackError(msg)
            window_size = cls._read_zstd_window_size(stream, fhd_bytes[0], archive_path)
        if window_size > _ZSTD_MAX_WINDOW_BYTES:
            msg = (
                f"zstd payload window size ({window_size} bytes) exceeds the 8 MiB launcher limit "
                f"({_ZSTD_MAX_WINDOW_BYTES} bytes) in {archive_path}. "
                "Recompress with zstd level 1-19 without --ultra or --long."
            )
            raise VacpackError(msg)

    @staticmethod
    def _normalize_tarinfo(info: tarfile.TarInfo) -> tarfile.TarInfo:
        raw_epoch = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
        info.uid = 0
        info.gid = 0
        info.uname = ""
        info.gname = ""
        info.mtime = int(raw_epoch) if raw_epoch.isdigit() else 0
        if info.isdir():
            info.mode = 0o755
        elif info.isfile():
            info.mode = 0o755 if (info.mode & 0o111) else 0o644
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


def verify_file_sha256(path: Path, expected_sha256: str) -> str:
    """Compute and verify ``path`` against ``expected_sha256``."""
    return OnefileBundler.verify_sha256(path, expected_sha256)


def archive_distribution(
    staging_dir: Path,
    archive_path: Path,
    *,
    root_name: Optional[str] = None,
    target: Optional[TargetSpec] = None,
    compression: CompressionMode = "gzip",
    compression_level: Optional[int] = None,
) -> tuple[Path, str]:
    """Pack ``staging_dir`` into a reproducible compressed tarball and return its SHA-256."""
    return OnefileBundler.archive(
        staging_dir,
        archive_path,
        root_name=root_name,
        target=target,
        compression=compression,
        compression_level=compression_level,
    )


def resolve_launcher_binary(
    target: TargetSpec,
    explicit_launcher: Optional[Path] = None,
    *,
    offline: bool = False,
    cache_dir: Optional[Path] = None,
) -> Path:
    """Locate, verify, or download a prebuilt native launcher binary for ``target``."""
    return OnefileBundler(target, offline=offline, launcher_cache_dir=cache_dir).resolve_launcher(
        explicit_launcher=explicit_launcher
    )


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


def combine_universal(
    inputs: Sequence[Path], output_path: Path, *, write_sha256_sidecar: bool = True, verify: bool = True
) -> tuple[Path, str]:
    """Combine prebuilt thin 64-bit macOS executables into one universal FAT Mach-O executable."""
    return OnefileBundler.combine_universal(
        inputs, output_path, write_sha256_sidecar=write_sha256_sidecar, verify=verify
    )
