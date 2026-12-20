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
  - by: "agent:flow-executor"
    at: "2026-12-20T21:30:00Z"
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
- Python 3.9–3.15 runtime (`uv_build`, `dependencies = []`, optional extras `hatch` and `toml`), Python 3.11+ dev tooling: Ruff `ALL`, strict `zuban`, `slotscheck`, `codespell`, `prek`, `zizmor`, `bump-my-version`, `twine`, `zensical`, and `pytest`.
- Go 1.24+ stdlib-only static launcher (`CGO_ENABLED=0`, `os.OpenRoot`, `debug/macho`, `debug/pe`, Win32 `LockFileEx`/Job Object) cross-compiled to 6 binaries (`linux/{amd64,arm64}`, `darwin/{amd64,arm64}`, `windows/{amd64,arm64}`); CI installs SHA-256-pinned Go `1.27.5`.
- GitHub Actions runs SHA-pinned Python 3.9–3.15 unit tests, Ubuntu/macOS/Windows Go launcher and integration tests, Zensical docs builds, 6-launcher wheel verification, and PyPI Trusted Publishing.
<!-- truth: end -->

## Runtime & Build

- **Python**: `>=3.9` runtime (`dependencies = []`), built with `uv_build>=0.11.0,<0.15.0` (`module-root = "src/py"`, root-anchored `source-exclude`), optional extras `hatch` (`hatchling>=1.26.0`, registering `vacpack.extensions.hatch`) and `toml` (`tomli>=2.0.1; python_version < '3.11'`), and composable `[dependency-groups]` (`lint`, `test`, `doc`, `build`, `dev`).[^pyproject]
- **Go**: Minimum `go 1.24` in `src/go/launcher/go.mod` using the standard library only, compiled with `CGO_ENABLED=0 -trimpath -ldflags="-s -w"` across Linux, macOS, and Windows.[^gomod]
- **CI/CD**: `.github/workflows/ci.yml` runs Ruff `ALL`, strict `zuban`, `slotscheck`, `codespell`, `zizmor`, Python `3.9`–`3.15` unit tests, multi-OS (`ubuntu-latest`, `macos-15`, `windows-latest`) `go vet` / `go test -race` / integration tests, and 6-launcher wheel/release smoke verification.[^ci] `.github/actions/setup-go/action.yml` installs SHA-256-pinned Go `1.27.5`.[^setup_go] `.github/workflows/release.yml` cross-compiles all 6 launchers, validates wheels with `verify_wheels.py --require-launchers`, `check_release`, and `twine check --strict`, and publishes to GitHub Releases and PyPI on `v*` tags.[^release]

[^pyproject]: `pyproject.toml`
[^gomod]: `src/go/launcher/go.mod`
[^ci]: `.github/workflows/ci.yml`
[^release]: `.github/workflows/release.yml`
[^setup_go]: `.github/actions/setup-go/action.yml`
