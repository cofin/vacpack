---
type: Task
id: "project-structure-alignment:ch03:t03"
chapter_id: ch03-docs-and-ci
title: "Harden GitHub Actions workflows and add docs, pr-title, dependabot, and zizmor configs"
description: "Pin all GitHub Actions by SHA, enforce least-privilege permissions, add Python 3.9-3.15 and zuban checks, add docs/pr-title workflows, and pass zizmor."
status: stable
state: completed
priority: P2
verification_strategy: static_validation
worksheet_format: compact
depends_on: []
read_set:
  - .github/workflows/ci.yml
  - .github/workflows/release.yml
  - .github/actions/setup-go/action.yml
files:
  - .github/dependabot.yml
  - .github/zizmor.yml
  - .github/actions/setup-go/action.yml
  - .github/workflows/ci.yml
  - .github/workflows/docs.yml
  - .github/workflows/pr-title.yml
  - .github/workflows/release.yml
tests: []
estimated_loc: 250
plan_revision: 2
plan_commit: "9305321"
claimed_by: null
claimed_at: null
commit: 977d9fd
sources:
  - id: ci_yml
    resource: "repo:.github/workflows/ci.yml"
    title: "Current CI workflow"
  - id: release_yml
    resource: "repo:.github/workflows/release.yml"
    title: "Current release workflow"
  - id: setup_go
    resource: "repo:.github/actions/setup-go/action.yml"
    title: "SHA-256-pinned Go installer action"
tags: [ci, github-actions, security, zizmor]
last_verified_at: "2026-12-20T19:32:34.891Z"
last_verified_commit: 977d9fd
---

# Task: Harden GitHub Actions Workflows and Add `docs`, `pr-title`, `dependabot`, and `zizmor` Configs

## Objective & Scope Boundary

Harden `.github/workflows/ci.yml`[^ci_yml], `.github/workflows/release.yml`[^release_yml], and `.github/actions/setup-go/action.yml`[^setup_go] (SHA-pinning `actions/cache` while preserving its SHA-256-verified Go download logic), and add `.github/dependabot.yml`, `.github/zizmor.yml`, `.github/workflows/docs.yml`, and `.github/workflows/pr-title.yml`. Touches `.github/` only (parallel with `ch03:t01` and `ch03:t02`).

## Bounded Read Manifest

- `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `.github/actions/setup-go/action.yml`

## Contracts & Edge Cases

- Top-level `permissions: { contents: read }` on `ci.yml`, `docs.yml`, and `release.yml` (elevating `contents: write`, `id-token: write`, or `pages: write` strictly per publish/deploy job), and `permissions: { pull-requests: read }` on `pr-title.yml`.
- `concurrency` with `cancel-in-progress` on PR workflows (never on `release.yml`).
- Pin every third-party `uses:` action in `.github/workflows/*.yml` and `.github/actions/setup-go/action.yml` to a full 40-character commit SHA with version comment (`# vX.Y.Z`) and `persist-credentials: false` on `actions/checkout`.
- `ci.yml`:
  - `quality` job: `uv sync --group lint`, runs `ruff check`, `ruff format --check`, `zuban check src/py/vacpack tools`, `slotscheck -m vacpack`, `codespell`, and `zizmor .github/workflows .github/actions`.
  - `test-python` matrix (`3.9`, `3.10`, `3.11`, `3.12`, `3.13`, `3.14`, `3.15`): `uv sync --group test`, runs `uv run --no-sync pytest src/py/tests/unit -q --tb=short`.
  - `test-go` job: `./.github/actions/setup-go`, runs `go vet ./...` and `go test -race -v ./...`.
  - `wheel-check` job: `./.github/actions/setup-go`, `uv sync --group build`, `make build-stubs`, `make build-wheel`, `uv run --no-sync python tools/scripts/verify_wheels.py --require-stubs dist/*.whl`, and `uv run --no-sync python tools/scripts/check_release.py`.
- `release.yml`: validates `GITHUB_REF_NAME` (`vX.Y.Z`) matches both `pyproject.toml` `[project].version` and `src/py/vacpack/__metadata__.py::__version__`, runs `uv sync --group build`, `make build-stubs`, `make build-wheel`, `verify_wheels.py --require-stubs`, `check_release.py`, `uv run --no-sync twine check --strict dist/*`, GitHub Release upload, and PyPI Trusted Publishing (`id-token: write`).
- `docs.yml`: triggers on `push` to `main` (paths `docs/**`, `zensical.toml`, `tools/docs/**`, `src/py/vacpack/cli.py`) and `workflow_dispatch`; builds docs (`uv sync --group doc`, `make docs`); deploys via SHA-pinned `actions/upload-pages-artifact` and `actions/deploy-pages` under `environment: github-pages` with `pages: write` and `id-token: write`.
- `pr-title.yml`: triggers on `pull_request_target` or `pull_request` (`opened`, `edited`, `synchronize`, `reopened`) with `permissions: { pull-requests: read }` and validates Conventional Commit types (`feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`).

## Test Matrix

- `uv run --no-sync zizmor .github/workflows .github/actions` exits `0` with zero findings.

## Verification

```bash
uv run --no-sync zizmor .github/workflows .github/actions
```

## Acceptance Criteria

- All 7 `.github/` files exist and parse as valid YAML.
- `uv run --no-sync zizmor .github/workflows .github/actions` exits `0`.

[^ci_yml]: `.github/workflows/ci.yml`
[^release_yml]: `.github/workflows/release.yml`
[^setup_go]: `.github/actions/setup-go/action.yml`
