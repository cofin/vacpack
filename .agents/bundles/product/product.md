---
type: product
title: "Product Definition"
description: "Core purpose, artifacts, and audience for vacpack."
status: stable
tags: [product, packaging, hermetic]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:36:00Z"
verified:
  - by: "agent:flow-executor"
    at: "2026-12-20T21:30:00Z"
sources:
  - id: readme
    resource: "repo:README.md"
    title: "vacpack README"
  - id: trailer
    resource: "repo:src/py/vacpack/trailer.py::encode_trailer"
    title: "VACPCK01 trailer framing"
---

# Product Definition

<!-- truth: start -->
vacpack builds hermetic standalone Python executables and relocatable archives for Linux (gnu and musl), macOS, and Windows.
One staging pipeline stages a pinned or local Python distribution, locked `uv` dependencies, static frontend assets, and optional companion runtimes (`bun` or `node`) into a reproducible `.tar.gz` archive and optionally seals that payload into a signed single-file executable.
Downstream consumers package apps via CLI, Python API (`PackConfig`/`pack()`), `VacpackPlugin` entry points, or Hatch (`hatch build -t onefile`) without installing Go or Rust locally.
<!-- truth: end -->

## Artifacts

- **Relocatable archive (`.tar.gz`)**: Pinned or local CPython runtime, locked dependencies, assets, and optional companion runtimes packed reproducibly (`mtime=0` or `SOURCE_DATE_EPOCH`).[^readme]
- **Single-file executable**: Prebuilt static native launcher + byte-identical `.tar.gz` + compact JSON launch config + 48-byte `VACPCK01` trailer (ELF EOF on Linux, Mach-O `__VACPACK`/`__payload` with ad-hoc or Developer ID signature on macOS, Authenticode-safe PE32+ overlay on Windows).[^trailer]

## Target Consumers

- Python frameworks, fullstack apps, and CLI tools (such as Litestar/Vite apps and Vertebra) that want offline single-file executables without compiling native launchers at package time.
- Operators deploying to Linux, macOS, or Windows hosts without host Python, pip, or network access.

[^readme]: `README.md`
[^trailer]: `src/py/vacpack/trailer.py::encode_trailer`
