---
type: Spec
parent_flow: cross-platform-api-and-signing
chapter_id: ch04-signing-and-ci
title: "Chapter 4: Mach-O/PE Containers, Native Signing, Multi-OS CI & Docs Sync"
description: "Implement pure-Python Mach-O __VACPACK segment injection and cross-host ad-hoc signing, PE Authenticode parsing, native signing facade, 6-launcher multi-OS CI, and full docs/OKF synchronization."
status: stable
state: completed
planning_status: complete
depends_on_chapters:
  - ch02-distro-assets-and-runtimes
  - ch03-cross-platform-launcher
planning_quality: standard
planning_degraded_reason: null
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
current_task: null
last_verified_checkpoint: "5769e74c8cb17dd6c367a5489a15df9b61634391"
last_reviewed_commit: "5769e74c8cb17dd6c367a5489a15df9b61634391"
generated:
  by: "agent:flow-spec"
  at: "2026-12-20T20:22:00Z"
verified:
  - by: "human:user"
    at: "2026-12-20T20:43:00Z"
    commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
sources:
  - id: root_spec
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/spec.md"
    title: "Root specification"
  - id: makefile
    resource: "repo:Makefile"
    title: "Existing launcher build and check targets"
  - id: ci
    resource: "repo:.github/workflows/ci.yml"
    title: "Existing CI workflow"
  - id: release
    resource: "repo:.github/workflows/release.yml"
    title: "Existing release workflow"
  - id: verify_wheels
    resource: "repo:tools/scripts/verify_wheels.py"
    title: "Existing wheel verification script"
tags:
  - macho
  - pe
  - signing
  - ci
  - docs
---

# Chapter 4: Mach-O/PE Containers, Native Signing, Multi-OS CI & Docs Sync

<!-- truth: start -->
- Adds `src/py/vacpack/macho.py` for pure-Python Mach-O 64-bit `__VACPACK`/`__payload` segment injection before `__LINKEDIT`, Mach-O section lookup, and Apple-format ad-hoc `LC_CODE_SIGNATURE` generation for cross-host `darwin-arm64` builds.
- Adds `src/py/vacpack/pe.py` (Authenticode `DataDirectory[4]` parser) and `src/py/vacpack/signing.py` (`sign_artifact`, `verify_signature`, macOS `codesign`/notarization hook, Windows `signtool`/`osslsigncode`, Linux `cosign`/`gpg`), wired into `bundler.py`, `trailer.py`, `packer.py`, and `vacpack sign` / `vacpack verify --check-signature`.
- Updates `Makefile`, `verify_wheels.py`, `.github/workflows/ci.yml`, and `.github/workflows/release.yml` to build and test all 6 native launchers across Ubuntu, macOS, and Windows runners.
- Synchronizes all 18 user documentation, CLI reference, example, and OKF knowledge/skill files in present tense.
<!-- truth: end -->

## 1. Specification, Context & Provenance

Appending payload bytes after `__LINKEDIT` on macOS breaks `codesign` and causes Apple Silicon `SIGKILL (137)`, while Authenticode-signed Windows PE binaries place a PKCS#7 certificate table after the `VACPCK01` trailer.[^root_spec] This chapter completes native binary container assembly, cross-platform signing and verification, 6-launcher multi-OS CI/release automation, and documentation parity.[^makefile][^ci][^release]

## 2. Requirements, Concrete Contracts & Architecture

### Concrete Public Contracts

- **`src/py/vacpack/macho.py`**:
  - `MACHO_SEGMENT_NAME: Final[str] = "__VACPACK"`, `MACHO_SECTION_NAME: Final[str] = "__payload"`.
  - `is_macho64(path: Path) -> bool`.
  - `find_macho_payload_region(path: Path) -> Optional[tuple[int, int]]`: returns `(offset, size)` of `(__VACPACK, __payload)`.
  - `inject_macho_payload(launcher_path: Path, payload_bytes: bytes, output_path: Path, *, identifier: str, adhoc_sign: bool = True) -> Path`: strips existing `LC_CODE_SIGNATURE`, inserts `LC_SEGMENT_64(__VACPACK)` + `section_64(__payload)` immediately before `__LINKEDIT`, page-aligns `fileoff`/`vmaddr` (`0x4000` on `arm64`, `0x1000` on `amd64`), shifts `__LINKEDIT` and all offset-bearing load commands (`LC_SYMTAB`, `LC_DYSYMTAB`, `LC_DYLD_INFO`/`LC_DYLD_INFO_ONLY`, `LC_FUNCTION_STARTS`, `LC_DATA_IN_CODE`, `LC_DYLD_EXPORTS_TRIE`, `LC_DYLD_CHAINED_FIXUPS`, `LC_SEGMENT_SPLIT_INFO`), and when `adhoc_sign=True` appends a valid Apple-format ad-hoc `LC_CODE_SIGNATURE` (SuperBlob `0xFADE0CC0`, CodeDirectory `0xFADE0C02`, `CS_ADHOC | CS_LINKER_SIGNED`, 4KB SHA-256 page hashes).
- **`src/py/vacpack/pe.py`**:
  - `is_pe64(path: Path) -> bool`.
  - `find_pe_trailer_end(path: Path) -> Optional[int]`: parses `MZ` + `e_lfanew` + `PE\0\0` + `OptionalHeader64.DataDirectory[4]`; when signed, probes `pad` in `0..7` requiring both all `pad` bytes in `[cert_offset - pad, cert_offset)` are `0x00` and `[cert_offset - pad - 48, cert_offset - pad - 40)` equals `VACPCK01` (preserving digests ending in `0x00`), returning `cert_offset - pad`, or `file_size` when unsigned.
