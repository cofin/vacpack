"""Unit tests for pure-Python Mach-O __VACPACK injection and ad-hoc signing."""

import hashlib
import struct
from pathlib import Path

import pytest

from vacpack.exceptions import VacpackError, VacpackIntegrityError
from vacpack.macho import (
    MACHO_SECTION_NAME,
    MACHO_SEGMENT_NAME,
    MachOBinary,
    build_adhoc_code_signature,
    create_fat_macho,
    find_macho_payload_region,
    inject_macho_payload,
    is_fat_macho,
    is_macho64,
)


def _build_minimal_macho64_launcher(cputype: int = 0x0100000C, *, header_pad: int = 512) -> bytes:
    page_align = 0x4000 if cputype == 0x0100000C else 0x1000
    text_sec_off = 32 + 72 + 80 + 72 + 24 + header_pad
    text_filesize = page_align
    linkedit_fileoff = page_align
    linkedit_bytes = b"SYMTAB-AND-LINKEDIT-DATA" + b"\x00" * 40
    sig_offset = linkedit_fileoff + len(linkedit_bytes)
    stale_sig = b"STALE-SIG-BYTES!"

    text_seg = struct.pack(
        "<II16sQQQQIIII",
        0x19,
        72 + 80,
        b"__TEXT".ljust(16, b"\x00"),
        0x100000000,
        text_filesize,
        0,
        text_filesize,
        5,
        5,
        1,
        0,
    )
    text_sec = struct.pack(
        "<16s16sQQIIIIIIII",
        b"__text".ljust(16, b"\x00"),
        b"__TEXT".ljust(16, b"\x00"),
        0x100000000 + text_sec_off,
        16,
        text_sec_off,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
    )
    symtab_cmd = struct.pack("<IIIIII", 0x02, 24, linkedit_fileoff, 1, linkedit_fileoff + 16, 8)
    linkedit_seg = struct.pack(
        "<II16sQQQQIIII",
        0x19,
        72,
        b"__LINKEDIT".ljust(16, b"\x00"),
        0x100000000 + text_filesize,
        page_align,
        linkedit_fileoff,
        len(linkedit_bytes) + len(stale_sig),
        1,
        1,
        0,
        0,
    )
    sig_cmd = struct.pack("<IIII", 0x1D, 16, sig_offset, len(stale_sig))
    cmds = text_seg + text_sec + symtab_cmd + linkedit_seg + sig_cmd
    header = struct.pack("<IIIIIIII", 0xFEEDFACF, cputype, 0, 2, 4, len(cmds), 0, 0)
    body = bytearray(header + cmds)
    body.extend(b"\x00" * (linkedit_fileoff - len(body)))
    body.extend(linkedit_bytes)
    body.extend(stale_sig)
    return bytes(body)


def test_macho_inject_payload_and_adhoc_signature_roundtrip(tmp_path: Path) -> None:
    launcher = tmp_path / "launcher-darwin-arm64"
    launcher.write_bytes(_build_minimal_macho64_launcher(0x0100000C))
    assert is_macho64(launcher) is True
    assert find_macho_payload_region(launcher) is None

    payload = b"VACPACK-MACHO-PAYLOAD-BYTES"
    out = tmp_path / "demo-darwin-arm64"
    inject_macho_payload(launcher, payload, out, identifier="demo", adhoc_sign=True)

    region = find_macho_payload_region(out)
    assert region is not None
    offset, size = region
    assert size == len(payload)
    out_bytes = out.read_bytes()
    assert out_bytes[offset : offset + size] == payload
    assert b"SYMTAB-AND-LINKEDIT-DATA" in out_bytes[offset + size :]
    assert b"STALE-SIG-BYTES!" not in out_bytes
    assert MACHO_SEGMENT_NAME == "__VACPACK"
    assert MACHO_SECTION_NAME == "__payload"

    _, _, _, _, ncmds, sizeofcmds, _, _ = struct.unpack_from("<IIIIIIII", out_bytes, 0)
    pos = 32
    symoff_found = None
    linkedit_off_found = None
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", out_bytes, pos)
        if cmd == 0x02:
            symoff_found, _, stroff_found, _ = struct.unpack_from("<IIII", out_bytes, pos + 8)
            assert stroff_found == symoff_found + 16
        elif cmd == 0x19 and out_bytes[pos + 8 : pos + 18] == b"__LINKEDIT":
            linkedit_off_found = struct.unpack_from("<Q", out_bytes, pos + 40)[0]
        pos += cmdsize
    assert symoff_found is not None
    assert linkedit_off_found is not None
    assert symoff_found == linkedit_off_found
    assert pos == 32 + sizeofcmds

    sig = build_adhoc_code_signature(b"A" * 5000, identifier="demo")
    magic, total_len, count, _, cd_off = struct.unpack_from(">IIIII", sig, 0)
    assert magic == 0xFADE0CC0
    assert total_len == len(sig)
    assert count == 1
    cd_magic, _, cd_ver, cd_flags, hash_off, _, _, n_slots, code_limit = struct.unpack_from(">IIIIIIIII", sig, cd_off)
    assert cd_magic == 0xFADE0C02
    assert cd_ver == 0x20400
    assert cd_flags == (0x2 | 0x20000)
    assert n_slots == 2
    assert code_limit == 5000
    assert sig[cd_off + hash_off : cd_off + hash_off + 32] == hashlib.sha256(b"A" * 4096).digest()


