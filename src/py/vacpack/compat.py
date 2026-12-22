"""Pure-Python ELF64, Mach-O 64-bit/fat, and PE compatibility verification."""

import struct
from io import BufferedReader
from pathlib import Path
from typing import Final, Optional

from vacpack.elf import ElfInspector
from vacpack.exceptions import VacpackError
from vacpack.targets import TargetSpec

__all__ = ("CompatibilityChecker", "extract_macho_info", "extract_pe_machine", "verify_staged_compat")

_ELF_MACHINE_MAP: Final[dict[int, str]] = {0x3E: "x86_64", 0xB7: "aarch64"}
_PE_MACHINE_MAP: Final[dict[int, str]] = {0x8664: "x86_64", 0xAA64: "aarch64"}
_MACHO_CPU_MAP: Final[dict[int, str]] = {0x01000007: "x86_64", 0x0100000C: "aarch64"}

_MH_MAGIC_64: Final[int] = 0xFEEDFACF
_MH_CIGAM_64: Final[int] = 0xCFFAEDFE
_FAT_MAGIC: Final[int] = 0xCAFEBABE
_FAT_CIGAM: Final[int] = 0xBEBAFECA
_FAT_MAGIC_64: Final[int] = 0xCAFEBABF
_FAT_CIGAM_64: Final[int] = 0xBFBAFECA

_LC_LOAD_DYLIB: Final[int] = 0x0C
_LC_LOAD_WEAK_DYLIB: Final[int] = 0x80000018
_LC_REEXPORT_DYLIB: Final[int] = 0x8000001F
_LC_VERSION_MIN_MACOSX: Final[int] = 0x24
_LC_BUILD_VERSION: Final[int] = 0x32
_DYLIB_CMDS: Final[frozenset[int]] = frozenset({_LC_LOAD_DYLIB, _LC_LOAD_WEAK_DYLIB, _LC_REEXPORT_DYLIB})

_MACHO_HEADER_64_SIZE: Final[int] = 32
_MACHO_MAGIC_SIZE: Final[int] = 4
_MACHO_MIN_BYTES: Final[int] = 8
_LC_HDR_SIZE: Final[int] = 8
_LC_VER_MIN_SIZE: Final[int] = 16
_LC_BUILD_MIN_SIZE: Final[int] = 24
_PE_DOS_MIN_SIZE: Final[int] = 64
_PE_COFF_MIN_SIZE: Final[int] = 24
_HOST_LEAK_PREFIXES: Final[tuple[str, ...]] = ("/Users/", "/home/", "/opt/homebrew/", "/usr/local/Cellar/")
_PACKAGING_TEMPLATE_DIRS: Final[tuple[str, ...]] = ("/pip/_vendor/distlib/", "/distlib/", "/setuptools/")
_LAUNCHER_BUNDLE_DIR: Final[str] = "/vacpack/_launchers/"


