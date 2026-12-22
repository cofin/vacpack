"""Pure-Python Windows PE32+ Authenticode ``DataDirectory[4]`` trailer boundary parser."""

import struct
from io import BufferedReader
from pathlib import Path
from typing import Final, Optional

from vacpack.exceptions import VacpackError, VacpackIntegrityError

__all__ = ("PEBinary", "find_pe_trailer_end", "is_pe64")

_PE_DOS_SIZE: Final[int] = 64
_PE_COFF_SIZE: Final[int] = 24
_PE_OPT_MAGIC_SIZE: Final[int] = 2
_PE32_PLUS_MAGIC: Final[int] = 0x20B
_SECURITY_DIR_INDEX: Final[int] = 4
_OPT_CHECKSUM_OFFSET: Final[int] = 64
_OPT_NUM_RVA_OFFSET: Final[int] = 108
_OPT_DATA_DIR_OFFSET: Final[int] = 112
_TRAILER_MAGIC: Final[bytes] = b"VACPCK01"
_TRAILER_SIZE: Final[int] = 48
_MAX_CERT_PAD: Final[int] = 7


class PEBinary:
    """Inspect Windows PE32+ binaries and locate Authenticode-safe ``VACPCK01`` trailer bounds."""

    __slots__ = ()

    @staticmethod
    def _read_security_dir(stream: BufferedReader, file_size: int) -> Optional[tuple[int, int]]:
        dos = stream.read(_PE_DOS_SIZE)
        if len(dos) < _PE_DOS_SIZE or dos[:2] != b"MZ":
            return None
        pe_off = struct.unpack_from("<I", dos, 60)[0]
        if pe_off + _PE_COFF_SIZE > file_size:
            return None
        stream.seek(pe_off)
        coff = stream.read(_PE_COFF_SIZE)
        if len(coff) < _PE_COFF_SIZE or coff[:4] != b"PE\x00\x00":
            return None
        opt_size = struct.unpack_from("<H", coff, 20)[0]
        opt = stream.read(opt_size)
        if len(opt) < _PE_OPT_MAGIC_SIZE or struct.unpack_from("<H", opt, 0)[0] != _PE32_PLUS_MAGIC:
            return None
        min_opt = _OPT_DATA_DIR_OFFSET + (_SECURITY_DIR_INDEX + 1) * 8
        if len(opt) < min_opt or struct.unpack_from("<I", opt, _OPT_NUM_RVA_OFFSET)[0] <= _SECURITY_DIR_INDEX:
            return (0, 0)
        sec_off = _OPT_DATA_DIR_OFFSET + _SECURITY_DIR_INDEX * 8
        cert_offset, cert_size = struct.unpack_from("<II", opt, sec_off)
        return (int(cert_offset), int(cert_size))

    @staticmethod
    def _probe_cert_padding(stream: BufferedReader, cert_offset: int) -> int:
        for pad in range(_MAX_CERT_PAD + 1):
            if cert_offset < pad + _TRAILER_SIZE:
                break
            candidate_end = cert_offset - pad
            if pad > 0:
                stream.seek(candidate_end)
                if any(b != 0 for b in stream.read(pad)):
                    continue
            stream.seek(candidate_end - _TRAILER_SIZE)
            if stream.read(len(_TRAILER_MAGIC)) == _TRAILER_MAGIC:
                return candidate_end
        return cert_offset

    @classmethod
    def is_pe64(cls, path: Path) -> bool:
        """Return ``True`` if ``path`` is a valid Windows PE32+ (64-bit) executable."""
        if not path.is_file():
            return False
        file_size = path.stat().st_size
        with path.open("rb") as stream:
            return cls._read_security_dir(stream, file_size) is not None

    @classmethod
    def has_signature(cls, path: Path) -> bool:
        """Return ``True`` if ``path`` is a PE32+ binary with a non-empty Authenticode certificate table."""
        if not path.is_file():
            return False
        file_size = path.stat().st_size
        with path.open("rb") as stream:
            sec_dir = cls._read_security_dir(stream, file_size)
        return sec_dir is not None and sec_dir[0] != 0 and sec_dir[1] != 0

    @staticmethod
    def _min_cert_offset(data: bytes, pe_off: int, opt_end: int) -> int:
        section_size = 40
        num_sections = int(struct.unpack_from("<H", data, pe_off + 6)[0])
        table_end = opt_end + num_sections * section_size
        if table_end > len(data):
            msg = "PE Authenticode directory exceeds file bounds"
            raise VacpackIntegrityError(msg)
        floor = table_end
        for idx in range(num_sections):
            hdr_off = opt_end + idx * section_size
            raw_size, raw_ptr = struct.unpack_from("<II", data, hdr_off + 16)
            if raw_size > 0:
                floor = max(floor, int(raw_ptr) + int(raw_size))
        return floor

    @classmethod
    def strip_signature(cls, data: bytes) -> bytes:
        """Remove a trailing PE32+ Authenticode certificate table and zero its header fields."""
        file_size = len(data)
        if file_size < _PE_DOS_SIZE or data[:2] != b"MZ":
            return data
        pe_off = struct.unpack_from("<I", data, 60)[0]
        if pe_off + _PE_COFF_SIZE > file_size or data[pe_off : pe_off + 4] != b"PE\x00\x00":
            return data
        opt_size = struct.unpack_from("<H", data, pe_off + 20)[0]
        opt_start = pe_off + _PE_COFF_SIZE
        min_opt = _OPT_DATA_DIR_OFFSET + (_SECURITY_DIR_INDEX + 1) * 8
        if (
            opt_size < min_opt
            or opt_start + min_opt > file_size
            or struct.unpack_from("<H", data, opt_start)[0] != _PE32_PLUS_MAGIC
            or struct.unpack_from("<I", data, opt_start + _OPT_NUM_RVA_OFFSET)[0] <= _SECURITY_DIR_INDEX
        ):
            return data
        sec_off = opt_start + _OPT_DATA_DIR_OFFSET + _SECURITY_DIR_INDEX * 8
        cert_offset, cert_size = struct.unpack_from("<II", data, sec_off)
        if cert_offset == 0 or cert_size == 0:
            return data
        min_cert = cls._min_cert_offset(data, pe_off, opt_start + opt_size)
        if cert_offset < min_cert or cert_offset > file_size or cert_size > file_size - cert_offset:
            msg = "PE Authenticode directory exceeds file bounds"
            raise VacpackIntegrityError(msg)
        if cert_offset + cert_size != file_size:
            msg = "Cannot strip PE Authenticode certificate table that does not end at EOF."
            raise VacpackError(msg)
        stripped = bytearray(data[:cert_offset])
        struct.pack_into("<I", stripped, opt_start + _OPT_CHECKSUM_OFFSET, 0)
        struct.pack_into("<II", stripped, sec_off, 0, 0)
        return bytes(stripped)

    @classmethod
    def find_trailer_end(cls, path: Path) -> Optional[int]:
        """Return the end offset of the ``VACPCK01`` trailer region for a PE32+ file, or ``None`` if not PE64."""
        if not path.is_file():
            return None
        file_size = path.stat().st_size
        with path.open("rb") as stream:
            sec_dir = cls._read_security_dir(stream, file_size)
            if sec_dir is None:
                return None
            cert_offset, cert_size = sec_dir
            if cert_offset == 0 or cert_size == 0:
                return file_size
            if cert_offset > file_size or cert_size > file_size - cert_offset:
                msg = f"PE Authenticode directory exceeds file bounds in {path}"
                raise VacpackIntegrityError(msg)
            return cls._probe_cert_padding(stream, cert_offset)


def is_pe64(path: Path) -> bool:
    """Return ``True`` if ``path`` is a valid Windows PE32+ (64-bit) executable."""
    return PEBinary.is_pe64(path)


def find_pe_trailer_end(path: Path) -> Optional[int]:
    """Return the end offset of the ``VACPCK01`` trailer region for a PE32+ file, or ``None`` if not PE64."""
    return PEBinary.find_trailer_end(path)