def test_macho_inject_rejects_insufficient_header_pad(tmp_path: Path) -> None:
    tight = tmp_path / "tight-launcher"
    tight.write_bytes(_build_minimal_macho64_launcher(0x01000007, header_pad=16))
    with pytest.raises(VacpackError, match="Insufficient Mach-O header pad space"):
        inject_macho_payload(tight, b"payload", tmp_path / "out", identifier="demo", adhoc_sign=True)


@pytest.mark.parametrize(
    ("filetype", "is_fat", "expected"),
    [(2, False, True), (6, False, False), (8, False, False), (2, True, True), (6, True, False)],
)
def test_macho_is_executable_thin_and_fat(tmp_path: Path, filetype: int, *, is_fat: bool, expected: bool) -> None:
    thin = struct.pack("<IIIIIIII", 0xFEEDFACF, 0x0100000C, 0, filetype, 0, 0, 0, 0)
    data = (
        struct.pack(">II", 0xCAFEBABE, 1) + struct.pack(">IIIII", 0x0100000C, 0, 28, len(thin), 0) + thin
        if is_fat
        else thin
    )
    target = tmp_path / "bin"
    target.write_bytes(data)
    assert MachOBinary.is_macho_or_fat(target) is True
    assert MachOBinary.is_executable(target) is expected


@pytest.mark.parametrize(("force_fat64", "expected_magic"), [(False, 0xCAFEBABE), (True, 0xCAFEBABF)])
def test_macho_create_fat_binary_alignment_and_slices(
    tmp_path: Path, *, force_fat64: bool, expected_magic: int
) -> None:
    arm_launcher = tmp_path / "arm-launcher"
    x64_launcher = tmp_path / "x64-launcher"
    arm_launcher.write_bytes(_build_minimal_macho64_launcher(0x0100000C))
    x64_launcher.write_bytes(_build_minimal_macho64_launcher(0x01000007))
    arm_bin = inject_macho_payload(arm_launcher, b"ARM-DATA", tmp_path / "arm", identifier="demo", adhoc_sign=True)
    x64_bin = inject_macho_payload(x64_launcher, b"X64-DATA", tmp_path / "x64", identifier="demo", adhoc_sign=True)

    fat = create_fat_macho([arm_bin, x64_bin], tmp_path / "universal", force_fat64=force_fat64)
    assert is_fat_macho(fat) is True
    assert struct.unpack_from(">I", fat.read_bytes(), 0)[0] == expected_magic
    slices = MachOBinary.read_fat_slices(fat)
    assert [s.arch for s in slices] == ["x86_64", "aarch64"]
    assert slices[0].offset % (1 << 14) == 0
    assert slices[1].offset % (1 << 14) == 0
    assert slices[0].size == x64_bin.stat().st_size
    assert slices[1].size == arm_bin.stat().st_size
    assert MachOBinary.has_code_signature(fat) is True

    x64_unsigned = inject_macho_payload(
        x64_launcher, b"X64-DATA", tmp_path / "x64-uns", identifier="demo", adhoc_sign=False
    )
    mixed = create_fat_macho([arm_bin, x64_unsigned], tmp_path / "mixed")
    assert MachOBinary.has_code_signature(mixed) is False

    with pytest.raises(VacpackError, match="Duplicate Mach-O architecture"):
        create_fat_macho([arm_bin, arm_bin], tmp_path / "dup")
    with pytest.raises(VacpackError, match="got a FAT binary"):
        create_fat_macho([fat, arm_bin], tmp_path / "nested")
    with pytest.raises(VacpackError, match="Invalid page_shift"):
        create_fat_macho([arm_bin], tmp_path / "bad-align", page_shift=10)

    java_class = tmp_path / "Main.class"
    java_class.write_bytes(b"\xca\xfe\xba\xbe\x00\x00\x00\x41" + b"\x00" * 64)
    assert is_fat_macho(java_class) is False
    with pytest.raises(VacpackIntegrityError, match="Invalid FAT Mach-O"):
        MachOBinary.read_fat_slices(java_class)

    fake_fat = tmp_path / "fake.bin"
    fake_fat.write_bytes(
        struct.pack(">II", 0xCAFEBABE, 1) + struct.pack(">IIIII", 0x0100000C, 0, 28, 16, 0) + b"X" * 16
    )
    assert is_fat_macho(fake_fat) is False
    with pytest.raises(VacpackIntegrityError, match="lacks any 64-bit Mach-O"):
        MachOBinary.read_fat_slices(fake_fat)
