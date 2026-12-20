---
type: Research
research_id: "project-structure-and-naming-20261220"
title: "Primary-Source Audit: Cross-Project Folder Structure & Naming Conventions"
description: "Synthesizes repository layout, module naming, tooling, docs, and CI patterns across 15 of Cody's repositories into a tailored convention proposal for vacpack."
scope: architecture
status: stable
state: promoted
promoted_to: project-structure-alignment
tags: [research, structure, naming, conventions, polyglot]
generated:
  by: "flow/research"
  at: "2026-12-20T18:55:00Z"
verified:
  - by: "agent:researcher"
    at: "2026-12-20T18:55:00Z"
    commit: "9305321"
sources:
  - id: vacpack-pyproject
    resource: "repo:pyproject.toml"
    title: "vacpack Python project manifest"
  - id: vacpack-makefile
    resource: "repo:Makefile"
    title: "vacpack root Makefile"
  - id: vacpack-errors
    resource: "repo:src/py/vacpack/exceptions.py"
    title: "vacpack exceptions module (renamed from errors.py)"
  - id: vacpack-init
    resource: "repo:src/py/vacpack/__init__.py"
    title: "vacpack public exports"
  - id: vertebra-pyproject
    resource: "file:///Users/cody/Code/calderous/vertebra/pyproject.toml"
    title: "Vertebra polyglot Python/Rust/TS manifest"
  - id: vertebra-makefile
    resource: "file:///Users/cody/Code/calderous/vertebra/Makefile"
    title: "Vertebra GNU Makefile automation"
  - id: vertebra-zensical
    resource: "file:///Users/cody/Code/calderous/vertebra/zensical.toml"
    title: "Vertebra Zensical documentation config"
  - id: vertebra-packaging
    resource: "file:///Users/cody/Code/calderous/vertebra/src/py/vertebra/build/packaging/__init__.py"
    title: "Vertebra standalone and onefile packaging exports"
  - id: sqlspec-pyproject
    resource: "file:///Users/cody/Code/litestar/sqlspec/pyproject.toml"
    title: "SQLSpec library manifest, Ruff ALL, mypy, pyright, slotscheck, prek"
  - id: sqlspec-makefile
    resource: "file:///Users/cody/Code/litestar/sqlspec/Makefile"
    title: "SQLSpec Makefile and Zensical docs targets"
  - id: fullstack-spa
    resource: "file:///Users/cody/Code/litestar/fullstack-spa/pyproject.toml"
    title: "Litestar Fullstack SPA polyglot src/py + src/js + uv_build manifest"
  - id: turnfront-pyproject
    resource: "file:///Users/cody/Code/calderous/turnfront/pyproject.toml"
    title: "Turnfront polyglot src/py + src/js + src/rs + src/tauri manifest"
  - id: trekster-pyproject
    resource: "file:///Users/cody/Code/calderous/trekster/pyproject.toml"
    title: "Trekster polyglot manifest and Makefile conventions"
  - id: litestar-vite
    resource: "file:///Users/cody/Code/litestar/litestar-vite/pyproject.toml"
    title: "Litestar-Vite polyglot src/py + src/js library manifest"
  - id: litestar-queues
    resource: "file:///Users/cody/Code/litestar/litestar-queues/pyproject.toml"
    title: "Litestar-Queues modern library layout, prek, zizmor, and lazy __init__"
  - id: litestar-security
    resource: "file:///Users/cody/Code/litestar/litestar-security/pyproject.toml"
    title: "Litestar-Security library layout, import boundaries, and release checks"
  - id: mogemma
    resource: "file:///Users/cody/Code/tools/mogemma/pyproject.toml"
    title: "Mogemma polyglot src/py + src/mo library manifest"
  - id: accord-makefile
    resource: "file:///Users/cody/Code/calderous/accord/Makefile"
    title: "Accord src/swift + tools/ + docs/adr layout"
---

