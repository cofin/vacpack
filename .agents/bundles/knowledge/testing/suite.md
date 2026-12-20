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
    resource: "repo:src/py/tests/test_trailer.py"
    title: "Trailer round-trip tests"
  - id: test_targets
    resource: "repo:src/py/tests/test_targets.py"
    title: "Target and ELF tests"
  - id: test_cache
    resource: "repo:src/py/tests/test_runtime_cache.py"
    title: "Runtime cache tests"
  - id: go_test
    resource: "repo:src/go/launcher/main_test.go"
    title: "Go launcher unit tests"
  - id: py_cli
    resource: "repo:src/py/vacpack/cli.py::main"
    title: "CLI entrypoint"
  - id: go_lock
    resource: "repo:src/go/launcher/lock_unix.go::withExclusiveLock"
    title: "Unix lock adapter"
---

# Test Suite & Verification

<!-- truth: start -->
- All tests exercise real files in `tmp_path` or `t.TempDir()` without mocked I/O or mocked modules.
- Python tests live under `src/py/tests/`; Go tests live alongside the launcher in `src/go/launcher/main_test.go`.
- Use `monkeypatch.setenv` for environment-variable isolation in Python cache tests.
<!-- truth: end -->

## Canonical Test Map

| Source Module | Canonical Test File | Coverage Notes |
| --- | --- | --- |
| `src/py/vacpack/trailer.py`, `src/py/vacpack/bundler.py`, `src/py/vacpack/errors.py` | `src/py/tests/test_trailer.py`[^test_trailer] | Round-trip assembly, SHA-256 tamper rejection, magic/config validation |
| `src/py/vacpack/targets.py`, `src/py/vacpack/elf.py` | `src/py/tests/test_targets.py`[^test_targets] | Known/unknown target resolution and non-ELF handling |
| `src/py/vacpack/runtime_cache.py` | `src/py/tests/test_runtime_cache.py`[^test_cache] | Cache inspection, dry-run prune, and active-hash retention |
| `src/py/vacpack/cli.py` | `src/py/tests/test_cli.py` (add when editing `cli.py`)[^py_cli] | Invoke `main(argv)` directly against real `tmp_path` fixtures |
| `src/go/launcher/main.go`, `src/go/launcher/lock_unix.go` | `src/go/launcher/main_test.go`[^go_test][^go_lock] | Trailer round-trip, bad magic, locked extraction, cache hit, env scrubbing |

## Fast Failing Test Commands

```bash
uv run --no-sync pytest src/py/tests/test_trailer.py -q
uv run --no-sync pytest src/py/tests/test_targets.py -q
uv run --no-sync pytest src/py/tests/test_runtime_cache.py -q
(cd src/go/launcher && go test -race -v ./...)
```

[^test_trailer]: `src/py/tests/test_trailer.py`
[^test_targets]: `src/py/tests/test_targets.py`
[^test_cache]: `src/py/tests/test_runtime_cache.py`
[^go_test]: `src/go/launcher/main_test.go`
[^py_cli]: `src/py/vacpack/cli.py::main`
[^go_lock]: `src/go/launcher/lock_unix.go::withExclusiveLock`
