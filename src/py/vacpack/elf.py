"""Pure-Python ELF64 GLIBC symbol version inspection for manylinux compatibility checks."""

import re
import struct
from pathlib import Path
from typing import Final, Optional

from vacpack.exceptions import VacpackError

__all__ = (
    "ElfInspector",
    "extract_elf_glibc_versions",
    "extract_elf_interp",
    "extract_elf_machine",
    "extract_elf_runpaths",
    "verify_elf_glibc_ceiling",
)

_ELF_MAGIC: Final[bytes] = b"\x7fELF"
_ELF_CLASS_64: Final[int] = 2
_ELF_DATA_LSB: Final[int] = 1
_ELF_DATA_MSB: Final[int] = 2
_ELF64_HEADER_SIZE: Final[int] = 64
_ELF64_PHDR_MIN_SIZE: Final[int] = 56
_ELF64_SHDR_MIN_SIZE: Final[int] = 64
_PT_INTERP: Final[int] = 3
_SHT_DYNAMIC: Final[int] = 6
_SHT_GNU_VERNEED: Final[int] = 0x6FFFFFFE
_DT_RPATH: Final[int] = 15
_DT_RUNPATH: Final[int] = 29
_GLIBC_VERSION_RE: Final[re.Pattern[str]] = re.compile(r"^GLIBC_(\d+)\.(\d+)(?:\.\d+)?$")


