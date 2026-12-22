---
type: product
title: "Product Definition"
description: "Core purpose, artifacts, and audience for vacpack."
status: stable
tags: [product, packaging, hermetic]
generated:
  by: "tool:bb-setup"
  at: "2026-12-20T18:36:00Z"
verified:
  - by: "agent:bb-review"
    at: "2026-12-22T15:05:00Z"
    commit: "60d5fdc"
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
One staging pipeline stages a pinned or local Python distribution (with `full`, `standard`, or `minimal` runtime sizing), locked or unlocked dependencies across `uv`, `pylock.toml`, `pdm`, `poetry`, `pipenv`, and `pip`, static frontend assets, and optional companion runtimes (`bun` or `node`) into a reproducible `.tar.gz` or `.tar.zst` archive (with `.sha256` sidecar) and optionally seals that payload into a signed single-file executable.
Downstream consumers package and pre-download apps via CLI (`pack`, `download`, `verify`, `sign`, `runtime`), Python API (`PackConfig`/`pack()`/`download()`), `VacpackPlugin` entry points, or Hatch (`hatch build -t onefile`) without installing Go or Rust locally.
<!-- truth: end -->

## Artifacts

- **Relocatable archive (`.tar.gz` or `.tar.zst`)**: Pinned or local CPython runtime, locked dependencies, assets, and optional companion runtimes packed reproducibly (`mtime=0` or `SOURCE_DATE_EPOCH`).[^readme]
- **Single-file executable**: Prebuilt static native launcher + byte-identical `.tar.gz` or `.tar.zst` + compact JSON launch config + 48-byte `VACPCK01` trailer (ELF EOF on Linux, Mach-O `__VACPACK`/`__payload` with ad-hoc or Developer ID signature on macOS, Authenticode-safe PE32+ overlay on Windows).[^trailer]
- **Distribution packages**: Six platform-tagged wheels (each bundling only its host launcher and `SHA256SUMS`), one binary-free `py3-none-any` fallback wheel, and one clean sdist containing `src/go/launcher/` and `SHA256SUMS` without compiled launchers.

## Target Consumers

- Python frameworks, fullstack apps, and CLI tools (such as Litestar/Vite apps, desktop bundlers, or CLI tools) that want offline single-file executables without compiling native launchers at package time.
- Operators deploying to Linux, macOS, or Windows hosts without host Python, pip, or network access.
