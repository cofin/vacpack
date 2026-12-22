"""Unit tests for pure-Python ELF, Mach-O, and PE compatibility verification."""

import struct
from pathlib import Path

import pytest

from tests.conftest import build_synthetic_elf64_verneed
from vacpack.compat import extract_macho_info, extract_pe_machine, verify_staged_compat
from vacpack.exceptions import VacpackError
from vacpack.targets import TargetSpec


def _build_synthetic_macho64(
    cputype: int, *, min_macos: tuple[int, int] = (11, 0), dylib: str = "/usr/lib/libSystem.B.dylib"
) -> bytes:
    dylib_bytes = dylib.encode("utf-8") + b"\x00"
    dylib_cmdsize = (24 + len(dylib_bytes) + 7) & ~7
    dylib_cmd = struct.pack("<IIIIII", 0x0C, dylib_cmdsize, 24, 0, 0, 0) + dylib_bytes.ljust(
        dylib_cmdsize - 24, b"\x00"
    )
    minos = (min_macos[0] << 16) | (min_macos[1] << 8)
    build_cmd = struct.pack("<IIIIII", 0x32, 24, 1, minos, minos, 0)
    cmds = dylib_cmd + build_cmd
    header = struct.pack("<IIIIIIII", 0xFEEDFACF, cputype, 0, 2, 2, len(cmds), 0, 0)
    return header + cmds


def _build_synthetic_pe(machine: int) -> bytes:
    dos = bytearray(64)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 60, 64)
    coff = b"PE\x00\x00" + struct.pack("<HHIIIHH", machine, 0, 0, 0, 0, 0, 0)
    return bytes(dos) + coff


def _build_synthetic_elf_interp(interp: str, *, e_machine: int = 0x3E) -> bytes:
    interp_bytes = interp.encode("ascii") + b"\x00"
    phoff = 64
    phentsize = 56
    interp_off = phoff + phentsize
    ehdr = bytearray(64)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 2
    ehdr[5] = 1
    struct.pack_into("<H", ehdr, 18, e_machine)
    struct.pack_into("<Q", ehdr, 32, phoff)
    struct.pack_into("<HH", ehdr, 54, phentsize, 1)
    phdr = struct.pack("<IIQQQQQQ", 3, 4, interp_off, interp_off, interp_off, len(interp_bytes), len(interp_bytes), 1)
    return bytes(ehdr + phdr + interp_bytes)


def test_compat_checks_linux_elf_arch_and_glibc(tmp_path: Path) -> None:
    linux_x64 = TargetSpec.resolve("linux-x64")
    ok_dir = tmp_path / "ok_linux"
    ok_dir.mkdir()
    (ok_dir / "ok.so").write_bytes(build_synthetic_elf64_verneed(["GLIBC_2.17", "GLIBC_2.28"]))
    assert verify_staged_compat(ok_dir, linux_x64) == []

    bad_arch = tmp_path / "bad_arch"
    bad_arch.mkdir()
    (bad_arch / "arm.so").write_bytes(build_synthetic_elf64_verneed([], e_machine=0xB7))
    with pytest.raises(VacpackError, match="ELF arch aarch64 does not match target x86_64"):
        verify_staged_compat(bad_arch, linux_x64)

    bad_glibc = tmp_path / "bad_glibc"
    bad_glibc.mkdir()
    (bad_glibc / "new.so").write_bytes(build_synthetic_elf64_verneed(["GLIBC_2.34"]))
    with pytest.raises(VacpackError, match=r"GLIBC 2\.34"):
        verify_staged_compat(bad_glibc, linux_x64)
    assert verify_staged_compat(bad_glibc, linux_x64, max_glibc=(2, 34)) == []

    musl_x64 = TargetSpec.resolve("linux-x64-musl")
    musl_with_glibc = tmp_path / "musl_with_glibc"
    musl_with_glibc.mkdir()
    (musl_with_glibc / "ext.so").write_bytes(build_synthetic_elf64_verneed(["GLIBC_2.17"]))
    with pytest.raises(VacpackError, match="musl"):
        verify_staged_compat(musl_with_glibc, musl_x64)

    gnu_with_musl = tmp_path / "gnu_with_musl"
    gnu_with_musl.mkdir()
    (gnu_with_musl / "app").write_bytes(_build_synthetic_elf_interp("/lib/ld-musl-x86_64.so.1"))
    with pytest.raises(VacpackError, match="musl"):
        verify_staged_compat(gnu_with_musl, linux_x64)


