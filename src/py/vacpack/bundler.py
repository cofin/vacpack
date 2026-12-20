"""Staging, archiving, Go stub compilation, and onefile assembly."""

import contextlib
import gzip
import hashlib
import os
import shutil
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Optional, Union

from vacpack.elf import verify_elf_glibc_ceiling
from vacpack.exceptions import VacpackError, VacpackIntegrityError
from vacpack.targets import TargetSpec, resolve_target
from vacpack.trailer import LaunchConfig, encode_trailer

__all__ = (
    "PackConfig",
    "archive_distribution",
    "assemble_onefile",
    "check_staged_glibc",
    "compile_go_launcher",
    "resolve_stub_binary",
    "verify_file_sha256",
)

_STUB_DIR: Final[Path] = Path(__file__).with_name("_stubs")
_HASH_CHUNK_SIZE: Final[int] = 1024 * 1024


@dataclass(frozen=True)
class PackConfig:
    """Configuration for assembling a vacpack onefile binary."""

    launch: LaunchConfig
    target: TargetSpec
    stub_path: Optional[Path] = None
    verify_glibc: bool = True


def verify_file_sha256(path: Path, expected_sha256: str) -> str:
    """Compute and verify ``path`` against ``expected_sha256``.

    Args:
        path: File path to verify.
        expected_sha256: Expected 64-character lowercase hexadecimal digest.

    Returns:
        Verified lowercase SHA-256 hex digest.

    Raises:
        VacpackIntegrityError: When the file is missing or the digest does not match.
    """
    if not path.is_file():
        msg = f"Artifact not found: {path}"
        raise VacpackIntegrityError(msg)
    digest = _sha256_file(path).hex()
    expected = expected_sha256.strip().lower()
    if digest != expected:
        msg = f"SHA-256 mismatch for {path}: expected {expected}, got {digest}"
        raise VacpackIntegrityError(msg)
    return digest


def _sha256_file(path: Path) -> bytes:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_HASH_CHUNK_SIZE):
            hasher.update(chunk)
    return hasher.digest()


def _normalize_tarinfo(info: tarfile.TarInfo) -> tarfile.TarInfo:
    raw_epoch = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    info.mtime = int(raw_epoch) if raw_epoch.isdigit() else 0
    return info


def archive_distribution(staging_dir: Path, archive_path: Path, *, root_name: Optional[str] = None) -> tuple[Path, str]:
    """Pack ``staging_dir`` into a reproducible gzip-compressed tarball and return its SHA-256.

    Args:
        staging_dir: Directory containing the staged runtime layout.
        archive_path: Output ``.tar.gz`` path.
        root_name: Optional archive root folder name (defaults to ``staging_dir.name``).

    Returns:
        Tuple of ``(archive_path, hex_sha256)``.
    """
    if not staging_dir.is_dir():
        msg = f"Staging directory not found: {staging_dir}"
        raise VacpackError(msg)
    out = archive_path.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    arc_root = root_name or staging_dir.name
    with contextlib.ExitStack() as stack:
        raw_out = stack.enter_context(out.open("wb"))
        gz_out = stack.enter_context(gzip.GzipFile(filename="", mode="wb", fileobj=raw_out, mtime=0))
        tar = stack.enter_context(tarfile.open(fileobj=gz_out, mode="w"))
        tar.add(staging_dir, arcname=arc_root, filter=_normalize_tarinfo)
    return out, _sha256_file(out).hex()


