---
type: decision
title: "ADR-001: Parameterized VACPCK01 Trailer and Prebuilt Static Go Stub"
description: "Embed launch metadata in a self-describing trailer appended to a reusable static Go launcher stub instead of compiling per-app launchers."
status: stable
tags: [decision, adr, trailer, launcher]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:flow-setup"
    at: "2026-12-20T18:45:00Z"
    commit: "9305321"
sources:
  - id: readme
    resource: "repo:README.md"
    title: "vacpack design and binary layout"
  - id: py_trailer
    resource: "repo:src/py/vacpack/trailer.py::encode_trailer"
    title: "Python VACPCK01 trailer encoder"
  - id: go_trailer
    resource: "repo:src/go/launcher/main.go::readTrailer"
    title: "Go VACPCK01 trailer parser"
  - id: gomod
    resource: "repo:src/go/launcher/go.mod"
    title: "Zero-dependency Go 1.24 module"
---

# ADR-001: Parameterized VACPCK01 Trailer and Prebuilt Static Go Stub

<!-- truth: start -->
- One prebuilt static Go stub (`CGO_ENABLED=0`, Go 1.24+ stdlib only) per OS/arch serves any Python app.
- Launch settings live in a compact UTF-8 JSON block + 4-byte LE length + 48-byte `VACPCK01` trailer behind a byte-identical `.tar.gz` payload.
- Downstream packagers ship standalone executables without installing Go or Rust locally.
<!-- truth: end -->

## Context

Packaging standalone Python executables typically requires compiling a native launcher per application at build time or shipping dynamically linked binaries sensitive to host glibc versions. vacpack targets offline Linux hosts and downstream Python packagers that must assemble onefile binaries in pure Python without a local Go or Rust toolchain.[^readme]

## Decision

1. Prebuild one static Go 1.24+ standard-library launcher stub per target OS/architecture (`CGO_ENABLED=0 -trimpath -ldflags="-s -w"`) and ship those stubs inside the vacpack wheel.[^gomod]
2. Assemble onefile binaries by concatenating `[Go stub][.tar.gz payload][UTF-8 LaunchConfig JSON][uint32 LE config_size][48-byte VACPCK01 trailer]` (`magic + uint64 LE payload_size + 32-byte raw SHA-256`).[^py_trailer][^go_trailer]
3. Keep the embedded `.tar.gz` byte-identical to the standalone relocatable archive so one staging pipeline serves both distribution formats.[^readme]

## Consequences

- **Positive**: Pure-Python assembly in milliseconds, zero native compiler requirement for consumers, static ELF stub with zero host glibc dependency, and identical SHA-256 verification across standalone archives and onefile payloads.
- **Trade-off**: Assembled executables must never be post-processed with `strip` or `objcopy`, and both Python (`trailer.py`) and Go (`main.go`) must maintain strict byte-layout parity.[^py_trailer][^go_trailer]

## Rejected Alternatives

- **Per-app Go/Rust compilation at package time**: Rejected because it forces every downstream CI and developer machine to install and pin a native compiler toolchain.
- **Compile-time `-ldflags -X` constants**: Rejected because baking `app_name` or `python_module` into the stub prevents reusing one prebuilt stub across applications.
- **Custom ELF sections for payload embedding**: Rejected because ELF section rewriting complicates pure-Python assembly and breaks direct byte-identical `.tar.gz` appending.

[^readme]: `README.md`
[^py_trailer]: `src/py/vacpack/trailer.py::encode_trailer`
[^go_trailer]: `src/go/launcher/main.go::readTrailer`
[^gomod]: `src/go/launcher/go.mod`