class CompatibilityChecker:
    """Verify staged binaries match target OS, CPU architecture, ABI floor, and relocatability."""

    __slots__ = ()

    @staticmethod
    def _parse_load_commands(
        data: bytes, endian: str, pos: int, end: int, ncmds: int
    ) -> tuple[Optional[tuple[int, int]], list[str]]:
        min_macos: Optional[tuple[int, int]] = None
        dylibs: list[str] = []
        for _ in range(ncmds):
            if pos + _LC_HDR_SIZE > end:
                break
            cmd, cmdsize = struct.unpack_from(f"{endian}II", data, pos)
            if cmdsize < _LC_HDR_SIZE or pos + cmdsize > end:
                break
            if cmd == _LC_VERSION_MIN_MACOSX and cmdsize >= _LC_VER_MIN_SIZE:
                ver = struct.unpack_from(f"{endian}I", data, pos + _LC_HDR_SIZE)[0]
                min_macos = ((ver >> 16) & 0xFFFF, (ver >> 8) & 0xFF)
            elif cmd == _LC_BUILD_VERSION and cmdsize >= _LC_BUILD_MIN_SIZE:
                platform_id, minos = struct.unpack_from(f"{endian}II", data, pos + _LC_HDR_SIZE)
                if platform_id == 1:
                    min_macos = ((minos >> 16) & 0xFFFF, (minos >> 8) & 0xFF)
            elif cmd in _DYLIB_CMDS and cmdsize >= _LC_BUILD_MIN_SIZE:
                name_off = struct.unpack_from(f"{endian}I", data, pos + _LC_HDR_SIZE)[0]
                if _LC_HDR_SIZE <= name_off < cmdsize:
                    raw = data[pos + name_off : pos + cmdsize].split(b"\x00", 1)[0]
                    dylibs.append(raw.decode("utf-8", errors="ignore"))
            pos += cmdsize
        return min_macos, dylibs

    @classmethod
    def _read_macho_slice(
        cls, stream: BufferedReader, offset: int, file_size: int
    ) -> Optional[tuple[str, Optional[tuple[int, int]], list[str]]]:
        if offset < 0 or offset + _MACHO_HEADER_64_SIZE > file_size:
            return None
        stream.seek(offset)
        header = stream.read(_MACHO_HEADER_64_SIZE)
        if len(header) < _MACHO_HEADER_64_SIZE:
            return None
        magic = struct.unpack_from(">I", header, 0)[0]
        if magic == _MH_MAGIC_64:
            endian = ">"
        elif magic == _MH_CIGAM_64:
            endian = "<"
        else:
            return None
        cputype, _, _, ncmds, sizeofcmds, _ = struct.unpack_from(f"{endian}IIIIII", header, 4)
        arch = _MACHO_CPU_MAP.get(cputype)
        if arch is None:
            return None
        cmd_bytes = stream.read(min(sizeofcmds, max(0, file_size - offset - _MACHO_HEADER_64_SIZE)))
        min_macos, dylibs = cls._parse_load_commands(cmd_bytes, endian, 0, len(cmd_bytes), ncmds)
        return arch, min_macos, dylibs

    @classmethod
    def _inspect_macho_full(cls, path: Path) -> Optional[dict[str, tuple[Optional[tuple[int, int]], list[str]]]]:
        if not path.is_file():
            return None
        file_size = path.stat().st_size
        if file_size < _MACHO_MIN_BYTES:
            return None
        with path.open("rb") as stream:
            lead = stream.read(_MACHO_MIN_BYTES)
            if len(lead) < _MACHO_MIN_BYTES:
                return None
            magic = struct.unpack_from(">I", lead, 0)[0]
            if magic in {_MH_MAGIC_64, _MH_CIGAM_64}:
                parsed = cls._read_macho_slice(stream, 0, file_size)
                return None if parsed is None else {parsed[0]: (parsed[1], parsed[2])}
            if magic not in {_FAT_MAGIC, _FAT_CIGAM, _FAT_MAGIC_64, _FAT_CIGAM_64}:
                return None

            endian = ">" if magic in {_FAT_MAGIC, _FAT_MAGIC_64} else "<"
            is_fat64 = magic in {_FAT_MAGIC_64, _FAT_CIGAM_64}
            nfat = struct.unpack_from(f"{endian}I", lead, _MACHO_MAGIC_SIZE)[0]
            entry_size = 32 if is_fat64 else 20
            table = stream.read(min(nfat * entry_size, max(0, file_size - _MACHO_MIN_BYTES)))
            slices: dict[str, tuple[Optional[tuple[int, int]], list[str]]] = {}
            for idx in range(nfat):
                off = idx * entry_size
                if off + entry_size > len(table):
                    break
                fmt = f"{endian}Q" if is_fat64 else f"{endian}I"
                slice_off = struct.unpack_from(fmt, table, off + _MACHO_MIN_BYTES)[0]
                parsed = cls._read_macho_slice(stream, slice_off, file_size)
                if parsed is not None:
                    arch, slice_min, slice_dylibs = parsed
                    slices[arch] = (slice_min, slice_dylibs)
        return slices or None

    @classmethod
    def extract_macho_info(cls, path: Path) -> Optional[tuple[set[str], Optional[tuple[int, int]]]]:
        """Return ``(architectures, min_macos_version)`` for a Mach-O 64-bit or fat binary."""
        slices = cls._inspect_macho_full(path)
        if slices is None:
            return None
        mins = [min_ver for min_ver, _ in slices.values() if min_ver is not None]
        return set(slices), (min(mins) if mins else None)

    @staticmethod
    def extract_pe_machine(path: Path) -> Optional[str]:
        """Return ``'x86_64'`` or ``'aarch64'`` for a Windows PE binary, or ``None``."""
        with path.open("rb") as stream:
            dos = stream.read(_PE_DOS_MIN_SIZE)
            if len(dos) < _PE_DOS_MIN_SIZE or dos[:2] != b"MZ":
                return None
            pe_off = struct.unpack_from("<I", dos, 60)[0]
            stream.seek(pe_off)
            coff = stream.read(_PE_COFF_MIN_SIZE)
        if len(coff) < _PE_COFF_MIN_SIZE or coff[:4] != b"PE\x00\x00":
            return None
        machine = struct.unpack_from("<H", coff, 4)[0]
        return _PE_MACHINE_MAP.get(machine)

    @staticmethod
    def _check_linux_binary(
        path: Path, rel: str, target: TargetSpec, ceiling: Optional[tuple[int, int]], violations: list[str]
    ) -> bool:
        machine = ElfInspector.extract_machine(path)
        if machine is None:
            return False
        arch = _ELF_MACHINE_MAP.get(machine, f"0x{machine:x}")
        if arch != target.arch:
            violations.append(f"{rel}: ELF arch {arch} does not match target {target.arch}")
        if target.abi == "gnu":
            interp = ElfInspector.extract_interp(path)
            if interp and "musl" in interp:
                violations.append(f"{rel}: ELF interpreter {interp!r} is musl (expected glibc)")
            if ceiling is not None:
                required = ElfInspector.extract_glibc_versions(path)
                too_new = sorted(v for v in required if v > ceiling)
                if too_new:
                    req_str = ", ".join(f"{maj}.{minor}" for maj, minor in too_new)
                    violations.append(f"{rel}: requires GLIBC {req_str} (max {ceiling[0]}.{ceiling[1]})")
        elif target.abi == "musl":
            interp = ElfInspector.extract_interp(path)
            if interp and "musl" not in interp:
                violations.append(f"{rel}: ELF interpreter {interp!r} is not musl")
            glibc_syms = sorted(ElfInspector.extract_glibc_versions(path))
            if glibc_syms:
                req_str = ", ".join(f"{maj}.{minor}" for maj, minor in glibc_syms)
                violations.append(f"{rel}: requires GLIBC {req_str} (incompatible with musl)")
        violations.extend(
            f"{rel}: non-relocatable ELF RUNPATH/RPATH {runpath!r}"
            for runpath in ElfInspector.extract_runpaths(path)
            if any(runpath.startswith(prefix) for prefix in _HOST_LEAK_PREFIXES)
        )
        return True

    @classmethod
    def _check_darwin_binary(
        cls, path: Path, rel: str, target: TargetSpec, macos_floor: Optional[tuple[int, int]], violations: list[str]
    ) -> bool:
        slices = cls._inspect_macho_full(path)
        if slices is None:
            return False
        if target.arch not in slices:
            violations.append(f"{rel}: Mach-O arches {sorted(slices)} do not include target {target.arch}")
            return True
        min_macos, dylibs = slices[target.arch]
        if macos_floor is not None and min_macos is not None and min_macos > macos_floor:
            violations.append(
                f"{rel}: requires macOS {min_macos[0]}.{min_macos[1]} (target floor {macos_floor[0]}.{macos_floor[1]})"
            )
        violations.extend(
            f"{rel}: non-relocatable Mach-O dylib {dylib!r}"
            for dylib in dylibs
            if any(dylib.startswith(prefix) for prefix in _HOST_LEAK_PREFIXES)
        )
        return True

    @classmethod
    def _check_windows_binary(cls, path: Path, rel: str, target: TargetSpec, violations: list[str]) -> bool:
        pe_arch = cls.extract_pe_machine(path)
        if pe_arch is None:
            return False
        if pe_arch != target.arch:
            violations.append(f"{rel}: PE arch {pe_arch} does not match target {target.arch}")
        return True

    @classmethod
    def _check_file(
        cls, path: Path, rel: str, target: TargetSpec, ceiling: Optional[tuple[int, int]], violations: list[str]
    ) -> None:
        if target.os_name == "linux":
            if not cls._check_linux_binary(path, rel, target, ceiling, violations) and (
                cls.extract_macho_info(path) is not None or cls.extract_pe_machine(path) is not None
            ):
                violations.append(f"{rel}: non-ELF native binary staged for {target.target_triple}")
            return
        if target.os_name == "darwin":
            if not cls._check_darwin_binary(path, rel, target, ceiling, violations) and (
                ElfInspector.extract_machine(path) is not None or cls.extract_pe_machine(path) is not None
            ):
                violations.append(f"{rel}: non-Mach-O native binary staged for {target.target_triple}")
            return
        if not cls._check_windows_binary(path, rel, target, violations) and (
            ElfInspector.extract_machine(path) is not None or cls.extract_macho_info(path) is not None
        ):
            violations.append(f"{rel}: non-PE native binary staged for {target.target_triple}")

    @classmethod
    def verify_staged(
        cls,
        staging_dir: Path,
        target: TargetSpec,
        *,
        max_glibc: Optional[tuple[int, int]] = None,
        min_macos_version: Optional[tuple[int, int]] = None,
    ) -> list[str]:
        """Inspect all staged binaries under ``staging_dir`` against ``target`` compatibility rules."""
        if target.os_name == "darwin":
            ceiling = min_macos_version if min_macos_version is not None else target.min_macos_version
        else:
            ceiling = max_glibc if max_glibc is not None else target.max_glibc
        violations: list[str] = []
        for path in sorted(staging_dir.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            rel = path.relative_to(staging_dir).as_posix()
            prefixed_rel = f"/{rel}"
            if _LAUNCHER_BUNDLE_DIR in prefixed_rel:
                continue
            if rel.lower().endswith(".exe") and any(marker in prefixed_rel for marker in _PACKAGING_TEMPLATE_DIRS):
                continue
            cls._check_file(path, rel, target, ceiling, violations)

        if violations:
            details = "\n".join(violations)
            msg = f"Binary compatibility verification failed for {target.target_triple}:\n{details}"
            raise VacpackError(msg)
        return violations


def extract_macho_info(path: Path) -> Optional[tuple[set[str], Optional[tuple[int, int]]]]:
    """Return ``(architectures, min_macos_version)`` for a Mach-O 64-bit or fat binary."""
    return CompatibilityChecker.extract_macho_info(path)


def extract_pe_machine(path: Path) -> Optional[str]:
    """Return ``'x86_64'`` or ``'aarch64'`` for a Windows PE binary, or ``None``."""
    return CompatibilityChecker.extract_pe_machine(path)


def verify_staged_compat(
    staging_dir: Path,
    target: TargetSpec,
    *,
    max_glibc: Optional[tuple[int, int]] = None,
    min_macos_version: Optional[tuple[int, int]] = None,
) -> list[str]:
    """Inspect all staged binaries under ``staging_dir`` against ``target`` compatibility rules."""
    return CompatibilityChecker.verify_staged(
        staging_dir, target, max_glibc=max_glibc, min_macos_version=min_macos_version
    )
