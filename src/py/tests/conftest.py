"""Shared pytest helpers for vacpack unit and integration suites."""

import struct
from collections.abc import Sequence
from typing import Optional

_SHT_STRTAB = 3
_SHT_DYNAMIC = 6
_SHT_GNU_VERNEED = 0x6FFFFFFE
_PT_INTERP = 3
_DT_NEEDED = 1
_DT_RUNPATH = 29


def build_synthetic_elf64_verneed(symbols: Sequence[str], *, e_machine: int = 0x3E) -> bytes:
    """Build a minimal little-endian ELF64 binary carrying ``SHT_GNU_VERNEED`` entries."""
    strtab = bytearray(b"\x00")
    offsets: list[int] = []
    for sym in symbols:
        offsets.append(len(strtab))
        strtab.extend(sym.encode("ascii"))
        strtab.append(0)

    verneed = bytearray(struct.pack("<HHIII", 1, len(offsets), 0, 16, 0))
    for idx, name_off in enumerate(offsets):
        vna_next = 16 if idx + 1 < len(offsets) else 0
        verneed.extend(struct.pack("<IHHII", 0, 0, idx + 2, name_off, vna_next))

    ehdr = bytearray(64)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 2
    ehdr[5] = 1
    struct.pack_into("<H", ehdr, 18, e_machine)
    struct.pack_into("<Q", ehdr, 40, 64)
    struct.pack_into("<HH", ehdr, 58, 64, 2)

    strtab_offset = 64 + 2 * 64
    verneed_offset = strtab_offset + len(strtab)

    shdr_strtab = bytearray(64)
    struct.pack_into("<I", shdr_strtab, 4, _SHT_STRTAB)
    struct.pack_into("<QQ", shdr_strtab, 24, strtab_offset, len(strtab))

    shdr_verneed = bytearray(64)
    struct.pack_into("<I", shdr_verneed, 4, _SHT_GNU_VERNEED)
    struct.pack_into("<QQ", shdr_verneed, 24, verneed_offset, len(verneed))
    struct.pack_into("<II", shdr_verneed, 40, 0, 1)

    return bytes(ehdr + shdr_strtab + shdr_verneed + strtab + verneed)


def build_synthetic_elf64_dynamic(
    needed: Sequence[str] = (),
    runpaths: Sequence[str] = (),
    *,
    e_machine: int = 0x3E,
    with_section_headers: bool = True,
    interp: Optional[str] = None,
) -> bytes:
    """Build a minimal little-endian ELF64 binary with optional ``PT_INTERP`` and ``SHT_DYNAMIC`` entries."""
    ehdr = bytearray(64)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 2
    ehdr[5] = 1
    struct.pack_into("<H", ehdr, 18, e_machine)

    body = bytearray()
    if interp is not None:
        interp_bytes = interp.encode("ascii") + b"\x00"
        phoff = 64
        interp_off = phoff + 56
        struct.pack_into("<Q", ehdr, 32, phoff)
        struct.pack_into("<HH", ehdr, 54, 56, 1)
        phdr = struct.pack(
            "<IIQQQQQQ", _PT_INTERP, 4, interp_off, interp_off, interp_off, len(interp_bytes), len(interp_bytes), 1
        )
        body.extend(phdr)
        body.extend(interp_bytes)

    if not with_section_headers:
        return bytes(ehdr + body)

    strtab = bytearray(b"\x00")
    dyn = bytearray()
    for name in needed:
        off = len(strtab)
        strtab.extend(name.encode("ascii") + b"\x00")
        dyn.extend(struct.pack("<qQ", _DT_NEEDED, off))
    for path in runpaths:
        off = len(strtab)
        strtab.extend(path.encode("ascii") + b"\x00")
        dyn.extend(struct.pack("<qQ", _DT_RUNPATH, off))
    dyn.extend(struct.pack("<qQ", 0, 0))

    shoff = 64 + len(body)
    struct.pack_into("<Q", ehdr, 40, shoff)
    struct.pack_into("<HH", ehdr, 58, 64, 2)
    strtab_off = shoff + 128
    dyn_off = strtab_off + len(strtab)

    shdr_strtab = bytearray(64)
    struct.pack_into("<I", shdr_strtab, 4, _SHT_STRTAB)
    struct.pack_into("<QQ", shdr_strtab, 24, strtab_off, len(strtab))

    shdr_dyn = bytearray(64)
    struct.pack_into("<I", shdr_dyn, 4, _SHT_DYNAMIC)
    struct.pack_into("<QQ", shdr_dyn, 24, dyn_off, len(dyn))
    struct.pack_into("<II", shdr_dyn, 40, 0, 0)

    return bytes(ehdr + body + shdr_strtab + shdr_dyn + strtab + dyn)
