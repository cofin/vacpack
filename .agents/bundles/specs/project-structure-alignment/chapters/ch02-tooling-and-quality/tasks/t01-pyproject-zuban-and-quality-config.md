---
type: Task
id: "project-structure-alignment:ch02:t01"
chapter_id: ch02-tooling-and-quality
title: "Upgrade pyproject.toml with zuban, Ruff ALL, composable groups, and sync uv.lock"
description: "Replace mypy with zuban, enable Ruff ALL with ban-relative-imports, configure composable dependency-groups, slotscheck, codespell, bumpversion, and lock dependencies."
status: stable
state: completed
priority: P1
verification_strategy: static_validation
worksheet_format: full
depends_on: []
read_set:
  - pyproject.toml
  - uv.lock
files:
  - pyproject.toml
  - uv.lock
tests: []
estimated_loc: 190
plan_revision: 2
plan_commit: "9305321"
claimed_by: null
claimed_at: null
commit: 6c2b7b9
sources:
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Current Python project manifest"
tags: [pyproject, zuban, ruff, dependencies]
last_verified_at: "2026-12-20T19:16:46.450Z"
last_verified_commit: 6c2b7b9
---

# Task: Upgrade `pyproject.toml` with `zuban`, Ruff `ALL`, Composable Groups, and Sync `uv.lock`

## Objective & Scope Boundary

Upgrade `pyproject.toml`[^pyproject] to Cody's modern library quality stack (`zuban`, Ruff `ALL`, `slotscheck`, `codespell`, `prek`, `zizmor`, `bump-my-version`, `zensical`, `mkdocstrings-python`, `coverage[toml]`), keep `dependencies = []`, and regenerate `uv.lock` + `.venv` via `uv lock && uv sync --all-groups`.

## Bounded Read Manifest

- `pyproject.toml`, `uv.lock`

## Symbol & Signature Contracts

- `[project.urls]`: `Homepage`, `Documentation`, `Source`, `Issues`, `Changelog` pointing to `calderous/vacpack`.
- `[dependency-groups]`:
  - `lint = ["codespell>=2.4.1", "prek>=0.4.11", "ruff>=0.14.0", "slotscheck>=0.16.5", "zizmor>=1.28.0", "zuban>=0.11.0"]`
  - `test = ["coverage[toml]>=7.6", "pytest>=8.3", "pytest-cov>=5.0"]`
  - `doc = ["mkdocstrings-python>=2.0.1", "pymdown-extensions>=10.16", "zensical>=0.0.71"]`
  - `build = ["bump-my-version>=1.2.0", "twine>=6.1.0"]`
  - `dev = [{ include-group = "lint" }, { include-group = "test" }, { include-group = "doc" }, { include-group = "build" }]`
- `[tool.uv]`: `exclude-newer = "7 days"` with `[tool.uv.exclude-newer-package]` (`ruff = false`, `zuban = false`, `uv-build = false`).
- `[tool.uv.build-backend]`: `module-root = "src/py"`, `module-name = "vacpack"`, preserve `wheel-exclude = ["**/.DS_Store", "**/.gitkeep"]`, and root-anchored `source-exclude` excludes `/.agents/**`, `/.github/**`, `/docs/**`, `/tools/**`, `/site/**`, `/.cache/**`, `**/.DS_Store`, `**/__pycache__`.
- `[tool.zuban]`: `mode = "default"`, `python_version = "3.11"`, `python_executable = ".venv/bin/python"`, `mypy_path = ["src/py"]`, `strict = true`, `disallow_untyped_defs = true`, `warn_unreachable = true`, `untyped_strict_optional = true`, `exclude_gitignore = true` (remove `[tool.mypy]`).
- `[tool.ruff]`: `line-length = 120`, `target-version = "py311"`, `src = ["src/py", "tools"]`, `select = ["ALL"]`, `ignore = ["COM812", "ISC001", "D203", "D213", "D100", "D104", "D107", "TD", "FIX", "CPY001"]`, `pylint.max-args = 6`, `isort.known-first-party = ["vacpack", "tools", "tests"]`, `isort.split-on-trailing-comma = false`, `flake8-tidy-imports.ban-relative-imports = "all"`, `pydocstyle.convention = "google"`, `format.preview = true`, `format.skip-magic-trailing-comma = true`, `format.docstring-code-format = true`, and explicit `per-file-ignores`:
  - `"src/py/vacpack/bundler.py" = ["S603"]` (verified `subprocess.run` for `go build`)
  - `"src/py/vacpack/cli.py" = ["T201"]` (CLI stdout output)
  - `"src/py/tests/**" = ["S101", "PLR2004", "SLF001", "D", "ANN", "S603", "S607"]`
  - `"tools/**" = ["T201", "S603", "S607", "D", "INP001"]`
