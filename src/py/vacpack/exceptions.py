"""Exceptions raised by vacpack packaging and verification operations."""

__all__ = ("DownloadNotFoundError", "VacpackError", "VacpackIntegrityError")


class VacpackError(RuntimeError):
    """Raised when standalone packaging, launcher resolution, or assembly fails."""


class VacpackIntegrityError(VacpackError):
    """Raised when a trailer, archive, or pinned artifact fails SHA-256 verification."""


class DownloadNotFoundError(VacpackError):
    """Raised when a remote HTTP download returns 404 or a ``file://`` source is missing."""
