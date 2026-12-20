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
- Python 3.11–3.15 with `uv_build`, Ruff, strict `mypy`, and `pytest`.
- Go 1.24+ stdlib-only static launcher (`CGO_ENABLED=0`, `os.OpenRoot`); CI installs SHA-256-pinned Go `1.27.5`.
- GitHub Actions runs Python/Go CI checks, cross-compiles stubs into wheels, and publishes via PyPI Trusted Publishing.
<!-- truth: end -->

## Runtime & Build

- **Python**: `>=3.11` (supporting 3.11–3.15), built with `uv_build>=0.11.0,<0.15.0` (`module-root = "src/py"`), zero runtime dependencies, and dev dependencies `mypy>=1.14`, `pytest>=8.3`, and `ruff>=0.9`.[^pyproject]
- **Go**: Minimum `go 1.24` in `src/go/launcher/go.mod` using the standard library only, compiled with `CGO_ENABLED=0 -trimpath -ldflags="-s -w"`.[^gomod]
- **CI/CD**: `.github/workflows/ci.yml` runs Ruff, strict `mypy`, `pytest`, `go vet`, and `go test -race -v ./...`.[^ci] `.github/actions/setup-go/action.yml` installs SHA-256-pinned Go `1.27.5`.[^setup_go] `.github/workflows/release.yml` cross-compiles stubs, embeds them into the wheel, and publishes to GitHub Releases and PyPI on `v*` tags.[^release]

[^pyproject]: `pyproject.toml`
[^gomod]: `src/go/launcher/go.mod`
[^ci]: `.github/workflows/ci.yml`
[^release]: `.github/workflows/release.yml`
[^setup_go]: `.github/actions/setup-go/action.yml`
