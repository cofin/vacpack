"""Pure-Python Mach-O 64-bit ``__VACPACK``/``__payload`` injection and ad-hoc code signing."""

import hashlib
import math
import struct
import tempfile
from pathlib import Path
from typing import BinaryIO, Final, Optional, Union

from vacpack.exceptions import VacpackError

__all__ = (
    "MACHO_SECTION_NAME",
    "MACHO_SEGMENT_NAME",
    "MachOBinary",
    "build_adhoc_code_signature",
    "find_macho_payload_region",
    "inject_macho_payload",
    "is_macho64",
)

MACHO_SEGMENT_NAME: Final[str] = "__VACPACK"
MACHO_SECTION_NAME: Final[str] = "__payload"

_MH_MAGIC_64: Final[int] = 0xFEEDFACF
_MH_CIGAM_64: Final[int] = 0xCFFAEDFE
_FAT_MAGIC: Final[int] = 0xCAFEBABE
_FAT_CIGAM: Final[int] = 0xBEBAFECA
_FAT_MAGIC_64: Final[int] = 0xCAFEBABF
_FAT_CIGAM_64: Final[int] = 0xBFBAFECA
_FAT_HEADER_SIZE: Final[int] = 8
_FAT_ARCH_SIZE: Final[int] = 20
_FAT_ARCH_64_SIZE: Final[int] = 32
_FAT_MAX_ARCHS: Final[int] = 44
_CPU_TYPE_ARM64: Final[int] = 0x0100000C
_HEADER_SIZE_64: Final[int] = 32
_SEG_CMD_SIZE_64: Final[int] = 72
_SEC_SIZE_64: Final[int] = 80
_LINKEDIT_DATA_CMD_SIZE: Final[int] = 16
_SYMTAB_CMD_SIZE: Final[int] = 24
_DYLD_INFO_CMD_SIZE: Final[int] = 48
_DYSYMTAB_CMD_SIZE: Final[int] = 80
_MIN_LC_SIZE: Final[int] = 8
_MAGIC_SIZE: Final[int] = 4
_FILETYPE_PREFIX_SIZE: Final[int] = 16
_MH_EXECUTE: Final[int] = 2

_LC_SYMTAB: Final[int] = 0x02
_LC_DYSYMTAB: Final[int] = 0x0B
_LC_SEGMENT_64: Final[int] = 0x19
_LC_CODE_SIGNATURE: Final[int] = 0x1D
_LC_SEGMENT_SPLIT_INFO: Final[int] = 0x1E
_LC_DYLD_INFO: Final[int] = 0x22
_LC_DYLD_INFO_ONLY: Final[int] = 0x80000022
_LC_FUNCTION_STARTS: Final[int] = 0x26
_LC_DATA_IN_CODE: Final[int] = 0x29
_LC_DYLD_EXPORTS_TRIE: Final[int] = 0x80000033
_LC_DYLD_CHAINED_FIXUPS: Final[int] = 0x80000034

_LINKEDIT_DATA_CMDS: Final[frozenset[int]] = frozenset({
    _LC_SEGMENT_SPLIT_INFO,
    _LC_FUNCTION_STARTS,
    _LC_DATA_IN_CODE,
    _LC_DYLD_EXPORTS_TRIE,
    _LC_DYLD_CHAINED_FIXUPS,
})
_SHIFT_OFFSETS_BY_CMD: Final[dict[int, tuple[int, tuple[int, ...]]]] = {
    _LC_SYMTAB: (_SYMTAB_CMD_SIZE, (8, 16)),
    _LC_DYSYMTAB: (_DYSYMTAB_CMD_SIZE, (32, 40, 48, 56, 64, 72)),
    _LC_DYLD_INFO: (_DYLD_INFO_CMD_SIZE, (8, 16, 24, 32, 40)),
    _LC_DYLD_INFO_ONLY: (_DYLD_INFO_CMD_SIZE, (8, 16, 24, 32, 40)),
}

