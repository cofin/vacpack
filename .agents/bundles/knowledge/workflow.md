---
type: workflow
title: "Development Workflow"
description: "Verified local setup, fast chapter checks, full release checks, and Flow chapter execution rules for vacpack."
status: stable
tags: [workflow, makefile, verification]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:flow-setup"
    at: "2026-12-20T18:45:00Z"
    commit: "9305321"
sources:
  - id: makefile
    resource: "repo:Makefile"
    title: "Root Makefile"
  - id: ci
    resource: "repo:.github/workflows/ci.yml"
    title: "CI workflow"
---

# Development Workflow

<!-- truth: start -->
- Host probe: `uv` (0.13.10), `python3` (3.9.6 system + 3.10–3.15 via `uv`), `git`, `make`, `ruff`, `zuban`, `slotscheck`, `codespell`, `prek`, `zizmor`, `zensical`, `pytest`, `flow`, `codex`, `opencode`, and `agy` are installed; `go` is not installed locally (Go checks run when `go` is present and in CI).
- Specifications (`specs/<flow_id>/spec.md`), chapter specs (`chapters/<ch_id>/spec.md`), and task worksheets (`tasks/<id>-<slug>.md`) are the sole authority for Flow state and commits.
- Group edits across the active chapter (`<= 4` tasks per worker) and validate once per group with the **Fast Chapter Check** (`< 60s`).
- Reserve **Full Release Check** (`make check`) for `/flow finish` or CI, never between intermediate tasks.
- Test through confirmed public interfaces in canonical module test files without mocks or standalone remediation test files.
- In linked `git worktree` checkouts, reuse the symlinked `.venv` via `uv run --no-sync` (do not run `make install`) and edit worktree `.agents/` (`ignore_policy: shared`).
- Never mark chapters or tasks `deferred` or `skipped` without `deferred_by: user`, never mutate Git tags, and never push or open PRs without explicit user instruction.
<!-- truth: end -->

## Verification Checks

```bash
# bootstrap (primary checkout only; symlinked automatically in worktrees): make install
# fast chapter check (< 60s — run once per chapter group): make lint-py && make test-unit
# scoped module check (cross-module interface changes only): uv run --no-sync pytest src/py/tests/unit -q
# full release check (run once at /flow finish or CI, never per-step): make check
```

## Canonical Commands

All targets live in the root `Makefile`[^makefile]; CI mirrors Python checks and adds Go `vet` plus `go test -race -v ./...` in `.github/workflows/ci.yml`[^ci].

```bash
make install        # setup-env + uv sync --all-groups
make lint-py        # ruff check + ruff format --check + zuban (3.9 & 3.11) + slotscheck + codespell
make lint-go        # go vet ./... (skips when go is absent)
make lint           # lint-py + lint-go
make lint-all       # lint + prek + zizmor
make fix            # ruff check --fix + ruff format + go fmt (alias: format)
make type-check     # zuban check src/py/vacpack (3.9) + tools (3.11) (alias: typecheck)
make test-unit      # pytest src/py/tests/unit -q --tb=short
make test-py        # pytest src/py/tests -q --tb=short
make test-go        # go test -race -v ./... (skips when go is absent)
make test           # test-py + test-go
make docs           # docstring scan + CLI check + zensical build + postbuild + artifact/link verify
make build-launchers # Cross-compile static native launchers into src/py/vacpack/_launchers
make build-wheel    # uv build into dist/
make verify-wheels  # Verify wheel metadata, py.typed, and absence of leaks
make release-smoke  # Build and offline-install wheel in isolated temp venv
make check          # lint + test
make clean          # Remove build, test, docs, and cache artifacts
```

## Direct Markdown Continuity and Chapter Loop

1. Resolve `.agents/setup-state.json`, read `.agents/bundles/index.md`, and load only the active chapter's `spec.md` and `tasks/*.md`.
2. Run preflight (`chapter_dependencies_closed_and_reviewed`, `chapter_planning_status_complete`, `dependencies_closed`, `worksheet_complete`, `verification_strategy_declared`, `plan_identity_matches`, `target_symbols_exist`).
3. Implement the chapter's tasks in grouped passes or parallel steps on separate files, then run the **Fast Chapter Check** (`exit 0`).
4. Commit owned code and test paths first to capture `<CODE_SHA>`, then record `<CODE_SHA>` and present-tense Markdown and OKF updates in the sync commit before independent chapter review.
5. Run `/flow learn` at any time to sync drift, capture discoveries, and update `.agents/bundles/knowledge/**`, `.agents/skills/`, and `.agents/agents/`.

[^makefile]: `Makefile`
[^ci]: `.github/workflows/ci.yml`
