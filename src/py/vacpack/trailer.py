"""VACPCK01 self-describing binary trailer framing and verification."""

import hashlib
import json
import platform as host_platform
import re
import struct
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Optional

from vacpack.exceptions import VacpackIntegrityError
from vacpack.macho import MachOBinary
from vacpack.pe import PEBinary

__all__ = (
    "CONFIG_LEN_STRUCT",
    "DEFAULT_PYTHON_RELPATH",
    "MAX_CONFIG_SIZE",
    "TRAILER_MAGIC",
    "TRAILER_SIZE",
    "TRAILER_STRUCT",
    "LaunchConfig",
    "TrailerCodec",
    "TrailerInfo",
    "encode_trailer",
    "extract_payload_archive",
    "verify_onefile_trailer",
)

TRAILER_MAGIC: Final[bytes] = b"VACPCK01"
TRAILER_STRUCT: Final[struct.Struct] = struct.Struct("<8sQ32s")
TRAILER_SIZE: Final[int] = TRAILER_STRUCT.size
CONFIG_LEN_STRUCT: Final[struct.Struct] = struct.Struct("<I")
_CONFIG_LEN_SIZE: Final[int] = CONFIG_LEN_STRUCT.size
MAX_CONFIG_SIZE: Final[int] = 64 * 1024
DEFAULT_PYTHON_RELPATH: Final[str] = "python/bin/python3"
_HASH_CHUNK_SIZE: Final[int] = 1024 * 1024
_SHA256_DIGEST_SIZE: Final[int] = 32
ENTRY_POINT_RE: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*:[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$"
)


def normalize_macho_arch(arch: str) -> str:
    """Normalize a Mach-O architecture alias to ``'aarch64'`` or ``'x86_64'``."""
    cleaned = arch.strip().lower()
    if cleaned in {"arm64", "aarch64"}:
        return "aarch64"
    if cleaned in {"x86_64", "amd64", "x64"}:
        return "x86_64"
    msg = f"Unsupported Mach-O architecture {arch!r} (expected arm64/aarch64 or x86_64/amd64)."
    raise VacpackIntegrityError(msg)


def validate_rel_posix(value: str, field_name: str, *, allow_empty: bool = True) -> str:
    """Validate and normalize a bundle-relative POSIX path without traversal."""
    if not value:
        if allow_empty:
            return ""
        msg = f"Invalid {field_name} path (must be non-empty relative POSIX): {value!r}"
        raise VacpackIntegrityError(msg)
    if value.startswith("/") or "\\" in value or ":" in value or "\x00" in value:
        msg = f"Invalid {field_name} path (must be relative POSIX): {value!r}"
        raise VacpackIntegrityError(msg)
    parts = [part for part in value.split("/") if part not in {"", "."}]
    if not parts or any(part == ".." for part in parts):
        msg = f"Invalid {field_name} path (escapes bundle root): {value!r}"
        raise VacpackIntegrityError(msg)
    return "/".join(parts)


