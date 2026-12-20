---
type: Task
id: "ch04:t02"
chapter_id: ch04-signing-and-ci
title: "Implement PE parser, signing facade, and CLI/bundler wiring"
description: "Add src/py/vacpack/pe.py and src/py/vacpack/signing.py, wire Mach-O/PE container support into trailer.py and bundler.py, and add vacpack sign and verify --check-signature."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: full
depends_on:
  - "ch04:t01"
read_set:
  - src/py/vacpack/macho.py
  - src/py/vacpack/trailer.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/packer.py
  - src/py/vacpack/cli.py
  - src/py/vacpack/__init__.py
files:
  - src/py/vacpack/pe.py
  - src/py/vacpack/signing.py
  - src/py/vacpack/trailer.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/packer.py
  - src/py/vacpack/cli.py
  - src/py/vacpack/__init__.py
tests:
  - src/py/tests/unit/test_pe.py
  - src/py/tests/unit/test_signing.py
  - src/py/tests/integration/test_onefile_roundtrip.py
estimated_loc: 320
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "81e8e3afd6c4a5a6a1366743b990d9aeb0186b5d"
sources:
  - id: ch04
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch04-signing-and-ci/spec.md"
    title: "Chapter 4 specification"
  - id: trailer
    resource: "repo:src/py/vacpack/trailer.py::verify_onefile_trailer"
    title: "Existing trailer verifier"
  - id: bundler
    resource: "repo:src/py/vacpack/bundler.py::assemble_onefile"
    title: "Existing onefile assembler"
tags:
  - pe
  - signing
  - trailer
  - cli
---

# Task t02: Implement PE parser, signing facade, and CLI/bundler wiring

## Objective & Scope Boundary

Create `src/py/vacpack/pe.py` (Authenticode `DataDirectory[4]` parser) and `src/py/vacpack/signing.py` (cross-platform signing and signature verification facade), wire Mach-O/PE container support into `trailer.py`, `bundler.py`, and `packer.py`, and expose `vacpack sign` and `vacpack verify --check-signature` in `cli.py`.[^ch04][^trailer][^bundler]

## Bounded Read Manifest

- `src/py/vacpack/macho.py`
- `src/py/vacpack/trailer.py`
- `src/py/vacpack/bundler.py`
- `src/py/vacpack/packer.py`
- `src/py/vacpack/cli.py`
- `src/py/vacpack/__init__.py`

## Symbol & Signature Contracts

- `src/py/vacpack/pe.py`: `is_pe64(path: Path) -> bool`, `find_pe_trailer_end(path: Path) -> Optional[int]` (validates `cert_offset + cert_size <= file_size`, probes `pad` in `0..7` requiring all `pad` bytes in `[cert_offset - pad, cert_offset)` are `0x00` AND `[cert_offset - pad - 48, cert_offset - pad - 40)` equals `VACPCK01` so digests ending in `0x00` are never truncated).
- `src/py/vacpack/signing.py`:
  - `SignatureReport` (frozen, `__slots__`): `target_os`, `signed`, `tool`, `details`, `signature_path`.
  - `sign_staged_macho_binaries(staging_dir: Path, config: SignConfig) -> int`.
  - `sign_artifact(path: Path, target: TargetSpec, config: SignConfig) -> SignatureReport`.
  - `verify_signature(path: Path, target: Optional[TargetSpec] = None) -> SignatureReport`.
- `src/py/vacpack/bundler.py`: `assemble_onefile` delegates Mach-O launchers to `inject_macho_payload` and ELF/PE launchers to EOF append.
- `src/py/vacpack/trailer.py`: `verify_onefile_trailer` and `extract_payload_archive` auto-detect Mach-O `__VACPACK`/`__payload`, PE `DataDirectory[4]` bounds, and ELF EOF.
- `src/py/vacpack/cli.py`: add `vacpack sign <artifact> [--target ...] [--mode ...] [--identity ...] [--tool ...] [--entitlements ...] [--notarize] [--notary-profile ...]` and `vacpack verify --check-signature <binary>`.

## Edge Cases & Error Semantics

- `sign_artifact` with `mode="auto"` uses `codesign --force --sign -` on macOS hosts (or pure-Python ad-hoc signature already embedded by `inject_macho_payload` on non-macOS hosts) and no-ops cleanly on unsigned Linux/Windows without failing.
- `sign_artifact` with `mode="sign"` fails with `VacpackError` if the required native signing tool (`codesign`, `signtool`/`osslsigncode`, `cosign`/`gpg`) or identity is missing.
- `verify_onefile_trailer` succeeds on unsigned PE, signed PE (0–7 zero padding bytes), Mach-O `__VACPACK`, and ELF EOF binaries.

## Public-Seam Test Blueprint

- `src/py/tests/unit/test_pe.py`: test `is_pe64` and `find_pe_trailer_end` across unsigned PE, Authenticode-signed PE with 0, 1, 3, and 7 zero padding bytes (including a payload SHA-256 digest ending in `0x00`), and malformed `DataDirectory[4]` bounds.
- `src/py/tests/unit/test_signing.py`: test `sign_artifact` and `verify_signature` command construction for macOS (`codesign` + `notarytool`), Windows (`signtool` / `osslsigncode`), and Linux (`cosign` / `gpg`) with stubbed `subprocess.run` and `shutil.which`, plus real `verify_onefile_trailer` round-trips on synthetic Mach-O and signed PE binaries.
- `src/py/tests/integration/test_onefile_roundtrip.py`: extend integration round-trip test to run on Linux, macOS (verifying `codesign --verify`), and Windows when Go is available.

## Verification

```bash
uv run --no-sync ruff check src/py/vacpack src/py/tests && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync pytest src/py/tests/unit/test_pe.py src/py/tests/unit/test_signing.py src/py/tests/unit/test_trailer.py src/py/tests/unit/test_bundler.py src/py/tests/unit/test_cli.py -q --tb=short
```

## Acceptance Criteria

- Python `verify_onefile_trailer` and Go `readTrailer` agree 1:1 on ELF, Mach-O `__VACPACK`, unsigned PE, and Authenticode-signed PE binaries.
- All new public exports are listed in `src/py/vacpack/__init__.py` with docstrings.

## Notes & Discoveries

Never embed signing credentials or pass secrets through shell strings (`shell=False` everywhere).

[^ch04]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch04-signing-and-ci/spec.md`
[^trailer]: `src/py/vacpack/trailer.py::verify_onefile_trailer`
[^bundler]: `src/py/vacpack/bundler.py::assemble_onefile`
