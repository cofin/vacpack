"""Exceptions raised by vacpack packaging and verification operations."""

__all__ = (
    "VacpackError",
    "VacpackIntegrityError",
)


class VacpackError(RuntimeError):
    """Raised when standalone packaging, stub resolution, or launcher assembly fails."""


class VacpackIntegrityError(VacpackError):
    """Raised when a trailer, archive, or pinned artifact fails SHA-256 verification."""
