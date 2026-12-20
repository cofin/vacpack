---
type: Task
id: "project-structure-alignment:ch01:t02"
chapter_id: ch01-package-and-tests
title: "Add py.typed, __metadata__.py, and __main__.py"
description: "Add PEP 561 py.typed marker, __metadata__.py version module, and __main__.py module entrypoint."
status: stable
state: completed
priority: P1
verification_strategy: behavior_tdd
worksheet_format: compact
depends_on:
  - "project-structure-alignment:ch01:t01"
read_set:
  - src/py/vacpack/__init__.py
  - src/py/vacpack/cli.py
  - pyproject.toml
files:
  - src/py/vacpack/py.typed
  - src/py/vacpack/__metadata__.py
  - src/py/vacpack/__main__.py
  - src/py/vacpack/__init__.py
tests: []
estimated_loc: 35
plan_revision: 2
plan_commit: "9305321"
claimed_by: null
claimed_at: null
commit: b211f86
sources:
  - id: pkg_init
    resource: "repo:src/py/vacpack/__init__.py"
    title: "Public package exports"
  - id: pkg_cli
    resource: "repo:src/py/vacpack/cli.py::main"
    title: "CLI entrypoint"
tags: [metadata, typing, cli]
last_verified_at: "2026-12-20T19:11:21.884Z"
last_verified_commit: b211f86
---

# Task: Add `py.typed`, `__metadata__.py`, and `__main__.py`

## Objective & Scope Boundary

Create `src/py/vacpack/py.typed` (empty PEP 561 marker), `src/py/vacpack/__metadata__.py`, and `src/py/vacpack/__main__.py`, and export `__project__` and `__version__` from `src/py/vacpack/__init__.py`[^pkg_init].

## Bounded Read Manifest

- `src/py/vacpack/__init__.py`, `src/py/vacpack/cli.py`, `pyproject.toml`

## Contracts & Edge Cases

- `src/py/vacpack/__metadata__.py`: `__all__ = ("__project__", "__version__")`, `__project__: Final[str] = "vacpack"`, `__version__: Final[str] = "0.1.0"`.
- `src/py/vacpack/__main__.py`: `__all__ = ("run_cli",)` with `def run_cli() -> NoReturn: raise SystemExit(main())` delegating to `vacpack.cli.main`[^pkg_cli], and `if __name__ == "__main__": run_cli()`.
- `src/py/vacpack/__init__.py` imports and exports `__project__` and `__version__` in `__all__`.

## Test Matrix

- `python -m vacpack --help` exits `0`.
- `vacpack.__version__ == "0.1.0"` and `vacpack.__project__ == "vacpack"`.
- `importlib.resources.files("vacpack").joinpath("py.typed").is_file()` is `True`.

## Verification

```bash
uv run --no-sync python -m vacpack --help >/dev/null && uv run --no-sync python -c "import importlib.resources, vacpack, vacpack.__metadata__ as m; assert m.__project__ == 'vacpack'; assert m.__version__; assert '__version__' in vacpack.__all__ and '__project__' in vacpack.__all__; assert importlib.resources.files('vacpack').joinpath('py.typed').is_file()" && uv run --no-sync ruff check src/py
```

## Acceptance Criteria

- `py.typed`, `__metadata__.py`, and `__main__.py` exist under `src/py/vacpack/`.
- `__project__` and `__version__` are exported in `vacpack.__all__`.
- `uv run --no-sync python -m vacpack --help` exits `0`.

[^pkg_init]: `src/py/vacpack/__init__.py`
[^pkg_cli]: `src/py/vacpack/cli.py::main`
