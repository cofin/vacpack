---
type: Spec
parent_flow: project-structure-alignment
chapter_id: ch01-package-and-tests
title: "Chapter 01: Python Package Hygiene & Canonical Test Layout"
description: "Rename errors.py to exceptions.py, add py.typed, __metadata__.py, and __main__.py, fix bundler.__all__, and split tests into unit/ and integration/."
status: stable
state: completed
planning_quality: standard
planning_degraded_reason: null
planning_status: complete
depends_on_chapters: []
replan_trigger: null
plan_revision: 2
plan_commit: "9305321"
current_task: null
last_verified_checkpoint: "987aace"
last_reviewed_commit: c3af897
generated:
  by: "flow/spec"
  at: "2026-12-20T19:00:00Z"
verified:
  - by: "agent:flow-planner"
    at: "2026-12-20T19:00:00Z"
    commit: "9305321"
sources:
  - id: pkg_errors
    resource: "repo:src/py/vacpack/exceptions.py"
    title: "Exceptions module (renamed from errors.py)"
  - id: pkg_init
    resource: "repo:src/py/vacpack/__init__.py"
    title: "Public package exports"
  - id: pkg_bundler
    resource: "repo:src/py/vacpack/bundler.py::check_staged_glibc"
    title: "Bundler module exporting check_staged_glibc in __all__"
  - id: pkg_cli
    resource: "repo:src/py/vacpack/cli.py::main"
    title: "CLI entrypoint"
  - id: test_trailer
    resource: "repo:src/py/tests/unit/test_trailer.py"
    title: "Unit trailer tests"
tags: [packaging, exceptions, testing, python]
---

# Chapter 01: Python Package Hygiene & Canonical Test Layout

<!-- truth: start -->
- Clean-break rename `src/py/vacpack/errors.py` to `src/py/vacpack/exceptions.py` with zero compatibility shim.
- Add `py.typed`, `__metadata__.py`, and `__main__.py`, export `__project__`/`__version__` in `__init__.py`, and add `"check_staged_glibc"` to `bundler.__all__`.
- Migrate flat `src/py/tests/test_*.py` into `src/py/tests/{__init__.py,conftest.py,fixtures/,unit/,integration/}` with real-file tests only.
- `t03` (unit suite) and `t04` (integration suite) touch disjoint paths and run in parallel after `t02`.
<!-- truth: end -->

## 1. Specification, Context & Provenance

This chapter delivers Requirements `R1`, `R2`, and `R3` from the root spec (`../../spec.md`), establishing a clean, typed, import-sound Python package and canonical test hierarchy before Chapter 2 switches the linter/typechecker stack to Ruff `ALL` and `zuban`.[^pkg_errors][^pkg_init][^pkg_bundler][^pkg_cli][^test_trailer]

## 2. Requirements, Concrete Contracts & Architecture

- **R1**: Replace `src/py/vacpack/errors.py` with `src/py/vacpack/exceptions.py`, update every internal and test import, and delete `errors.py`.
- **R2**: Add `src/py/vacpack/py.typed`, `src/py/vacpack/__metadata__.py` (`__project__ = "vacpack"`, `__version__ = "0.1.0"`), and `src/py/vacpack/__main__.py` (`run_cli() -> NoReturn`); export `__project__` and `__version__` in `vacpack.__init__.__all__` and `"check_staged_glibc"` in `vacpack.bundler.__all__`.
- **R3**: Create `src/py/tests/{__init__.py,conftest.py,fixtures/__init__.py,unit/__init__.py,integration/__init__.py}`, move existing unit tests to `src/py/tests/unit/`, add unit tests for `bundler`, `elf`, and `cli`, and add `src/py/tests/integration/test_onefile_roundtrip.py` marked `@pytest.mark.integration`.

### Non-Goals / Out-of-Scope

- No edits to `pyproject.toml`, `Makefile`, `src/go/launcher/`, or `.agents/bundles/knowledge/**` (owned by Chapters 2 and 3).

### Failure Modes / Invariants

- Every task leaves the package importable and existing tests green.
- Zero mocked filesystem I/O in unit or integration tests (`tmp_path` and `monkeypatch.setenv` only).
- `test_onefile_roundtrip.py` skips cleanly when `go` is absent, cross-compiles and verifies on any OS with `go` installed, and skips binary execution on non-Linux hosts.

## 3. Documentation & OKF Knowledge Plan

Chapter 1 modifies Python source and tests only; user docs and `.agents/` OKF knowledge updates for `exceptions.py` and the new test tree are tracked in root `spec.md` Section 3 and executed in `ch03:t04`.

## 4. Requirement-to-Task Traceability Matrix

| Requirement | Task ID | Target Verification |
| --- | --- | --- |
| R1 (`errors.py` &rarr; `exceptions.py`) | `project-structure-alignment:ch01:t01` | `uv run --no-sync pytest src/py/tests -q --tb=short` |
| R2 (`py.typed`, `__metadata__`, `__main__`, `__all__`) | `project-structure-alignment:ch01:t01`, `project-structure-alignment:ch01:t02` | `uv run --no-sync pytest src/py/tests/unit/test_cli.py -q --tb=short` |
| R3 (`unit/` + `integration/` test tree & coverage) | `project-structure-alignment:ch01:t03`, `project-structure-alignment:ch01:t04` | `uv run --no-sync pytest src/py/tests/unit -q --tb=short` |

## 5. Implementation Plan

- [x] [f7bf367] `project-structure-alignment:ch01:t01` — Rename `errors.py` to `exceptions.py`, update imports, and fix `bundler.__all__` (tasks/t01-exceptions-rename-and-imports.md)
- [x] [b211f86] `project-structure-alignment:ch01:t02` — Add `py.typed`, `__metadata__.py`, and `__main__.py` (tasks/t02-package-markers-and-main.md)
- [x] [e19290f] `project-structure-alignment:ch01:t03` — Migrate flat tests into `src/py/tests/unit/` and add `bundler`/`elf`/`cli` tests (tasks/t03-unit-test-layout-and-coverage.md)
- [x] [34214a2] `project-structure-alignment:ch01:t04` — Add `src/py/tests/integration/test_onefile_roundtrip.py` (tasks/t04-integration-roundtrip-suite.md)

### Chapter / Phase Recovery Checkpoint

```bash
uv run --no-sync ruff check src/py && uv run --no-sync pytest src/py/tests/unit -q --tb=short
```

## 6. Current State & Remaining Plan Snapshot

- **State**: `completed` (`4/4` tasks complete; verified at `987aace` with `22 passed` unit tests, `ruff check`, `ruff format --check`, and `mypy`).
- **Next Action**: Stamp chapter review and advance to `ch02-tooling-and-quality`.

[^pkg_errors]: `src/py/vacpack/exceptions.py`
[^pkg_init]: `src/py/vacpack/__init__.py`
[^pkg_bundler]: `src/py/vacpack/bundler.py::check_staged_glibc`
[^pkg_cli]: `src/py/vacpack/cli.py::main`
[^test_trailer]: `src/py/tests/unit/test_trailer.py`