# Primary-Source Audit: Cross-Project Folder Structure & Naming Conventions

<!-- truth: start -->
- Every modern polyglot repository uses `src/<lang>/` (`src/py/<pkg>/`, `src/py/tests/{unit,integration}/`, `src/rs/`, `src/js/`, `src/mo/`, `src/swift/`, `src/tauri/`).
- Python packages consistently expose `py.typed`, `__metadata__.py`, `__main__.py`, `exceptions.py` (not `errors.py`), explicit tuple `__all__`, frozen slotted dataclasses, zero `from __future__ import annotations`, and `ban-relative-imports = "all"`.
- Quality stacks standardize on `uv` (`exclude-newer = "7 days"`), composable `[dependency-groups]`, Ruff `select = ["ALL"]` with Google docstrings, dual typechecking (`mypy` + `pyright`, or `zuban` in Python 3.15 apps), `slotscheck`, `codespell`, `prek`, `zizmor`, and `bump-my-version`.
- Automation lives in `tools/{scripts,docs,hooks}/` (never root `scripts/`) paired with a Rodete-aware GNU `Makefile` (`##@` sections, `INFO`/`OK`/`WARN`/`ERROR` macros).
- Modern libraries standardize on `zensical.toml` + `docs/` + `tools/docs/` verification scripts and single-source root `AGENTS.md` + `.agents/`.
<!-- truth: end -->

## Cross-Repository Audit Matrix

| Repository | Source Layout | Test Layout | Build Backend | Docs Stack | Quality Gates | Tooling Dir |
| --- | --- | --- | --- | --- | --- | --- |
| `vertebra`[^vertebra-pyproject][^vertebra-makefile] | `src/py/vertebra/`, `src/rs/vertebra-*/`, `src/ts/vertebra-client/` | `src/py/tests/{unit,integration}/` | `maturin` | `zensical.toml` + `docs/`[^vertebra-zensical] | Ruff, `mypy`, `pyright`, `stubtest`, Clippy, Biome | `tools/{scripts,docs,benchmarks,pgo}/` |
| `turnfront`[^turnfront-pyproject] | `src/py/turnfront/`, `src/js/`, `src/rs/turnfront-wasm/`, `src/tauri/` | `src/py/tests/{unit,integration}/`, `src/js/tests/` | `hatchling` | `docs/*.md` | Ruff, `mypy`, `tsc`, Vitest, `cargo test` | `tools/{deploy/docker,maps,scripts}/` |
| `trekster`[^trekster-pyproject] | `src/py/trekster/`, `src/js/`, `src/tauri/` | `src/py/tests/` | `hatchling` | `docs/*.md` | Ruff, `zuban`, `prek`, `bun test` | `tools/{deploy/docker,scripts}/` |
| `accord`[^accord-makefile] | `src/swift/{Sources,Tests,Apps}/` | `src/swift/Tests/` | SwiftPM | `docs/{adr,distribution,planning}/` | SwiftLint, SwiftFormat, `swift test` | `tools/{apple,swift}/` |
| `fullstack-spa`[^fullstack-spa] | `src/py/app/`, `src/js/{web,templates}/` | `src/py/tests/` | `uv_build` | Sphinx (`docs/`) | Ruff `ALL`, `mypy`, `pyright`, `slotscheck`, `codespell`, `zizmor`, Biome | `tools/deploy/{docker,k8s,railway}/` |
| `litestar-vite`[^litestar-vite] | `src/py/litestar_vite/`, `src/js/{src,tests}/` | `src/py/tests/{unit,integration,e2e}/` | `hatchling` | `zensical.toml` + `docs/` | Ruff `ALL`, `mypy`, `pyright`, `slotscheck`, `prek`, `oxlint` | `tools/{docs,scripts}/` |
| `mogemma`[^mogemma] | `src/py/mogemma/`, `src/mo/mogemma/` | `src/py/tests/`, `src/mo/tests/` | `hatchling` + `hatch-mojo` | `docs/architecture/` | Ruff `ALL`, `mypy`, `pyright`, `bump-my-version` | `tools/` |
| `sqlspec`[^sqlspec-pyproject][^sqlspec-makefile] | `sqlspec/` (legacy root) | `tests/{unit,integration,fixtures,typing}/` | `hatchling` + `hatch-mypyc` | `zensical.toml` + `docs/` | Ruff `ALL`, `mypy`, `pyright`, `slotscheck`, `prek`, `codespell`, `zizmor` | `tools/{docs,scripts,perf_baselines}/` |
| `litestar-queues`[^litestar-queues] | `src/litestar_queues/` | `src/tests/{unit,integration,helpers}/` | `hatchling` | `zensical.toml` + `docs/` | Ruff `ALL`, `mypy`, `pyright`, `slotscheck`, `prek`, `zizmor`, `no_future_annotations` | `tools/{docs,hooks,scripts,queue_bench}/` |
| `litestar-security`[^litestar-security] | `src/litestar_security/` | `src/tests/{unit,integration,examples,fixtures,helpers}/` | `hatchling` | Sphinx (`docs/`) | Ruff `ALL`, `mypy`, `pyright`, `slotscheck`, `prek`, `codespell`, `zizmor`, import-boundary check | `tools/{hooks,check_*.py}` |
| `vacpack` (current)[^vacpack-pyproject][^vacpack-makefile] | `src/py/vacpack/`, `src/go/launcher/` | `src/py/tests/test_*.py` (flat) | `uv_build` | `README.md` only | Ruff (subset), `mypy`, `pytest`, `go vet` | None yet |

