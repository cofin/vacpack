---
type: Task
id: "project-structure-alignment:ch01:t01"
chapter_id: ch01-package-and-tests
title: "Rename errors.py to exceptions.py, update imports, and fix bundler.__all__"
description: "Replace src/py/vacpack/errors.py with exceptions.py, update all internal and test imports, and export check_staged_glibc in bundler.__all__."
status: stable
state: completed
priority: P1
verification_strategy: behavior_tdd
worksheet_format: full
depends_on: []
read_set:
  - src/py/vacpack/errors.py
  - src/py/vacpack/__init__.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/cli.py
  - src/py/vacpack/elf.py
  - src/py/vacpack/targets.py
  - src/py/vacpack/trailer.py
  - src/py/tests/test_targets.py
  - src/py/tests/test_trailer.py
files:
  - src/py/vacpack/exceptions.py
  - src/py/vacpack/errors.py
  - src/py/vacpack/__init__.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/cli.py
  - src/py/vacpack/elf.py
  - src/py/vacpack/targets.py
  - src/py/vacpack/trailer.py
tests:
  - src/py/tests/test_targets.py
  - src/py/tests/test_trailer.py
estimated_loc: 45
plan_revision: 2
plan_commit: "9305321"
claimed_by: null
claimed_at: null
commit: f7bf367
sources:
  - id: pkg_errors
    resource: "repo:src/py/vacpack/exceptions.py"
    title: "Exceptions module"
  - id: pkg_bundler
    resource: "repo:src/py/vacpack/bundler.py::check_staged_glibc"
    title: "Bundler module exports"
tags: [exceptions, refactor, exports]
last_verified_at: "2026-12-20T19:10:53.384Z"
last_verified_commit: f7bf367
---

# Task: Rename `errors.py` to `exceptions.py`, Update Imports, and Fix `bundler.__all__`

## Objective & Scope Boundary

Create `src/py/vacpack/exceptions.py` with `VacpackError` and `VacpackIntegrityError`, delete `src/py/vacpack/errors.py`[^pkg_errors], update every import from `vacpack.errors` to `vacpack.exceptions`, and add `"check_staged_glibc"` to `src/py/vacpack/bundler.py::__all__`[^pkg_bundler]. Do not keep an `errors.py` shim.

## Bounded Read Manifest

- `src/py/vacpack/errors.py`, `__init__.py`, `bundler.py`, `cli.py`, `elf.py`, `targets.py`, `trailer.py`
- `src/py/tests/test_targets.py`, `src/py/tests/test_trailer.py`

## Symbol & Signature Contracts

- `src/py/vacpack/exceptions.py` defines `__all__ = ("VacpackError", "VacpackIntegrityError")`, `class VacpackError(RuntimeError)`, and `class VacpackIntegrityError(VacpackError)`.
- `src/py/vacpack/bundler.py::__all__` includes `"check_staged_glibc"`.
- `src/py/vacpack/__init__.py` re-exports `VacpackError` and `VacpackIntegrityError` from `vacpack.exceptions`.

## Edge Cases & Error Semantics

- `VacpackIntegrityError` remains a subclass of `VacpackError`, which remains a subclass of `RuntimeError`.
- Importing `vacpack.errors` raises `ModuleNotFoundError` (clean break).

## Public-Seam Test Blueprint

- Existing tests in `src/py/tests/test_targets.py` and `src/py/tests/test_trailer.py` import `VacpackError` and `VacpackIntegrityError` from `vacpack.exceptions` and pass unchanged.

## Verification

```bash
uv run --no-sync ruff check src/py && uv run --no-sync pytest src/py/tests -q --tb=short
```

## Acceptance Criteria

- `src/py/vacpack/exceptions.py` exists and `src/py/vacpack/errors.py` is deleted.
- `git grep -n -F "vacpack.errors" src/py/vacpack` returns zero matches.
- `check_staged_glibc` appears in `vacpack.bundler.__all__`.
- All 8 existing tests pass.

## Notes & Discoveries

None.

[^pkg_errors]: `src/py/vacpack/exceptions.py`
[^pkg_bundler]: `src/py/vacpack/bundler.py::check_staged_glibc`