def compile_go_launcher(launcher_dir: Path, output_path: Path, target: TargetSpec, *, go_binary: str = "go") -> Path:
    """Compile a static, stripped Go launcher stub for ``target``.

    Args:
        launcher_dir: Directory containing ``go.mod`` and ``main.go``.
        output_path: Destination path for the compiled stub binary.
        target: Target platform spec controlling ``GOOS`` and ``GOARCH``.
        go_binary: Path or name of the ``go`` executable.

    Returns:
        Resolved path to the compiled stub binary.

    Raises:
        VacpackError: When ``go`` is missing or compilation fails.
    """
    resolved_go = shutil.which(go_binary)
    if resolved_go is None:
        msg = f"Go toolchain not found ({go_binary!r}); install Go 1.24+ or pass a prebuilt stub"
        raise VacpackError(msg)
    out = output_path.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "CGO_ENABLED": "0", "GOOS": target.go_os, "GOARCH": target.go_arch}
    cmd = [resolved_go, "build", "-trimpath", "-ldflags=-s -w", "-o", str(out), "."]
    result = subprocess.run(cmd, cwd=launcher_dir, env=env, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        msg = f"Go launcher build failed ({target.target_triple}): {result.stderr.strip()}"
        raise VacpackError(msg)
    out.chmod(0o755)
    return out


def resolve_stub_binary(target: TargetSpec, explicit_stub: Optional[Path] = None) -> Path:
    """Locate a prebuilt launcher stub for ``target``.

    Args:
        target: Target platform spec.
        explicit_stub: Optional caller-provided stub path.

    Returns:
        Path to the launcher stub binary.

    Raises:
        VacpackError: When no matching stub is found.
    """
    if explicit_stub is not None:
        if not explicit_stub.is_file():
            msg = f"Launcher stub not found: {explicit_stub}"
            raise VacpackError(msg)
        return explicit_stub
    bundled = _STUB_DIR / f"vacpack-stub-{target.go_os}-{target.go_arch}"
    if bundled.is_file():
        return bundled
    msg = (
        f"No prebuilt stub found for {target.target_triple} at {bundled}. "
        "Run `make build-stubs` or pass --stub explicitly."
    )
    raise VacpackError(msg)


def assemble_onefile(
    archive_path: Path,
    output_path: Path,
    launch_config: LaunchConfig,
    *,
    stub_path: Optional[Path] = None,
    target: Union[str, TargetSpec, None] = None,
    write_sha256_sidecar: bool = True,
) -> tuple[Path, str]:
    """Append ``archive_path``, launch config JSON, and the VACPCK01 trailer to a static Go stub.

    Args:
        archive_path: Path to the ``.tar.gz`` payload archive.
        output_path: Destination path for the executable onefile binary.
        launch_config: Runtime launch metadata embedded before the 48-byte trailer.
        stub_path: Optional explicit path to a prebuilt Go stub binary.
        target: Target triple or ``TargetSpec`` used when resolving a bundled stub.
        write_sha256_sidecar: Write ``<output_path>.sha256`` alongside the binary.

    Returns:
        Tuple of ``(output_path, hex_sha256)``.
    """
    if not archive_path.is_file():
        msg = f"Payload archive not found: {archive_path}"
        raise VacpackError(msg)
    spec = target if isinstance(target, TargetSpec) else resolve_target(target)
    stub = resolve_stub_binary(spec, explicit_stub=stub_path)
    normalized = launch_config.normalized()
    payload_size = archive_path.stat().st_size
    payload_digest = _sha256_file(archive_path)
    trailer_bytes = encode_trailer(payload_size, payload_digest, normalized)

    out = output_path.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.name}.tmp")
    try:
        with tmp.open("wb") as sink:
            with stub.open("rb") as stub_src:
                shutil.copyfileobj(stub_src, sink)
            with archive_path.open("rb") as archive_src:
                shutil.copyfileobj(archive_src, sink)
            sink.write(trailer_bytes)
        tmp.chmod(0o755)
        tmp.replace(out)
    finally:
        if tmp.exists():
            tmp.unlink()

    exe_digest = _sha256_file(out).hex()
    if write_sha256_sidecar:
        out.with_name(f"{out.name}.sha256").write_text(f"{exe_digest}  {out.name}\n", encoding="utf-8")
    return out, exe_digest


def check_staged_glibc(staging_dir: Path, target: Union[str, TargetSpec, None] = None) -> None:
    """Verify staged ELF64 binaries do not exceed the target glibc ceiling."""
    spec = target if isinstance(target, TargetSpec) else resolve_target(target)
    verify_elf_glibc_ceiling(staging_dir, spec.max_glibc)
