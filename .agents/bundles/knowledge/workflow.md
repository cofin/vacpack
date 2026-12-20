---
type: workflow
title: "Development Workflow"
description: "Verified local setup, lint, typecheck, test, and build commands for vacpack."
status: stable
tags: [workflow, makefile, verification]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:36:00Z"
verified:
  - by: "flow/setup"
    at: "2026-12-20T18:36:00Z"
sources:
  - id: makefile
    resource: "repo:Makefile"
    title: "Root Makefile"
---

# Development Workflow

<!-- truth: start -->
Host probe: `uv` (0.13.10), `python3`, `git`, `make`, `ruff`, `mypy`, and `flow` are available; `go` is not currently installed on this workstation.
Use `make check` for fast Python verification (`ruff`, `mypy`, `pytest`); Go checks run automatically when `go` is present and in CI.
<!-- truth: end -->

## Canonical Commands

```bash
make install       # uv sync --dev
make lint          # ruff check + ruff format --check + go vet (when go is installed)
make format        # ruff check --fix + ruff format + go fmt (when go is installed)
make typecheck     # mypy src/py/vacpack (strict, python_version = 3.11)
make test          # pytest -q + go test -v ./... (when go is installed)
make test-py       # pytest -q
make test-go       # go test -v ./...
make build-stubs   # Cross-compile static Go stubs into src/py/vacpack/_stubs
make build-wheel   # uv build into dist/
make check         # lint + typecheck + test
```

## Notes

- All targets live in the root `Makefile`.[^makefile]
- `go` is skipped gracefully by `make lint` and `make test` when absent locally; run `make test-go` and `make build-stubs` once Go 1.24+ is installed or in GitHub Actions.

[^makefile]: `Makefile`
