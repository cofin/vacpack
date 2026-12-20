---
type: Spec
parent_flow: project-structure-alignment
chapter_id: ch02-tooling-and-quality
title: "Chapter 02: Zuban Quality Stack, Tools & Rodete Makefile"
description: "Upgrade pyproject.toml to zuban, Ruff ALL, prek, slotscheck, zizmor, and bump-my-version, add tools/ hooks and scripts, upgrade Makefile, and remediate lint/type findings."
status: stable
state: completed
planning_quality: standard
planning_degraded_reason: null
planning_status: complete
depends_on_chapters:
  - ch01-package-and-tests
replan_trigger: null
plan_revision: 2
plan_commit: "9305321"
current_task: null
last_verified_checkpoint: "2f00458"
last_reviewed_commit: ed92e1a
generated:
  by: "flow/spec"
  at: "2026-12-20T19:00:00Z"
verified:
  - by: "agent:flow-planner"
    at: "2026-12-20T19:00:00Z"
    commit: "9305321"
sources:
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Current Python project manifest"
  - id: makefile
    resource: "repo:Makefile"
    title: "Current root Makefile"
  - id: pkg_init
    resource: "repo:src/py/vacpack/__init__.py"
    title: "Public package exports"
tags: [tooling, zuban, ruff, prek, makefile]
---

# Chapter 02: Zuban Quality Stack, Tools & Rodete Makefile

<!-- truth: start -->
- Zero runtime dependencies (`dependencies = []`) preserved; dev tools live in composable `[dependency-groups]`.
- Replace `mypy` with `zuban` (`python_version = "3.11"`, `strict = true`), upgrade Ruff to `select = ["ALL"]` with `ban-relative-imports = "all"`, and add `slotscheck`, `codespell`, `prek`, `zizmor`, and `bump-my-version`.
- Add `.pre-commit-config.yaml`, `tools/hooks/no_future_annotations.py`, and `tools/scripts/{setup-env.sh,verify_wheels.py,check_release.py}`.
- Upgrade root `Makefile` with `##@` sections, `INFO`/`OK`/`WARN`/`ERROR` macros, Rodete auto-detection, and graceful Go skipping when `go` is absent.
- `t02` (`prek` + `tools/`) and `t03` (`Makefile`) touch disjoint files and run in parallel after `t01`.
<!-- truth: end -->

## 1. Specification, Context & Provenance

This chapter delivers Requirements `R4`, `R5`, `R6`, and `R7` from root `../../spec.md`, upgrading `pyproject.toml`[^pyproject] and `Makefile`[^makefile] to match Cody's standard library quality stack and verifying wheel hygiene against `vacpack`[^pkg_init].

## 2. Requirements, Concrete Contracts & Architecture

- **R4**: Configure composable `[dependency-groups]` (`lint`, `test`, `doc`, `build`, `dev`), `[tool.uv] exclude-newer = "7 days"`, Ruff `select = ["ALL"]`, `[tool.zuban]`, `[tool.slotscheck]`, `[tool.codespell]`, `[tool.coverage]`, `[tool.pytest.ini_options]`, and `[tool.bumpversion]`; refresh `uv.lock` and sync `.venv`.
- **R5**: Create `.pre-commit-config.yaml` and `tools/{__init__.py,hooks/no_future_annotations.py,scripts/{setup-env.sh,verify_wheels.py,check_release.py}}`.
- **R6**: Rewrite root `Makefile` with `##@` section headers, Rodete detection, and canonical targets while skipping Go commands gracefully when `go` is absent.
- **R7**: Remediate any Ruff `ALL`, `zuban`, `slotscheck`, or `codespell` findings across `src/py/` and `tools/`, and add unit tests in `src/py/tests/unit/test_tools.py`.

### Non-Goals / Out-of-Scope

- No Zensical `docs/` pages or `.github/workflows/` edits (owned by Chapter 3).
- No edits to `src/go/launcher/`.

### Failure Modes / Invariants

- `uv lock` and `uv sync --all-groups` in `ch02:t01` require PyPI network access; subsequent commands use `uv run --no-sync`.
- `verify_wheels.py` fails loudly if `Requires-Dist` is non-empty, `py.typed`/`__metadata__.py` are missing, or `tests/`/`.agents/` leak into the wheel.
- All `Makefile` targets remain valid GNU Make rules verified by `flow setup audit`.

## 3. Documentation & OKF Knowledge Plan

Updating `AGENTS.md`, `README.md`, and `.agents/` chapters for `zuban` and the new `Makefile` targets is tracked in root `spec.md` Section 3 and executed in `ch03:t04`.

## 4. Requirement-to-Task Traceability Matrix

| Requirement | Task ID | Target Verification |
| --- | --- | --- |
| R4 (`pyproject.toml`, `zuban`, Ruff `ALL`, `uv.lock`) | `project-structure-alignment:ch02:t01` | `uv run --no-sync zuban --version && uv run --no-sync ruff --version` |
| R5 (`.pre-commit-config.yaml` + `tools/{hooks,scripts}/`) | `project-structure-alignment:ch02:t02` | `uv run --no-sync python tools/hooks/no_future_annotations.py src/py/vacpack/*.py` |
| R6 (Rodete-aware `Makefile`) | `project-structure-alignment:ch02:t03` | `make help && make lint-py` |
| R7 (Ruff `ALL` / `zuban` / `slotscheck` remediation + tests) | `project-structure-alignment:ch02:t04` | `uv run --no-sync pytest src/py/tests/unit/test_tools.py -q --tb=short` |

## 5. Implementation Plan

- [x] [6c2b7b9] `project-structure-alignment:ch02:t01` — Upgrade `pyproject.toml` with `zuban`, Ruff `ALL`, composable groups, and sync `uv.lock` (tasks/t01-pyproject-zuban-and-quality-config.md)
- [x] [e1f7703] `project-structure-alignment:ch02:t02` — Add `.pre-commit-config.yaml` and `tools/{hooks,scripts}/` (tasks/t02-prek-hooks-and-tools-scripts.md)
- [x] [4bf2435] `project-structure-alignment:ch02:t03` — Upgrade root `Makefile` with `##@` sections and Rodete detection (tasks/t03-makefile-rodete-and-targets.md)
- [x] [2f00458] `project-structure-alignment:ch02:t04` — Remediate Ruff `ALL` / `zuban` / `slotscheck` findings and add tool unit tests (tasks/t04-remediate-ruff-all-and-zuban.md)

### Chapter / Phase Recovery Checkpoint

```bash
uv run --no-sync ruff check src/py tools && uv run --no-sync zuban check src/py/vacpack tools && uv run --no-sync slotscheck -m vacpack && uv run --no-sync pytest src/py/tests/unit -q --tb=short
```

## 6. Current State & Remaining Plan Snapshot

- **State**: `completed` (`4/4` tasks complete; verified at `2f00458` with `make lint-py`, `make test-unit` (`24 passed`), `make build-wheel`, `make verify-wheels`, and `make release-smoke`).
- **Next Action**: Stamp chapter review and advance to `ch03-docs-and-ci`.

[^pyproject]: `pyproject.toml`
[^makefile]: `Makefile`
[^pkg_init]: `src/py/vacpack/__init__.py`
