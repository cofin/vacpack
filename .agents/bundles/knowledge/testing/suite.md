---
type: testing
title: "Test Suite & Verification"
description: "Canonical test file map, dependency boundaries, and real-artifact testing rules for vacpack."
status: stable
tags: [testing, pytest, go-test]
generated:
  by: "tool:bb-setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:bb-review"
    at: "2026-12-20T23:55:00Z"
    commit: "5e009ad"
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
- Python unit tests live under `src/py/tests/unit/` (20 test modules mirroring `src/py/vacpack/`, including `extensions/test_hatch.py`); integration tests live in `src/py/tests/integration/test_onefile_roundtrip.py`; Go tests live alongside package sources in `src/go/launcher/{main,config_json,lock,tar_extract,trailer_format}_test.go`.
- Use `monkeypatch.setenv` for environment-variable isolation in Python cache and target tests.
<!-- truth: end -->

## Canonical Test Map

| Source Module | Canonical Test File | Coverage Notes |
| --- | --- | --- |
| `targets.py`, `runtime_cache.py` | `test_targets.py`[^test_targets], `test_runtime_cache.py`[^test_cache] | All 8 targets, aliases, native host detection, OS cache paths, inspect/prune |
| `config.py`, `plugins.py`, `packer.py`, `extensions/hatch.py` | `test_config.py`[^test_config], `test_plugins.py`, `test_packer.py`, `extensions/test_hatch.py` | `[tool.vacpack]`, `TomlReader`, `download()`, plugin lifecycle, inner-signing copy/rehash, Hatch `pluggy` discovery |
| `distro.py`, `_markers.py`, `_tooling.py`, `assets.py`, `runtimes.py` | `test_distro.py`[^test_distro], `test_assets.py`, `test_runtimes.py` | PBS `20260807` pins, confined tar/zip, PEP 440/508/751 markers, lockfile exporters/readers, `uv`/`pip` installs, assets, `bun`/`node` pins |
| `elf.py`, `compat.py`, `macho.py`, `pe.py`, `signing.py` | `test_elf.py`, `test_compat.py`[^test_compat], `test_macho.py`[^test_macho], `test_pe.py`[^test_pe], `test_signing.py` | ELF/Mach-O/PE checks, `__VACPACK` injection, `is_executable`, PE `0x00` pad probe and `strip_signature`, `notarytool`/`signtool`/`osslsigncode`/`sign.command` |
| `trailer.py`, `bundler.py`, `_download.py`, `cli.py`, `tools/` | `test_trailer.py`[^test_trailer], `test_bundler.py`, `test_cli.py`, `test_tools.py`, `test_docs_sync.py` | Trailer v1/v1-ext, gzip/zstd archiving, pinned launcher fetch and `file://` mirrors, `download` CLI, platform wheels/sdist, docs sync |
| Go launcher & integration | `test_onefile_roundtrip.py`[^test_integration], `src/go/launcher/*_test.go`[^go_test] | Cross-OS launcher round-trip, macOS `codesign --options=runtime` re-sign, Windows Go stub execution and self-signed `signtool` round-trip, Mach-O/PE trailers, Windows tar confinement |

## Fast Failing Test Commands

```bash
uv run --no-sync pytest src/py/tests/unit -q --tb=short
uv run --no-sync pytest src/py/tests/integration -q --tb=short
(cd src/go/launcher && go test -race -v ./...)
```
