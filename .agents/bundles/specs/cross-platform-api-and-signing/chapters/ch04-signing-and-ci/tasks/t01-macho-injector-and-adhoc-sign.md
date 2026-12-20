---
type: Task
id: "ch04:t01"
chapter_id: ch04-signing-and-ci
title: "Implement pure-Python Mach-O __VACPACK injector and ad-hoc signer"
description: "Create src/py/vacpack/macho.py to inject __VACPACK/__payload before __LINKEDIT, read payload bounds, and emit Apple-format ad-hoc LC_CODE_SIGNATURE."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: full
depends_on:
  - "ch02:t04"
  - "ch03:t03"
read_set:
  - src/py/vacpack/exceptions.py
  - src/py/vacpack/trailer.py
files:
  - src/py/vacpack/macho.py
tests:
  - src/py/tests/unit/test_macho.py
estimated_loc: 320
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "81e8e3afd6c4a5a6a1366743b990d9aeb0186b5d"
sources:
  - id: ch04
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch04-signing-and-ci/spec.md"
    title: "Chapter 4 specification"
tags:
  - macho
  - macos
  - codesign
---

# Task t01: Implement pure-Python Mach-O __VACPACK injector and ad-hoc signer

## Objective & Scope Boundary

Create `src/py/vacpack/macho.py` using Python stdlib (`struct`, `hashlib`) to inject a `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` payload immediately before `__LINKEDIT`, read payload bounds for verification, and emit a deterministic Apple-format ad-hoc `LC_CODE_SIGNATURE` so cross-built `darwin-arm64` binaries execute on Apple Silicon without `SIGKILL (137)`.[^ch04]

## Bounded Read Manifest

- `src/py/vacpack/exceptions.py`
- `src/py/vacpack/trailer.py`

## Symbol & Signature Contracts

- `MACHO_SEGMENT_NAME: Final[str] = "__VACPACK"`, `MACHO_SECTION_NAME: Final[str] = "__payload"`.
- `is_macho64(path: Path) -> bool`.
- `find_macho_payload_region(path: Path) -> Optional[tuple[int, int]]`.
- `build_adhoc_code_signature(binary_bytes: bytes, *, identifier: str, page_size: int = 4096) -> bytes`: emits big-endian SuperBlob (`0xFADE0CC0`) + CodeDirectory (`0xFADE0C02`, version `0x20400`, flags `CS_ADHOC | CS_LINKER_SIGNED`, SHA-256 4KB page hashes, `execSegBase`/`execSegLimit`).
- `inject_macho_payload(launcher_path: Path, payload_bytes: bytes, output_path: Path, *, identifier: str, adhoc_sign: bool = True) -> Path`.

## Edge Cases & Error Semantics

- Strips any existing `LC_CODE_SIGNATURE` (truncating `__LINKEDIT` back to `dataoff`) before inserting `__VACPACK` so re-injection is clean.
- Updates `fileoff`, `vmaddr`, and all `__LINKEDIT` offset-bearing load commands (`LC_SYMTAB`, `LC_DYSYMTAB`, `LC_DYLD_INFO`, `LC_DYLD_INFO_ONLY`, `LC_FUNCTION_STARTS`, `LC_DATA_IN_CODE`, `LC_DYLD_EXPORTS_TRIE`, `LC_DYLD_CHAINED_FIXUPS`, `LC_SEGMENT_SPLIT_INFO`) by the exact page-aligned shift (`0x4000` for `CPU_TYPE_ARM64`, `0x1000` for `CPU_TYPE_X86_64`).
- Raises `VacpackError` if the launcher binary lacks header pad room for the new load command (152 bytes for `LC_SEGMENT_64` + 1 `section_64`) or has no `__LINKEDIT` segment.

## Public-Seam Test Blueprint

- `src/py/tests/unit/test_macho.py`: synthesize valid minimal Mach-O 64-bit `arm64` and `x86_64` binaries (with `__PAGEZERO`, `__TEXT`, `__LINKEDIT`, `LC_SYMTAB`, and stale `LC_CODE_SIGNATURE`); verify `inject_macho_payload` keeps `__LINKEDIT` last, preserves exact `__LINKEDIT` bytes at shifted offsets, round-trips `find_macho_payload_region`, produces valid big-endian `0xFADE0CC0`/`0xFADE0C02` ad-hoc signatures with matching page hashes, and rejects insufficient header pad space.

## Verification

```bash
uv run --no-sync ruff check src/py/vacpack/macho.py src/py/tests/unit/test_macho.py && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync pytest src/py/tests/unit/test_macho.py -q --tb=short
```

## Acceptance Criteria

- Pure-Python stdlib implementation passes unit tests on Linux, macOS, and Windows without `LIEF` or `codesign`.
- Output Mach-O layout satisfies `__LINKEDIT` last-segment and page-alignment invariants.

## Notes & Discoveries

Follow Go `cmd/internal/codesign` big-endian SuperBlob/CodeDirectory layout for Apple Silicon compatibility.

[^ch04]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch04-signing-and-ci/spec.md`
