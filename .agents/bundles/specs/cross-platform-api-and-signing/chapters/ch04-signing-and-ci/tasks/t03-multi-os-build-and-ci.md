---
type: Task
id: "ch04:t03"
chapter_id: ch04-signing-and-ci
title: "Update Makefile, wheel checks, and multi-OS CI/release workflows"
description: "Cross-compile all 6 native Go launchers, update verify_wheels.py for 6 launchers and optional extras, and add Ubuntu, macOS, and Windows CI/release matrix jobs."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: compact
depends_on:
  - "ch03:t02"
  - "ch03:t03"
  - "ch04:t02"
read_set:
  - Makefile
  - tools/scripts/verify_wheels.py
  - .github/workflows/ci.yml
  - .github/workflows/release.yml
  - src/py/tests/unit/test_tools.py
files:
  - Makefile
  - tools/scripts/verify_wheels.py
  - .github/workflows/ci.yml
  - .github/workflows/release.yml
tests:
  - src/py/tests/unit/test_tools.py
estimated_loc: 200
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "9bb7d9be00803d67f3d2d9e1a0221b30a7568671"
sources:
  - id: ch04
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch04-signing-and-ci/spec.md"
    title: "Chapter 4 specification"
  - id: ci
    resource: "repo:.github/workflows/ci.yml"
    title: "Existing CI workflow"
  - id: release
    resource: "repo:.github/workflows/release.yml"
    title: "Existing release workflow"
tags:
  - ci
  - release
  - makefile
  - wheels
---

# Task t03: Update Makefile, wheel checks, and multi-OS CI/release workflows

## Objective & Scope Boundary

Update `Makefile`, `tools/scripts/verify_wheels.py`, `.github/workflows/ci.yml`, and `.github/workflows/release.yml` to cross-compile all 6 native Go launchers (`linux/{amd64,arm64}`, `darwin/{amd64,arm64}`, `windows/{amd64,arm64}`), verify them in wheels, and run native integration tests on Ubuntu, macOS, and Windows runners.[^ch04][^ci][^release]

## Bounded Read Manifest

- `Makefile`
- `tools/scripts/verify_wheels.py`
- `.github/workflows/ci.yml`
- `.github/workflows/release.yml`
- `src/py/tests/unit/test_tools.py`

## Contracts & Edge Cases

- `Makefile`: `build-launchers` builds all 6 static binaries (`vacpack-launcher-linux-amd64`, `vacpack-launcher-linux-arm64`, `vacpack-launcher-darwin-amd64`, `vacpack-launcher-darwin-arm64`, `vacpack-launcher-windows-amd64.exe`, `vacpack-launcher-windows-arm64.exe`) and writes `SHA256SUMS`.
- `tools/scripts/verify_wheels.py`: expand `_REQUIRED_LAUNCHERS` to check all 6 launcher filenames (including `.exe` for Windows); `_check_metadata` optional-extra allowance was already landed in `ch01:t04`.
- `.github/workflows/ci.yml` & `.github/workflows/ci-full.yml`: keep SHA-pinned actions and `zizmor --offline` clean; run fast Linux-only scope-gated canary + boundary Python matrix + 6-target Go cross-compilation in `ci.yml`, and opt-in `macos-15` (`codesign --verify`) + `windows-latest` + full Python 3.9–3.15/3.14t matrix in `ci-full.yml` (`workflow_dispatch` or `full-ci`/`macos`/`windows` labels), plus `cache-cleanup.yml` on PR close.
- `.github/workflows/release.yml`: build all 6 launchers before `uv build`, validate with `verify_wheels.py --require-launchers`, and attach all 6 launchers + `SHA256SUMS` to GitHub Releases.

## Test Matrix

- `src/py/tests/unit/test_tools.py`: update `verify_wheel` tests for all 6 required launchers and optional extra `Requires-Dist` allowance vs unconditional `Requires-Dist` rejection.
- Run `uv run --no-sync zizmor --offline .github/workflows .github/actions`.

## Verification

```bash
uv run --no-sync ruff check tools src/py/tests/unit/test_tools.py && uv run --no-sync zuban check --python-version 3.11 tools && uv run --no-sync zizmor --offline .github/workflows .github/actions && uv run --no-sync pytest src/py/tests/unit/test_tools.py -q --tb=short
```

## Acceptance Criteria

- `zizmor --offline` passes with 0 findings on updated workflows.
- `verify_wheels.py` enforces all 6 launchers and zero unconditional runtime dependencies.

[^ch04]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch04-signing-and-ci/spec.md`
[^ci]: `.github/workflows/ci.yml`
[^release]: `.github/workflows/release.yml`
