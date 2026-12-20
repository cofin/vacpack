---
type: testing
title: "Test Suite & Verification"
description: "Canonical test file map and real-artifact testing rules for vacpack."
status: stable
tags: [testing, pytest, go-test]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:36:00Z"
verified:
  - by: "flow/setup"
    at: "2026-12-20T18:36:00Z"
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
---

# Test Suite & Verification

<!-- truth: start -->
All tests exercise real files in temporary directories without mocks.
Python tests live under `src/py/tests/`; Go tests live alongside the launcher in `src/go/launcher/main_test.go`.
<!-- truth: end -->

## Canonical Test Map

| Source Module | Canonical Test File |
| --- | --- |
| `src/py/vacpack/trailer.py`, `src/py/vacpack/bundler.py` | `src/py/tests/test_trailer.py`[^test_trailer] |
| `src/py/vacpack/targets.py`, `src/py/vacpack/elf.py` | `src/py/tests/test_targets.py`[^test_targets] |
| `src/py/vacpack/runtime_cache.py` | `src/py/tests/test_runtime_cache.py`[^test_cache] |
| `src/go/launcher/main.go` | `src/go/launcher/main_test.go`[^go_test] |

[^test_trailer]: `src/py/tests/test_trailer.py`
[^test_targets]: `src/py/tests/test_targets.py`
[^test_cache]: `src/py/tests/test_runtime_cache.py`
[^go_test]: `src/go/launcher/main_test.go`
