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
  - by: "agent:flow-executor"
    at: "2026-12-20T21:30:00Z"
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
- Host probe: `uv`, `python3` (3.9–3.15), `git`, `make`, `ruff`, `zuban`, `slotscheck`, `codespell`, `prek`, `zizmor`, `zensical`, `pytest`, and `flow` are installed; `go` is not installed locally (Go checks run when `go` is present and in multi-OS CI).
- Specifications (`specs/<flow_id>/spec.md`), chapter specs (`chapters/<ch_id>/spec.md`), and task worksheets (`tasks/<id>-<slug>.md`) are the sole authority for Flow state and commits.
- Group edits across the active chapter and validate once per group with the **Fast Chapter Check** (`< 60s`).
- Reserve **Full Release Check** (`make check`, `make docs`, `make release-smoke`) for `/flow finish` or CI.
- Never mutate Git tags, never commit directly to `main`, and never push without explicit user instruction.
<!-- truth: end -->

## Verification Checks

```bash
# bootstrap (primary checkout only): make install
# fast chapter check (< 60s): make lint-py && make test-unit
# full release check: make check && make docs && make release-smoke && make zizmor
```

## Canonical Commands

- **CI/CD**: `.github/workflows/ci.yml` runs path-gated Linux quality (`ruff`, `zuban`, `slotscheck`, `codespell`, `zizmor`), a fast Python 3.13 + Go launcher + 6-target cross-compile canary, a boundary Python matrix on PRs (full 3.9–3.15 on `main`), docs verification, and 6-launcher wheel smoke tests; opt-in `.github/workflows/ci-full.yml` (`workflow_dispatch` or `full-ci`/`macos`/`windows` PR labels) runs native `macos-15` (`codesign --verify`), `windows-latest`, and full Python 3.9–3.15/3.14t matrices; `.github/workflows/cache-cleanup.yml` prunes PR-scoped caches on PR close.[^ci]

```bash
make install         # setup-env + uv sync --all-groups
make lint-py         # ruff check + ruff format --check + zuban (3.9 & 3.11) + slotscheck + codespell
make lint-go         # go vet ./... (skips when go is absent)
make lint            # lint-py + lint-go
make lint-all        # lint + prek + zizmor
make fix             # ruff check --fix + ruff format + go fmt (alias: format)
make type-check      # zuban check src/py/vacpack (3.9) + tools (3.11)
make test-unit       # pytest src/py/tests/unit -q --tb=short
make test-py         # pytest src/py/tests -q --tb=short
make test-go         # go test -race -v ./... (skips when go is absent)
make test            # test-py + test-go
make docs            # docstring scan + CLI check + zensical build + postbuild + artifact/link verify
make build-launchers # Cross-compile all 6 static native launchers (linux/darwin/windows x amd64/arm64)
make build-wheel     # uv build into dist/
make verify-wheels   # Verify wheel metadata, py.typed, and absence of leaks (CI/release pass --require-launchers for all 6 launchers)
make release-smoke   # Build and offline-install wheel in isolated temp venv
make check           # lint + test
```

[^makefile]: `Makefile`
[^ci]: `.github/workflows/ci.yml`