def test_compat_checks_darwin_macho_and_host_dylib_leaks(tmp_path: Path) -> None:
    darwin_arm64 = TargetSpec.resolve("darwin-arm64")
    ok_dir = tmp_path / "ok_darwin"
    ok_dir.mkdir()
    ok_bin = ok_dir / "ext.so"
    ok_bin.write_bytes(_build_synthetic_macho64(0x0100000C, min_macos=(11, 0)))
    assert extract_macho_info(ok_bin) == ({"aarch64"}, (11, 0))
    assert verify_staged_compat(ok_dir, darwin_arm64) == []

    leak_dir = tmp_path / "leak_darwin"
    leak_dir.mkdir()
    (leak_dir / "leak.so").write_bytes(
        _build_synthetic_macho64(0x0100000C, min_macos=(11, 0), dylib="/opt/homebrew/opt/openssl/lib/libssl.dylib")
    )
    with pytest.raises(VacpackError, match="non-relocatable Mach-O dylib"):
        verify_staged_compat(leak_dir, darwin_arm64)

    wrong_os = tmp_path / "wrong_os_darwin"
    wrong_os.mkdir()
    (wrong_os / "linux.so").write_bytes(build_synthetic_elf64_verneed([], e_machine=0xB7))
    with pytest.raises(VacpackError, match="non-Mach-O native binary"):
        verify_staged_compat(wrong_os, darwin_arm64)

    x64_slice = _build_synthetic_macho64(0x01000007, min_macos=(10, 15))
    arm_slice = _build_synthetic_macho64(0x0100000C, min_macos=(11, 0))
    fat_header_size = 8 + 2 * 20
    x64_off = fat_header_size
    arm_off = x64_off + len(x64_slice)
    fat_bytes = (
        struct.pack(">II", 0xCAFEBABE, 2)
        + struct.pack(">IIIII", 0x01000007, 0, x64_off, len(x64_slice), 0)
        + struct.pack(">IIIII", 0x0100000C, 0, arm_off, len(arm_slice), 0)
        + x64_slice
        + arm_slice
    )
    fat_dir = tmp_path / "fat_darwin"
    fat_dir.mkdir()
    (fat_dir / "universal2.so").write_bytes(fat_bytes)
    template_dir = fat_dir / "python" / "lib" / "python3.13" / "site-packages" / "pip" / "_vendor" / "distlib"
    template_dir.mkdir(parents=True)
    (template_dir / "t64.exe").write_bytes(_build_synthetic_pe(0x8664))
    assert verify_staged_compat(fat_dir, TargetSpec.resolve("darwin-x64")) == []
    assert verify_staged_compat(fat_dir, darwin_arm64) == []


def test_compat_checks_windows_pe_machine(tmp_path: Path) -> None:
    win_x64 = TargetSpec.resolve("windows-x64")
    ok_dir = tmp_path / "ok_win"
    ok_dir.mkdir()
    exe = ok_dir / "python.exe"
    exe.write_bytes(_build_synthetic_pe(0x8664))
    assert extract_pe_machine(exe) == "x86_64"
    assert verify_staged_compat(ok_dir, win_x64) == []

    bad_dir = tmp_path / "bad_win"
    bad_dir.mkdir()
    (bad_dir / "arm64.dll").write_bytes(_build_synthetic_pe(0xAA64))
    with pytest.raises(VacpackError, match="PE arch aarch64 does not match target x86_64"):
        verify_staged_compat(bad_dir, win_x64)


@pytest.mark.parametrize("target_alias", ["linux-x64", "darwin-arm64", "windows-x64"])
def test_compat_skips_bundled_vacpack_launchers_for_all_formats(tmp_path: Path, target_alias: str) -> None:
    ldir = tmp_path / "python" / "lib" / "python3.13" / "site-packages" / "vacpack" / "_launchers"
    ldir.mkdir(parents=True)
    (ldir / "vacpack-launcher-linux-arm64").write_bytes(build_synthetic_elf64_verneed([], e_machine=0xB7))
    (ldir / "vacpack-launcher-darwin-amd64").write_bytes(_build_synthetic_macho64(0x01000007, min_macos=(13, 0)))
    (ldir / "vacpack-launcher-windows-arm64.exe").write_bytes(_build_synthetic_pe(0xAA64))
    assert verify_staged_compat(tmp_path, TargetSpec.resolve(target_alias)) == []


@pytest.mark.parametrize(("target_alias", "cputype"), [("darwin-x64", 0x01000007), ("darwin-arm64", 0x0100000C)])
def test_compat_enforces_macos_13_floor(tmp_path: Path, target_alias: str, cputype: int) -> None:
    target = TargetSpec.resolve(target_alias)
    assert target.min_macos_version == (13, 0)
    ok_dir = tmp_path / "ok"
    ok_dir.mkdir()
    (ok_dir / "ext.so").write_bytes(_build_synthetic_macho64(cputype, min_macos=(13, 0)))
    assert verify_staged_compat(ok_dir, target) == []

    too_new = tmp_path / "too_new"
    too_new.mkdir()
    (too_new / "ext.so").write_bytes(_build_synthetic_macho64(cputype, min_macos=(14, 0)))
    with pytest.raises(VacpackError, match=r"requires macOS 14\.0 \(target floor 13\.0\)"):
        verify_staged_compat(too_new, target)
    assert verify_staged_compat(too_new, target, min_macos_version=(15, 0)) == []
    with pytest.raises(VacpackError, match=r"requires macOS 13\.0 \(target floor 12\.0\)"):
        verify_staged_compat(ok_dir, target, min_macos_version=(12, 0))
