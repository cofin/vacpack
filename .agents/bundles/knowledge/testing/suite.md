---
type: testing
title: "Test Suite & Verification"
description: "Canonical test file map, dependency boundaries, and real-artifact testing rules for vacpack."
status: stable
tags: [testing, pytest, go-test]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:flow-executor"
    at: "2026-12-20T21:30:00Z"
sources:
  - id: test_trailer
    resource: "repo:src/py/tests/unit/test_trailer.py"
    title: "Trailer round-trip tests"
  - id: test_targets
    resource: "repo:src/py/tests/unit/test_targets.py"
    title: "8-target resolution tests"
  - id: test_cache
    resource: "repo:src/py/tests/unit/test_runtime_cache.py"
    title: "OS-standard runtime cache tests"
  - id: test_config
    resource: "repo:src/py/tests/unit/test_config.py"
    title: "PackConfig and TomlReader tests"
  - id: test_distro
    resource: "repo:src/py/tests/unit/test_distro.py"
    title: "Python distro and uv staging tests"
  - id: test_compat
    resource: "repo:src/py/tests/unit/test_compat.py"
    title: "ELF, Mach-O, and PE compatibility tests"
  - id: test_macho
    resource: "repo:src/py/tests/unit/test_macho.py"
    title: "Mach-O __VACPACK injection and ad-hoc signing tests"
  - id: test_pe
    resource: "repo:src/py/tests/unit/test_pe.py"
    title: "PE Authenticode trailer tests"
  - id: test_integration
    resource: "repo:src/py/tests/integration/test_onefile_roundtrip.py"
    title: "Multi-OS launcher round-trip integration tests"
  - id: go_test
    resource: "repo:src/go/launcher/trailer_format_test.go"
    title: "Go Mach-O and PE trailer unit tests"
---

# Test Suite & Verification

<!-- truth: start -->
- All tests exercise real files and archives in `tmp_path` or `t.TempDir()` without mocking filesystem I/O.
- Python unit tests live under `src/py/tests/unit/` (18 test modules mirroring `src/py/vacpack/`, including `extensions/test_hatch.py`); integration tests live in `src/py/tests/integration/test_onefile_roundtrip.py`; Go tests live alongside package sources in `src/go/launcher/{main,lock,tar_extract,trailer_format}_test.go`.
- Use `monkeypatch.setenv` for environment-variable isolation in Python cache and target tests.
<!-- truth: end -->

## Canonical Test Map

| Source Module | Canonical Test File | Coverage Notes |
| --- | --- | --- |
| `targets.py`, `runtime_cache.py` | `test_targets.py`[^test_targets], `test_runtime_cache.py`[^test_cache] | All 8 targets, aliases, native host detection, OS cache paths, inspect/prune |
| `config.py`, `plugins.py`, `packer.py`, `extensions/hatch.py` | `test_config.py`[^test_config], `test_plugins.py`, `test_packer.py`, `extensions/test_hatch.py` | `[tool.vacpack]`, `TomlReader`, plugin lifecycle, Hatch `pluggy` discovery |
| `distro.py`, `assets.py`, `runtimes.py` | `test_distro.py`[^test_distro], `test_assets.py`, `test_runtimes.py` | PBS `20260807` pins, confined tar/zip, `uv` commands, assets, `bun`/`node` pins |
| `elf.py`, `compat.py`, `macho.py`, `pe.py`, `signing.py` | `test_elf.py`, `test_compat.py`[^test_compat], `test_macho.py`[^test_macho], `test_pe.py`[^test_pe], `test_signing.py` | ELF/Mach-O/PE checks, `__VACPACK` injection, ad-hoc signing, PE `0x00` pad probe |
| `trailer.py`, `bundler.py`, `cli.py`, `tools/` | `test_trailer.py`[^test_trailer], `test_bundler.py`, `test_cli.py`, `test_tools.py`, `test_docs_sync.py` | Trailer v1/v1-ext, deterministic archiving, CLI, 6-launcher wheels, docs sync |
| Go launcher & integration | `test_onefile_roundtrip.py`[^test_integration], `src/go/launcher/*_test.go`[^go_test] | Cross-OS launcher round-trip, `codesign --verify`, Mach-O/PE trailers, Windows tar confinement |

## Fast Failing Test Commands

```bash
uv run --no-sync pytest src/py/tests/unit -q --tb=short
uv run --no-sync pytest src/py/tests/integration -q --tb=short
(cd src/go/launcher && go test -race -v ./...)
```

[^test_trailer]: `src/py/tests/unit/test_trailer.py`
[^test_targets]: `src/py/tests/unit/test_targets.py`
[^test_cache]: `src/py/tests/unit/test_runtime_cache.py`
[^test_config]: `src/py/tests/unit/test_config.py`
[^test_distro]: `src/py/tests/unit/test_distro.py`
[^test_compat]: `src/py/tests/unit/test_compat.py`
[^test_macho]: `src/py/tests/unit/test_macho.py`
[^test_pe]: `src/py/tests/unit/test_pe.py`
[^test_integration]: `src/py/tests/integration/test_onefile_roundtrip.py`
[^go_test]: `src/go/launcher/trailer_format_test.go`
