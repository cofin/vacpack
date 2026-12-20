---
type: Task
id: "project-structure-alignment:ch03:t02"
chapter_id: ch03-docs-and-ci
title: "Create tools/docs/ docstring, CLI, postbuild, and artifact verifiers"
description: "Add Python documentation verification scripts under tools/docs/ invoked by make docs and CI."
status: stable
state: completed
priority: P2
verification_strategy: documentation_validation
worksheet_format: compact
depends_on: []
read_set:
  - src/py/vacpack/__init__.py
  - src/py/vacpack/cli.py
  - Makefile
files:
  - tools/docs/__init__.py
  - tools/docs/scan_public_docstrings.py
  - tools/docs/generate_cli_docs.py
  - tools/docs/postbuild.py
  - tools/docs/verify_docs_artifacts.py
  - docs/reference/cli.md
tests: []
estimated_loc: 220
plan_revision: 2
plan_commit: "9305321"
claimed_by: null
claimed_at: null
commit: 5265f59
sources:
  - id: pkg_init
    resource: "repo:src/py/vacpack/__init__.py"
    title: "Public exports scanned for docstrings"
  - id: pkg_cli
    resource: "repo:src/py/vacpack/cli.py::main"
    title: "CLI parser inspected for CLI docs"
tags: [docs, tools, verification]
last_verified_at: "2026-12-20T19:27:09.723Z"
last_verified_commit: 5265f59
---

# Task: Create `tools/docs/` Docstring, CLI, Postbuild, and Artifact Verifiers

## Objective & Scope Boundary

Create `tools/docs/{__init__,scan_public_docstrings,generate_cli_docs,postbuild,verify_docs_artifacts}.py` and generate `docs/reference/cli.md` via `generate_cli_docs.py` so `make docs` enforces docstring coverage on `vacpack.__all__`[^pkg_init], keeps `docs/reference/cli.md` synchronized with `vacpack.cli`[^pkg_cli], emits `site/llms.txt`, and verifies built HTML links/artifacts. Disjoint from `ch03:t01` and `ch03:t03` (runs in parallel).

## Bounded Read Manifest

- `src/py/vacpack/__init__.py`, `src/py/vacpack/cli.py`, `Makefile`

## Contracts & Edge Cases

- `scan_public_docstrings.py`: inspects every symbol in `vacpack.__all__`, failing (`exit 1`) if any public class/function lacks a docstring.
- `generate_cli_docs.py`: renders `docs/reference/cli.md` from `vacpack.cli._build_parser()` (invoked once without `--check` during this task to materialize `docs/reference/cli.md`); supports `--check` (exits `1` on drift without modifying disk).
- `postbuild.py`: generates `site/llms.txt` summarizing the Zensical nav and docs pages.
- `verify_docs_artifacts.py`: verifies `--site-dir site` contains `index.html`, `sitemap.xml`, `search.json`, and `llms.txt`, and checks local `href` links resolve on disk.

## Test Matrix

- All four scripts pass `ruff check`, `zuban check`, and run cleanly against the built `site/`.

## Verification

```bash
uv run --no-sync ruff check tools/docs && uv run --no-sync zuban check tools/docs && uv run --no-sync python tools/docs/scan_public_docstrings.py && uv run --no-sync python tools/docs/generate_cli_docs.py && uv run --no-sync python tools/docs/generate_cli_docs.py --check
```

## Acceptance Criteria

- All 5 files under `tools/docs/` pass Ruff `ALL` and `zuban check`.
- `docs/reference/cli.md` is generated and `generate_cli_docs.py --check` exits `0`.

[^pkg_init]: `src/py/vacpack/__init__.py`
[^pkg_cli]: `src/py/vacpack/cli.py::main`