## Signature Naming Conventions

- **Distribution, import, and CLI**: Kebab-case PyPI distribution (`vacpack`), snake_case import (`vacpack`), and a single concise CLI entrypoint (`vacpack = "vacpack.__main__:run_cli"` or `"vacpack.cli:main"`).[^sqlspec-pyproject][^fullstack-spa]
- **Canonical Python package files**:
  - `py.typed` (PEP 561 marker) and `__metadata__.py` (`__all__ = ("__project__", "__version__")`) synced by `bump-my-version`.[^sqlspec-pyproject][^litestar-queues]
  - `__main__.py` supporting `python -m vacpack`.[^sqlspec-pyproject][^fullstack-spa]
  - `exceptions.py` at package root rather than `errors.py` (used consistently in `sqlspec`, `litestar-queues`, `litestar-vite`, and `advanced-alchemy`).[^vacpack-errors][^sqlspec-pyproject][^litestar-queues]
  - Private modules and assets prefixed with `_` (`_stubs/`, `_typing.py`, `_internal.py`); public re-exports declared in tuple `__all__ = (...)` enforced by `flake8-dunder-all --use-tuple`.[^vertebra-packaging][^litestar-queues]
  - Zero `from __future__ import annotations` (enforced via `tools/hooks/no_future_annotations.py`) and `ban-relative-imports = "all"` in Ruff.[^litestar-queues][^litestar-security]
- **Types, exceptions, and environment variables**:
  - Value objects use `@dataclass(frozen=True, slots=True)` named `<Noun>Config`, `<Noun>Spec`, `<Noun>Info`, `<Noun>Report`, or `<Noun>Entry` (`LaunchConfig`, `PackConfig`, `TargetSpec`, `TrailerInfo`).[^vacpack-init]
  - Exceptions inherit from one root `<Project>Error` (`VacpackError`) with specific `<Domain><Kind>Error` subclasses (`VacpackIntegrityError`, and as surface grows: `StubNotFoundError`, `GlibcCeilingError`, `TargetResolutionError`).[^vacpack-errors][^litestar-queues]
  - Environment variables follow `<PREFIX>_<NOUN>` SCREAMING_SNAKE_CASE (`<APP>_RUNTIME_HOME`, `<APP>_RUNTIME_MODE`, `<APP>_RUNTIME_HASH`, `<APP>_RUNTIME_BASE`, `<APP>_RUNTIME_BINARY`, `<APP>_EXTENSION_PATH`).
