"""Target triples and pinned runtime artifact metadata for vacpack."""

import platform as host_platform
from dataclasses import dataclass
from typing import Final, Optional

from vacpack.exceptions import VacpackError

__all__ = (
    "PBS_CPYTHON_VERSION",
    "PBS_RELEASE_TAG",
    "PYTHON_MINOR",
    "TARGET_SPECS",
    "ArtifactPin",
    "TargetSpec",
    "guess_target",
    "resolve_target",
)

PYTHON_MINOR: Final[str] = "3.13"
PBS_CPYTHON_VERSION: Final[str] = "3.13.15"
PBS_RELEASE_TAG: Final[str] = "20260807"


@dataclass(frozen=True)
class ArtifactPin:
    """Pinned HTTPS artifact URL, cache filename, and lowercase 64-hex SHA-256 digest."""

    __slots__ = ("filename", "sha256", "url")

    url: str
    sha256: str
    filename: str


@dataclass(frozen=True)
class TargetSpec:
    """Platform packaging metadata linking target triples, uv, Go, and python-build-standalone."""

    __slots__ = ("go_arch", "go_os", "max_glibc", "pbs_pin", "site_packages_relpath", "target_triple", "uv_platform")

    target_triple: str
    uv_platform: str
    go_os: str
    go_arch: str
    max_glibc: tuple[int, int]
    site_packages_relpath: str
    pbs_pin: ArtifactPin


TARGET_SPECS: Final[dict[str, TargetSpec]] = {
    "x86_64-unknown-linux-gnu": TargetSpec(
        target_triple="x86_64-unknown-linux-gnu",
        uv_platform="x86_64-manylinux_2_28",
        go_os="linux",
        go_arch="amd64",
        max_glibc=(2, 28),
        site_packages_relpath=f"python/lib/python{PYTHON_MINOR}/site-packages",
        pbs_pin=ArtifactPin(
            url=(
                f"https://github.com/astral-sh/python-build-standalone/releases/download/{PBS_RELEASE_TAG}/"
                f"cpython-{PBS_CPYTHON_VERSION}%2B{PBS_RELEASE_TAG}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
            ),
            sha256="faae10a9faa9bec06da009ac69326cc1d9691dc138fec6a1b69159dff1781f35",
            filename=(
                f"cpython-{PBS_CPYTHON_VERSION}+{PBS_RELEASE_TAG}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
            ),
        ),
    ),
    "aarch64-unknown-linux-gnu": TargetSpec(
        target_triple="aarch64-unknown-linux-gnu",
        uv_platform="aarch64-manylinux_2_28",
        go_os="linux",
        go_arch="arm64",
        max_glibc=(2, 28),
        site_packages_relpath=f"python/lib/python{PYTHON_MINOR}/site-packages",
        pbs_pin=ArtifactPin(
            url=(
                f"https://github.com/astral-sh/python-build-standalone/releases/download/{PBS_RELEASE_TAG}/"
                f"cpython-{PBS_CPYTHON_VERSION}%2B{PBS_RELEASE_TAG}-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz"
            ),
            sha256="1dfc9565c26f8892a33202b5966bdf9ff45c56a57b06e8fa65fecf05030afe5b",
            filename=(
                f"cpython-{PBS_CPYTHON_VERSION}+{PBS_RELEASE_TAG}"
                "-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz"
            ),
        ),
    ),
}


def guess_target() -> str:
    """Return the target triple matching the active host architecture.

    Returns:
        Matching key in ``TARGET_SPECS``.

    Raises:
        VacpackError: When the host OS or CPU architecture is unsupported.
    """
    system_name = host_platform.system().lower()
    machine_name = host_platform.machine().lower()
    if machine_name in {"x86_64", "amd64", "x64"}:
        arch = "x86_64"
    elif machine_name in {"aarch64", "arm64"}:
        arch = "aarch64"
    else:
        msg = f"Unsupported host architecture: {machine_name}"
        raise VacpackError(msg)

    if system_name != "linux":
        msg = f"Unsupported host platform for Linux standalone bundles: {system_name} ({machine_name})"
        raise VacpackError(msg)

    candidate = f"{arch}-unknown-linux-gnu"
    if candidate not in TARGET_SPECS:
        msg = f"Unsupported target: {candidate}"
        raise VacpackError(msg)
    return candidate


def resolve_target(target: Optional[str] = None) -> TargetSpec:
    """Resolve a target triple string or default to the active host target.

    Args:
        target: Explicit target triple, or ``None`` to detect from the host.

    Returns:
        Matching ``TargetSpec`` entry.

    Raises:
        VacpackError: When the target triple is unknown.
    """
    triple = target or guess_target()
    spec = TARGET_SPECS.get(triple)
    if spec is None:
        supported = ", ".join(sorted(TARGET_SPECS))
        msg = f"Unsupported target {triple!r}. Supported targets: {supported}"
        raise VacpackError(msg)
    return spec
