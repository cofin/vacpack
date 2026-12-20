---
type: Spec
parent_flow: project-structure-alignment
chapter_id: ch03-docs-and-ci
title: "Chapter 03: Zensical Docs, Hardened CI & OKF Knowledge Sync"
description: "Scaffold Zensical documentation site and verification scripts, harden GitHub Actions workflows for zizmor, and synchronize AGENTS.md and .agents/ knowledge and skills."
status: stable
state: completed
planning_quality: standard
planning_degraded_reason: null
planning_status: complete
depends_on_chapters:
  - ch02-tooling-and-quality
replan_trigger: null
plan_revision: 2
plan_commit: "9305321"
current_task: null
last_verified_checkpoint: "de5e833"
last_reviewed_commit: d86cd43
generated:
  by: "flow/spec"
  at: "2026-12-20T19:00:00Z"
verified:
  - by: "agent:flow-planner"
    at: "2026-12-20T19:00:00Z"
    commit: "9305321"
sources:
  - id: readme
    resource: "repo:README.md"
    title: "Project README"
  - id: ci_yml
    resource: "repo:.github/workflows/ci.yml"
    title: "Current CI workflow"
  - id: release_yml
    resource: "repo:.github/workflows/release.yml"
    title: "Current release workflow"
  - id: agents_md
    resource: "repo:AGENTS.md"
    title: "Root agent instructions"
tags: [docs, zensical, ci, zizmor, okf]
---

# Chapter 03: Zensical Docs, Hardened CI & OKF Knowledge Sync

<!-- truth: start -->
- Add Zensical documentation (`zensical.toml`, `docs/`, `CHANGELOG.md`) and `tools/docs/` verification scripts (`scan_public_docstrings`, `generate_cli_docs`, `postbuild`, `verify_docs_artifacts`).
- Harden `.github/workflows/{ci,release}.yml` and add `docs.yml`, `pr-title.yml`, `dependabot.yml`, and `zizmor.yml` with SHA-pinned actions and zero `zizmor` findings.
- Synchronize `AGENTS.md`, `.agents/bundles/{product,knowledge}/**`, `.agents/skills/**`, `.agents/agents/**`, and Codex pointer agents so zero stale `errors.py` or `mypy` references remain.
- `t01` (`zensical` + `docs/`), `t02` (`tools/docs/`), and `t03` (`.github/`) touch disjoint paths and run in parallel; `t04` runs after all three to sync `.agents/` and validate everything.
<!-- truth: end -->

## 1. Specification, Context & Provenance

This chapter delivers Requirements `R8`, `R9`, and `R10` from root `../../spec.md`, completing user documentation[^readme], hardened CI/CD[^ci_yml][^release_yml], and present-tense agent/OKF documentation sync[^agents_md].

## 2. Requirements, Concrete Contracts & Architecture

- **R8**: Create `zensical.toml`, `CHANGELOG.md`, `docs/` (`getting-started/`, `usage/`, `architecture/`, `reference/`, `examples/`), and `tools/docs/{__init__,scan_public_docstrings,generate_cli_docs,postbuild,verify_docs_artifacts}.py`; update `README.md` and `.gitignore` (`site/`, `.cache/`).
- **R9**: Add `.github/dependabot.yml`, `.github/zizmor.yml`, `.github/workflows/pr-title.yml`, and `.github/workflows/docs.yml`; harden `.github/workflows/ci.yml` and `.github/workflows/release.yml` to pass `zizmor`.
- **R10**: Update `AGENTS.md`, `.agents/bundles/{product,knowledge}/**`, `.agents/skills/**`, and `.agents/agents/**` to reflect `exceptions.py`, `zuban`, `src/py/tests/{unit,integration}/`, and upgraded `Makefile` targets, and re-run `flow agents sync --harness codex --json`.

### Non-Goals / Out-of-Scope

- No edits to `src/py/vacpack/` or `src/go/launcher/` runtime logic.
- No remote pushes or GitHub Pages deployment actions triggered outside CI.

### Failure Modes / Invariants

- `make docs` builds cleanly offline without broken links, missing docstrings, or stale CLI docs.
- `uv run --no-sync zizmor .github/workflows .github/actions` exits `0`.
- `flow okf validate --json`, `flow catalog lint --json`, and `flow setup audit --json` report zero errors, warnings, broken links, or missing sources.

## 3. Documentation & OKF Knowledge Plan

This chapter executes all 15 items in root `spec.md` Section 3 (`ch03:t01` delivers `README.md`, `CHANGELOG.md`, `zensical.toml`, `docs/**`; `ch03:t04` delivers `AGENTS.md` and all `.agents/` updates).

## 4. Requirement-to-Task Traceability Matrix

| Requirement | Task ID | Target Verification |
| --- | --- | --- |
| R8 (Zensical docs + `tools/docs/`) | `project-structure-alignment:ch03:t01`, `project-structure-alignment:ch03:t02` | `make docs` |
| R9 (Hardened GitHub Actions + `zizmor`) | `project-structure-alignment:ch03:t03` | `uv run --no-sync zizmor .github/workflows .github/actions` |
| R10 (`AGENTS.md` + `.agents/` OKF & Codex sync) | `project-structure-alignment:ch03:t04` | `flow okf validate --json && flow catalog lint --json && flow setup audit --json` |

## 5. Implementation Plan

- [x] [2a26a2f] `project-structure-alignment:ch03:t01` — Create `zensical.toml`, `CHANGELOG.md`, `docs/` site, and update `README.md`/`.gitignore` (tasks/t01-zensical-and-docs-site.md)
- [x] [5265f59] `project-structure-alignment:ch03:t02` — Create `tools/docs/` docstring, CLI, postbuild, and artifact verifiers (tasks/t02-tools-docs-verification-scripts.md)
- [x] [977d9fd] `project-structure-alignment:ch03:t03` — Harden `.github/workflows/` and add `docs.yml`, `pr-title.yml`, `dependabot.yml`, `zizmor.yml` (tasks/t03-github-workflows-and-security.md)
- [x] [de5e833] `project-structure-alignment:ch03:t04` — Sync `AGENTS.md`, `.agents/` knowledge/skills/subagents, and Codex pointers (tasks/t04-sync-agents-docs-and-okf.md)

### Chapter / Phase Recovery Checkpoint

```bash
uv run --no-sync python tools/docs/scan_public_docstrings.py && uv run --no-sync python tools/docs/generate_cli_docs.py --check && uv run --no-sync zensical build --clean && uv run --no-sync python tools/docs/postbuild.py && uv run --no-sync python tools/docs/verify_docs_artifacts.py --site-dir site && uv run --no-sync zizmor .github/workflows .github/actions && flow okf validate --json
```

## 6. Current State & Remaining Plan Snapshot

- **State**: `completed` (`4/4` tasks complete plus Python 3.9–3.15 runtime extension at `72f3867`; verified at `de5e833` with `make docs`, `make zizmor`, `flow okf validate`, `flow catalog lint`, and `flow setup audit`).
- **Next Action**: Stamp chapter review and complete `project-structure-alignment`.

[^readme]: `README.md`
[^ci_yml]: `.github/workflows/ci.yml`
[^release_yml]: `.github/workflows/release.yml`
[^agents_md]: `AGENTS.md`
