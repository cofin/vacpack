---
type: Task
id: "ch02:t04"
chapter_id: ch02-distro-assets-and-runtimes
title: "Extend LaunchConfig, harden archiving, wire Packer and CLI"
description: "Add backward-compatible path_prepend and extra_env to LaunchConfig, harden cross-OS tar archiving, wire distro/assets/runtimes/compat into Packer, and update vacpack pack CLI."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: full
depends_on:
  - "ch01:t03"
  - "ch02:t01"
  - "ch02:t02"
  - "ch02:t03"
read_set:
  - src/py/vacpack/trailer.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/packer.py
  - src/py/vacpack/cli.py
  - src/py/vacpack/__init__.py
  - src/py/tests/unit/test_trailer.py
  - src/py/tests/unit/test_bundler.py
  - src/py/tests/unit/test_cli.py
files:
  - src/py/vacpack/trailer.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/packer.py
  - src/py/vacpack/cli.py
  - src/py/vacpack/__init__.py
tests:
  - src/py/tests/unit/test_trailer.py
  - src/py/tests/unit/test_bundler.py
  - src/py/tests/unit/test_cli.py
estimated_loc: 280
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "29c860fd801ed4f2f0e8b465e45538c9cd5b4422"
sources:
  - id: ch02
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch02-distro-assets-and-runtimes/spec.md"
    title: "Chapter 2 specification"
  - id: trailer
    resource: "repo:src/py/vacpack/trailer.py::LaunchConfig"
    title: "Existing LaunchConfig contract"
  - id: cli
    resource: "repo:src/py/vacpack/cli.py::_build_parser"
    title: "Existing CLI parser"
tags:
  - trailer
  - bundler
  - cli
  - packer
---

# Task t04: Extend LaunchConfig, harden archiving, wire Packer and CLI

## Objective & Scope Boundary

Wire all Chapter 2 stagers (`distro`, `assets`, `runtimes`, `compat`) into `Packer`, extend `LaunchConfig` with `path_prepend` and `extra_env`, harden `archive_distribution` for cross-OS builds, and update `vacpack pack` CLI flags.[^ch02][^trailer][^cli]

## Bounded Read Manifest

- `src/py/vacpack/trailer.py`
- `src/py/vacpack/bundler.py`
- `src/py/vacpack/packer.py`
- `src/py/vacpack/cli.py`
- `src/py/vacpack/__init__.py`
- `src/py/tests/unit/test_trailer.py`
- `src/py/tests/unit/test_bundler.py`
- `src/py/tests/unit/test_cli.py`

## Symbol & Signature Contracts

- `LaunchConfig` (`src/py/vacpack/trailer.py`): add `path_prepend: tuple[str, ...] = ()`, `extra_env: tuple[tuple[str, str], ...] = ()`, `python_script: str = ""`, `exec_relpath: str = ""`, `working_dir: str = ""`, `python_path: tuple[str, ...] = ()`; serialize as JSON omitting empty fields for 100% v1 backward compatibility; validate relative POSIX paths (no `..`, leading `/`, `\`, or NUL) and non-empty env keys; default `python_relpath` from `TargetSpec.python_relpath` when assembling.
- `archive_distribution(..., *, target: Optional[TargetSpec] = None)` (`src/py/vacpack/bundler.py`): walk entries in deterministic `sorted()` order, normalize arcnames with POSIX `/`, ensure `bin/*`, `python/bin/*`, and `runtimes/*/bin/*` carry `0o755` for POSIX targets even when packed on Windows, and reject symlinks when `target.os_name == "windows"`.
- `resolve_launcher_binary(target: TargetSpec, explicit_launcher: Optional[Path] = None) -> Path`: resolve `_LAUNCHER_DIR / target.launcher_filename` (including `.exe` on Windows).
- `Packer.run()` (`src/py/vacpack/packer.py`): apply `spec.effective_target_settings(target)` (`uv_platform`, `max_glibc`), run `run_asset_stage`, `stage_python_distribution`, `install_dependencies`, `stage_companion_runtimes`, optional `compile_staged_bytecode`, `verify_staged_compat`, optional atomic `dir_output`, `archive_distribution`, and `assemble_onefile`.
- `vacpack pack` (`src/py/vacpack/cli.py`): support `--config`, `--staging-dir`, `--project`, `--wheel`, `--requirements`, `--python`, `--python-dist`, `--python-url`, `--python-sha256`, `--platform`, `--max-glibc`, `--find-links`, `--offline`, `--no-index`, `--require-hashes`, `--compile-bytecode`, `--assets-cmd`, `--assets-mount`, `--runtime`, `--runtime-dist`, `--target`, `--launcher`, `--dir-output`, `--archive-output`, `--output` (with `--onefile` as an alias for `--output`), `--tauri-sidecar`, `--skip-compat-check` (keeping `--skip-glibc-check` as a backward-compatible alias).

## Edge Cases & Error Semantics

- Legacy v1 `LaunchConfig` JSON without `path_prepend` or `env` decodes cleanly with empty tuples.
- Invalid `path_prepend` entries (`../escape`, `/abs/path`, `a\b`) raise `VacpackIntegrityError`.
- `vacpack pack` with `--config pyproject.toml` allows omitting `--app-name` and `--module` when defined in `[tool.vacpack]` or `[project]`.

## Public-Seam Test Blueprint

- `src/py/tests/unit/test_trailer.py`: test `path_prepend` and `extra_env` round-trip, legacy v1 JSON decoding without new keys, and invalid `path_prepend`/env rejection.
- `src/py/tests/unit/test_bundler.py`: test Windows launcher filename resolution (`.exe`), symlink rejection for Windows targets, and POSIX executable bit preservation.
- `src/py/tests/unit/test_cli.py`: test `vacpack pack` via `--staging-dir`, `--config pyproject.toml`, `--python-dist`, `--runtime`, `--tauri-sidecar`, and error handling.

## Verification

```bash
uv run --no-sync ruff check src/py/vacpack src/py/tests && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync pytest src/py/tests/unit/test_trailer.py src/py/tests/unit/test_bundler.py src/py/tests/unit/test_cli.py -q --tb=short
```

## Acceptance Criteria

- `vacpack pack` works from `--staging-dir`, `--python-dist`, `--project`, or `[tool.vacpack]` with zero Go/stub mentions in CLI help or output.
- All unit tests pass with zero PEP 604 unions and zero `from __future__ import annotations`.

## Notes & Discoveries

Keep `check_staged_glibc` exported as a thin wrapper for existing callers while `verify_staged_compat` handles all 8 targets.

[^ch02]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch02-distro-assets-and-runtimes/spec.md`
[^trailer]: `src/py/vacpack/trailer.py::LaunchConfig`
[^cli]: `src/py/vacpack/cli.py::_build_parser`
