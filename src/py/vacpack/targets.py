"""Target triples and pinned runtime artifact metadata for vacpack."""

import platform as host_platform
from dataclasses import dataclass
from typing import Final, Literal, Optional, Union

from vacpack.exceptions import VacpackError

__all__ = (
    "PBS_CPYTHON_VERSION",
    "PBS_RELEASE_TAG",
    "PYTHON_MINOR",
    "TARGET_ALIASES",
    "TARGET_SPECS",
    "UNIVERSAL_DARWIN_ALIASES",
    "UNIVERSAL_DARWIN_SLICES",
    "UNIVERSAL_DARWIN_TRIPLE",
    "ArtifactPin",
    "TargetSpec",
    "guess_target",
    "resolve_target",
)

PYTHON_MINOR: Final[str] = "3.13"
PBS_CPYTHON_VERSION: Final[str] = "3.13.15"
PBS_RELEASE_TAG: Final[str] = "20260807"
_MINOR_PARTS: Final[int] = 2
_SHORT_TARGET_NAMES: Final[tuple[str, ...]] = (
    "linux-x64",
    "linux-arm64",
    "linux-x64-musl",
    "linux-arm64-musl",
    "macos-x64",
    "macos-arm64",
    "windows-x64",
    "windows-arm64",
)
UNIVERSAL_DARWIN_TRIPLE: Final[str] = "universal-apple-darwin"
UNIVERSAL_DARWIN_ALIASES: Final[frozenset[str]] = frozenset({
    "darwin-universal",
    "macos-universal",
    "universal-apple-darwin",
    "universal2-apple-darwin",
})
UNIVERSAL_DARWIN_SLICES: Final[tuple[str, ...]] = ("aarch64-apple-darwin", "x86_64-apple-darwin")
_PBS_BASE_URL: Final[str] = f"https://github.com/astral-sh/python-build-standalone/releases/download/{PBS_RELEASE_TAG}"

TargetOS = Literal["linux", "darwin", "windows"]
TargetArch = Literal["x86_64", "aarch64", "universal"]
TargetABI = Literal["gnu", "musl", "apple", "msvc"]
GoArch = Literal["amd64", "arm64", "universal"]


def _pbs_pin(triple: str, sha256: str) -> "ArtifactPin":
    filename = f"cpython-{PBS_CPYTHON_VERSION}+{PBS_RELEASE_TAG}-{triple}-install_only_stripped.tar.gz"
    url = f"{_PBS_BASE_URL}/cpython-{PBS_CPYTHON_VERSION}%2B{PBS_RELEASE_TAG}-{triple}-install_only_stripped.tar.gz"
    return ArtifactPin(url=url, sha256=sha256, filename=filename)


@dataclass(frozen=True)
class ArtifactPin:
    """Pinned HTTPS artifact URL, cache filename, and lowercase 64-hex SHA-256 digest."""

    __slots__ = ("filename", "sha256", "url")

    url: str
    sha256: str
    filename: str


