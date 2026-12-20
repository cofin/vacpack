"""Shared pytest helpers for vacpack unit and integration suites."""

import struct
from collections.abc import Sequence

import pytest

_SHT_STRTAB = 3
_SHT_GNU_VERNEED = 0x6FFFFFFE


def build_synthetic_elf64_verneed(symbols: Sequence[str]) -> bytes:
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


@pytest.fixture
def synthetic_elf_builder() -> object:
    """Provide the synthetic ELF64 ``SHT_GNU_VERNEED`` builder helper."""
    return build_synthetic_elf64_verneed
