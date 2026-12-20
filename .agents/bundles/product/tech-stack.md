---
type: tech-stack
title: "Tech Stack"
description: "Verified languages, build backends, linters, and CI workflows for vacpack."
status: stable
tags: [tech-stack, python, go, ci]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:flow-setup"
    at: "2026-12-20T18:45:00Z"
    commit: "9305321"
sources:
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Python manifest"
  - id: gomod
    resource: "repo:src/go/launcher/go.mod"
    title: "Go launcher module"
  - id: ci
    resource: "repo:.github/workflows/ci.yml"
    title: "CI workflow"
  - id: release
    resource: "repo:.github/workflows/release.yml"
    title: "Release workflow"
  - id: setup_go
    resource: "repo:.github/actions/setup-go/action.yml"
    title: "SHA-256-pinned Go installer action"
---

# Tech Stack

<!-- truth: start -->
- Python 3.9–3.15 runtime (`uv_build`), Python 3.11+ dev tooling: Ruff `ALL`, strict `zuban`, `slotscheck`, `codespell`, `prek`, `zizmor`, `bump-my-version`, `twine`, `zensical`, and `pytest`.
- Go 1.24+ stdlib-only static launcher (`CGO_ENABLED=0`, `os.OpenRoot`); CI installs SHA-256-pinned Go `1.27.5`.
- GitHub Actions runs SHA-pinned Python 3.9–3.15 and Go CI checks, builds Zensical docs to GitHub Pages, cross-compiles stubs into wheels, and publishes via PyPI Trusted Publishing.
<!-- truth: end -->

## Runtime & Build

- **Python**: `>=3.9` runtime (supporting 3.9–3.15 so legacy hosts can `pip install vacpack` and pack newer standalone Linux runtimes), built with `uv_build>=0.11.0,<0.15.0` (`module-root = "src/py"`, root-anchored `source-exclude`), zero runtime dependencies, and composable `[dependency-groups]` (`lint`, `test`, `doc`, `build`, `dev`) with `zuban`, Ruff `ALL`, `slotscheck`, `codespell`, `prek`, `zizmor`, `zensical`, `bump-my-version`, `twine`, and `pytest`.[^pyproject]
- **Go**: Minimum `go 1.24` in `src/go/launcher/go.mod` using the standard library only, compiled with `CGO_ENABLED=0 -trimpath -ldflags="-s -w"`.[^gomod]
- **CI/CD**: `.github/workflows/ci.yml` runs Ruff `ALL`, strict `zuban`, `slotscheck`, `codespell`, `zizmor`, Python `3.9`–`3.15` unit tests, `go vet`, `go test -race -v ./...`, and wheel/release smoke verification.[^ci] `.github/actions/setup-go/action.yml` installs SHA-256-pinned Go `1.27.5` with SHA-pinned `actions/cache`.[^setup_go] `.github/workflows/release.yml` verifies tag/package version parity, cross-compiles stubs, validates wheels with `verify_wheels.py`, `check_release`, and `twine check --strict`, and publishes to GitHub Releases and PyPI on `v*` tags.[^release]

[^pyproject]: `pyproject.toml`
[^gomod]: `src/go/launcher/go.mod`
[^ci]: `.github/workflows/ci.yml`
[^release]: `.github/workflows/release.yml`
[^setup_go]: `.github/actions/setup-go/action.yml`
