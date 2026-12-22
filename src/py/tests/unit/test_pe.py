"""Unit tests for pure-Python PE32+ Authenticode DataDirectory[4] trailer parsing."""

import hashlib
import struct
from pathlib import Path

import pytest

from vacpack.exceptions import VacpackError, VacpackIntegrityError
from vacpack.pe import PEBinary, find_pe_trailer_end, is_pe64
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


def test_pe64_has_signature_and_strip_signature(tmp_path: Path) -> None:
    unsigned_bytes = _build_pe64_with_trailer(b"CODE")
    unsigned = tmp_path / "unsigned.exe"
    unsigned.write_bytes(unsigned_bytes)
    assert PEBinary.has_signature(unsigned) is False
    assert PEBinary.strip_signature(unsigned_bytes) == unsigned_bytes
    assert PEBinary.strip_signature(b"not-a-pe") == b"not-a-pe"

    signed_raw = bytearray(_build_pe64_with_trailer(b"CODE", cert_blob=b"PKCS7-CERT-BLOB!"))
    opt_start = 64 + 24
    struct.pack_into("<I", signed_raw, opt_start + 64, 0x12345678)
    signed = tmp_path / "signed.exe"
    signed.write_bytes(bytes(signed_raw))
    assert PEBinary.has_signature(signed) is True

    stripped_bytes = PEBinary.strip_signature(bytes(signed_raw))
    stripped = tmp_path / "stripped.exe"
    stripped.write_bytes(stripped_bytes)
    assert PEBinary.has_signature(stripped) is False
    assert len(stripped_bytes) == len(unsigned_bytes)
    assert struct.unpack_from("<I", stripped_bytes, opt_start + 64)[0] == 0
    assert struct.unpack_from("<II", stripped_bytes, opt_start + 112 + 4 * 8) == (0, 0)

    with pytest.raises(VacpackError, match="does not end at EOF"):
        PEBinary.strip_signature(bytes(signed_raw) + b"TRAILING")

    corrupt = _build_pe64_with_trailer(b"CODE", bad_cert_size=99999)
    with pytest.raises(VacpackIntegrityError, match="exceeds file bounds"):
        PEBinary.strip_signature(corrupt)

    truncated_opt = bytes(signed_raw[: opt_start + 160])
    truncated_file = tmp_path / "trunc-opt.exe"
    truncated_file.write_bytes(truncated_opt)
    assert PEBinary.has_signature(truncated_file) is True
    with pytest.raises(VacpackIntegrityError, match="exceeds file bounds"):
        PEBinary.strip_signature(truncated_opt)