@dataclass(frozen=True)
class LaunchConfig:
    """Launch metadata embedded alongside the payload so one prebuilt launcher serves any app."""

    app_name: str
    python_module: str = ""
    entry_point: str = ""
    python_minor: str = "3.13"
    env_prefix: str = ""
    python_relpath: str = DEFAULT_PYTHON_RELPATH
    extension_subdir: str = ""
    path_prepend: tuple[str, ...] = ()
    extra_env: tuple[tuple[str, str], ...] = ()
    python_script: str = ""
    exec_relpath: str = ""
    working_dir: str = ""
    python_path: tuple[str, ...] = ()

    def normalized(self) -> "LaunchConfig":
        """Validate required fields and return a copy with defaulted env and extension paths."""
        self._validate_identity_and_mode()
        norm_prepend = tuple(validate_rel_posix(item, "path_prepend", allow_empty=False) for item in self.path_prepend)
        norm_pypath = tuple(validate_rel_posix(item, "python_path", allow_empty=False) for item in self.python_path)
        norm_script = validate_rel_posix(self.python_script, "python_script")
        norm_exec = validate_rel_posix(self.exec_relpath, "exec_relpath")
        norm_workdir = validate_rel_posix(self.working_dir, "working_dir")
        norm_env = self._validate_extra_env()

        env_prefix = self.env_prefix or self.app_name.replace("-", "_").upper()
        python_relpath = validate_rel_posix(
            self.python_relpath or DEFAULT_PYTHON_RELPATH, "python_relpath", allow_empty=False
        )
        extension_subdir = validate_rel_posix(
            self.extension_subdir or f"python/share/{self.app_name}/extensions", "extension_subdir", allow_empty=False
        )
        return LaunchConfig(
            app_name=self.app_name,
            python_module=self.python_module,
            entry_point=self.entry_point,
            python_minor=self.python_minor,
            env_prefix=env_prefix,
            python_relpath=python_relpath,
            extension_subdir=extension_subdir,
            path_prepend=norm_prepend,
            extra_env=norm_env,
            python_script=norm_script,
            exec_relpath=norm_exec,
            working_dir=norm_workdir,
            python_path=norm_pypath,
        )

    def to_json_bytes(self) -> bytes:
        """Serialize normalized config as compact UTF-8 JSON bytes (omitting empty v1-ext fields)."""
        norm = self.normalized()
        payload: dict[str, object] = {
            "app_name": norm.app_name,
            "env_prefix": norm.env_prefix,
            "extension_subdir": norm.extension_subdir,
            "python_minor": norm.python_minor,
            "python_module": norm.python_module,
            "python_relpath": norm.python_relpath,
        }
        if norm.entry_point:
            payload["entry_point"] = norm.entry_point
        if norm.path_prepend:
            payload["path_prepend"] = list(norm.path_prepend)
        if norm.extra_env:
            payload["env"] = dict(norm.extra_env)
        if norm.python_script:
            payload["python_script"] = norm.python_script
        if norm.exec_relpath:
            payload["exec_relpath"] = norm.exec_relpath
        if norm.working_dir:
            payload["working_dir"] = norm.working_dir
        if norm.python_path:
            payload["python_path"] = list(norm.python_path)
        encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        if len(encoded) > MAX_CONFIG_SIZE:
            msg = f"Encoded launch config exceeds {MAX_CONFIG_SIZE} bytes ({len(encoded)})"
            raise VacpackIntegrityError(msg)
        return encoded

    @classmethod
    def from_json_bytes(cls, raw: bytes) -> "LaunchConfig":
        """Decode and validate a launch config JSON payload."""
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            msg = f"Invalid launch config JSON: {exc}"
            raise VacpackIntegrityError(msg) from exc
        if not isinstance(data, dict):
            msg = "Launch config JSON must be an object"
            raise VacpackIntegrityError(msg)
        raw_env = data.get("env")
        extra_env: tuple[tuple[str, str], ...] = ()
        if raw_env is not None:
            if not isinstance(raw_env, Mapping):
                msg = "Launch config 'env' field must be an object"
                raise VacpackIntegrityError(msg)
            extra_env = tuple((str(k), str(v)) for k, v in sorted(raw_env.items()))
        raw_prepend: Optional[object] = data.get("path_prepend")
        path_prepend: tuple[str, ...] = ()
        if raw_prepend is not None:
            if not isinstance(raw_prepend, list):
                msg = "Launch config 'path_prepend' field must be a list"
                raise VacpackIntegrityError(msg)
            path_prepend = tuple(str(item) for item in raw_prepend)
        raw_pypath: Optional[object] = data.get("python_path")
        python_path: tuple[str, ...] = ()
        if raw_pypath is not None:
            if not isinstance(raw_pypath, list):
                msg = "Launch config 'python_path' field must be a list"
                raise VacpackIntegrityError(msg)
            python_path = tuple(str(item) for item in raw_pypath)
        try:
            cfg = cls(
                app_name=str(data["app_name"]),
                python_module=str(data.get("python_module", "")),
                entry_point=str(data.get("entry_point", "")),
                python_minor=str(data["python_minor"]),
                env_prefix=str(data.get("env_prefix", "")),
                python_relpath=str(data.get("python_relpath", DEFAULT_PYTHON_RELPATH)),
                extension_subdir=str(data.get("extension_subdir", "")),
                path_prepend=path_prepend,
                extra_env=extra_env,
                python_script=str(data.get("python_script", "")),
                exec_relpath=str(data.get("exec_relpath", "")),
                working_dir=str(data.get("working_dir", "")),
                python_path=python_path,
            )
        except KeyError as exc:
            msg = f"Missing required launch config field: {exc}"
            raise VacpackIntegrityError(msg) from exc
        return cfg.normalized()

    def _validate_identity_and_mode(self) -> None:
        if not self.app_name or self.app_name in {".", ".."} or any(ch in self.app_name for ch in "/\\: \t\r\n\x00"):
            msg = f"Invalid app_name: {self.app_name!r}"
            raise VacpackIntegrityError(msg)
        mode_count = sum(
            bool(val) for val in (self.python_module, self.entry_point, self.python_script, self.exec_relpath)
        )
        if mode_count == 0:
            msg = "LaunchConfig requires at least one of python_module, entry_point, python_script, or exec_relpath"
            raise VacpackIntegrityError(msg)
        if mode_count > 1:
            msg = "LaunchConfig accepts only one of python_module, entry_point, python_script, or exec_relpath"
            raise VacpackIntegrityError(msg)
        if self.python_module and any(ch in self.python_module for ch in " \t\r\n"):
            msg = f"Invalid python_module: {self.python_module!r}"
            raise VacpackIntegrityError(msg)
        if self.entry_point and not ENTRY_POINT_RE.fullmatch(self.entry_point):
            msg = f"Invalid entry_point: {self.entry_point!r} (expected 'module.path:callable')"
            raise VacpackIntegrityError(msg)
        if (
            not self.python_minor
            or self.python_minor == "."
            or ".." in self.python_minor
            or any(ch in self.python_minor for ch in "/\\ \t\r\n\x00")
        ):
            msg = f"Invalid python_minor: {self.python_minor!r}"
            raise VacpackIntegrityError(msg)

    def _validate_extra_env(self) -> tuple[tuple[str, str], ...]:
        norm_env: list[tuple[str, str]] = []
        for key, val in self.extra_env:
            if not key or "=" in key or "\x00" in key:
                msg = f"Invalid extra_env key: {key!r}"
                raise VacpackIntegrityError(msg)
            norm_env.append((key, val))
        return tuple(norm_env)


