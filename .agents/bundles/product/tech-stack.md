---
type: tech-stack
title: "Tech Stack"
description: "Verified languages, build backends, linters, and CI workflows for vacpack."
status: stable
tags: [tech-stack, python, go, ci]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:36:00Z"
verified:
  - by: "flow/setup"
    at: "2026-12-20T18:36:00Z"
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
---

# Tech Stack

<!-- truth: start -->
Python 3.11–3.15 with `uv_build`, Ruff, strict `mypy`, and `pytest`.
Go 1.24+ stdlib-only static launcher (`CGO_ENABLED=0`, `os.OpenRoot`).
GitHub Actions builds stubs via a SHA-256-pinned Go installer and publishes via PyPI Trusted Publishing.
<!-- truth: end -->

## Runtime & Build

- **Python**: `>=3.11` (supporting 3.11–3.15), built with `uv_build>=0.11.0,<0.15.0` (`module-root = "src/py"`).[^pyproject]
- **Go**: `1.24+` standard library only (`src/go/launcher/`), compiled with `CGO_ENABLED=0 -trimpath -ldflags="-s -w"`.[^gomod]
- **CI/CD**: `.github/workflows/ci.yml` runs Python checks and Go tests; `.github/workflows/release.yml` cross-compiles stubs, embeds them into the wheel, and publishes on `v*` tags.[^ci]

[^pyproject]: `pyproject.toml`
[^gomod]: `src/go/launcher/go.mod`
[^ci]: `.github/workflows/ci.yml`
