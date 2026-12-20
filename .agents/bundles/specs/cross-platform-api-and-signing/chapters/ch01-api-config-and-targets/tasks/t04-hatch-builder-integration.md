---
type: Task
id: "ch01:t04"
chapter_id: ch01-api-config-and-targets
title: "Add lazy Hatchling onefile and vacpack builder plugin"
description: "Register [project.entry-points.hatch] targets (onefile, vacpack) with lazy hatchling import so vacpack keeps zero runtime dependencies."
status: stable
state: pending
priority: medium
verification_strategy: unit
worksheet_format: compact
depends_on:
  - "ch01:t03"
read_set:
  - pyproject.toml
  - src/py/vacpack/config.py
  - src/py/vacpack/packer.py
  - tools/scripts/verify_wheels.py
  - src/py/tests/unit/test_tools.py
files:
  - src/py/vacpack/integrations/__init__.py
  - src/py/vacpack/integrations/hatch.py
  - pyproject.toml
  - tools/scripts/verify_wheels.py
tests:
  - src/py/tests/unit/test_hatch_integration.py
  - src/py/tests/unit/test_tools.py
estimated_loc: 160
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: null
sources:
  - id: ch01
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch01-api-config-and-targets/spec.md"
    title: "Chapter 1 specification"
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Entry points and optional dependency groups"
tags:
  - hatch
  - build-backend
  - integrations
---

# Task t04: Add lazy Hatchling onefile and vacpack builder plugin

## Objective & Scope Boundary

Add `src/py/vacpack/integrations/hatch.py` and register `[project.entry-points.hatch]` in `pyproject.toml` so Hatch projects run `hatch build -t onefile` or `hatch build -t vacpack` (`onefile` and `archive` versions) while `vacpack` retains `dependencies = []`.[^ch01][^pyproject]

## Bounded Read Manifest

- `pyproject.toml`
- `src/py/vacpack/config.py`
- `src/py/vacpack/packer.py`

## Contracts & Edge Cases

- `pyproject.toml`: add `[project.entry-points.hatch] vacpack = "vacpack.integrations.hatch"`, `[project.optional-dependencies] hatch = ["hatchling>=1.26.0"]`, and add `hatchling>=1.26.0; python_version >= '3.11'` to `test` and `lint` dependency groups (NEVER `[project].dependencies`).
- `tools/scripts/verify_wheels.py`: update `_check_metadata` so optional extra `Requires-Dist:` lines containing `; extra ==` are permitted while unconditional runtime `Requires-Dist:` lines remain rejected.
- `src/py/vacpack/integrations/hatch.py`:
  - `hatch_register_builder()` lazily imports `hatchling.builders.config.BuilderConfig`, `hatchling.builders.plugin.interface.BuilderInterface`, and `hatchling.plugin.hookimpl`, returning `[VacpackBuilder, OnefileBuilder]`.
  - `VacpackBuilder` (`PLUGIN_NAME = "vacpack"`, versions `["onefile", "archive"]`) and `OnefileBuilder` (`PLUGIN_NAME = "onefile"`, version `["standard"]`) load `[tool.vacpack]` merged with `[tool.hatch.build.targets.<name>]` overrides and delegate to `vacpack.pack(...)`.
  - Importing `vacpack` never imports `hatchling`; calling `hatch_register_builder()` without `hatchling` raises `VacpackError` with installation guidance (`pip install "vacpack[hatch]"`).

## Test Matrix

- `src/py/tests/unit/test_hatch_integration.py`: verify `vacpack` import does not load `hatchling`, verify `hatch_register_builder()` returns valid `BuilderInterface` subclasses with `PLUGIN_NAME` `"vacpack"` and `"onefile"`, verify target config merging into `PackSpec`, and verify `verify_wheels.py` still enforces zero `Requires-Dist` (outside optional extra markers).

## Verification

```bash
uv run --no-sync ruff check src/py/vacpack/integrations tools/scripts/verify_wheels.py src/py/tests/unit/test_hatch_integration.py src/py/tests/unit/test_tools.py && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync pytest src/py/tests/unit/test_hatch_integration.py src/py/tests/unit/test_tools.py -q --tb=short
```

## Acceptance Criteria

- `hatch_register_builder()` exposes both `"vacpack"` and `"onefile"` Hatch build targets.
- `pyproject.toml` `[project].dependencies` remains `[]`.

[^ch01]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch01-api-config-and-targets/spec.md`
[^pyproject]: `pyproject.toml`
