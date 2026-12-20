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
  - by: "flow/setup"
    at: "2026-12-20T18:36:00Z"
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
vacpack builds hermetic standalone Python executables and relocatable archives.
One staging pipeline produces a reproducible `.tar.gz` archive and optionally appends it to a prebuilt static launcher stub with a self-describing `VACPCK01` trailer.
Downstream consumers package apps without installing Go or Rust locally.
<!-- truth: end -->

## Artifacts

- **Relocatable archive (`.tar.gz`)**: Pinned CPython runtime, locked dependencies, and application code packed reproducibly (`mtime=0` or `SOURCE_DATE_EPOCH`).[^readme]
- **Single-file executable**: Prebuilt static launcher stub + byte-identical `.tar.gz` + compact JSON launch config + 48-byte `VACPCK01` trailer.[^trailer]

## Target Consumers

- Python frameworks and CLI tools (starting with Vertebra) that want offline single-file executables without compiling native launchers at package time.
- Operators deploying to Linux hosts without host Python, pip, or network access.

[^readme]: `README.md`
[^trailer]: `src/py/vacpack/trailer.py::encode_trailer`