class ElfInspector:
    """Pure-Python ELF64 binary inspector for glibc symbol ceilings."""

    __slots__ = ()

    @staticmethod
    def _read_c_string(table: bytes, offset: int) -> str:
        if offset < 0 or offset >= len(table):
            return ""
        end = table.find(b"\x00", offset)
        raw = table[offset:] if end == -1 else table[offset:end]
        return raw.decode("ascii", errors="ignore")

    @staticmethod
    def _detect_endian(data: bytes) -> Optional[str]:
        if len(data) < _ELF64_HEADER_SIZE or data[:4] != _ELF_MAGIC or data[4] != _ELF_CLASS_64:
            return None
        if data[5] == _ELF_DATA_LSB:
            return "<"
        if data[5] == _ELF_DATA_MSB:
            return ">"
        return None

    @staticmethod
    def _parse_sections(data: bytes, endian: str) -> list[tuple[int, int, int, int, int]]:
        e_shoff: int = struct.unpack_from(f"{endian}Q", data, 40)[0]
        e_shentsize, e_shnum = struct.unpack_from(f"{endian}HH", data, 58)
        if e_shoff == 0 or e_shentsize < _ELF64_SHDR_MIN_SIZE or e_shnum == 0:
            return []
        sections: list[tuple[int, int, int, int, int]] = []
        for idx in range(e_shnum):
            off = e_shoff + idx * e_shentsize
            if off + _ELF64_SHDR_MIN_SIZE > len(data):
                break
            sh_type = struct.unpack_from(f"{endian}I", data, off + 4)[0]
            sh_offset, sh_size = struct.unpack_from(f"{endian}QQ", data, off + 24)
            sh_link, sh_info = struct.unpack_from(f"{endian}II", data, off + 40)
            sections.append((sh_type, sh_offset, sh_size, sh_link, sh_info))
        return sections

    @classmethod
    def _parse_verneed(
        cls, data: bytes, endian: str, sh_offset: int, sh_size: int, sh_info: int, strtab: bytes
    ) -> set[tuple[int, int]]:
        versions: set[tuple[int, int]] = set()
        vn_pos = sh_offset
        vn_end = min(sh_offset + sh_size, len(data))
        for _ in range(sh_info):
            if vn_pos + 16 > vn_end:
                break
            _, vn_cnt, _, vn_aux, vn_next = struct.unpack_from(f"{endian}HHIII", data, vn_pos)
            vna_pos = vn_pos + vn_aux
            for _ in range(vn_cnt):
                if vna_pos + 16 > vn_end:
                    break
                _, _, _, vna_name, vna_next = struct.unpack_from(f"{endian}IHHII", data, vna_pos)
                match = _GLIBC_VERSION_RE.match(cls._read_c_string(strtab, vna_name))
                if match:
                    versions.add((int(match.group(1)), int(match.group(2))))
                if vna_next == 0:
                    break
                vna_pos += vna_next
            if vn_next == 0:
                break
            vn_pos += vn_next
        return versions

    @classmethod
    def extract_machine(cls, path: Path) -> Optional[int]:
        """Return the ELF64 ``e_machine`` field (``0x3E`` x86_64, ``0xB7`` aarch64) or ``None``."""
        with path.open("rb") as stream:
            header = stream.read(_ELF64_HEADER_SIZE)
        endian = cls._detect_endian(header)
        if endian is None:
            return None
        return int(struct.unpack_from(f"{endian}H", header, 18)[0])

    @classmethod
    def extract_interp(cls, path: Path) -> Optional[str]:
        """Return the ELF64 ``PT_INTERP`` loader path (for example musl vs glibc) or ``None``."""
        data = path.read_bytes()
        endian = cls._detect_endian(data)
        if endian is None:
            return None
        e_phoff: int = struct.unpack_from(f"{endian}Q", data, 32)[0]
        e_phentsize, e_phnum = struct.unpack_from(f"{endian}HH", data, 54)
        if e_phoff == 0 or e_phentsize < _ELF64_PHDR_MIN_SIZE or e_phnum == 0:
            return None
        for idx in range(e_phnum):
            off = e_phoff + idx * e_phentsize
            if off + _ELF64_PHDR_MIN_SIZE > len(data):
                break
            p_type: int = struct.unpack_from(f"{endian}I", data, off)[0]
            if p_type != _PT_INTERP:
                continue
            p_offset: int = struct.unpack_from(f"{endian}Q", data, off + 8)[0]
            p_filesz: int = struct.unpack_from(f"{endian}Q", data, off + 32)[0]
            raw = data[p_offset : p_offset + p_filesz]
            return raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore")
        return None

    @classmethod
    def extract_runpaths(cls, path: Path) -> list[str]:
        """Return ``DT_RUNPATH`` and ``DT_RPATH`` entries from an ELF64 binary."""
        data = path.read_bytes()
        endian = cls._detect_endian(data)
        if endian is None:
            return []
        sections = cls._parse_sections(data, endian)
        runpaths: list[str] = []
        for sh_type, sh_offset, sh_size, sh_link, _ in sections:
            if sh_type != _SHT_DYNAMIC or sh_link >= len(sections):
                continue
            _, str_off, str_size, _, _ = sections[sh_link]
            strtab = data[str_off : str_off + str_size]
            pos = sh_offset
            end = min(sh_offset + sh_size, len(data))
            while pos + 16 <= end:
                d_tag, d_val = struct.unpack_from(f"{endian}qQ", data, pos)
                pos += 16
                if d_tag == 0:
                    break
                if d_tag in {_DT_RPATH, _DT_RUNPATH}:
                    value = cls._read_c_string(strtab, d_val)
                    if value:
                        runpaths.extend(part for part in value.split(":") if part)
        return runpaths

    @classmethod
    def extract_glibc_versions(cls, path: Path) -> set[tuple[int, int]]:
        """Return all ``GLIBC_(major, minor)`` symbol versions referenced by an ELF64 binary."""
        data = path.read_bytes()
        endian = cls._detect_endian(data)
        if endian is None:
            return set()

        sections = cls._parse_sections(data, endian)
        versions: set[tuple[int, int]] = set()
        for sh_type, sh_offset, sh_size, sh_link, sh_info in sections:
            if sh_type != _SHT_GNU_VERNEED or sh_link >= len(sections):
                continue
            _, str_off, str_size, _, _ = sections[sh_link]
            strtab = data[str_off : str_off + str_size]
            versions.update(cls._parse_verneed(data, endian, sh_offset, sh_size, sh_info, strtab))
        return versions

    @classmethod
    def verify_glibc_ceiling(cls, root_dir: Path, max_glibc: tuple[int, int]) -> list[str]:
        """Scan ELF64 files under ``root_dir`` and fail if any exceeds ``max_glibc``."""
        violations: list[str] = []
        for path in sorted(root_dir.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            required = cls.extract_glibc_versions(path)
            too_new = sorted(v for v in required if v > max_glibc)
            if too_new:
                rel = path.relative_to(root_dir)
                req_str = ", ".join(f"{maj}.{minor}" for maj, minor in too_new)
                violations.append(f"{rel}: requires GLIBC {req_str} (max {max_glibc[0]}.{max_glibc[1]})")
        if violations:
            details = "\n".join(violations)
            msg = f"ELF glibc ceiling exceeded:\n{details}"
            raise VacpackError(msg)
        return violations


def extract_elf_machine(path: Path) -> Optional[int]:
    """Return the ELF64 ``e_machine`` field or ``None`` for non-ELF64 files."""
    return ElfInspector.extract_machine(path)


def extract_elf_interp(path: Path) -> Optional[str]:
    """Return the ELF64 ``PT_INTERP`` loader path or ``None``."""
    return ElfInspector.extract_interp(path)


def extract_elf_runpaths(path: Path) -> list[str]:
    """Return ``DT_RUNPATH`` and ``DT_RPATH`` entries from an ELF64 binary."""
    return ElfInspector.extract_runpaths(path)


def extract_elf_glibc_versions(path: Path) -> set[tuple[int, int]]:
    """Return all ``GLIBC_(major, minor)`` symbol versions referenced by an ELF64 binary."""
    return ElfInspector.extract_glibc_versions(path)


def verify_elf_glibc_ceiling(root_dir: Path, max_glibc: tuple[int, int]) -> list[str]:
    """Scan ELF64 files under ``root_dir`` and fail if any exceeds ``max_glibc``."""
    return ElfInspector.verify_glibc_ceiling(root_dir, max_glibc)
