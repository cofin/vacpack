---
type: pattern
title: "Python & Go Implementation Conventions"
description: "Idiomatic patterns and anti-patterns for atomic packaging, reproducible archives, and trailer parity."
status: stable
tags: [patterns, python, go, conventions]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:flow-learn"
    at: "2026-12-20T21:55:00Z"
    commit: "5769e74"
sources:
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Python lint, zuban, and version config"
  - id: py_bundler
    resource: "repo:src/py/vacpack/bundler.py::assemble_onefile"
    title: "Atomic onefile assembly"
  - id: py_archive
    resource: "repo:src/py/vacpack/bundler.py::archive_distribution"
    title: "Reproducible archive packing"
  - id: py_trailer
    resource: "repo:src/py/vacpack/trailer.py::encode_trailer"
    title: "Python trailer encoder"
  - id: go_trailer
    resource: "repo:src/go/launcher/main.go::readTrailer"
    title: "Go overflow-safe trailer reader"
  - id: go_extract
    resource: "repo:src/go/launcher/main.go::ensureExtracted"
    title: "Go atomic staging extraction"
---

# Python & Go Implementation Conventions

<!-- truth: start -->
- Use `@dataclass(frozen=True)` with explicit `__slots__` on non-defaulted dataclasses (plain `@dataclass(frozen=True)` for defaulted `PackConfig`/`LaunchConfig` to preserve Python 3.9 compatibility) and explicit tuple `__all__` exports across `src/py/vacpack/*.py`.
- Promote assembled binaries and extracted runtimes atomically via temp file/dir + `replace`/`os.Rename`.
- Normalize gzip/tar timestamps and ownership so identical inputs yield byte-identical `.tar.gz` digests.
- Compare unsigned `uint64` sizes before converting to signed `int64` offsets in Go trailer parsing.
- Keep `src/py/vacpack/` syntax compatible with Python 3.9 (`pyproject.toml` `target-version = "py39"`, `zuban` `python_version = "3.9"`, zero runtime deps, zero `from __future__ import annotations`, no inline `#` comments).
<!-- truth: end -->

## Idiomatic Patterns

- **Immutable value objects & explicit exports**: Define data containers with `@dataclass(frozen=True)` (explicit `__slots__` on non-defaulted classes; defaulted `PackConfig`/`LaunchConfig` excluded in `[tool.slotscheck]` for Python 3.9 compatibility) and declare module exports in `__all__` tuples (`LaunchConfig`, `TrailerInfo`, `PackConfig`, `TargetSpec`, `RuntimeCacheEntry`).[^py_trailer][^py_bundler]
  - Anti-pattern: Mutable dicts for trailer or cache metadata. Reason: Weakens strict `zuban` checks and risks accidental mutation between normalization and serialization.
- **Atomic promotion on disk**: `assemble_onefile` writes to `.<name>.tmp`, sets `0o755`, calls `tmp.replace(out)`, and unlinks the temp file in `finally`.[^py_bundler] Go `ensureExtracted` extracts into `os.MkdirTemp(baseDir, ".extract-"+hexHash+"-*")`, writes `.complete`, verifies `isCacheReady`, and promotes via `os.Rename`.[^go_extract]
  - Anti-pattern: Writing directly to the final output binary or target cache directory. Reason: Interrupted builds or extractions leave partial executables or corrupt cache hits.
- **Reproducible tarballs**: `archive_distribution` passes `filename="", mtime=0` to `gzip.GzipFile` and normalizes `uid=0`, `gid=0`, `uname=""`, `gname=""`, and `mtime` (`SOURCE_DATE_EPOCH` or `0`).[^py_archive]
  - Anti-pattern: Default `tarfile.open(..., "w:gz")`. Reason: Embeds host timestamps and UIDs, breaking deterministic SHA-256 digests.
- **Cross-language trailer parity**: Python packs `<I` config length and `<8sQ32s` trailer (`encode_trailer`), while Go checks `configSize` and `PayloadSize` as `uint64` against remaining file bytes before signed `int64` subtraction (`readTrailer`).[^py_trailer][^go_trailer]
  - Anti-pattern: Casting untrusted `uint64` trailer sizes straight to `int64`. Reason: Crafted sizes with bit 63 set turn negative and bypass naive bounds checks.
- **Class-first architecture & lazy extensions**: Organize domain subsystems as slotted classes (`OnefileBundler`, `TrailerCodec`, `RuntimeCache`, `TomlReader`, `Packer`, `MachOBinary`, `PEBinary`, `ArtifactSigner`) with thin top-level function delegates and `*Config` frozen dataclasses (`PackConfig`, `PythonConfig`, `AssetConfig`, `RuntimeConfig`, `SignConfig`). Keep optional build-tool integrations under `vacpack.extensions.*` (`vacpack.extensions.hatch` with `pluggy` `hatch_impl` marker) and load `tomllib` (3.11+) / optional `tomli` (`vacpack[toml]`) lazily inside `TomlReader`.[^pyproject]
- **Mirrored test placement**: Place Go `*_test.go` files beside their `.go` package files (`main_test.go`, `lock_test.go`, `tar_extract_test.go`, `trailer_format_test.go`) per Go convention; mirror `src/py/vacpack/` 1:1 under `src/py/tests/unit/` (including `unit/extensions/test_hatch.py`).[^pyproject]
- **Python 3.9 ceiling & clean prose**: Follow PEP 585 generic builtins (`list[str]`, `tuple[int, int]`), `Optional[T]` / `Union[A, B]` from `typing` (zero `from __future__ import annotations`), string forward references (`"LaunchConfig"`), Google docstrings, and zero inline `#` comments under Ruff `ALL`, `slotscheck`, and strict `zuban`.[^pyproject][^py_trailer]
  - Anti-pattern: PEP 604 `X | Y` or `"X | Y"` union annotations, `dataclass(slots=True)`, PEP 695 `type` aliases, or third-party runtime imports. Reason: Breaks Python 3.9 runtime or `typing.get_type_hints()` evaluation or zero-dependency packaging.

[^pyproject]: `pyproject.toml`
[^py_bundler]: `src/py/vacpack/bundler.py::assemble_onefile`
[^py_archive]: `src/py/vacpack/bundler.py::archive_distribution`
[^py_trailer]: `src/py/vacpack/trailer.py::encode_trailer`
[^go_trailer]: `src/go/launcher/main.go::readTrailer`
[^go_extract]: `src/go/launcher/main.go::ensureExtracted`
