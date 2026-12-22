---
type: tech-stack
title: "Tech Stack"
description: "Verified languages, build backends, linters, and CI workflows for vacpack."
status: stable
tags: [tech-stack, python, go, ci]
generated:
  by: "tool:bb-setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:bb-review"
    at: "2026-12-20T23:55:00Z"
    commit: "5e009ad"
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
- Python 3.9–3.15 runtime (`uv_build`, `dependencies = []`, optional extras `hatch`, `toml`, and `zstd`), Python 3.11+ dev tooling: Ruff `ALL`, strict `zuban`, `slotscheck`, `codespell`, `prek`, `zizmor`, `bump-my-version`, `twine`, `zensical`, and `pytest`.
- Go 1.24+ static launcher with zero external modules (`CGO_ENABLED=0`, `os.OpenRoot`, direct `encoding/binary` Mach-O/PE parsing, reflection-free `config_json.go`, verbatim Go 1.27.4 BSD-3-Clause `internal/zstd`, Win32 `LockFileEx`/Job Object) cross-compiled to 6 binaries (`linux/{amd64,arm64}`, `darwin/{amd64,arm64}`, `windows/{amd64,arm64}`); CI installs SHA-256-pinned Go `1.27.5`.
- GitHub Actions runs path-gated Linux quality/canary/matrix/docs/wheel checks in `ci.yml`, opt-in macOS (`macos-15`) + Windows (`windows-latest`) + full Python 3.9–3.15/3.14t matrices in `ci-full.yml`, PR cache cleanup in `cache-cleanup.yml`, and PyPI Trusted Publishing in `release.yml`.
<!-- truth: end -->

## Runtime & Build

- **Python**: `>=3.9` runtime (`dependencies = []`), built with `uv_build>=0.11.0,<0.15.0` (`module-root = "src/py"`, `source-include = ["src/go/launcher/**"]`, root-anchored `source-exclude`) plus stdlib `tools/scripts/build_wheels.py` for 6 platform wheels. Optional extras are `hatch` (`hatchling>=1.26.0`), `toml` (`tomli>=2.0.1; python_version < '3.11'`), and `zstd` (`backports.zstd>=1.0.0; python_version >= '3.10' and python_version < '3.14'`), with composable `[dependency-groups]` (`lint`, `test`, `doc`, `build`, `dev`).[^pyproject]
- **Go**: Minimum `go 1.24` in `src/go/launcher/go.mod` with zero external modules (plus verbatim Go 1.27.4 `src/internal/zstd` under `src/go/launcher/internal/zstd/`), compiled with `CGO_ENABLED=0 -trimpath -buildvcs=false -ldflags="-s -w -buildid="` across Linux, macOS, and Windows.[^gomod]
- **CI/CD**:
  - `.github/workflows/ci.yml` runs path-gated Linux quality (`ruff`, `zuban`, `slotscheck`, `codespell`, `zizmor`), a Python 3.13 Go canary, boundary PR matrices (full 3.9–3.15 on `main`), Zensical docs checks, and 6-launcher wheel smoke tests.[^ci]
  - `.github/workflows/ci-full.yml` (`workflow_dispatch` or `full-ci`/`macos`/`windows` PR labels) runs native `macos-15` (`codesign --verify`), `windows-latest`, and full Python `3.9`–`3.15`/`3.14t` matrices.
  - `.github/workflows/cache-cleanup.yml` deletes PR-scoped caches on PR close.
  - `.github/actions/setup-go/action.yml` installs SHA-256-pinned Go `1.27.5` on Linux and macOS and verifies preinstalled Go `>= 1.24` in pure Bash on Windows.[^setup_go]
  - `.github/workflows/release.yml` cross-compiles all 6 launchers (with `.gz` copies and `SHA256SUMS`), builds 7 wheels plus 1 clean sdist, validates them with `verify_wheels.py --require-launchers --require-full-set dist/*`, `check_release --require-launchers`, and `twine check --strict`, then publishes to GitHub Releases and PyPI on `v*` tags.[^release]
