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

__all__ = ("DownloadNotFoundError", "download_verified", "replace_verified", "sha256_bytes", "verify_sha256")

_CHUNK_SIZE: Final[int] = 1024 * 1024
_HTTP_NOT_FOUND: Final[int] = 404


class DownloadNotFoundError(VacpackError):
    """Raised when a remote HTTP download returns 404 or a ``file://`` source is missing."""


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
    if parsed.scheme not in {"https", "http", "file"}:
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
    tmp_path, digest = _copy_file_to_temp(parsed, url, dest) if parsed.scheme == "file" else _stream_to_temp(url, dest)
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


def _copy_file_to_temp(parsed: urllib.parse.ParseResult, url: str, dest: Path) -> tuple[Path, str]:
    if parsed.netloc and parsed.netloc.lower() != "localhost":
        msg = f"Unsupported remote host {parsed.netloc!r} in file URL {url}"
        raise VacpackError(msg)
    if parsed.path.startswith("//"):
        msg = f"Unsupported UNC path in file URL {url}"
        raise VacpackError(msg)
    try:
        raw_path = urllib.request.url2pathname(parsed.path)
    except OSError as exc:
        msg = f"Invalid file URL {url}: {exc}"
        raise VacpackError(msg) from exc
    if raw_path.startswith("\\\\"):
        msg = f"Unsupported UNC path in file URL {url}"
        raise VacpackError(msg)
    source = Path(raw_path)
    if not source.is_file():
        msg = f"Failed to download {url}: file not found ({source})"
        raise DownloadNotFoundError(msg)
    hasher = hashlib.sha256()
    with tempfile.NamedTemporaryFile(
        dir=str(dest.parent), prefix=f".{dest.name}.", suffix=".tmp", delete=False
    ) as sink:
        tmp_path = Path(sink.name)
        try:
            with source.open("rb") as src:
                while chunk := src.read(_CHUNK_SIZE):
                    sink.write(chunk)
                    hasher.update(chunk)
        except FileNotFoundError as exc:
            sink.close()
            tmp_path.unlink(missing_ok=True)
            msg = f"Failed to download {url}: file not found ({source})"
            raise DownloadNotFoundError(msg) from exc
        except OSError as exc:
            sink.close()
            tmp_path.unlink(missing_ok=True)
            msg = f"Failed to read {url}: {exc}"
            raise VacpackError(msg) from exc
        except BaseException:
            sink.close()
            tmp_path.unlink(missing_ok=True)
            raise
    return tmp_path, hasher.hexdigest()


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
            if isinstance(exc, urllib.error.HTTPError) and exc.code == _HTTP_NOT_FOUND:
                raise DownloadNotFoundError(msg) from exc
            raise VacpackError(msg) from exc
        except BaseException:
            sink.close()
            tmp_path.unlink(missing_ok=True)
            raise
    return tmp_path, hasher.hexdigest()
