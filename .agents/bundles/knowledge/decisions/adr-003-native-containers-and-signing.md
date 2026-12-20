---
type: decision
title: "ADR-003: Native Binary Container Framing, Signing & Lazy Build Extensions"
description: "Rationale for pure-Python Mach-O __VACPACK injection, PE Authenticode 0-7 zero-pad magic probing, and lazy vacpack.extensions.hatch entry points."
status: stable
tags: [adr, macho, pe, signing, extensions, zero-deps]
generated:
  by: "agent:flow-learn"
  at: "2026-12-20T21:55:00Z"
verified:
  - by: "agent:flow-learn"
    at: "2026-12-20T21:55:00Z"
    commit: "5769e74"
sources:
  - id: py_macho
    resource: "repo:src/py/vacpack/macho.py::MachOBinary"
    title: "Pure-Python Mach-O __VACPACK injector and ad-hoc signer"
  - id: py_pe
    resource: "repo:src/py/vacpack/pe.py::PEBinary"
    title: "PE32+ Authenticode trailer parser"
  - id: go_format
    resource: "repo:src/go/launcher/trailer_format.go::locateTrailerBounds"
    title: "Go Mach-O/PE/ELF container trailer locator"
  - id: py_hatch
    resource: "repo:src/py/vacpack/extensions/hatch.py::hatch_register_builder"
    title: "Lazy Hatchling build extension"
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Zero runtime dependencies and optional extras"
---

# ADR-003: Native Binary Container Framing, Signing & Lazy Build Extensions

<!-- truth: start -->
- macOS Mach-O binaries embed `[payload][config][u32][VACPCK01]` inside `LC_SEGMENT_64(__VACPACK)`/`section_64(__payload)` before `__LINKEDIT` with a pure-Python Apple-format ad-hoc `LC_CODE_SIGNATURE` so cross-host `darwin-arm64` builds execute without `SIGKILL (137)`.
- Windows PE32+ binaries place the payload and trailer before the Authenticode Certificate Table (`DataDirectory[4]`) and probe `pad` in `0..7` checking both zero bytes and `VACPCK01` magic so payload SHA-256 digests ending in `0x00` are never corrupted.
- Build-backend integration lives in `vacpack.extensions.hatch` with a lazy `hatchling` import and `[project.entry-points.hatch]` registration so `vacpack` retains `dependencies = []`.
<!-- truth: end -->

## Context

`vacpack` must produce signed, executable standalone binaries for Linux, macOS (including Apple Silicon), and Windows from any host OS while keeping zero runtime dependencies (`dependencies = []`) across Python 3.9–3.15.[^pyproject] Appending raw payload bytes after EOF works on Linux ELF, but fails on macOS (Apple Silicon kills unsigned or post-`__LINKEDIT` binaries with `SIGKILL (137)` and `codesign` rejects trailing bytes) and breaks on Windows once Authenticode signing appends a PKCS#7 certificate table after EOF.[^py_macho][^py_pe] Separately, `uv_build` provides no custom build-target plugin hook, whereas Hatchling exposes a `pluggy` builder hook.

## Decision

1. **Pure-Python Mach-O `__VACPACK` Injection & Ad-Hoc Signing**: `MachOBinary.inject_payload` strips any stale `LC_CODE_SIGNATURE`, inserts `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` immediately before `__LINKEDIT`, shifts all 9 offset-bearing load commands by the page-aligned delta (`0x4000` arm64 / `0x1000` x86_64), computes the closed-form SuperBlob size, and appends an 88-byte big-endian `CS_CodeDirectory` v`0x20400` ad-hoc signature (`CS_ADHOC | CS_LINKER_SIGNED`).[^py_macho] Go reads the section directly via `debug/macho`.[^go_format]
2. **PE Authenticode 0–7 Zero-Pad Magic Probe**: Both `PEBinary.find_trailer_end` and Go `locatePEBounds` read `OptionalHeader64.DataDirectory[4]` and probe `pad` in `0..7` requiring both all `pad` bytes to be `0x00` and the 8 bytes at `cert_offset - pad - 48` to equal `VACPCK01`.[^py_pe][^go_format]
3. **Lazy Optional Build Extensions**: Hatchling targets (`onefile`, `vacpack`) live under `src/py/vacpack/extensions/hatch.py`, decorate `hatch_register_builder` with the `hatch_impl` `pluggy` marker, and import `hatchling` only when Hatch invokes the builder (`vacpack[hatch]`).[^py_hatch]

## Alternatives Rejected

- **Appending Mach-O payloads at EOF**: Rejected because macOS `codesign` fails and Apple Silicon kernels terminate modified binaries with `SIGKILL (137)`.
- **Using `LIEF` or requiring `codesign` on macOS hosts**: Rejected because `LIEF` breaks `dependencies = []` and prevents cross-host Linux/Windows builds targeting `darwin-arm64`.
- **Blindly calling `rstrip(b"\x00")` before PE `DataDirectory[4]`**: Rejected because 1 in 256 SHA-256 payload digests ends in `0x00`, which would truncate the trailer and fail verification.
- **Adding `hatchling` or `tomli` to core `dependencies`**: Rejected because standalone `vacpack` users on Python 3.11+ need zero runtime dependencies.

## Consequences

- Cross-host builds on Linux can emit valid ad-hoc signed `darwin-arm64` executables and Authenticode-ready Windows `.exe` binaries without native SDKs.
- Post-signing digest recomputation is mandatory whenever `ArtifactSigner.sign()` modifies a binary in place (`Packer._emit_outputs` computes `onefile_sha256` and writes `.sha256` after signing).
- Both Python and Go container parsers must stay synchronized when modifying trailer or Mach-O/PE layout constants.

[^py_macho]: `src/py/vacpack/macho.py::MachOBinary`
[^py_pe]: `src/py/vacpack/pe.py::PEBinary`
[^go_format]: `src/go/launcher/trailer_format.go::locateTrailerBounds`
[^py_hatch]: `src/py/vacpack/extensions/hatch.py::hatch_register_builder`
[^pyproject]: `pyproject.toml`