@dataclass(frozen=True)
class TargetSpec:
    """Platform packaging metadata linking target triples, uv, launchers, and python-build-standalone."""

    __slots__ = (
        "abi",
        "arch",
        "exe_suffix",
        "go_arch",
        "go_os",
        "max_glibc",
        "min_macos_version",
        "os_name",
        "pbs_pin",
        "python_relpath",
        "site_packages_relpath",
        "target_triple",
        "uv_platform",
    )

    target_triple: str
    os_name: TargetOS
    arch: TargetArch
    abi: TargetABI
    uv_platform: str
    go_os: TargetOS
    go_arch: GoArch
    exe_suffix: str
    python_relpath: str
    max_glibc: Optional[tuple[int, int]]
    min_macos_version: Optional[tuple[int, int]]
    site_packages_relpath: str
    pbs_pin: ArtifactPin

    @property
    def launcher_filename(self) -> str:
        """Return the bundled native launcher filename for this target."""
        return f"vacpack-launcher-{self.go_os}-{self.go_arch}{self.exe_suffix}"

    def site_packages_relpath_for(self, python_version: str) -> str:
        """Return the relative ``site-packages`` path for ``python_version`` on this target.

        Args:
            python_version: Python major.minor version string (for example ``"3.13"`` or ``"3.14t"``).

        Returns:
            POSIX-style relative path to ``site-packages`` within the bundle root.
        """
        if self.os_name == "windows":
            return "python/Lib/site-packages"
        cleaned = python_version.strip()
        freethreaded = cleaned.endswith("t")
        base = cleaned[:-1] if freethreaded else cleaned
        parts = base.split(".")
        minor = ".".join(parts[:_MINOR_PARTS]) if len(parts) >= _MINOR_PARTS else base
        suffix = "t" if freethreaded else ""
        return f"python/lib/python{minor}{suffix}/site-packages"

    @classmethod
    def detect_host(cls) -> str:
        """Return the canonical target triple matching the active host OS and CPU architecture."""
        system_name = host_platform.system().lower()
        machine_name = host_platform.machine().lower()
        if machine_name in {"x86_64", "amd64", "x64"}:
            arch = "x86_64"
        elif machine_name in {"aarch64", "arm64"}:
            arch = "aarch64"
        else:
            msg = f"Unsupported host architecture: {machine_name}"
            raise VacpackError(msg)

        if system_name == "linux":
            candidate = f"{arch}-unknown-linux-gnu"
        elif system_name == "darwin":
            candidate = f"{arch}-apple-darwin"
        elif system_name == "windows":
            candidate = f"{arch}-pc-windows-msvc"
        else:
            msg = f"Unsupported host platform: {system_name} ({machine_name})"
            raise VacpackError(msg)

        return candidate

    @staticmethod
    def is_universal_darwin(target: Optional[Union[str, "TargetSpec"]]) -> bool:
        """Return ``True`` if ``target`` denotes a macOS universal (FAT Mach-O) target."""
        if isinstance(target, TargetSpec):
            return target.target_triple == UNIVERSAL_DARWIN_TRIPLE
        if not isinstance(target, str):
            return False
        return target.strip().lower() in UNIVERSAL_DARWIN_ALIASES

    @classmethod
    def universal_darwin(cls) -> "TargetSpec":
        """Return the ``TargetSpec`` describing a combined macOS universal executable."""
        arm64 = TARGET_SPECS["aarch64-apple-darwin"]
        return cls(
            target_triple=UNIVERSAL_DARWIN_TRIPLE,
            os_name="darwin",
            arch="universal",
            abi="apple",
            uv_platform="universal-apple-darwin",
            go_os="darwin",
            go_arch="universal",
            exe_suffix="",
            python_relpath=arm64.python_relpath,
            max_glibc=None,
            min_macos_version=arm64.min_macos_version,
            site_packages_relpath=arm64.site_packages_relpath,
            pbs_pin=ArtifactPin(url="", sha256="", filename=""),
        )

    @classmethod
    def resolve(cls, target: Optional[str] = None) -> "TargetSpec":
        """Resolve a target triple, friendly alias, or host default into a ``TargetSpec``."""
        cleaned = target.strip().lower() if target else ""
        if not cleaned or cleaned in {"host", "native"}:
            triple = cls.detect_host()
        else:
            triple = TARGET_ALIASES.get(cleaned, target.strip() if target else "")
        spec = TARGET_SPECS.get(triple)
        if spec is None:
            supported = ", ".join(_SHORT_TARGET_NAMES)
            msg = f"Unsupported target {target!r}. Supported targets: {supported} (full target triples also work)."
            raise VacpackError(msg)
        return spec


