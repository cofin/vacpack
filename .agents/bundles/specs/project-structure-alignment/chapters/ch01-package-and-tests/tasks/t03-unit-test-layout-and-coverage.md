---
type: Task
id: "project-structure-alignment:ch01:t03"
chapter_id: ch01-package-and-tests
title: "Migrate flat tests into src/py/tests/unit/ and add bundler/elf/cli coverage"
description: "Create canonical unit test layout with conftest.py and real-file tests covering bundler, ELF64 glibc checks, CLI, and package metadata."
status: stable
state: completed
priority: P1
verification_strategy: behavior_tdd
worksheet_format: compact
depends_on:
  - "project-structure-alignment:ch01:t02"
read_set:
  - src/py/tests/test_trailer.py
  - src/py/tests/test_targets.py
  - src/py/tests/test_runtime_cache.py
  - src/py/vacpack/__init__.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/elf.py
  - src/py/vacpack/cli.py
files: []
tests:
  - src/py/tests/__init__.py
  - src/py/tests/conftest.py
  - src/py/tests/fixtures/__init__.py
  - src/py/tests/unit/__init__.py
  - src/py/tests/unit/test_trailer.py
  - src/py/tests/unit/test_targets.py
  - src/py/tests/unit/test_runtime_cache.py
  - src/py/tests/unit/test_bundler.py
  - src/py/tests/unit/test_elf.py
  - src/py/tests/unit/test_cli.py
  - src/py/tests/test_trailer.py
  - src/py/tests/test_targets.py
  - src/py/tests/test_runtime_cache.py
estimated_loc: 220
plan_revision: 2
plan_commit: "9305321"
claimed_by: null
claimed_at: null
commit: e19290f
sources:
  - id: test_trailer
    resource: "repo:src/py/tests/unit/test_trailer.py"
    title: "Unit trailer tests"
  - id: pkg_elf
    resource: "repo:src/py/vacpack/elf.py::verify_elf_glibc_ceiling"
    title: "Pure-Python ELF64 glibc verifier"
  - id: pkg_cli
    resource: "repo:src/py/vacpack/cli.py::main"
    title: "CLI entrypoint"
tags: [testing, unit-tests, elf, cli]
last_verified_at: "2026-12-20T19:12:35.528Z"
last_verified_commit: e19290f
---

# Task: Migrate Flat Tests into `src/py/tests/unit/` and Add `bundler`/`elf`/`cli` Coverage

## Objective & Scope Boundary

Move `test_trailer.py`, `test_targets.py`, and `test_runtime_cache.py` into `src/py/tests/unit/`, delete the old flat files[^test_trailer], add `src/py/tests/{__init__.py,conftest.py,fixtures/__init__.py,unit/__init__.py}`, and add real-file unit tests in `test_bundler.py`, `test_elf.py`, and `test_cli.py`. Do not touch `src/py/tests/integration/`.

## Bounded Read Manifest

- `src/py/tests/test_{trailer,targets,runtime_cache}.py`
- `src/py/vacpack/{__init__,bundler,elf,cli}.py` (plus `src/py/vacpack/__metadata__.py` created by `ch01:t02`)

## Contracts & Edge Cases

- All tests use `tmp_path` and `monkeypatch.setenv` with zero mocked filesystem I/O.
- `src/py/tests/conftest.py` starts minimal (shared `tmp_path`/trailer helper fixtures only as needed), and `src/py/tests/fixtures/__init__.py` is an empty package marker for future fixture modules.
- `test_elf.py` builds a minimal valid ELF64 binary with `SHT_GNU_VERNEED` entries to test both compliant (`GLIBC_2.17`) and violating (`GLIBC_2.34` > `(2, 28)`) cases via `verify_elf_glibc_ceiling`[^pkg_elf].
- `test_bundler.py` tests deterministic `archive_distribution` hashes, `verify_file_sha256` match/mismatch, `check_staged_glibc` compliant/violating staging directories, and `resolve_stub_binary` explicit vs. missing stub errors.
- `test_cli.py` exercises `cli.main` (`pack`, `verify`, `verify --extract-archive`, `runtime status/prune`, `build-stub` missing-Go error exit `1`, general error exit `1`), `python -m vacpack --help`, `__metadata__`, and `py.typed`[^pkg_cli].

## Test Matrix

- `test_trailer.py`: round-trip assemble/verify/extract, corrupted payload, missing magic, invalid `app_name`.
- `test_targets.py`: known/unknown target resolution.
- `test_runtime_cache.py`: inspect, dry-run prune, real prune retaining active hash.
- `test_bundler.py`: reproducible tarball SHA-256, `verify_file_sha256`, `check_staged_glibc`, `resolve_stub_binary`.
- `test_elf.py`: non-ELF ignored, synthetic ELF64 compliant vs. glibc ceiling violation.
- `test_cli.py`: `pack`, `verify`, `verify --extract-archive`, `runtime`, `build-stub` error exit `1`, `__metadata__`, `py.typed`.

## Verification

```bash
uv run --no-sync ruff check src/py && uv run --no-sync pytest src/py/tests/unit -q --tb=short
```

## Acceptance Criteria

- Zero flat `src/py/tests/test_*.py` files remain.
- All unit test modules under `src/py/tests/unit/` pass (`exit 0`).

[^test_trailer]: `src/py/tests/unit/test_trailer.py`
[^pkg_elf]: `src/py/vacpack/elf.py::verify_elf_glibc_ceiling`
[^pkg_cli]: `src/py/vacpack/cli.py::main`
