"""Shared SHA-256 verification and atomic HTTP download helpers."""

import hashlib
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Final
from urllib.request import Request

from vacpack.exceptions import VacpackError, VacpackIntegrityError

__all__ = ("download_verified", "replace_verified", "sha256_bytes", "verify_sha256")

_CHUNK_SIZE: Final[int] = 1024 * 1024


def sha256_bytes(path: Path) -> bytes:
    """Return the raw 32-byte SHA-256 digest of ``path``."""
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_SIZE):
            hasher.update(chunk)
    return hasher.digest()


def verify_sha256(path: Path, expected_sha256: str) -> str:
    """Compute and verify ``path`` against ``expected_sha256``."""
    try:
        digest = sha256_bytes(path).hex()
    except (FileNotFoundError, IsADirectoryError) as exc:
        msg = f"Artifact not found: {path}"
        raise VacpackIntegrityError(msg) from exc
    expected = expected_sha256.strip().lower()
    if digest != expected:
        msg = f"SHA-256 mismatch for {path}: expected {expected}, got {digest}"
        raise VacpackIntegrityError(msg)
    return digest


def download_verified(
    url: str,
    destination: Path,
    expected_sha256: str,
    *,
    refresh: bool = False,
    offline: bool = False,
    offline_hint: str = "Pre-populate the download cache or pass --python-build / python.path.",
) -> Path:
    """Download ``url`` into ``destination`` atomically and verify its SHA-256 digest."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"https", "http"}:
        msg = f"Unsupported download URL scheme {parsed.scheme!r} for {url}"
        raise VacpackError(msg)
    dest = destination.resolve()
    if dest.is_file() and not refresh:
        try:
            verify_sha256(dest, expected_sha256)
        except VacpackIntegrityError:
            pass
        else:
            return dest

    if offline:
        msg = f"Offline mode is enabled, but verified archive is not cached at {dest}. {offline_hint}"
        raise VacpackError(msg)

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path, digest = _stream_to_temp(url, dest)
    expected = expected_sha256.strip().lower()
    if digest != expected:
        tmp_path.unlink(missing_ok=True)
        msg = f"SHA-256 mismatch for {url}: expected {expected}, got {digest}"
        raise VacpackIntegrityError(msg)
    replace_verified(tmp_path, dest, expected)
    return dest


def replace_verified(tmp_path: Path, dest: Path, expected_sha256: str) -> None:
    """Atomically move ``tmp_path`` onto ``dest``, tolerating a concurrent verified writer on Windows."""
    try:
        tmp_path.replace(dest)
    except PermissionError:
        tmp_path.unlink(missing_ok=True)
        try:
            verify_sha256(dest, expected_sha256)
        except VacpackIntegrityError:
            pass
        else:
            return
        raise
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _stream_to_temp(url: str, dest: Path) -> tuple[Path, str]:
    opener = urllib.request.build_opener()
    req = Request(url, headers={"User-Agent": "vacpack"})
    hasher = hashlib.sha256()
    with tempfile.NamedTemporaryFile(
        dir=str(dest.parent), prefix=f".{dest.name}.", suffix=".tmp", delete=False
    ) as sink:
        tmp_path = Path(sink.name)
        try:
            with opener.open(req, timeout=120) as response:
                while chunk := response.read(_CHUNK_SIZE):
                    sink.write(chunk)
                    hasher.update(chunk)
        except urllib.error.URLError as exc:
            sink.close()
            tmp_path.unlink(missing_ok=True)
            reason = f"HTTP {exc.code}: {exc.reason}" if isinstance(exc, urllib.error.HTTPError) else str(exc.reason)
            msg = f"Failed to download {url}: {reason}"
            raise VacpackError(msg) from exc
        except BaseException:
            sink.close()
            tmp_path.unlink(missing_ok=True)
            raise
    return tmp_path, hasher.hexdigest()