@dataclass(frozen=True)
class TrailerInfo:
    """Verified trailer metadata parsed from an assembled vacpack executable."""

    __slots__ = ("config", "launcher_size", "payload_offset", "payload_size", "sha256")

    payload_offset: int
    payload_size: int
    sha256: str
    config: LaunchConfig
    launcher_size: int


class TrailerCodec:
    """Encode, verify, and extract ``VACPCK01`` onefile trailers."""

    __slots__ = ()

    @staticmethod
    def encode(payload_size: int, payload_sha256: bytes, config: LaunchConfig) -> bytes:
        """Encode the config block, 4-byte config length, and 48-byte VACPCK01 trailer."""
        if payload_size <= 0:
            msg = f"payload_size must be positive, got {payload_size}"
            raise VacpackIntegrityError(msg)
        if len(payload_sha256) != _SHA256_DIGEST_SIZE:
            msg = f"payload_sha256 must be {_SHA256_DIGEST_SIZE} raw bytes, got {len(payload_sha256)}"
            raise VacpackIntegrityError(msg)
        cfg_bytes = config.to_json_bytes()
        return (
            cfg_bytes
            + CONFIG_LEN_STRUCT.pack(len(cfg_bytes))
            + TRAILER_STRUCT.pack(TRAILER_MAGIC, payload_size, payload_sha256)
        )

    @staticmethod
    def _locate_region(binary_path: Path, file_size: int) -> tuple[int, int]:
        if MachOBinary.is_macho64(binary_path):
            region = MachOBinary.find_payload_region(binary_path)
            if region is None:
                msg = f"Missing Mach-O __VACPACK/__payload section in {binary_path}"
                raise VacpackIntegrityError(msg)
            start, size = region
            if size <= 0 or start < 0 or start + size > file_size:
                msg = f"Mach-O __VACPACK/__payload region exceeds file bounds in {binary_path}"
                raise VacpackIntegrityError(msg)
            return start, start + size
        if PEBinary.is_pe64(binary_path):
            pe_end = PEBinary.find_trailer_end(binary_path)
            if pe_end is not None:
                return 0, pe_end
        return 0, file_size

    @staticmethod
    def _verify_region(
        binary_path: Path, file_size: int, region_start: int, region_end: int, *, slice_base: int = 0
    ) -> TrailerInfo:
        min_size = TRAILER_SIZE + _CONFIG_LEN_SIZE
        if region_end - region_start < min_size:
            msg = f"Executable too small ({file_size} bytes) for VACPCK01 trailer"
            raise VacpackIntegrityError(msg)

        with binary_path.open("rb") as stream:
            trailer_start = region_end - TRAILER_SIZE
            stream.seek(trailer_start)
            magic, payload_size, expected_digest = TRAILER_STRUCT.unpack(stream.read(TRAILER_SIZE))
            if magic != TRAILER_MAGIC:
                msg = f"Missing {TRAILER_MAGIC.decode('ascii')} trailer magic in {binary_path}"
                raise VacpackIntegrityError(msg)

            config_len_start = trailer_start - _CONFIG_LEN_SIZE
            stream.seek(config_len_start)
            (config_size,) = CONFIG_LEN_STRUCT.unpack(stream.read(_CONFIG_LEN_SIZE))
            if config_size == 0 or config_size > MAX_CONFIG_SIZE or config_size > config_len_start - region_start:
                msg = f"Invalid launch config size {config_size} in {binary_path}"
                raise VacpackIntegrityError(msg)

            config_start = config_len_start - config_size
            stream.seek(config_start)
            config = LaunchConfig.from_json_bytes(stream.read(config_size))

            if payload_size == 0 or payload_size > config_start - region_start:
                msg = f"Invalid payload size {payload_size} in {binary_path}"
                raise VacpackIntegrityError(msg)

            payload_offset = config_start - payload_size
            stream.seek(payload_offset)
            hasher = hashlib.sha256()
            remaining = payload_size
            while remaining > 0:
                chunk = stream.read(min(_HASH_CHUNK_SIZE, remaining))
                if not chunk:
                    msg = f"Unexpected EOF while hashing payload in {binary_path}"
                    raise VacpackIntegrityError(msg)
                hasher.update(chunk)
                remaining -= len(chunk)

        actual_digest = hasher.digest()
        if actual_digest != expected_digest:
            msg = (
                f"Payload SHA-256 mismatch in {binary_path}: "
                f"expected {expected_digest.hex()}, got {actual_digest.hex()}"
            )
            raise VacpackIntegrityError(msg)

        return TrailerInfo(
            payload_offset=payload_offset,
            payload_size=payload_size,
            sha256=actual_digest.hex(),
            config=config,
            launcher_size=payload_offset - slice_base,
        )

    @staticmethod
    def select_default_arch(results: Mapping[str, TrailerInfo]) -> str:
        """Return the host architecture key when present in ``results``, else the first sorted key."""
        machine = host_platform.machine().lower()
        if machine in {"arm64", "aarch64"}:
            host_arch = "aarch64"
        elif machine in {"x86_64", "amd64", "x64"}:
            host_arch = "x86_64"
        else:
            host_arch = ""
        if host_arch in results:
            return host_arch
        return min(results)

    @classmethod
    def verify_all(cls, binary_path: Path) -> dict[str, TrailerInfo]:
        """Parse and verify every architecture slice inside a universal (FAT Mach-O) executable."""
        if not binary_path.is_file():
            msg = f"Onefile executable does not exist: {binary_path}"
            raise VacpackIntegrityError(msg)
        if not MachOBinary.is_fat_macho(binary_path):
            msg = f"Not a universal (FAT Mach-O) executable: {binary_path}"
            raise VacpackIntegrityError(msg)
        file_size = binary_path.stat().st_size
        slices = MachOBinary.read_fat_slices(binary_path)
        regions = MachOBinary.find_payload_regions(binary_path)
        results: dict[str, TrailerInfo] = {}
        for fat_slice in sorted(slices, key=lambda item: item.arch):
            region = regions.get(fat_slice.arch)
            if region is None:
                msg = f"Missing Mach-O __VACPACK/__payload section in {fat_slice.arch} slice of {binary_path}"
                raise VacpackIntegrityError(msg)
            start, size = region
            if size <= 0 or start < fat_slice.offset or start + size > fat_slice.offset + fat_slice.size:
                msg = f"Mach-O __VACPACK/__payload region exceeds {fat_slice.arch} slice bounds in {binary_path}"
                raise VacpackIntegrityError(msg)
            results[fat_slice.arch] = cls._verify_region(
                binary_path, file_size, start, start + size, slice_base=fat_slice.offset
            )
        return results

    @classmethod
    def verify(cls, binary_path: Path, *, arch: Optional[str] = None) -> TrailerInfo:
        """Parse and verify the trailer, config block, and payload SHA-256 of a onefile binary."""
        if not binary_path.is_file():
            msg = f"Onefile executable does not exist: {binary_path}"
            raise VacpackIntegrityError(msg)
        if MachOBinary.is_fat_macho(binary_path):
            results = cls.verify_all(binary_path)
            if arch is not None:
                selected = normalize_macho_arch(arch)
                if selected not in results:
                    available = ", ".join(sorted(results))
                    msg = f"Architecture {arch!r} not found in {binary_path} (available: {available})."
                    raise VacpackIntegrityError(msg)
                return results[selected]
            return results[cls.select_default_arch(results)]
        if arch is not None:
            msg = f"Architecture selection ({arch!r}) is only valid for universal (FAT Mach-O) binaries: {binary_path}"
            raise VacpackIntegrityError(msg)
        file_size = binary_path.stat().st_size
        region_start, region_end = cls._locate_region(binary_path, file_size)
        return cls._verify_region(binary_path, file_size, region_start, region_end)

    @classmethod
    def extract_archive(cls, binary_path: Path, destination: Path, *, arch: Optional[str] = None) -> TrailerInfo:
        """Verify a onefile binary and copy its embedded ``.tar.gz`` or ``.tar.zst`` payload to ``destination``."""
        if not binary_path.is_file():
            msg = f"Onefile executable does not exist: {binary_path}"
            raise VacpackIntegrityError(msg)
        if MachOBinary.is_fat_macho(binary_path):
            results = cls.verify_all(binary_path)
            if arch is None and len(results) > 1:
                available = ", ".join(sorted(results))
                msg = (
                    f"Universal executable {binary_path} contains multiple architectures ({available}); "
                    "specify arch (for example --arch arm64)."
                )
                raise VacpackIntegrityError(msg)
            selected = normalize_macho_arch(arch) if arch is not None else min(results)
            if selected not in results:
                available = ", ".join(sorted(results))
                msg = f"Architecture {arch!r} not found in {binary_path} (available: {available})."
                raise VacpackIntegrityError(msg)
            info = results[selected]
        else:
            info = cls.verify(binary_path, arch=arch)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with binary_path.open("rb") as src, destination.open("wb") as dst:
            src.seek(info.payload_offset)
            remaining = info.payload_size
            while remaining > 0:
                chunk = src.read(min(_HASH_CHUNK_SIZE, remaining))
                if not chunk:
                    msg = f"Unexpected EOF while extracting payload from {binary_path}"
                    raise VacpackIntegrityError(msg)
                dst.write(chunk)
                remaining -= len(chunk)
        return info


def encode_trailer(payload_size: int, payload_sha256: bytes, config: LaunchConfig) -> bytes:
    """Encode the config block, 4-byte config length, and 48-byte VACPCK01 trailer."""
    return TrailerCodec.encode(payload_size, payload_sha256, config)


def verify_onefile_trailer(binary_path: Path, *, arch: Optional[str] = None) -> TrailerInfo:
    """Parse and verify the trailer, config block, and payload SHA-256 of a onefile binary."""
    return TrailerCodec.verify(binary_path, arch=arch)


def extract_payload_archive(binary_path: Path, destination: Path, *, arch: Optional[str] = None) -> TrailerInfo:
    """Verify a onefile binary and copy its embedded ``.tar.gz`` or ``.tar.zst`` payload to ``destination``."""
    return TrailerCodec.extract_archive(binary_path, destination, arch=arch)
