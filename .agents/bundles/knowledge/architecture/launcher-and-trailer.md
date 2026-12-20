---
type: architecture
title: "Launcher & Trailer Architecture"
description: "Cross-platform binary framing (ELF, Mach-O, PE), deep module boundaries, confined extraction, signing, and environment scrubbing across Python and Go."
status: stable
tags: [architecture, launcher, trailer, security, signing]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:flow-executor"
    at: "2026-12-20T21:30:00Z"
sources:
  - id: go_main
    resource: "repo:src/go/launcher/main.go::readTrailer"
    title: "Go trailer parser"
  - id: go_format
    resource: "repo:src/go/launcher/trailer_format.go::locateTrailerBounds"
    title: "Go format-aware Mach-O/PE/ELF bounds locator"
  - id: go_extract
    resource: "repo:src/go/launcher/tar_extract.go::extractTarSafely"
    title: "Cross-platform confined tar extractor"
  - id: go_lock
    resource: "repo:src/go/launcher/lock_unix.go::withExclusiveLock"
    title: "Unix flock wrapper"
  - id: py_trailer
    resource: "repo:src/py/vacpack/trailer.py::TrailerCodec"
    title: "Python format-aware trailer codec"
  - id: py_macho
    resource: "repo:src/py/vacpack/macho.py::MachOBinary"
    title: "Python Mach-O __VACPACK injector and ad-hoc signer"
  - id: py_pe
    resource: "repo:src/py/vacpack/pe.py::PEBinary"
    title: "Python PE32+ Authenticode trailer parser"
  - id: py_packer
    resource: "repo:src/py/vacpack/packer.py::Packer"
    title: "High-level Packer orchestrator"
---

# Launcher & Trailer Architecture

<!-- truth: start -->
- Framing: Linux ELF appends `[.tar.gz][JSON][u32][48B VACPCK01]` at EOF; macOS Mach-O embeds it inside `LC_SEGMENT_64(__VACPACK)`/`section_64(__payload)` before `__LINKEDIT` with ad-hoc or Developer ID `LC_CODE_SIGNATURE`; Windows PE32+ appends it before the Authenticode Certificate Table (`DataDirectory[4]`).
- Both Python `TrailerCodec` and Go `locateTrailerBounds` probe PE `DataDirectory[4]` with `pad` in `0..7` checking both zero padding bytes and `VACPCK01` magic so digests ending in `0x00` are preserved.
- Extraction uses exclusive locking (`flock` on Unix, Win32 `LockFileEx` on Windows), SHA-256 verification, atomic staging rename (with Defender retry on Windows), and `os.OpenRoot` confinement.
- Warm starts stat `.complete` and the target executable before `exec` (Unix `syscall.Exec`, Windows Job Object child exec).
<!-- truth: end -->

## Build-to-Exec Flow

```mermaid
flowchart LR
  S["PackConfig / Packer"] --> D["distro + assets + runtimes + compat"]
  D --> A["OnefileBundler.archive"]
  A --> B["OnefileBundler.assemble + ArtifactSigner"]
  B --> E["Native launcher (ELF / Mach-O / PE)"]
  E --> T["locateTrailerBounds + readTrailer"]
  T --> X["ensureExtracted (os.OpenRoot)"]
  X --> P["execProcess (python -P -s -m / script / exec)"]
```

## Deep Module & Adapter Boundaries

| Module | Public Interface | Hidden Implementation | Dependency Category |
| --- | --- | --- | --- |
| High-Level Orchestrator | `Packer`, `pack`, `PackConfig`, `TomlReader`, `PluginRegistry`[^py_packer] | `[tool.vacpack]` loading, plugin hooks, staging pipeline, atomic `dir_output` | Local filesystem + `uv` |
| Trailer & Containers | `TrailerCodec`, `MachOBinary`, `PEBinary`; Go `readTrailer`, `locateTrailerBounds`[^py_trailer][^py_macho][^py_pe][^go_main][^go_format] | `<8sQ32s` + `<I` framing, Mach-O `__VACPACK` + ad-hoc SuperBlob, PE `DataDirectory[4]` 0–7 pad probe | In-process |
| Confined Tar & Locking | Go `extractTarSafely`, `withExclusiveLock`, `execProcess`[^go_extract][^go_lock] | `os.OpenRoot`, Windows reserved-name/drive/UNC checks, `flock` vs Win32 `LockFileEx` + Job Object | Local OS adapter (`*_unix.go`, `*_windows.go`) |

## Runtime Invariants

- Scrubs host Python env vars, `VIRTUAL_ENV`, `LD_*`, `DYLD_*`, and `<PREFIX>_RUNTIME_*` (case-insensitively on Windows), defaults `PYTHONDONTWRITEBYTECODE=1`, prepends `path_prepend` onto `PATH`/`Path`, expands `${BUNDLE_ROOT}` in `env`, and exports `<PREFIX>_RUNTIME_DIR`.[^go_main]
- Rejects absolute/UNC paths, `..`, drive colons, Windows reserved device names, trailing dots/spaces, escaping symlinks/hardlinks, and unsupported tar entry types during extraction.[^go_extract]

[^go_main]: `src/go/launcher/main.go::readTrailer`
[^go_format]: `src/go/launcher/trailer_format.go::locateTrailerBounds`
[^go_extract]: `src/go/launcher/tar_extract.go::extractTarSafely`
[^go_lock]: `src/go/launcher/lock_unix.go::withExclusiveLock`
[^py_trailer]: `src/py/vacpack/trailer.py::TrailerCodec`
[^py_macho]: `src/py/vacpack/macho.py::MachOBinary`
[^py_pe]: `src/py/vacpack/pe.py::PEBinary`
[^py_packer]: `src/py/vacpack/packer.py::Packer`