- **Go launcher naming**: Keep `src/go/launcher/` as a single flat `package main` module (`go.mod`, `main.go`, `lock_unix.go`, `main_test.go`) while single-binary; if `main.go` grows past ~700 LOC, split by responsibility into `trailer.go`, `extract.go`, `env.go`, `lock_unix.go`, and paired `*_test.go` files without adding unnecessary `cmd/` nesting.
- **Docs, tests, Make targets, and Git**:
  - Docs use `kebab-case.md` under `docs/{getting-started,usage,architecture,reference,examples}/` configured by root `zensical.toml`.[^vertebra-zensical][^sqlspec-makefile]
  - Tests mirror module paths under `src/py/tests/{unit,integration,fixtures}/` with `conftest.py`.[^vertebra-pyproject][^turnfront-pyproject]
  - Makefile targets use `##@` section headers, `INFO`/`OK`/`WARN`/`ERROR` macros, Rodete registry detection (`setup-env`), and standard names: `install`, `destroy`, `clean`, `upgrade`, `fix`, `lint`, `lint-py`, `lint-go`, `lint-all`, `type-check`, `slotscheck`, `prek`, `zizmor`, `test`, `test-unit`, `test-integration`, `test-go`, `coverage`, `build-stubs`, `build-wheel`, `build`, `docs`, `docs-serve`, `docs-linkcheck`, `release`, `pre-release`, `check`.[^vertebra-makefile][^sqlspec-makefile]
  - Branches use `feat/<slug>`, `fix/<slug>`, `chore/<slug>`, `docs/<slug>`, `release/<version>` with Conventional Commits (`<type>(<scope>): <summary>`).[^vertebra-makefile][^litestar-security]

## Proposed Folder Structure for vacpack

