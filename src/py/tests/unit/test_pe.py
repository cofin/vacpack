"""Unit tests for pure-Python PE32+ Authenticode DataDirectory[4] trailer parsing."""

import hashlib
import struct
from pathlib import Path

import pytest

from vacpack.exceptions import VacpackIntegrityError
from vacpack.pe import find_pe_trailer_end, is_pe64
from vacpack.trailer import LaunchConfig, TrailerCodec, verify_onefile_trailer


def _build_pe64_with_trailer(
    trailer_block: bytes, *, pad_len: int = 0, cert_blob: bytes = b"", bad_cert_size: int = 0
) -> bytes:
    dos = bytearray(64)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 60, 64)
    opt_size = 240
    pe_hdr = bytearray(4 + 20 + opt_size)
    pe_hdr[0:4] = b"PE\x00\x00"
    struct.pack_into("<H", pe_hdr, 4, 0x8664)
    struct.pack_into("<H", pe_hdr, 20, opt_size)
    opt_start = 24
    struct.pack_into("<H", pe_hdr, opt_start, 0x20B)
    struct.pack_into("<I", pe_hdr, opt_start + 108, 16)

    cert_offset = len(dos) + len(pe_hdr) + len(trailer_block) + pad_len
    if cert_blob or bad_cert_size:
        sec_off = opt_start + 112 + 4 * 8
        struct.pack_into("<II", pe_hdr, sec_off, cert_offset, bad_cert_size or len(cert_blob))
    return bytes(dos) + bytes(pe_hdr) + trailer_block + (b"\x00" * pad_len) + cert_blob


def test_pe64_unsigned_and_authenticode_signed_padding_with_trailing_zero_digest(tmp_path: Path) -> None:
    payload = b"windows-onefile-payload"
    digest = bytearray(hashlib.sha256(payload).digest())
    cfg = LaunchConfig(app_name="demo", python_module="demo.cli", python_relpath="python/python.exe")

    unsigned = tmp_path / "unsigned.exe"
    real_block = payload + TrailerCodec.encode(len(payload), bytes(digest), cfg)
    unsigned.write_bytes(_build_pe64_with_trailer(real_block))
    assert is_pe64(unsigned) is True
    assert find_pe_trailer_end(unsigned) == unsigned.stat().st_size
    info = verify_onefile_trailer(unsigned)
    assert info.config.app_name == "demo"

    corrupt = tmp_path / "corrupt.exe"
    corrupt.write_bytes(_build_pe64_with_trailer(real_block, bad_cert_size=99999))
    with pytest.raises(VacpackIntegrityError, match="exceeds file bounds"):
        find_pe_trailer_end(corrupt)

    truncated = bytearray(_build_pe64_with_trailer(real_block))
    struct.pack_into("<H", truncated, 64 + 20, 1)
    malformed = tmp_path / "malformed.exe"
    malformed.write_bytes(bytes(truncated))
    assert is_pe64(malformed) is False


@pytest.mark.parametrize("pad_len", [0, 1, 3, 7])
def test_pe64_authenticode_padding_with_trailing_zero_digest(tmp_path: Path, pad_len: int) -> None:
    payload = b"windows-onefile-payload"
    digest = bytearray(hashlib.sha256(payload).digest())
    digest[-1] = 0x00
    cfg = LaunchConfig(app_name="demo", python_module="demo.cli", python_relpath="python/python.exe")
    zero_block = payload + TrailerCodec.encode(len(payload), bytes(digest), cfg)
    signed = tmp_path / f"signed_{pad_len}.exe"
    signed.write_bytes(_build_pe64_with_trailer(zero_block, pad_len=pad_len, cert_blob=b"PKCS7-FAKE-CERT"))
    expected_end = signed.stat().st_size - len(b"PKCS7-FAKE-CERT") - pad_len
    assert find_pe_trailer_end(signed) == expected_end