TARGET_SPECS: Final[dict[str, TargetSpec]] = {
    "x86_64-unknown-linux-gnu": TargetSpec(
        target_triple="x86_64-unknown-linux-gnu",
        os_name="linux",
        arch="x86_64",
        abi="gnu",
        uv_platform="x86_64-manylinux_2_28",
        go_os="linux",
        go_arch="amd64",
        exe_suffix="",
        python_relpath="python/bin/python3",
        max_glibc=(2, 28),
        min_macos_version=None,
        site_packages_relpath=f"python/lib/python{PYTHON_MINOR}/site-packages",
        pbs_pin=_pbs_pin(
            "x86_64-unknown-linux-gnu", "faae10a9faa9bec06da009ac69326cc1d9691dc138fec6a1b69159dff1781f35"
        ),
    ),
    "aarch64-unknown-linux-gnu": TargetSpec(
        target_triple="aarch64-unknown-linux-gnu",
        os_name="linux",
        arch="aarch64",
        abi="gnu",
        uv_platform="aarch64-manylinux_2_28",
        go_os="linux",
        go_arch="arm64",
        exe_suffix="",
        python_relpath="python/bin/python3",
        max_glibc=(2, 28),
        min_macos_version=None,
        site_packages_relpath=f"python/lib/python{PYTHON_MINOR}/site-packages",
        pbs_pin=_pbs_pin(
            "aarch64-unknown-linux-gnu", "1dfc9565c26f8892a33202b5966bdf9ff45c56a57b06e8fa65fecf05030afe5b"
        ),
    ),
    "x86_64-unknown-linux-musl": TargetSpec(
        target_triple="x86_64-unknown-linux-musl",
        os_name="linux",
        arch="x86_64",
        abi="musl",
        uv_platform="x86_64-unknown-linux-musl",
        go_os="linux",
        go_arch="amd64",
        exe_suffix="",
        python_relpath="python/bin/python3",
        max_glibc=None,
        min_macos_version=None,
        site_packages_relpath=f"python/lib/python{PYTHON_MINOR}/site-packages",
        pbs_pin=_pbs_pin(
            "x86_64-unknown-linux-musl", "00613f7203052c2605f0a8f8f837d5858771f663bdadf3c17d51f40aabf280f3"
        ),
    ),
    "aarch64-unknown-linux-musl": TargetSpec(
        target_triple="aarch64-unknown-linux-musl",
        os_name="linux",
        arch="aarch64",
        abi="musl",
        uv_platform="aarch64-unknown-linux-musl",
        go_os="linux",
        go_arch="arm64",
        exe_suffix="",
        python_relpath="python/bin/python3",
        max_glibc=None,
        min_macos_version=None,
        site_packages_relpath=f"python/lib/python{PYTHON_MINOR}/site-packages",
        pbs_pin=_pbs_pin(
            "aarch64-unknown-linux-musl", "05e5f536da0990e707545631b2b871e2a590d773771fbab24f663d72d43f9e6e"
        ),
    ),
    "x86_64-apple-darwin": TargetSpec(
        target_triple="x86_64-apple-darwin",
        os_name="darwin",
        arch="x86_64",
        abi="apple",
        uv_platform="x86_64-apple-darwin",
        go_os="darwin",
        go_arch="amd64",
        exe_suffix="",
        python_relpath="python/bin/python3",
        max_glibc=None,
        min_macos_version=(13, 0),
        site_packages_relpath=f"python/lib/python{PYTHON_MINOR}/site-packages",
        pbs_pin=_pbs_pin("x86_64-apple-darwin", "187eed2282e9c3a5b6b14953d564ee25a9f35cf2c209c9fa292186ee48b0e4a1"),
    ),
    "aarch64-apple-darwin": TargetSpec(
        target_triple="aarch64-apple-darwin",
        os_name="darwin",
        arch="aarch64",
        abi="apple",
        uv_platform="aarch64-apple-darwin",
        go_os="darwin",
        go_arch="arm64",
        exe_suffix="",
        python_relpath="python/bin/python3",
        max_glibc=None,
        min_macos_version=(13, 0),
        site_packages_relpath=f"python/lib/python{PYTHON_MINOR}/site-packages",
        pbs_pin=_pbs_pin("aarch64-apple-darwin", "dbadb0ffe46f8bace50daaf8a0c5fc6903c003690776da9eb5269e33c856bb53"),
    ),
    "x86_64-pc-windows-msvc": TargetSpec(
        target_triple="x86_64-pc-windows-msvc",
        os_name="windows",
        arch="x86_64",
        abi="msvc",
        uv_platform="x86_64-pc-windows-msvc",
        go_os="windows",
        go_arch="amd64",
        exe_suffix=".exe",
        python_relpath="python/python.exe",
        max_glibc=None,
        min_macos_version=None,
        site_packages_relpath="python/Lib/site-packages",
        pbs_pin=_pbs_pin("x86_64-pc-windows-msvc", "44bf9ae71f4b45e3ba3104ae331c6eff3f7002593c26fd12453eb9310c4f259a"),
    ),
    "aarch64-pc-windows-msvc": TargetSpec(
        target_triple="aarch64-pc-windows-msvc",
        os_name="windows",
        arch="aarch64",
        abi="msvc",
        uv_platform="aarch64-pc-windows-msvc",
        go_os="windows",
        go_arch="arm64",
        exe_suffix=".exe",
        python_relpath="python/python.exe",
        max_glibc=None,
        min_macos_version=None,
        site_packages_relpath="python/Lib/site-packages",
        pbs_pin=_pbs_pin("aarch64-pc-windows-msvc", "aa90bcd4eccbec2753cd6e134d7a0477b23f2f972d83c7894e507bbc874c4fef"),
    ),
}

TARGET_ALIASES: Final[dict[str, str]] = {
    "linux-x86_64": "x86_64-unknown-linux-gnu",
    "linux-x64": "x86_64-unknown-linux-gnu",
    "linux-amd64": "x86_64-unknown-linux-gnu",
    "linux-aarch64": "aarch64-unknown-linux-gnu",
    "linux-arm64": "aarch64-unknown-linux-gnu",
    "linux-x86_64-musl": "x86_64-unknown-linux-musl",
    "linux-x64-musl": "x86_64-unknown-linux-musl",
    "linux-amd64-musl": "x86_64-unknown-linux-musl",
    "linux-aarch64-musl": "aarch64-unknown-linux-musl",
    "linux-arm64-musl": "aarch64-unknown-linux-musl",
    "darwin-x86_64": "x86_64-apple-darwin",
    "darwin-x64": "x86_64-apple-darwin",
    "darwin-amd64": "x86_64-apple-darwin",
    "macos-x86_64": "x86_64-apple-darwin",
    "macos-x64": "x86_64-apple-darwin",
    "macos-amd64": "x86_64-apple-darwin",
    "darwin-aarch64": "aarch64-apple-darwin",
    "darwin-arm64": "aarch64-apple-darwin",
    "macos-aarch64": "aarch64-apple-darwin",
    "macos-arm64": "aarch64-apple-darwin",
    "windows-x86_64": "x86_64-pc-windows-msvc",
    "windows-x64": "x86_64-pc-windows-msvc",
    "windows-amd64": "x86_64-pc-windows-msvc",
    "windows-aarch64": "aarch64-pc-windows-msvc",
    "windows-arm64": "aarch64-pc-windows-msvc",
}


def guess_target() -> str:
    """Return the canonical target triple matching the active host OS and CPU architecture."""
    return TargetSpec.detect_host()


def resolve_target(target: Optional[str] = None) -> TargetSpec:
    """Resolve a target triple, friendly alias, or host default into a ``TargetSpec``."""
    return TargetSpec.resolve(target)