- `[tool.slotscheck]`: `strict-imports = true`, `require-superclass = true`, `require-subclass = true`.
- `[tool.codespell]`: `skip = "uv.lock,site,.git,*.tar.gz"`.
- `[tool.coverage.run]` (`source_pkgs = ["vacpack"]`, `branch = true`) and `[tool.coverage.report]` (`show_missing = true`).
- `[tool.pytest.ini_options]`: preserve `pythonpath = ["src/py", "."]` (enabling `tools.*` imports in `test_tools.py`) and `testpaths = ["src/py/tests"]`, `addopts = "--strict-markers --strict-config"`, and `markers = ["unit: fast isolated unit tests", "integration: end-to-end tests requiring Go or Linux host"]`.
- `[tool.bumpversion]`: `current_version = "0.1.0"`, with scoped `[[tool.bumpversion.files]]` for `pyproject.toml` (`search = 'version = "{current_version}"'`), `src/py/vacpack/__metadata__.py` (`search = '__version__: Final[str] = "{current_version}"'`), and `uv.lock` (TOML basic string `search = "name = \"vacpack\"\nversion = \"{current_version}\""`, `replace = "name = \"vacpack\"\nversion = \"{new_version}\""`).

## Edge Cases & Error Semantics

- `uv lock` and `uv sync --all-groups` require PyPI network access; run unsandboxed only for the lock/sync command if the sandbox blocks network.
- Verify `dependencies = []` stays empty so zero runtime dependencies are introduced.

## Public-Seam Test Blueprint

- Verify `uv run --no-sync zuban --version`, `uv run --no-sync slotscheck --version`, `uv run --no-sync prek --version`, `uv run --no-sync zizmor --version`, and `uv run --no-sync zensical --version` all exit `0`.

## Verification

```bash
uv run --no-sync zuban --version && uv run --no-sync slotscheck --version && uv run --no-sync prek --version && uv run --no-sync zizmor --version && uv run --no-sync zensical --version
```

## Acceptance Criteria

- `pyproject.toml` has zero `[tool.mypy]` sections and defines `[tool.zuban]`, Ruff `ALL`, composable `[dependency-groups]`, `[tool.uv] exclude-newer = "7 days"`, and `[tool.bumpversion]`.
- `uv.lock` is updated and `.venv` contains all `dev` tools cleanly.

## Notes & Discoveries

- `uv_build` matches unanchored `source-exclude` globs (such as `.cache/**`) against the unpacked sdist temp path under `~/.cache/uv/sdists-v11/`, which produced an empty wheel until root-level excludes were anchored with a leading `/` (`/.agents/**`, `/.github/**`, `/docs/**`, `/tools/**`, `/site/**`, `/.cache/**`).
- Added `CPY001` to `[tool.ruff.lint] ignore`, `[tool.ruff.lint.pylint] max-args = 6` (preserving public `assemble_onefile` signature), and `[tool.ruff.lint.isort] split-on-trailing-comma = false` (avoiding formatter conflict with `skip-magic-trailing-comma = true`).

[^pyproject]: `pyproject.toml`
