---
type: Task
id: "project-structure-alignment:ch02:t04"
chapter_id: ch02-tooling-and-quality
title: "Remediate Ruff ALL, zuban, slotscheck findings and add tool unit tests"
description: "Fix all static analysis findings surfaced by Ruff ALL, zuban, slotscheck, and codespell across src/py and tools, and test hooks/wheel verification."
status: stable
state: completed
priority: P1
verification_strategy: behavior_tdd
worksheet_format: compact
depends_on:
  - "project-structure-alignment:ch02:t02"
  - "project-structure-alignment:ch02:t03"
read_set:
  - pyproject.toml
  - Makefile
  - src/py/vacpack/__init__.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/cli.py
  - src/py/vacpack/elf.py
  - src/py/vacpack/runtime_cache.py
  - src/py/vacpack/targets.py
  - src/py/vacpack/trailer.py
files:
  - src/py/vacpack/__init__.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/cli.py
  - src/py/vacpack/elf.py
  - src/py/vacpack/exceptions.py
  - src/py/vacpack/runtime_cache.py
  - src/py/vacpack/targets.py
  - src/py/vacpack/trailer.py
  - tools/hooks/no_future_annotations.py
  - tools/scripts/verify_wheels.py
  - tools/scripts/check_release.py
tests:
  - src/py/tests/unit/test_tools.py
estimated_loc: 150
plan_revision: 2
plan_commit: "9305321"
claimed_by: null
claimed_at: null
commit: 2f00458
sources:
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Ruff ALL, zuban, slotscheck, and codespell config"
  - id: makefile
    resource: "repo:Makefile"
    title: "Verification targets"
tags: [lint, zuban, slotscheck, testing]
last_verified_at: "2026-12-20T19:20:35.204Z"
last_verified_commit: 2f00458
---

# Task: Remediate Ruff `ALL`, `zuban`, `slotscheck` Findings and Add Tool Unit Tests

## Objective & Scope Boundary

Run the upgraded quality gates (`ruff`, `zuban`, `slotscheck`, `codespell`, `verify-wheels`) across `src/py/` and `tools/`[^pyproject][^makefile], resolve every diagnostic cleanly without adding unnecessary `# noqa` or inline `#` comments, and add unit tests in `src/py/tests/unit/test_tools.py`.

## Bounded Read Manifest

- `pyproject.toml`, `Makefile`, `src/py/vacpack/*.py`, `tools/{hooks,scripts}/*.py`

## Contracts & Edge Cases

- Zero inline `#` comments in `src/py/vacpack/*.py`.
- Python 3.11 syntax compatibility preserved (no PEP 695 `type` aliases).
- `src/py/tests/unit/test_tools.py` tests:
  - `no_future_annotations.main` returns `0` on a clean `.py` file in `tmp_path` and `1` on a file importing `from __future__ import annotations`.
  - `verify_wheels.verify_wheel` passes on a valid wheel built in `tmp_path` and fails on a synthetic wheel missing `py.typed`, leaking `tests/`, or declaring non-empty `Requires-Dist`.

## Test Matrix

- `test_no_future_annotations_accepts_clean_and_rejects_future_import`
- `test_verify_wheel_accepts_valid_wheel_and_rejects_leaks_or_deps`

## Verification

```bash
uv run --no-sync ruff check src/py tools && uv run --no-sync ruff format --check src/py tools && uv run --no-sync zuban check src/py/vacpack tools && uv run --no-sync slotscheck -m vacpack && uv run --no-sync codespell && uv run --no-sync pytest src/py/tests/unit -q --tb=short
```

## Acceptance Criteria

- `make lint-py`, `make verify-wheels`, and `make test-unit` all exit `0`.
- `src/py/tests/unit/test_tools.py` passes on real temporary files and zip archives.

[^pyproject]: `pyproject.toml`
[^makefile]: `Makefile`
