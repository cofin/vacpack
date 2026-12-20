---
type: Task
id: "project-structure-alignment:ch01:t04"
chapter_id: ch01-package-and-tests
title: "Add integration round-trip test for Go stub and onefile assembly"
description: "Create src/py/tests/integration/test_onefile_roundtrip.py exercising real Go stub compilation and onefile assembly when Go is installed."
status: stable
state: completed
priority: P1
verification_strategy: integration_acceptance
worksheet_format: compact
depends_on:
  - "project-structure-alignment:ch01:t02"
read_set:
  - src/py/vacpack/bundler.py
  - src/py/vacpack/trailer.py
  - src/go/launcher/go.mod
files: []
tests:
  - src/py/tests/integration/__init__.py
  - src/py/tests/integration/test_onefile_roundtrip.py
estimated_loc: 75
plan_revision: 2
plan_commit: "9305321"
claimed_by: null
claimed_at: null
commit: 34214a2
sources:
  - id: pkg_compile
    resource: "repo:src/py/vacpack/bundler.py::compile_go_launcher"
    title: "Go launcher compiler wrapper"
  - id: go_mod
    resource: "repo:src/go/launcher/go.mod"
    title: "Go launcher module root"
tags: [testing, integration, go-launcher]
last_verified_at: "2026-12-20T19:12:36.160Z"
last_verified_commit: 34214a2
---

# Task: Add Integration Round-Trip Test for Go Stub and Onefile Assembly

## Objective & Scope Boundary

Create `src/py/tests/integration/__init__.py` and `src/py/tests/integration/test_onefile_roundtrip.py` marked `@pytest.mark.integration` to verify real `compile_go_launcher`[^pkg_compile] + `assemble_onefile` + `verify_onefile_trailer` end-to-end when `go` is installed on disk[^go_mod].

## Bounded Read Manifest

- `src/py/vacpack/bundler.py`, `src/py/vacpack/trailer.py`, `src/go/launcher/go.mod`

## Contracts & Edge Cases

- If `shutil.which("go") is None`, skip cleanly with `pytest.skip("go toolchain not installed")`.
- On any OS with `go` installed, cross-compile the Linux stub via `compile_go_launcher`, assemble a onefile binary in `tmp_path`, and verify it with `verify_onefile_trailer`.
- On Linux hosts matching the compiled target arch, additionally execute the assembled binary with a stub `python3` shell script in `tmp_path` and `<PREFIX>_RUNTIME_HOME` pointed to a `tmp_path` subdirectory (so `src/go/launcher/main.go::resolveRuntimeBase` never writes to `~/.<app>/runtime`), and verify stdout and `.complete` extraction.
- `@pytest.mark.integration` may emit `PytestUnknownMarkWarning` during Chapter 1 verification until `ch02:t01` registers `unit` and `integration` markers in `[tool.pytest.ini_options]`.

## Test Matrix

- `test_compile_go_stub_and_verify_onefile`: compiles real stub, assembles, verifies SHA-256 and `LaunchConfig` (skips cleanly when `go` absent).

## Verification

```bash
uv run --no-sync ruff check src/py && uv run --no-sync pytest src/py/tests/integration -q --tb=short
```

## Acceptance Criteria

- `src/py/tests/integration/test_onefile_roundtrip.py` passes or skips cleanly when `go` is absent without errors.

[^pkg_compile]: `src/py/vacpack/bundler.py::compile_go_launcher`
[^go_mod]: `src/go/launcher/go.mod`