```text
vacpack/
├── .agents/                        # Flow OKF v0.3 bundle, project skills, and paired subagents
├── .github/
│   ├── actions/
│   │   └── setup-go/action.yml     # SHA-256-pinned Go installer
│   ├── workflows/
│   │   ├── ci.yml                  # Path-scoped lint, mypy/pyright, pytest matrix, go test, wheel check
│   │   ├── docs.yml                # Zensical build & GitHub Pages deploy
│   │   ├── pr-title.yml            # Conventional Commits PR title check
│   │   └── release.yml             # Stubs -> wheel/sdist -> smoke test -> twine -> Release + PyPI
│   ├── dependabot.yml
│   └── zizmor.yml
├── .pre-commit-config.yaml         # prek hooks: conventional-pre-commit, ruff, codespell, dunder-all, slotscheck, no-future-annotations
├── AGENTS.md                       # Single agent entrypoint (no duplicate CLAUDE.md/GEMINI.md)
├── CHANGELOG.md
├── LICENSE
├── Makefile                        # Rodete-aware GNU Make with ##@ sections and standard targets
├── README.md
├── pyproject.toml                  # uv_build, exclude-newer, composable dependency-groups, Ruff ALL, mypy, pyright, slotscheck, bumpversion
├── uv.lock
├── zensical.toml                   # Modern Inter + JetBrains Mono + mkdocstrings docs site
├── docs/
│   ├── index.md
│   ├── assets/
│   ├── stylesheets/extra.css
│   ├── getting-started/            # index.md, installation.md, quickstart.md, cli.md
│   ├── usage/                      # archives.md, onefile.md, targets-and-glibc.md, runtime-cache.md
│   ├── architecture/               # binary-layout.md, go-launcher.md, security-model.md
│   ├── reference/                  # mkdocstrings API & generated CLI reference
│   └── examples/                   # Runnable verified Python examples
├── src/
│   ├── go/
│   │   └── launcher/
│   │       ├── go.mod              # go 1.24, zero external modules
│   │       ├── main.go             # (split into trailer.go, extract.go, env.go as it grows)
│   │       ├── lock_unix.go
│   │       └── main_test.go
│   └── py/
│       ├── vacpack/
│       │   ├── __init__.py         # Explicit tuple __all__ public surface
│       │   ├── __main__.py         # `python -m vacpack` -> run_cli
│       │   ├── __metadata__.py     # __project__, __version__
│       │   ├── py.typed            # PEP 561 typed marker
│       │   ├── _stubs/             # Gitignored prebuilt Go stubs embedded in wheel
│       │   ├── bundler.py          # Staging archive, stub resolution, onefile assembly
│       │   ├── cli.py              # CLI parser and command dispatch
│       │   ├── elf.py              # Pure-Python ELF64 glibc ceiling checker
│       │   ├── exceptions.py       # VacpackError hierarchy (replaces errors.py)
│       │   ├── runtime_cache.py    # Runtime environment inspection and CAS pruning
│       │   ├── targets.py          # TargetSpec, ArtifactPin, TARGET_SPECS
│       │   └── trailer.py          # VACPCK01 framing, LaunchConfig, verification
│       └── tests/
│           ├── __init__.py
│           ├── conftest.py
│           ├── fixtures/           # Shared binary/tar/ELF test helpers
│           ├── unit/
│           │   ├── test_bundler.py
│           │   ├── test_cli.py
│           │   ├── test_elf.py
│           │   ├── test_runtime_cache.py
│           │   ├── test_targets.py
│           │   └── test_trailer.py
│           └── integration/
│               └── test_onefile_roundtrip.py  # Real Go stub build + exec (skipped when go absent)
└── tools/
    ├── __init__.py
    ├── hooks/
    │   └── no_future_annotations.py
    ├── docs/
    │   ├── generate_cli_docs.py
    │   ├── postbuild.py
    │   ├── scan_public_docstrings.py
    │   └── verify_docs_artifacts.py
    └── scripts/
        ├── check_release.py
        ├── setup-env.sh            # Rodete public-registry helper
        └── verify_wheels.py        # Wheel payload + stub inclusion check
```

## Current vs. Proposed Delta for vacpack

| Area | Current State in `vacpack` | Proposed Upgrade | Priority |
| --- | --- | --- | --- |
| Polyglot `src/` layout | `src/py/vacpack/`, `src/go/launcher/`, `uv_build`[^vacpack-pyproject] | Keep as-is; already matches Cody's polyglot standard[^fullstack-spa][^mogemma] | Keep |
| Package markers & entrypoints | Missing `py.typed`, `__metadata__.py`, `__main__.py`[^vacpack-init] | Add all three for PEP 561, `bump-my-version`, and `python -m vacpack`[^sqlspec-pyproject] | P1 |
| Exceptions module name | `src/py/vacpack/errors.py`[^vacpack-errors] | Rename to `exceptions.py` (with `VacpackError` base) to match ecosystem convention[^sqlspec-pyproject][^litestar-queues] | P1 |
| Test tree layout | Flat `src/py/tests/test_*.py`, no `conftest.py` | Split into `src/py/tests/{unit,integration,fixtures}/` + `conftest.py`[^vertebra-pyproject][^turnfront-pyproject] | P1 |
| `pyproject.toml` quality stack | Flat `dev` group, minimal Ruff subset, `mypy` only[^vacpack-pyproject] | Composable `dependency-groups` (`lint`, `test`, `doc`, `build`, `dev`), `[tool.uv] exclude-newer = "7 days"`, Ruff `ALL` + `ban-relative-imports = "all"`, `pyright` (or `zuban`), `slotscheck`, `codespell`, `prek`, `zizmor`, `bump-my-version`[^sqlspec-pyproject][^litestar-queues][^trekster-pyproject] | P1 |
| `Makefile` & `tools/` | Basic 11-target `Makefile`, no `tools/`[^vacpack-makefile] | Add `##@` sections, `INFO`/`OK`/`WARN`/`ERROR` macros, `setup-env` (`tools/scripts/setup-env.sh`), `fix`, `lint-py`, `lint-go`, `lint-all`, `type-check`, `slotscheck`, `prek`, `zizmor`, `coverage`, `release`, `pre-release`, `tools/hooks/no_future_annotations.py`, `tools/scripts/verify_wheels.py`[^vertebra-makefile][^sqlspec-makefile] | P1 |
| Documentation & CI | `README.md` only; minimal `ci.yml` + `release.yml` | Add `zensical.toml`, `docs/`, `tools/docs/`, `CHANGELOG.md`, `.pre-commit-config.yaml`, `.github/{dependabot.yml,zizmor.yml,workflows/{docs,pr-title}.yml}`, and wheel verification in CI[^vertebra-zensical][^litestar-security] | P2 |