_CSMAGIC_EMBEDDED_SIGNATURE: Final[int] = 0xFADE0CC0
_CSMAGIC_CODEDIRECTORY: Final[int] = 0xFADE0C02
_CS_VERSION: Final[int] = 0x20400
_CS_ADHOC: Final[int] = 0x00000002
_CS_LINKER_SIGNED: Final[int] = 0x00020000
_CS_HASHTYPE_SHA256: Final[int] = 2
_CS_EXECSEG_MAIN_BINARY: Final[int] = 0x1
_SHA256_SIZE: Final[int] = 32
_DEFAULT_PAGE_SIZE: Final[int] = 4096
_ARM64_PAGE_SIZE: Final[int] = 0x4000
_X86_64_PAGE_SIZE: Final[int] = 0x1000
_SIG_ALIGN: Final[int] = 16


class MachOBinary:
    """Pure-Python Mach-O 64-bit segment injector, reader, and ad-hoc signer."""

    __slots__ = ()

    @staticmethod
    def _detect_endian(data: bytes) -> Optional[str]:
        if len(data) < _HEADER_SIZE_64:
            return None
        magic = struct.unpack_from(">I", data, 0)[0]
        if magic == _MH_MAGIC_64:
            return ">"
        if magic == _MH_CIGAM_64:
            return "<"
        return None

    @staticmethod
    def is_macho64(path: Path) -> bool:
        """Return ``True`` if ``path`` begins with a 64-bit Mach-O magic header."""
        if not path.is_file():
            return False
        with path.open("rb") as stream:
            prefix = stream.read(_MAGIC_SIZE)
        if len(prefix) < _MAGIC_SIZE:
            return False
        magic = struct.unpack_from(">I", prefix, 0)[0]
        return magic in {_MH_MAGIC_64, _MH_CIGAM_64}

    @staticmethod
    def _is_macho64_prefix(prefix: bytes, *, require_executable: bool) -> bool:
        if len(prefix) < _MAGIC_SIZE:
            return False
        magic = struct.unpack_from(">I", prefix, 0)[0]
        if magic not in {_MH_MAGIC_64, _MH_CIGAM_64}:
            return False
        if not require_executable:
            return True
        if len(prefix) < _FILETYPE_PREFIX_SIZE:
            return False
        endian = ">" if magic == _MH_MAGIC_64 else "<"
        filetype: int = struct.unpack_from(f"{endian}I", prefix, 12)[0]
        return filetype == _MH_EXECUTE

    @classmethod
    def _has_fat_macho64_entry(
        cls, stream: BinaryIO, header: bytes, magic: int, file_size: int, *, require_executable: bool = False
    ) -> bool:
        endian = ">" if magic in {_FAT_MAGIC, _FAT_MAGIC_64} else "<"
        nfat = struct.unpack_from(f"{endian}I", header, _MAGIC_SIZE)[0]
        is_fat64 = magic in {_FAT_MAGIC_64, _FAT_CIGAM_64}
        entry_size = _FAT_ARCH_64_SIZE if is_fat64 else _FAT_ARCH_SIZE
        if nfat == 0 or nfat > _FAT_MAX_ARCHS or file_size < _FAT_HEADER_SIZE + nfat * entry_size:
            return False
        table = stream.read(nfat * entry_size)
        off_fmt = f"{endian}Q" if is_fat64 else f"{endian}I"
        need = _FILETYPE_PREFIX_SIZE if require_executable else _MAGIC_SIZE
        for idx in range(nfat):
            entry_off = struct.unpack_from(off_fmt, table, idx * entry_size + _FAT_HEADER_SIZE)[0]
            if entry_off + need > file_size:
                continue
            stream.seek(entry_off)
            if cls._is_macho64_prefix(stream.read(need), require_executable=require_executable):
                return True
        return False

    @classmethod
    def _check_macho_or_fat(cls, path: Path, *, require_executable: bool) -> bool:
        if not path.is_file():
            return False
        file_size = path.stat().st_size
        with path.open("rb") as stream:
            header = stream.read(_FAT_HEADER_SIZE)
            if len(header) < _MAGIC_SIZE:
                return False
            magic = struct.unpack_from(">I", header, 0)[0]
            if magic in {_MH_MAGIC_64, _MH_CIGAM_64}:
                if not require_executable:
                    return True
                rest = stream.read(_FILETYPE_PREFIX_SIZE - len(header))
                return cls._is_macho64_prefix(header + rest, require_executable=True)
            if magic not in {_FAT_MAGIC, _FAT_CIGAM, _FAT_MAGIC_64, _FAT_CIGAM_64} or len(header) < _FAT_HEADER_SIZE:
                return False
            return cls._has_fat_macho64_entry(stream, header, magic, file_size, require_executable=require_executable)

    @classmethod
    def is_macho_or_fat(cls, path: Path) -> bool:
        """Return ``True`` if ``path`` begins with a 64-bit Mach-O or a fat binary with a 64-bit Mach-O entry."""
        return cls._check_macho_or_fat(path, require_executable=False)

    @classmethod
    def is_executable(cls, path: Path) -> bool:
        """Return ``True`` if ``path`` is a thin or fat 64-bit Mach-O executable (``MH_EXECUTE``)."""
        return cls._check_macho_or_fat(path, require_executable=True)

    @staticmethod
    def _find_section_in_segment(seg_bytes: bytes, endian: str) -> Optional[tuple[int, int]]:
        nsects = struct.unpack_from(f"{endian}I", seg_bytes, 64)[0]
        sec_pos = _SEG_CMD_SIZE_64
        for _ in range(nsects):
            if sec_pos + _SEC_SIZE_64 > len(seg_bytes):
                break
            if (
                MachOBinary._decode_cstr16(seg_bytes[sec_pos : sec_pos + 16]) == MACHO_SECTION_NAME
                and MachOBinary._decode_cstr16(seg_bytes[sec_pos + 16 : sec_pos + 32]) == MACHO_SEGMENT_NAME
            ):
                sec_size = struct.unpack_from(f"{endian}Q", seg_bytes, sec_pos + 40)[0]
                sec_off = struct.unpack_from(f"{endian}I", seg_bytes, sec_pos + 48)[0]
                return (int(sec_off), int(sec_size))
            sec_pos += _SEC_SIZE_64
        return None

    @classmethod
    def has_code_signature(cls, path: Path) -> bool:
        """Return ``True`` if ``path`` contains a non-empty ``LC_CODE_SIGNATURE`` load command."""
        loaded = cls._read_header_and_commands(path)
        if loaded is None:
            return False
        endian, ncmds, sizeofcmds, data = loaded
        for cmd_bytes in cls._parse_commands(data, endian, ncmds, sizeofcmds):
            cmd = struct.unpack_from(f"{endian}I", cmd_bytes, 0)[0]
            if cmd == _LC_CODE_SIGNATURE and len(cmd_bytes) >= _LINKEDIT_DATA_CMD_SIZE:
                _, datasize = struct.unpack_from(f"{endian}II", cmd_bytes, 8)
                return bool(datasize > 0)
        return False

    @classmethod
    def find_payload_region(cls, path: Path) -> Optional[tuple[int, int]]:
        """Return ``(offset, size)`` of ``(__VACPACK, __payload)`` or ``None`` if absent."""
        loaded = cls._read_header_and_commands(path)
        if loaded is None:
            return None
        endian, ncmds, sizeofcmds, data = loaded
        for cmd_bytes in cls._parse_commands(data, endian, ncmds, sizeofcmds):
            cmd = struct.unpack_from(f"{endian}I", cmd_bytes, 0)[0]
            if (
                cmd == _LC_SEGMENT_64
                and len(cmd_bytes) >= _SEG_CMD_SIZE_64
                and cls._decode_cstr16(bytes(cmd_bytes[8:24])) == MACHO_SEGMENT_NAME
            ):
                found = cls._find_section_in_segment(bytes(cmd_bytes), endian)
                if found is not None:
                    return found
        return None

    @staticmethod
    def _adhoc_signature_size(code_limit: int, identifier: str, page_size: int = _DEFAULT_PAGE_SIZE) -> int:
        ident_len = len(identifier.encode("utf-8")) + 1
        n_code_slots = (code_limit + page_size - 1) // page_size
        return 20 + 88 + ident_len + (n_code_slots * _SHA256_SIZE)

    @staticmethod
    def build_adhoc_signature(
        binary_bytes: Union[bytes, bytearray, memoryview],
        *,
        identifier: str,
        page_size: int = _DEFAULT_PAGE_SIZE,
        exec_seg_base: int = 0,
        exec_seg_limit: int = 0,
    ) -> bytes:
        """Build a big-endian Apple-format ad-hoc ``LC_CODE_SIGNATURE`` SuperBlob."""
        ident_bytes = identifier.encode("utf-8") + b"\x00"
        view = memoryview(binary_bytes)
        code_limit = len(view)
        n_code_slots = (code_limit + page_size - 1) // page_size
        page_shift = int(math.log2(page_size))

        cd_header_size = 88
        ident_offset = cd_header_size
        hash_offset = ident_offset + len(ident_bytes)
        hashes = bytearray()
        for page_idx in range(n_code_slots):
            start = page_idx * page_size
            chunk = view[start : min(start + page_size, code_limit)]
            hashes.extend(hashlib.sha256(chunk).digest())

        cd_length = hash_offset + len(hashes)
        cd_header = struct.pack(
            ">IIIIIIIIIBBBBIIIIQQQQ",
            _CSMAGIC_CODEDIRECTORY,
            cd_length,
            _CS_VERSION,
            _CS_ADHOC | _CS_LINKER_SIGNED,
            hash_offset,
            ident_offset,
            0,
            n_code_slots,
            code_limit,
            _SHA256_SIZE,
            _CS_HASHTYPE_SHA256,
            0,
            page_shift,
            0,
            0,
            0,
            0,
            0,
            exec_seg_base,
            exec_seg_limit,
            _CS_EXECSEG_MAIN_BINARY,
        )
        cd_blob = cd_header + ident_bytes + bytes(hashes)
        super_header_size = 20
        super_header = struct.pack(
            ">IIIII", _CSMAGIC_EMBEDDED_SIGNATURE, super_header_size + len(cd_blob), 1, 0, super_header_size
        )
        return super_header + cd_blob

    @staticmethod
    def _shift_load_command(cmd_bytes: bytearray, endian: str, linkedit_fileoff: int, shift: int) -> None:
        cmd = struct.unpack_from(f"{endian}I", cmd_bytes, 0)[0]
        if cmd in _LINKEDIT_DATA_CMDS and len(cmd_bytes) >= _LINKEDIT_DATA_CMD_SIZE:
            dataoff = struct.unpack_from(f"{endian}I", cmd_bytes, 8)[0]
            if dataoff >= linkedit_fileoff:
                struct.pack_into(f"{endian}I", cmd_bytes, 8, dataoff + shift)
            return
        spec = _SHIFT_OFFSETS_BY_CMD.get(cmd)
        if spec is None:
            return
        min_size, offsets = spec
        if len(cmd_bytes) < min_size:
            return
        for field_off in offsets:
            val = struct.unpack_from(f"{endian}I", cmd_bytes, field_off)[0]
            if val >= linkedit_fileoff:
                struct.pack_into(f"{endian}I", cmd_bytes, field_off, val + shift)

    @staticmethod
    def _parse_commands(data: bytes, endian: str, ncmds: int, sizeofcmds: int) -> list[bytearray]:
        commands: list[bytearray] = []
        pos = _HEADER_SIZE_64
        end = min(pos + sizeofcmds, len(data))
        for _ in range(ncmds):
            if pos + _MIN_LC_SIZE > end:
                break
            _, cmdsize = struct.unpack_from(f"{endian}II", data, pos)
            if cmdsize < _MIN_LC_SIZE or pos + cmdsize > end:
                break
            commands.append(bytearray(data[pos : pos + cmdsize]))
            pos += cmdsize
        return commands

    @staticmethod
    def _find_first_section_offset(commands: list[bytearray], endian: str, fallback: int) -> int:
        first_off = fallback
        for cmd_bytes in commands:
            cmd = struct.unpack_from(f"{endian}I", cmd_bytes, 0)[0]
            if cmd != _LC_SEGMENT_64 or len(cmd_bytes) < _SEG_CMD_SIZE_64:
                continue
            nsects = struct.unpack_from(f"{endian}I", cmd_bytes, 64)[0]
            sec_pos = _SEG_CMD_SIZE_64
            for _ in range(nsects):
                if sec_pos + _SEC_SIZE_64 > len(cmd_bytes):
                    break
                sec_off = struct.unpack_from(f"{endian}I", cmd_bytes, sec_pos + 48)[0]
                if 0 < sec_off < first_off:
                    first_off = sec_off
                sec_pos += _SEC_SIZE_64
        return first_off

    @classmethod
    def _build_vacpack_segment_cmd(
        cls, endian: str, vmaddr: int, fileoff: int, payload_len: int, aligned_len: int
    ) -> bytearray:
        seg_cmdsize = _SEG_CMD_SIZE_64 + _SEC_SIZE_64
        seg = struct.pack(
            f"{endian}II16sQQQQIIII",
            _LC_SEGMENT_64,
            seg_cmdsize,
            cls._encode_cstr16(MACHO_SEGMENT_NAME),
            vmaddr,
            aligned_len,
            fileoff,
            aligned_len,
            1,
            1,
            1,
            0,
        )
        sec = struct.pack(
            f"{endian}16s16sQQIIIIIIII",
            cls._encode_cstr16(MACHO_SECTION_NAME),
            cls._encode_cstr16(MACHO_SEGMENT_NAME),
            vmaddr,
            payload_len,
            fileoff,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
        )
        return bytearray(seg + sec)

    @staticmethod
    def _strip_existing_sig_and_locate_segments(
        commands: list[bytearray], endian: str, raw_len: int, launcher_path: Path
    ) -> tuple[list[bytearray], int, int, int, int]:
        trimmed_len = raw_len
        filtered: list[bytearray] = []
        linkedit_idx: Optional[int] = None
        text_fileoff = 0
        text_filesize = 0
        for cmd_bytes in commands:
            cmd = struct.unpack_from(f"{endian}I", cmd_bytes, 0)[0]
            if cmd == _LC_CODE_SIGNATURE and len(cmd_bytes) >= _LINKEDIT_DATA_CMD_SIZE:
                sig_off = struct.unpack_from(f"{endian}I", cmd_bytes, 8)[0]
                if 0 < sig_off < trimmed_len:
                    trimmed_len = sig_off
                continue
            if cmd == _LC_SEGMENT_64 and len(cmd_bytes) >= _SEG_CMD_SIZE_64:
                segname = MachOBinary._decode_cstr16(bytes(cmd_bytes[8:24]))
                if segname == MACHO_SEGMENT_NAME:
                    msg = f"Mach-O binary already contains a {MACHO_SEGMENT_NAME} segment: {launcher_path}"
                    raise VacpackError(msg)
                if segname == "__TEXT":
                    text_fileoff, text_filesize = struct.unpack_from(f"{endian}QQ", cmd_bytes, 40)
                if segname == "__LINKEDIT":
                    linkedit_idx = len(filtered)
            filtered.append(cmd_bytes)
        if linkedit_idx is None:
            msg = f"Mach-O launcher is missing required __LINKEDIT segment: {launcher_path}"
            raise VacpackError(msg)
        return filtered, linkedit_idx, trimmed_len, text_fileoff, text_filesize

    @staticmethod
    def _write_atomic(body: Union[bytes, bytearray, memoryview], output_path: Path) -> Path:
        out = output_path.resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=str(out.parent), prefix=f".{out.name}.", suffix=".tmp", delete=False
        ) as handle:
            tmp_path = Path(handle.name)
            try:
                handle.write(body)
            except BaseException:
                handle.close()
                tmp_path.unlink(missing_ok=True)
                raise
        try:
            tmp_path.chmod(0o755)
            tmp_path.replace(out)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
        return out

    @classmethod
    def inject_payload(
        cls, launcher_path: Path, payload_bytes: bytes, output_path: Path, *, identifier: str, adhoc_sign: bool = True
    ) -> Path:
        """Inject ``payload_bytes`` into ``__VACPACK``/``__payload`` before ``__LINKEDIT``."""
        raw = launcher_path.read_bytes()
        endian = cls._detect_endian(raw)
        if endian is None:
            msg = f"Launcher is not a 64-bit Mach-O binary: {launcher_path}"
            raise VacpackError(msg)

        magic_raw, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, reserved = struct.unpack_from(
            f"{endian}IIIIIIII", raw, 0
        )
        page_align = _ARM64_PAGE_SIZE if cputype == _CPU_TYPE_ARM64 else _X86_64_PAGE_SIZE
        commands = cls._parse_commands(raw, endian, ncmds, sizeofcmds)
        filtered, linkedit_idx, trimmed_len, text_fileoff, text_filesize = cls._strip_existing_sig_and_locate_segments(
            commands, endian, len(raw), launcher_path
        )

        le_vmaddr, le_vmsize, le_fileoff, _ = struct.unpack_from(f"{endian}QQQQ", filtered[linkedit_idx], 24)
        le_data = raw[le_fileoff:trimmed_len]
        vacpack_fileoff = cls._align_up(le_fileoff, page_align)
        pre_pad = vacpack_fileoff - le_fileoff
        vacpack_aligned_size = cls._align_up(len(payload_bytes), page_align)
        shift = pre_pad + vacpack_aligned_size
        vacpack_vmaddr = cls._align_up(le_vmaddr, page_align)

        for cmd_bytes in filtered:
            cls._shift_load_command(cmd_bytes, endian, le_fileoff, shift)

        vacpack_cmd = cls._build_vacpack_segment_cmd(
            endian, vacpack_vmaddr, vacpack_fileoff, len(payload_bytes), vacpack_aligned_size
        )
        new_commands = [*filtered[:linkedit_idx], vacpack_cmd, *filtered[linkedit_idx:]]
        new_linkedit_cmd = new_commands[linkedit_idx + 1]

        extra_sig_size = _LINKEDIT_DATA_CMD_SIZE if adhoc_sign else 0
        first_sec_off = cls._find_first_section_offset(filtered, endian, le_fileoff)
        needed_hdr = _HEADER_SIZE_64 + sum(len(c) for c in new_commands) + extra_sig_size
        if needed_hdr > first_sec_off:
            msg = f"Insufficient Mach-O header pad space in {launcher_path}: need {needed_hdr}, have {first_sec_off}"
            raise VacpackError(msg)

        body = bytearray(raw[:le_fileoff])
        body.extend(b"\x00" * pre_pad)
        body.extend(payload_bytes)
        body.extend(b"\x00" * (vacpack_aligned_size - len(payload_bytes)))
        body.extend(le_data)

        sig_pad = (cls._align_up(len(body), _SIG_ALIGN) - len(body)) if adhoc_sign else 0
        body.extend(b"\x00" * sig_pad)
        sig_off = len(body)
        sig_len = cls._adhoc_signature_size(sig_off, identifier) if adhoc_sign else 0
        new_le_filesize = len(le_data) + sig_pad + sig_len
        new_le_vmsize = max(le_vmsize, cls._align_up(new_le_filesize, page_align))
        struct.pack_into(f"{endian}QQ", new_linkedit_cmd, 24, vacpack_vmaddr + vacpack_aligned_size, new_le_vmsize)
        struct.pack_into(f"{endian}QQ", new_linkedit_cmd, 40, vacpack_fileoff + vacpack_aligned_size, new_le_filesize)
        if adhoc_sign:
            new_commands.append(
                bytearray(struct.pack(f"{endian}IIII", _LC_CODE_SIGNATURE, _LINKEDIT_DATA_CMD_SIZE, sig_off, sig_len))
            )

        cmd_table = b"".join(bytes(c) for c in new_commands)
        body[0:_HEADER_SIZE_64] = struct.pack(
            f"{endian}IIIIIIII",
            magic_raw,
            cputype,
            cpusubtype,
            filetype,
            len(new_commands),
            len(cmd_table),
            flags,
            reserved,
        )
        body[_HEADER_SIZE_64 : _HEADER_SIZE_64 + len(cmd_table)] = cmd_table
        if _HEADER_SIZE_64 + len(cmd_table) < _HEADER_SIZE_64 + sizeofcmds:
            body[_HEADER_SIZE_64 + len(cmd_table) : _HEADER_SIZE_64 + sizeofcmds] = b"\x00" * (
                sizeofcmds - len(cmd_table)
            )
        if adhoc_sign:
            body.extend(
                cls.build_adhoc_signature(
                    memoryview(body), identifier=identifier, exec_seg_base=text_fileoff, exec_seg_limit=text_filesize
                )
            )
        return cls._write_atomic(body, output_path)

    @classmethod
    def _read_header_and_commands(cls, path: Path) -> Optional[tuple[str, int, int, bytes]]:
        if not path.is_file():
            return None
        file_size = path.stat().st_size
        if file_size < _HEADER_SIZE_64:
            return None
        with path.open("rb") as stream:
            header = stream.read(_HEADER_SIZE_64)
            endian = cls._detect_endian(header)
            if endian is None:
                return None
            _, _, _, ncmds, sizeofcmds, _ = struct.unpack_from(f"{endian}IIIIII", header, 4)
            read_len = min(sizeofcmds, max(0, file_size - _HEADER_SIZE_64))
            cmd_data = stream.read(read_len)
        return endian, ncmds, sizeofcmds, header + cmd_data

    @staticmethod
    def _align_up(value: int, alignment: int) -> int:
        return (value + alignment - 1) & ~(alignment - 1)

    @staticmethod
    def _decode_cstr16(raw: bytes) -> str:
        return raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore")

    @staticmethod
    def _encode_cstr16(name: str) -> bytes:
        return name.encode("ascii")[:16].ljust(16, b"\x00")


def is_macho64(path: Path) -> bool:
    """Return ``True`` if ``path`` begins with a 64-bit Mach-O magic header."""
    return MachOBinary.is_macho64(path)


def find_macho_payload_region(path: Path) -> Optional[tuple[int, int]]:
    """Return ``(offset, size)`` of ``(__VACPACK, __payload)`` or ``None`` if absent."""
    return MachOBinary.find_payload_region(path)


def build_adhoc_code_signature(binary_bytes: bytes, *, identifier: str, page_size: int = _DEFAULT_PAGE_SIZE) -> bytes:
    """Build a big-endian Apple-format ad-hoc ``LC_CODE_SIGNATURE`` SuperBlob."""
    return MachOBinary.build_adhoc_signature(binary_bytes, identifier=identifier, page_size=page_size)


def inject_macho_payload(
    launcher_path: Path, payload_bytes: bytes, output_path: Path, *, identifier: str, adhoc_sign: bool = True
) -> Path:
    """Inject ``payload_bytes`` into ``__VACPACK``/``__payload`` before ``__LINKEDIT``."""
    return MachOBinary.inject_payload(
        launcher_path, payload_bytes, output_path, identifier=identifier, adhoc_sign=adhoc_sign
    )
