---
type: Task
id: "ch02:t03"
chapter_id: ch02-distro-assets-and-runtimes
title: "Add pure-Python ELF, Mach-O, and PE compatibility checks"
description: "Inspect staged native binaries for ELF64 arch/glibc/musl, Mach-O 64-bit/fat arch/min-macOS, and Windows PE machine type compatibility."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: full
depends_on:
  - "ch01:t01"
read_set:
  - src/py/vacpack/elf.py
  - src/py/vacpack/targets.py
  - src/py/vacpack/exceptions.py
files:
  - src/py/vacpack/compat.py
  - src/py/vacpack/elf.py
tests:
  - src/py/tests/unit/test_compat.py
estimated_loc: 240
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "29c860fd801ed4f2f0e8b465e45538c9cd5b4422"
sources:
  - id: ch02
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch02-distro-assets-and-runtimes/spec.md"
    title: "Chapter 2 specification"
  - id: elf
    resource: "repo:src/py/vacpack/elf.py::verify_elf_glibc_ceiling"
    title: "Existing ELF64 glibc verifier"
tags:
  - compatibility
  - elf
  - macho
  - pe
---

# Task t03: Add pure-Python ELF, Mach-O, and PE compatibility checks

## Objective & Scope Boundary

Create `src/py/vacpack/compat.py` (and add `extract_elf_machine` to `src/py/vacpack/elf.py`) to verify staged binaries match the target OS, CPU architecture, and ABI floor across Linux (`gnu`/`musl`), macOS (`darwin`), and Windows (`msvc`) using pure Python stdlib.[^ch02][^elf]

## Bounded Read Manifest

- `src/py/vacpack/elf.py`
- `src/py/vacpack/targets.py`
- `src/py/vacpack/exceptions.py`

## Symbol & Signature Contracts

- `src/py/vacpack/elf.py`: add `extract_elf_machine(path: Path) -> Optional[int]` (`e_machine`: `0x3E` for `x86_64`, `0xB7` for `aarch64`) and `extract_elf_interp(path: Path) -> Optional[str]` (`PT_INTERP` check to detect glibc vs musl loaders).
- `src/py/vacpack/compat.py`:
  - `extract_macho_info(path: Path) -> Optional[tuple[set[str], Optional[tuple[int, int]]]]`: parses Mach-O 64-bit (`MH_MAGIC_64` / `MH_CIGAM_64`) and universal fat (`FAT_MAGIC` / `FAT_CIGAM`) headers for CPU architectures (`"x86_64"`, `"aarch64"`) and minimum macOS version from `LC_BUILD_VERSION` (`0x32`) / `LC_VERSION_MIN_MACOSX` (`0x24`).
  - `extract_pe_machine(path: Path) -> Optional[str]`: parses `MZ` + `e_lfanew` + `PE\0\0` + `IMAGE_FILE_HEADER.Machine` (`0x8664` -> `"x86_64"`, `0xAA64` -> `"aarch64"`).
  - `verify_staged_compat(staging_dir: Path, target: TargetSpec, *, max_glibc: Optional[tuple[int, int]] = None) -> list[str]`: scans regular non-symlink files under `staging_dir` and raises `VacpackError` listing every offending relative path when architecture, glibc ceiling (`max_glibc` override or `target.max_glibc`), musl loader mismatch (`musl`), minimum macOS version, or non-relocatable host library paths (`/opt/homebrew/`, `/usr/local/`, `/Users/`, `/home/` in Mach-O `LC_LOAD_DYLIB` / ELF `DT_RUNPATH`) are violated.

## Edge Cases & Error Semantics

- Non-binary text/script/data files and symlinks are skipped cleanly without raising.
- Truncated or corrupted headers shorter than header bounds return `None` instead of raising `struct.error`.
- Universal fat Mach-O binaries pass when the target slice (`x86_64` or `aarch64`) is present.
- Cross-OS contamination (for example an ELF `.so` staged into a `darwin` or `windows` bundle) is flagged as a compatibility violation.

## Public-Seam Test Blueprint

- `src/py/tests/unit/test_compat.py`: synthesize minimal valid ELF64 (`x86_64`, `aarch64`, `PT_INTERP`), Mach-O 64-bit (`x86_64`, `arm64`, fat universal, `LC_BUILD_VERSION`), and PE (`0x8664`, `0xAA64`) files in `tmp_path`; test matching targets pass and mismatched arch/glibc/OS/min-macOS raise `VacpackError` naming the offending file.

## Verification

```bash
uv run --no-sync ruff check src/py/vacpack/compat.py src/py/vacpack/elf.py src/py/tests/unit/test_compat.py && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync pytest src/py/tests/unit/test_compat.py -q --tb=short
```

## Acceptance Criteria

- Pure-Python verification covers all 8 targets without `readelf`, `otool`, or `dumpbin`.
- Existing `extract_elf_glibc_versions` and `verify_elf_glibc_ceiling` signatures remain backward compatible.

## Notes & Discoveries

Only read small header chunks from disk when inspecting Mach-O and PE files to keep large bundle scans fast.

[^ch02]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch02-distro-assets-and-runtimes/spec.md`
[^elf]: `src/py/vacpack/elf.py::verify_elf_glibc_ceiling`
