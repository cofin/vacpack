---
type: architecture
title: "Launcher & Trailer Architecture"
description: "Binary framing, parameterized launch config, confined extraction, and environment scrubbing."
status: stable
tags: [architecture, launcher, trailer, security]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:36:00Z"
verified:
  - by: "flow/setup"
    at: "2026-12-20T18:36:00Z"
sources:
  - id: go_main
    resource: "repo:src/go/launcher/main.go::readTrailer"
    title: "Go trailer parser"
  - id: go_lock
    resource: "repo:src/go/launcher/lock_unix.go::withExclusiveLock"
    title: "Unix flock wrapper"
  - id: py_trailer
    resource: "repo:src/py/vacpack/trailer.py::encode_trailer"
    title: "Python trailer encoder"
  - id: py_elf
    resource: "repo:src/py/vacpack/elf.py::verify_elf_glibc_ceiling"
    title: "ELF glibc checker"
---

# Launcher & Trailer Architecture

<!-- truth: start -->
Layout: `[Go stub][.tar.gz payload][JSON launch config][uint32 LE config_size][48B VACPCK01 trailer]`.
The payload remains byte-identical to the standalone `.tar.gz` archive.
Extraction uses exclusive locking, SHA-256 verification, atomic staging rename, and `os.OpenRoot` confinement.
Warm starts stat `.complete` and the bundled `python3` executable before `exec`.
<!-- truth: end -->

## Module Boundaries

- **Trailer codec (`vacpack.trailer` / `readTrailer`)**: Encodes and parses the trailing config length, UTF-8 JSON `LaunchConfig`, and `<8sQ32s` `VACPCK01` trailer with overflow-safe bounds checks.[^py_trailer][^go_main]
- **Platform lock/exec (`lock_unix.go`)**: Isolates `flock` and `syscall.Exec` behind `withExclusiveLock` and `execProcess` so non-Unix targets can add separate build-tagged files.[^go_lock]
- **GLIBC ceiling check (`vacpack.elf`)**: Parses ELF64 `SHT_GNU_VERNEED` entries in pure Python to enforce `manylinux_2_28` compatibility before packaging.[^py_elf]

## Runtime Invariants

- Scrubs host Python environment variables (`PYTHONPATH`, `PYTHONHOME`, etc.) and launcher internal env keys before `exec`.[^go_main]
- Rejects absolute paths, `..` traversal, symlink escapes, and unsupported tar entry types during extraction.[^go_main]

[^go_main]: `src/go/launcher/main.go::readTrailer`
[^go_lock]: `src/go/launcher/lock_unix.go::withExclusiveLock`
[^py_trailer]: `src/py/vacpack/trailer.py::encode_trailer`
[^py_elf]: `src/py/vacpack/elf.py::verify_elf_glibc_ceiling`
