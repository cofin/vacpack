---
type: Task
id: "project-structure-alignment:ch02:t02"
chapter_id: ch02-tooling-and-quality
title: "Add .pre-commit-config.yaml and tools/{hooks,scripts}/"
description: "Create prek hook configuration, no_future_annotations AST hook, Rodete setup-env.sh, verify_wheels.py, and check_release.py."
status: stable
state: completed
priority: P1
verification_strategy: static_validation
worksheet_format: compact
depends_on:
  - "project-structure-alignment:ch02:t01"
read_set:
  - pyproject.toml
  - src/py/vacpack/__init__.py
files:
  - .pre-commit-config.yaml
  - tools/__init__.py
  - tools/hooks/__init__.py
  - tools/hooks/no_future_annotations.py
  - tools/scripts/__init__.py
  - tools/scripts/setup-env.sh
  - tools/scripts/verify_wheels.py
  - tools/scripts/check_release.py
tests: []
estimated_loc: 230
plan_revision: 2
plan_commit: "9305321"
claimed_by: null
claimed_at: null
commit: e1f7703
sources:
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Build backend and metadata config"
  - id: pkg_init
    resource: "repo:src/py/vacpack/__init__.py"
    title: "Public exports verified in release smoke test"
tags: [prek, hooks, packaging, release]
last_verified_at: "2026-12-20T19:17:59.319Z"
last_verified_commit: e1f7703
---

# Task: Add `.pre-commit-config.yaml` and `tools/{hooks,scripts}/`

## Objective & Scope Boundary

Add `.pre-commit-config.yaml` for `prek` and create `tools/{hooks,scripts}/` for annotation hygiene, Rodete registry setup, wheel payload inspection, and isolated release smoke testing.[^pyproject][^pkg_init] Do not edit `Makefile` (owned by `ch02:t03`).

## Bounded Read Manifest

- `pyproject.toml`, `src/py/vacpack/__init__.py`

## Contracts & Edge Cases

- `.pre-commit-config.yaml`: local `no-future-annotations` hook + `conventional-pre-commit` (`stages: [commit-msg]`), `pre-commit-hooks`, `ruff-pre-commit` (`ruff-check --fix`, `ruff-format`), `codespell`, `flake8-dunder-all` (`--use-tuple`, excluding `src/py/tests|tools|docs`), and `slotscheck`.
- `tools/hooks/no_future_annotations.py`: AST-based check rejecting `from __future__ import annotations`; exits `0` when clean, `1` with file list on stderr when violated.
- `tools/scripts/setup-env.sh`: executable (`0o755`) script detecting Rodete (`/etc/os-release`) and configuring public PyPI `uv.toml`; safe no-op on macOS/standard Linux.
- `tools/scripts/verify_wheels.py`: `verify_wheel(wheel_path: Path, *, require_stubs: bool = False) -> list[str]` checks `vacpack/py.typed`, `vacpack/__metadata__.py`, `Name == "vacpack"`, empty `Requires-Dist`, zero `tests/` or `.agents/` entries, and (when `require_stubs=True`) `vacpack/_stubs/vacpack-stub-linux-amd64` + `vacpack/_stubs/vacpack-stub-linux-arm64`.
- `tools/scripts/check_release.py`: builds wheel + sdist into a temp dir, runs `verify_wheel`, installs the built wheel offline (`--no-deps --no-index`) into an isolated temp venv, imports all public modules, asserts `py.typed` and `__version__`, and runs `vacpack --help` and `python -m vacpack --help`.

## Test Matrix

- `no_future_annotations.py` exits `0` on `src/py/vacpack/*.py`.
- `setup-env.sh` exits `0` as a no-op on macOS.
- `verify_wheels.py` exits `0` on a freshly built `dist/vacpack-*.whl`.

## Verification

```bash
uv run --no-sync python tools/hooks/no_future_annotations.py src/py/vacpack/*.py && bash tools/scripts/setup-env.sh
```

## Acceptance Criteria

- All 8 files exist with executable bit on `tools/scripts/setup-env.sh`.
- `no_future_annotations.py` passes on `src/py/vacpack/*.py`.

[^pyproject]: `pyproject.toml`
[^pkg_init]: `src/py/vacpack/__init__.py`
