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
  - by: "agent:flow-setup"
    at: "2026-12-20T18:45:00Z"
    commit: "9305321"
sources:
  - id: test_trailer
    resource: "repo:src/py/tests/unit/test_trailer.py"
    title: "Trailer round-trip tests"
  - id: test_targets
    resource: "repo:src/py/tests/unit/test_targets.py"
    title: "Target resolution tests"
  - id: test_cache
    resource: "repo:src/py/tests/unit/test_runtime_cache.py"
    title: "Runtime cache tests"
  - id: test_bundler
    resource: "repo:src/py/tests/unit/test_bundler.py"
    title: "Bundler, glibc, and stub tests"
  - id: test_elf
    resource: "repo:src/py/tests/unit/test_elf.py"
    title: "Synthetic ELF64 glibc tests"
  - id: test_cli
    resource: "repo:src/py/tests/unit/test_cli.py"
    title: "CLI and metadata unit tests"
  - id: test_integration
    resource: "repo:src/py/tests/integration/test_onefile_roundtrip.py"
    title: "Go stub round-trip integration tests"
  - id: go_test
    resource: "repo:src/go/launcher/main_test.go"
    title: "Go launcher unit tests"
  - id: go_lock
    resource: "repo:src/go/launcher/lock_unix.go::withExclusiveLock"
    title: "Unix lock adapter"
---

# Test Suite & Verification

<!-- truth: start -->
- All tests exercise real files in `tmp_path` or `t.TempDir()` without mocked I/O or mocked modules.
- Python tests live under `src/py/tests/{unit,integration}/` with shared helpers in `src/py/tests/conftest.py`; Go tests live alongside the launcher in `src/go/launcher/main_test.go`.
- Use `monkeypatch.setenv` for environment-variable isolation in Python cache tests.
<!-- truth: end -->

## Canonical Test Map

| Source Module | Canonical Test File | Coverage Notes |
| --- | --- | --- |
| `src/py/vacpack/trailer.py`, `src/py/vacpack/exceptions.py` | `src/py/tests/unit/test_trailer.py`[^test_trailer] | Round-trip assembly, SHA-256 tamper rejection, magic/config validation |
| `src/py/vacpack/bundler.py` | `src/py/tests/unit/test_bundler.py`[^test_bundler] | Deterministic archive hashes, `verify_file_sha256`, `check_staged_glibc`, `resolve_launcher_binary` |
| `src/py/vacpack/elf.py` | `src/py/tests/unit/test_elf.py`[^test_elf] | Non-ELF handling and synthetic ELF64 `SHT_GNU_VERNEED` ceiling checks |
| `src/py/vacpack/targets.py` | `src/py/tests/unit/test_targets.py`[^test_targets] | Known/unknown target resolution |
| `src/py/vacpack/runtime_cache.py` | `src/py/tests/unit/test_runtime_cache.py`[^test_cache] | Cache inspection, dry-run prune, and active-hash retention |
| `src/py/vacpack/cli.py`, `__metadata__.py`, `__main__.py` | `src/py/tests/unit/test_cli.py`[^test_cli] | `pack`, `verify`, `runtime`, `build-stub` errors, `python -m vacpack`, `py.typed` |
| `tools/hooks/`, `tools/scripts/` | `src/py/tests/unit/test_tools.py` | `no_future_annotations` AST hook and `verify_wheel` checks |
| Go stub + onefile round-trip | `src/py/tests/integration/test_onefile_roundtrip.py`[^test_integration] | Real `compile_go_launcher` + `assemble_onefile` + Linux execution (skips when `go` absent) |
| `src/go/launcher/main.go`, `src/go/launcher/lock_unix.go` | `src/go/launcher/main_test.go`[^go_test][^go_lock] | Trailer round-trip, bad magic, locked extraction, cache hit, env scrubbing |

## Fast Failing Test Commands

```bash
uv run --no-sync pytest src/py/tests/unit -q --tb=short
uv run --no-sync pytest src/py/tests/integration -q --tb=short
(cd src/go/launcher && go test -race -v ./...)
```

[^test_trailer]: `src/py/tests/unit/test_trailer.py`
[^test_targets]: `src/py/tests/unit/test_targets.py`
[^test_cache]: `src/py/tests/unit/test_runtime_cache.py`
[^test_bundler]: `src/py/tests/unit/test_bundler.py`
[^test_elf]: `src/py/tests/unit/test_elf.py`
[^test_cli]: `src/py/tests/unit/test_cli.py`
[^test_integration]: `src/py/tests/integration/test_onefile_roundtrip.py`
[^go_test]: `src/go/launcher/main_test.go`
[^go_lock]: `src/go/launcher/lock_unix.go::withExclusiveLock`
