---
type: architecture
title: "Launcher & Trailer Architecture"
description: "Binary framing, deep module boundaries, confined extraction, and environment scrubbing across Python and Go."
status: stable
tags: [architecture, launcher, trailer, security]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:flow-executor"
    at: "2026-12-20T19:30:00Z"
    commit: "977d9fd"
sources:
  - id: go_main
    resource: "repo:src/go/launcher/main.go::readTrailer"
    title: "Go trailer parser"
  - id: go_extract
    resource: "repo:src/go/launcher/main.go::extractTarSafely"
    title: "Confined tar extractor"
  - id: go_lock
    resource: "repo:src/go/launcher/lock_unix.go::withExclusiveLock"
    title: "Unix flock wrapper"
  - id: py_trailer
    resource: "repo:src/py/vacpack/trailer.py::encode_trailer"
    title: "Python trailer encoder"
  - id: py_bundler
    resource: "repo:src/py/vacpack/bundler.py::assemble_onefile"
    title: "Python onefile assembler"
  - id: py_elf
    resource: "repo:src/py/vacpack/elf.py::verify_elf_glibc_ceiling"
    title: "ELF glibc checker"
  - id: py_cache
    resource: "repo:src/py/vacpack/runtime_cache.py::inspect_runtime_environment"
    title: "Runtime cache inspector"
---

# Launcher & Trailer Architecture

<!-- truth: start -->
- Layout: `[Go stub][.tar.gz payload][JSON launch config][uint32 LE config_size][48B VACPCK01 trailer]`.
- The payload remains byte-identical to the standalone `.tar.gz` archive.
- Extraction uses exclusive locking, SHA-256 verification, atomic staging rename, and `os.OpenRoot` confinement.
- Warm starts stat `.complete` and the bundled `python3` executable before `exec`.
<!-- truth: end -->

## Build-to-Exec Flow

```mermaid
flowchart LR
  S["staging_dir"] --> A["archive_distribution"]
  A --> B["assemble_onefile"]
  B --> E["Go stub executable"]
  E --> T["readTrailer"]
  T --> X["ensureExtracted"]
  X --> P["execProcess (python3 -P -s -m)"]
```

## Deep Module & Adapter Boundaries

| Module | Public Interface | Hidden Implementation | Dependency Category |
| --- | --- | --- | --- |
| Trailer Codec | `encode_trailer`, `verify_onefile_trailer`, `extract_payload_archive`; Go `readTrailer`[^py_trailer][^go_main] | `<8sQ32s` + `<I` framing, JSON validation, unsigned bounds checks | In-process |
| Bundler & Stub Assembly | `archive_distribution`, `assemble_onefile`, `compile_go_launcher`, `resolve_stub_binary`, `check_staged_glibc`[^py_bundler] | Reproducible gzip/tar normalization, `.<name>.tmp` atomic replace, `go build` subprocess | Local filesystem + external `go` binary |
| ELF GLIBC Inspector | `extract_elf_glibc_versions`, `verify_elf_glibc_ceiling`[^py_elf] | Pure-Python ELF64 `SHT_GNU_VERNEED` section parsing | In-process |
| Runtime Cache | `inspect_runtime_environment`, `prune_runtime_cache`[^py_cache] | CAS hash classification, recursive byte sizing, stale entry removal | Local filesystem + env vars |
| Static Go Launcher | `run`, `ensureExtracted`, `extractTarSafely`, `buildPythonEnv`; `withExclusiveLock`, `execProcess`[^go_extract][^go_lock] | `os.OpenRoot` file writes, two-pass symlink checks, Unix `flock` / `syscall.Exec` adapter | Local OS adapter (`lock_unix.go`) |

## Runtime Invariants

- Scrubs host Python environment variables (`PYTHONPATH`, `PYTHONHOME`, etc.) and launcher internal env keys before `exec`.[^go_main]
- Rejects absolute paths, `..` traversal, escaping symlinks/hardlinks, and unsupported tar entry types during extraction.[^go_extract]
- Isolates `flock` and `syscall.Exec` behind `withExclusiveLock` and `execProcess` in build-tagged `lock_unix.go`.[^go_lock]

[^go_main]: `src/go/launcher/main.go::readTrailer`
[^go_extract]: `src/go/launcher/main.go::extractTarSafely`
[^go_lock]: `src/go/launcher/lock_unix.go::withExclusiveLock`
[^py_trailer]: `src/py/vacpack/trailer.py::encode_trailer`
[^py_bundler]: `src/py/vacpack/bundler.py::assemble_onefile`
[^py_elf]: `src/py/vacpack/elf.py::verify_elf_glibc_ceiling`
[^py_cache]: `src/py/vacpack/runtime_cache.py::inspect_runtime_environment`