## Confidence & Limitations

- **Confidence**: High. All 15 sibling repositories (`vertebra`, `turnfront`, `trekster`, `accord`, `fullstack-spa`, `fullstack-inertia`, `litestar-vite`, `litestar-queues`, `litestar-security`, `litestar-mcp`, `litestar-email`, `litestar-autowire`, `advanced-alchemy`, `flow`, `mogemma`) were inspected directly on disk via their `pyproject.toml`, `Makefile`, `zensical.toml`, `.pre-commit-config.yaml`, `.github/workflows/`, and directory trees.
- **Limitations & open user choices**:
  - `vacpack` is the first Go+Python polyglot package in the portfolio, so `src/go/launcher/` adapts the `src/<lang>/` pattern established by `src/rs/`, `src/mo/`, `src/js/`, and `src/swift/`.
  - Two preferences warrant user confirmation before promoting into a `/flow spec`: (1) renaming `errors.py` to `exceptions.py` vs. keeping `errors.py`, and (2) standardizing static typechecking on `mypy` + `pyright` (used across `vertebra`, `sqlspec`, `litestar-*`, `fullstack-spa`) vs. `zuban` (adopted in `trekster` for Python 3.15).

[^vacpack-pyproject]: `pyproject.toml`
[^vacpack-makefile]: `Makefile`
[^vacpack-errors]: `src/py/vacpack/exceptions.py`
[^vacpack-init]: `src/py/vacpack/__init__.py`
[^vertebra-pyproject]: `/Users/cody/Code/calderous/vertebra/pyproject.toml`
[^vertebra-makefile]: `/Users/cody/Code/calderous/vertebra/Makefile`
[^vertebra-zensical]: `/Users/cody/Code/calderous/vertebra/zensical.toml`
[^vertebra-packaging]: `/Users/cody/Code/calderous/vertebra/src/py/vertebra/build/packaging/__init__.py`
[^sqlspec-pyproject]: `/Users/cody/Code/litestar/sqlspec/pyproject.toml`
[^sqlspec-makefile]: `/Users/cody/Code/litestar/sqlspec/Makefile`
[^fullstack-spa]: `/Users/cody/Code/litestar/fullstack-spa/pyproject.toml`
[^turnfront-pyproject]: `/Users/cody/Code/calderous/turnfront/pyproject.toml`
[^trekster-pyproject]: `/Users/cody/Code/calderous/trekster/pyproject.toml`
[^litestar-vite]: `/Users/cody/Code/litestar/litestar-vite/pyproject.toml`
[^litestar-queues]: `/Users/cody/Code/litestar/litestar-queues/pyproject.toml`
[^litestar-security]: `/Users/cody/Code/litestar/litestar-security/pyproject.toml`
[^mogemma]: `/Users/cody/Code/tools/mogemma/pyproject.toml`
[^accord-makefile]: `/Users/cody/Code/calderous/accord/Makefile`
