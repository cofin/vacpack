---
type: Task
id: "project-structure-alignment:ch02:t03"
chapter_id: ch02-tooling-and-quality
title: "Upgrade root Makefile with ##@ sections and Rodete detection"
description: "Standardize Makefile targets, colorized status output, Rodete registry overrides, zuban/slotscheck/prek/zizmor checks, docs targets, and release workflow."
status: stable
state: completed
priority: P1
verification_strategy: static_validation
worksheet_format: compact
depends_on:
  - "project-structure-alignment:ch02:t01"
read_set:
  - Makefile
  - pyproject.toml
files:
  - Makefile
tests: []
estimated_loc: 210
plan_revision: 2
plan_commit: "9305321"
claimed_by: null
claimed_at: null
commit: 4bf2435
sources:
  - id: makefile
    resource: "repo:Makefile"
    title: "Current root Makefile"
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Project tool commands"
tags: [makefile, automation, rodete]
last_verified_at: "2026-12-20T19:17:59.926Z"
last_verified_commit: 4bf2435
---

# Task: Upgrade Root `Makefile` with `##@` Sections and Rodete Detection

## Objective & Scope Boundary

Rewrite root `Makefile`[^makefile] to match Cody's standard automation layout (`##@` section headers, `INFO`/`OK`/`WARN`/`ERROR` macros, Rodete detection, `zuban`, `slotscheck`, `prek`, `zizmor`, `docs`, `verify-wheels`, `release`, `pre-release`) while preserving graceful Go skipping when `go` is absent. Touches `Makefile` only (parallel with `ch02:t02`).

## Bounded Read Manifest

- `Makefile`, `pyproject.toml`

## Contracts & Edge Cases

- Header: `SHELL := /bin/bash`, `.DEFAULT_GOAL := help`, `.ONESHELL:`, `.EXPORT_ALL_VARIABLES:`, `MAKEFLAGS += --no-print-directory`, `.SHELLFLAGS := -eu -o pipefail -c`, `.SILENT:` (unless `VERBOSE`).
- Required target groups:
  - `##@ Setup & Environment`: `setup-env`, `install`, `destroy`, `clean`, `upgrade`, `lock`
  - `##@ Quality & Formatting`: `fix`, `format` (alias), `lint-py`, `lint-go`, `lint-all`, `lint`, `type-check`, `typecheck` (alias), `slotscheck`, `prek`, `codespell`, `zizmor`
  - `##@ Testing`: `test`, `test-unit`, `test-py`, `test-integration`, `test-go`, `coverage`
  - `##@ Build & Release`: `build-stubs`, `build-wheel`, `build`, `verify-wheels`, `release-smoke`, `release`, `pre-release`
  - `##@ Documentation`: `docs`, `docs-serve`, `docs-clean`, `docs-linkcheck`
  - `##@ Aggregate`: `check`, `check-all`
- `lint-py` runs the full Python quality stack: `ruff check src/py tools`, `ruff format --check src/py tools`, `zuban check src/py/vacpack tools`, `slotscheck -m vacpack`, and `codespell`.
- `type-check` / `typecheck` runs `uv run --no-sync zuban check src/py/vacpack tools`[^pyproject] as a standalone alias.
- `lint-go`, `test-go`, and `test` skip `go vet` / `go test` with an informational message when `go` is not installed.
- `clean` removes `site/`, `.cache/`, `.coverage`, and `htmlcov/` in addition to `dist/`, `build/`, and `__pycache__`.
- `release` blocks execution on `main` branch (`_release-preflight`).

## Test Matrix

- `make help` prints grouped sections cleanly and exits `0`.
- `make -n lint-py type-check test-unit build-wheel` resolves every target without syntax errors.

## Verification

```bash
make help >/dev/null && make -n lint-py type-check test-unit build-wheel verify-wheels docs >/dev/null
```

## Acceptance Criteria

- `make help` renders all `##@` sections.
- All targets parse cleanly and invoke `uv run --no-sync` (never bare global `python` or `pytest`).

[^makefile]: `Makefile`
[^pyproject]: `pyproject.toml`
