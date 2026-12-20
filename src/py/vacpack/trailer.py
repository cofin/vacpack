"""VACPCK01 self-describing binary trailer framing and verification."""

import hashlib
import json
import struct
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final

from vacpack.exceptions import VacpackIntegrityError

__all__ = (
    "CONFIG_LEN_STRUCT",
    "DEFAULT_PYTHON_RELPATH",
    "MAX_CONFIG_SIZE",
    "TRAILER_MAGIC",
    "TRAILER_SIZE",
    "TRAILER_STRUCT",
    "LaunchConfig",
    "TrailerInfo",
    "encode_trailer",
    "extract_payload_archive",
    "verify_onefile_trailer",
)

TRAILER_MAGIC: Final[bytes] = b"VACPCK01"
TRAILER_STRUCT: Final[struct.Struct] = struct.Struct("<8sQ32s")
TRAILER_SIZE: Final[int] = TRAILER_STRUCT.size
CONFIG_LEN_STRUCT: Final[struct.Struct] = struct.Struct("<I")
CONFIG_LEN_SIZE: Final[int] = CONFIG_LEN_STRUCT.size
MAX_CONFIG_SIZE: Final[int] = 64 * 1024
DEFAULT_PYTHON_RELPATH: Final[str] = "python/bin/python3"
_HASH_CHUNK_SIZE: Final[int] = 1024 * 1024
_SHA256_DIGEST_SIZE: Final[int] = 32


@dataclass(frozen=True)
class LaunchConfig:
    """Launch metadata embedded alongside the payload so one prebuilt launcher serves any app."""

    app_name: str
    python_module: str
    python_minor: str = "3.13"
    env_prefix: str = ""
    python_relpath: str = DEFAULT_PYTHON_RELPATH
    extension_subdir: str = ""

    def normalized(self) -> "LaunchConfig":
        """Validate required fields and return a copy with defaulted env and extension paths.

        Returns:
            Normalized ``LaunchConfig``.

        Raises:
            VacpackIntegrityError: When required fields are missing or contain invalid characters.
        """
        if not self.app_name or any(ch in self.app_name for ch in "/\\ \t\r\n"):
            msg = f"Invalid app_name: {self.app_name!r}"
            raise VacpackIntegrityError(msg)
        if not self.python_module or any(ch in self.python_module for ch in " \t\r\n"):
            msg = f"Invalid python_module: {self.python_module!r}"
            raise VacpackIntegrityError(msg)
        if not self.python_minor:
            msg = "python_minor must be non-empty"
            raise VacpackIntegrityError(msg)
        env_prefix = self.env_prefix or self.app_name.replace("-", "_").upper()
        extension_subdir = self.extension_subdir or f"python/share/{self.app_name}/extensions"
        return LaunchConfig(
            app_name=self.app_name,
            python_module=self.python_module,
            python_minor=self.python_minor,
            env_prefix=env_prefix,
            python_relpath=self.python_relpath or DEFAULT_PYTHON_RELPATH,
            extension_subdir=extension_subdir,
        )

    def to_json_bytes(self) -> bytes:
        """Serialize normalized config as compact UTF-8 JSON bytes."""
        encoded = json.dumps(asdict(self.normalized()), separators=(",", ":"), sort_keys=True).encode("utf-8")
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
        try:
            cfg = cls(
                app_name=str(data["app_name"]),
                python_module=str(data["python_module"]),
                python_minor=str(data["python_minor"]),
                env_prefix=str(data.get("env_prefix", "")),
                python_relpath=str(data.get("python_relpath", DEFAULT_PYTHON_RELPATH)),
                extension_subdir=str(data.get("extension_subdir", "")),
            )
        except KeyError as exc:
            msg = f"Missing required launch config field: {exc}"
            raise VacpackIntegrityError(msg) from exc
        return cfg.normalized()


@dataclass(frozen=True)
class TrailerInfo:
    """Verified trailer metadata parsed from an assembled vacpack executable."""

    __slots__ = ("config", "launcher_size", "payload_offset", "payload_size", "sha256")

    payload_offset: int
    payload_size: int
    sha256: str
    config: LaunchConfig
    launcher_size: int


def encode_trailer(payload_size: int, payload_sha256: bytes, config: LaunchConfig) -> bytes:
    """Encode the config block, 4-byte config length, and 48-byte VACPCK01 trailer.

    Args:
        payload_size: Byte length of the appended payload archive.
        payload_sha256: Raw 32-byte SHA-256 digest of the payload archive.
        config: Application launch metadata.

    Returns:
        Byte sequence to append immediately after the payload archive.
    """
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


def verify_onefile_trailer(binary_path: Path) -> TrailerInfo:
    """Parse and verify the trailer, config block, and payload SHA-256 of a onefile binary.

    Args:
        binary_path: Path to the assembled executable.

    Returns:
        Verified ``TrailerInfo``.

    Raises:
        VacpackIntegrityError: When the file is truncated, malformed, or fails SHA-256 verification.
    """
    if not binary_path.is_file():
        msg = f"Onefile executable does not exist: {binary_path}"
        raise VacpackIntegrityError(msg)
    file_size = binary_path.stat().st_size
    min_size = TRAILER_SIZE + CONFIG_LEN_SIZE
    if file_size < min_size:
        msg = f"Executable too small ({file_size} bytes) for VACPCK01 trailer"
        raise VacpackIntegrityError(msg)

    with binary_path.open("rb") as stream:
        trailer_start = file_size - TRAILER_SIZE
        stream.seek(trailer_start)
        magic, payload_size, expected_digest = TRAILER_STRUCT.unpack(stream.read(TRAILER_SIZE))
        if magic != TRAILER_MAGIC:
            msg = f"Missing {TRAILER_MAGIC.decode('ascii')} trailer magic in {binary_path}"
            raise VacpackIntegrityError(msg)

        config_len_start = trailer_start - CONFIG_LEN_SIZE
        stream.seek(config_len_start)
        (config_size,) = CONFIG_LEN_STRUCT.unpack(stream.read(CONFIG_LEN_SIZE))
        if config_size == 0 or config_size > MAX_CONFIG_SIZE or config_size > config_len_start:
            msg = f"Invalid launch config size {config_size} in {binary_path}"
            raise VacpackIntegrityError(msg)

        config_start = config_len_start - config_size
        stream.seek(config_start)
        config = LaunchConfig.from_json_bytes(stream.read(config_size))

        if payload_size == 0 or payload_size > config_start:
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
        msg = f"Payload SHA-256 mismatch in {binary_path}: expected {expected_digest.hex()}, got {actual_digest.hex()}"
        raise VacpackIntegrityError(msg)

    return TrailerInfo(
        payload_offset=payload_offset,
        payload_size=payload_size,
        sha256=actual_digest.hex(),
        config=config,
        launcher_size=payload_offset,
    )


def extract_payload_archive(binary_path: Path, destination: Path) -> TrailerInfo:
    """Verify a onefile binary and copy its embedded ``.tar.gz`` payload to ``destination``.

    Args:
        binary_path: Path to the assembled executable.
        destination: Output file path for the extracted ``.tar.gz`` archive.

    Returns:
        Verified ``TrailerInfo``.
    """
    info = verify_onefile_trailer(binary_path)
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