- **`src/py/vacpack/signing.py`**:
  - `SignatureReport` (frozen, `__slots__`): `target_os: str`, `signed: bool`, `tool: str`, `details: str`, `signature_path: Optional[Path]`.
  - `sign_staged_macho_binaries(staging_dir: Path, config: SignConfig) -> int`: optionally signs inner Mach-O executables/`.so`/`.dylib` before archiving when macOS Developer ID signing with `sign_inner_macho=True` is enabled.
  - `sign_artifact(path: Path, target: TargetSpec, config: SignConfig) -> SignatureReport`: dispatches to macOS `codesign` (ad-hoc `-` or Developer ID with `--options=runtime --timestamp` + optional `xcrun notarytool`), Windows `signtool` / `osslsigncode`, or Linux detached `cosign` / `gpg`.
  - `verify_signature(path: Path, target: Optional[TargetSpec] = None) -> SignatureReport`.
- **Integration (`trailer.py`, `bundler.py`, `packer.py`, `cli.py`)**:
  - `assemble_onefile` automatically selects Mach-O `__VACPACK`/`__payload` injection for `darwin` targets and EOF append for `linux`/`windows`.
  - `verify_onefile_trailer` and `extract_payload_archive` automatically resolve ELF EOF, Mach-O `__VACPACK`/`__payload`, and PE `DataDirectory[4]` bounds.
  - CLI adds `vacpack sign <artifact>` and `vacpack verify --check-signature <binary>`.
- **Multi-OS Build & CI (`Makefile`, `verify_wheels.py`, `ci.yml`, `ci-full.yml`, `release.yml`)**:
  - `make build-launchers` builds all 6 native binaries (`linux/{amd64,arm64}`, `darwin/{amd64,arm64}`, `windows/{amd64,arm64}`).
  - `verify_wheels.py --require-launchers` verifies all 6 launchers (including `.exe` for Windows) and allows optional extra `Requires-Dist` lines only when gated by `; extra ==`.[^verify_wheels]
  - `ci.yml` runs path-gated Linux quality, canary (Python 3.13 + Go launcher + 6-target cross-compile), boundary Python matrix, and wheel verification; opt-in `ci-full.yml` (`workflow_dispatch` or `full-ci`/`macos`/`windows` PR labels) runs native macOS (`codesign --verify`), Windows, and full Python 3.9–3.15/3.14t matrices.

### Non-Goals / Out-of-Scope

- Storing private signing certificates or Apple notarization credentials in the repository (CI uses ad-hoc signing for tests; production signing reads caller-provided identities/env vars).

### Failure Modes / Invariants

- Insufficient Mach-O header pad space between load commands and first section offset raises `VacpackError` clearly instead of corrupting `__TEXT`.
- `sign_artifact` with `mode="none"` performs no external tool invocation and leaves unsigned (or Mach-O ad-hoc when `adhoc_sign=True`) artifacts intact.
- `make docs`, `tools/docs/generate_cli_docs.py --check`, `zizmor`, and `flow okf validate` all pass with zero warnings/errors.

## 3. Documentation & OKF Knowledge Plan

Task `ch04:t04` updates all 18 files tracked in the root spec `## 3. Documentation & OKF Knowledge Plan` (`[18/18 files documented]`).

## 4. Requirement-to-Task Traceability Matrix

| Contract | Task | Tests |
| :--- | :--- | :--- |
| Mach-O `__VACPACK` injector, reader, and pure-Python ad-hoc `LC_CODE_SIGNATURE` | `ch04:t01` | `test_macho.py` |
| PE Authenticode parser, signing facade, `bundler`/`trailer`/`cli` wiring | `ch04:t02` | `test_pe.py`, `test_signing.py`, `test_onefile_roundtrip.py` |
| 6-launcher `Makefile`, `verify_wheels.py`, multi-OS `ci.yml` and `release.yml` | `ch04:t03` | `test_tools.py` |
| All 18 docs, CLI reference, example, and OKF/skill files | `ch04:t04` | `test_docs_sync.py`, `make docs`, `flow okf validate` |

## 5. Implementation Plan

- [x] [`81e8e3a`] `ch04:t01` — Implement pure-Python Mach-O `__VACPACK` injector and ad-hoc signer (`tasks/t01-macho-injector-and-adhoc-sign.md`)
- [x] [`81e8e3a`] `ch04:t02` — Implement PE parser, signing facade, and CLI/bundler/trailer wiring (`tasks/t02-pe-parser-and-signing-facade.md`)
- [x] [`9bb7d9b`] `ch04:t03` — Update `Makefile`, `verify_wheels.py`, and multi-OS CI/release workflows (`tasks/t03-multi-os-build-and-ci.md`)
- [x] [`69b413a`] `ch04:t04` — Sync all 18 docs, examples, and OKF/skill files (`tasks/t04-docs-and-okf-sync.md`)

Fast chapter recovery check (`< 60s`):

```bash
uv run --no-sync ruff check src/py tools && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync pytest src/py/tests/unit/test_macho.py src/py/tests/unit/test_pe.py src/py/tests/unit/test_signing.py src/py/tests/unit/test_tools.py -q --tb=short
```

## 6. Current State & Remaining Plan Snapshot

Chapter 4 is complete, independently reviewed (`code-reviewer`, `quality-reviewer`, `go-launcher-reviewer`), and verified at commit `5769e74c8cb17dd6c367a5489a15df9b61634391` (`64 passed`, `make lint-py`, `make docs`, `make release-smoke`, `zizmor --offline`).

[^root_spec]: `.agents/bundles/specs/cross-platform-api-and-signing/spec.md`
[^makefile]: `Makefile`
[^ci]: `.github/workflows/ci.yml`
[^release]: `.github/workflows/release.yml`
[^verify_wheels]: `tools/scripts/verify_wheels.py`
