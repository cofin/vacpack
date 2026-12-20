---
type: Spec
flow_id: project-structure-alignment
title: "Project Structure, Naming, Zuban Quality Stack, Docs & CI Alignment"
description: "Align vacpack package modules, test layout, zuban/Ruff ALL/prek/zizmor quality gates, Makefile, Zensical docs, and GitHub Actions with Cody's cross-project conventions."
status: stable
state: completed
planning_quality: standard
planning_degraded_reason: null
has_chapters: true
chapters:
  - ch01-package-and-tests
  - ch02-tooling-and-quality
  - ch03-docs-and-ci
current_chapter: null
current_task: null
parent_flow: null
chapter_id: null
planning_status: complete
depends_on_chapters: []
replan_trigger: null
plan_revision: 2
plan_commit: "9305321"
last_verified_checkpoint: "d86cd43"
last_reviewed_chapter: ch03-docs-and-ci
last_reviewed_commit: "d86cd43"
research:
  - research/project-structure-and-naming_20261220.md
generated:
  by: "flow/spec"
  at: "2026-12-20T19:00:00Z"
verified:
  - by: "agent:flow-planner"
    at: "2026-12-20T19:00:00Z"
    commit: "9305321"
sources:
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Python manifest and tool configuration"
  - id: makefile
    resource: "repo:Makefile"
    title: "Root Makefile targets"
  - id: pkg_init
    resource: "repo:src/py/vacpack/__init__.py"
    title: "Public package exports"
  - id: pkg_errors
    resource: "repo:src/py/vacpack/exceptions.py"
    title: "Exceptions module"
  - id: pkg_bundler
    resource: "repo:src/py/vacpack/bundler.py::assemble_onefile"
    title: "Python bundler and stub assembly"
  - id: pkg_cli
    resource: "repo:src/py/vacpack/cli.py::main"
    title: "CLI entrypoint"
  - id: go_main
    resource: "repo:src/go/launcher/main.go::readTrailer"
    title: "Go launcher trailer parser"
  - id: ci_yml
    resource: "repo:.github/workflows/ci.yml"
    title: "CI workflow"
  - id: release_yml
    resource: "repo:.github/workflows/release.yml"
    title: "Release workflow"
  - id: agents_md
    resource: "repo:AGENTS.md"
    title: "Root agent instructions"
tags: [architecture, packaging, tooling, zuban, docs, ci]
---

# Project Structure, Naming, Zuban Quality Stack, Docs & CI Alignment

<!-- truth: start -->
- Zero runtime dependencies (`pyproject.toml` `dependencies = []`) and Python 3.9–3.15 runtime compatibility (Python 3.11+ dev/docs tooling) remain non-negotiable.
- Clean-break rename `src/py/vacpack/errors.py` to `src/py/vacpack/exceptions.py`; add `py.typed`, `__metadata__.py`, and `__main__.py`, and export `check_staged_glibc` in `bundler.__all__`.
- Typechecking standardizes on `zuban` (`python_version = "3.9"` on `src/py/vacpack`, `3.11` on `tools`, `strict = true`) replacing `mypy`, paired with Ruff `select = ["ALL"]`, `ban-relative-imports = "all"`, `slotscheck`, `codespell`, `prek`, `zizmor`, and `bump-my-version`.
- Tests reorganize into `src/py/tests/{__init__.py,conftest.py,fixtures/,unit/,integration/}` using real temporary files with zero mocked I/O.
- Automation lives in `tools/{hooks,scripts,docs}/` paired with a Rodete-aware `Makefile`, `zensical.toml` + `docs/`, and `zizmor`-clean GitHub Actions workflows.
- The static Go launcher (`src/go/launcher/`, `CGO_ENABLED=0`, `VACPCK01` trailer) stays wire-compatible and untouched.
<!-- truth: end -->

## 1. Specification, Context & Provenance

### 1.1 Problem Statement & Objectives

The initial `vacpack` scaffold already follows the polyglot `src/py/vacpack/` + `src/go/launcher/` layout and `uv_build` backend[^pyproject], but lacks the package hygiene, test separation, quality gates, tooling scripts, documentation site, and hardened CI workflows shared across Cody's other repositories (`vertebra`, `sqlspec`, `turnfront`, `trekster`, `fullstack-spa`, `litestar-queues`, `litestar-security`).

This specification aligns `vacpack` in three gated chapters:

1. **Package hygiene & test layout (`ch01`)**: Rename `errors.py` to `exceptions.py`[^pkg_errors], add `py.typed`, `__metadata__.py`, and `__main__.py`, repair `bundler.__all__`[^pkg_bundler], and split flat tests into `unit/` and `integration/`.
2. **Zuban quality stack, `tools/`, & `Makefile` (`ch02`)**: Upgrade `pyproject.toml`[^pyproject] to composable `[dependency-groups]`, `[tool.uv] exclude-newer = "7 days"`, Ruff `ALL`, `[tool.zuban]`, `slotscheck`, `codespell`, `prek`, `zizmor`, and `[tool.bumpversion]`; add `tools/{hooks,scripts}/` and upgrade `Makefile`[^makefile].
3. **Zensical docs, hardened CI, & OKF sync (`ch03`)**: Add `zensical.toml`, `docs/`, `tools/docs/`, `CHANGELOG.md`, `zizmor`-clean `.github/workflows/`[^ci_yml][^release_yml], and synchronize `AGENTS.md`[^agents_md] and `.agents/` knowledge/skills.

### 1.2 Upstream Execution Baseline

- Base commit: `9305321` on branch `feat/scaffolding`.
- Promoted primary-source research: `research/project-structure-and-naming_20261220.md` (15 audited sibling repositories).
- Host probe: `uv` (`0.13.10`), `python3` (`3.13.7`), `make`, `git`, `ruff`, `pytest`, `flow` installed; `go` absent locally (Go checks run in CI and when `go` is installed).

### 1.3 Code Analysis & Interface Summary

| Area | Files Examined | Public Interface & Dependency Category | Affected Docs / OKF Chapters |
| --- | --- | --- | --- |
| Exceptions & Exports | `src/py/vacpack/errors.py`, `src/py/vacpack/__init__.py`[^pkg_errors][^pkg_init] | `VacpackError`, `VacpackIntegrityError`, `__all__`; In-process | `domains/packaging-and-runtime.md`, `testing/suite.md`, `skills/python-packager/` |
| Bundler & CLI | `src/py/vacpack/bundler.py::assemble_onefile`, `src/py/vacpack/cli.py::main`[^pkg_bundler][^pkg_cli] | `archive_distribution`, `assemble_onefile`, `check_staged_glibc`, `main(argv)`; Local filesystem + optional `go` subprocess | `architecture/launcher-and-trailer.md`, `docs/reference/` |
| Build & Tooling | `pyproject.toml`, `Makefile`[^pyproject][^makefile] | `uv_build`, `make` targets; Local toolchain + PyPI lock sync | `product/tech-stack.md`, `knowledge/workflow.md`, `AGENTS.md`, `README.md` |
| Go Launcher | `src/go/launcher/main.go::readTrailer`[^go_main] | `VACPCK01` trailer & `CGO_ENABLED=0` stub; Unchanged wire contract | `docs/architecture/go-launcher.md` |
| CI & Release | `.github/workflows/ci.yml`, `.github/workflows/release.yml`[^ci_yml][^release_yml] | GitHub Actions CI, Pages deploy, PyPI Trusted Publishing | `product/tech-stack.md`, `docs/usage/` |

### 1.4 Relevant OKF Knowledge Chapters & Skills

- `.agents/bundles/knowledge/workflow.md` — Canonical verification and chapter-loop rules.
- `.agents/bundles/knowledge/domains/packaging-and-runtime.md` — Entity glossary and error contracts.
- `.agents/bundles/knowledge/patterns/python-and-go-conventions.md` — Dataclass, atomic write, and Python 3.11 rules.
- `.agents/bundles/knowledge/testing/suite.md` — Real-artifact testing rules and canonical test map.
- `.agents/skills/python-packager/SKILL.md` and `.agents/skills/review-python-packager/SKILL.md`.

## 2. Requirements, Concrete Contracts & Architecture

### Requirements

- **R1 (Clean-Break Exceptions Rename)**: Rename `src/py/vacpack/errors.py` to `src/py/vacpack/exceptions.py`, update every internal and test import, and remove `errors.py` without leaving a compatibility shim.
- **R2 (Package Metadata, Typing Marker & Module CLI)**: Add `src/py/vacpack/py.typed`, `src/py/vacpack/__metadata__.py` (`__project__ = "vacpack"`, `__version__ = "0.1.0"`), and `src/py/vacpack/__main__.py` (`run_cli() -> NoReturn`), exporting `__project__` and `__version__` in `vacpack.__init__.__all__` and adding `"check_staged_glibc"` to `vacpack.bundler.__all__`.
- **R3 (Canonical Test Hierarchy & Coverage)**: Reorganize tests into `src/py/tests/{__init__.py,conftest.py,fixtures/,unit/,integration/}`, delete flat `src/py/tests/test_*.py`, add real-file unit tests for `bundler`, `elf` (synthetic ELF64 `SHT_GNU_VERNEED`), `cli`, and `__metadata__`/`py.typed`, and add `@pytest.mark.integration` Go round-trip tests that skip cleanly when `go` is absent or host is non-Linux.
- **R4 (Zuban & Composable `pyproject.toml`)**: Keep `dependencies = []`, configure composable `[dependency-groups]` (`lint`, `test`, `doc`, `build` including `bump-my-version` and `twine`, `dev`), `[tool.uv] exclude-newer = "7 days"`, Ruff `select = ["ALL"]` with `ban-relative-imports = "all"` and Google docstrings, `[tool.zuban]` (`python_version = "3.11"`, `strict = true`) replacing `[tool.mypy]`, `[tool.slotscheck]`, `[tool.codespell]`, `[tool.coverage]`, `[tool.pytest.ini_options]`, and `[tool.bumpversion]` syncing `pyproject.toml`, `uv.lock`, and `src/py/vacpack/__metadata__.py`.
- **R5 (`prek` & `tools/` Hygiene Scripts)**: Add `.pre-commit-config.yaml`, `tools/hooks/no_future_annotations.py`, `tools/scripts/setup-env.sh`, `tools/scripts/verify_wheels.py`, and `tools/scripts/check_release.py`.
- **R6 (Rodete-Aware `Makefile`)**: Upgrade `Makefile` with `##@` section headers, `INFO`/`OK`/`WARN`/`ERROR` macros, Rodete registry detection (`setup-env`), standard lint/type/test/docs/release targets, and graceful Go skipping when `go` is absent.
- **R7 (Zero Lint/Type Regressions)**: Remediate any Ruff `ALL`, `zuban`, `slotscheck`, or `codespell` findings across `src/py/` and `tools/`, with unit tests covering `tools/hooks/no_future_annotations.py` and `tools/scripts/verify_wheels.py`.
- **R8 (Zensical Documentation Site & Verifiers)**: Add `zensical.toml`, `CHANGELOG.md`, `docs/` (`getting-started/`, `usage/`, `architecture/`, `reference/`, `examples/`), and `tools/docs/{scan_public_docstrings,generate_cli_docs,postbuild,verify_docs_artifacts}.py`; update `README.md` and `.gitignore` (`site/`, `.cache/`).
- **R9 (Hardened GitHub Actions)**: Add `.github/dependabot.yml`, `.github/zizmor.yml`, `.github/workflows/pr-title.yml`, and `.github/workflows/docs.yml`; harden `ci.yml` and `release.yml` with SHA-pinned actions, least-privilege `permissions`, Python `3.11`–`3.15` matrix, `zuban`/`ruff`/`slotscheck`/`zizmor`, Go `vet`/`test -race`, and wheel/release smoke verification.
- **R10 (Full Agent & OKF Knowledge Sync)**: Update `AGENTS.md`, `.agents/bundles/{product,knowledge}/**`, `.agents/skills/**`, and `.agents/agents/**` to remove stale `errors.py` and `mypy` references, re-sync Codex pointers, and pass `flow okf validate`, `flow catalog lint`, and `flow setup audit`.

### Non-Goals / Out-of-Scope

- No changes to the `VACPCK01` binary trailer format or `src/go/launcher/` runtime behavior.
- No runtime third-party dependencies added to `pyproject.toml`.
- No compatibility re-export shim for `vacpack.errors` (pre-1.0 clean break).
- No Git tag mutations or remote pushes.

### Concrete Public Contracts

```python
# src/py/vacpack/__metadata__.py
__all__ = ("__project__", "__version__")
__project__: Final[str] = "vacpack"
__version__: Final[str] = "0.1.0"

# src/py/vacpack/exceptions.py
__all__ = ("VacpackError", "VacpackIntegrityError")
class VacpackError(RuntimeError): ...
class VacpackIntegrityError(VacpackError): ...

# src/py/vacpack/__main__.py
__all__ = ("run_cli",)
def run_cli() -> NoReturn:
    raise SystemExit(main())
```

- **CLI**: `vacpack = "vacpack.cli:main"` (retained) and `python -m vacpack` via `__main__.py::run_cli`.
- **Wheel Verification (`tools/scripts/verify_wheels.py`)**: `verify_wheel(wheel_path: Path, *, require_stubs: bool = False) -> list[str]` returns violations (missing `py.typed` or `__metadata__.py`, non-empty `Requires-Dist`, leaked `tests/` or `.agents/`, missing `_stubs/vacpack-stub-linux-{amd64,arm64}` when `require_stubs=True`); CLI exits `0` when empty, `1` otherwise.
- **No-Future-Annotations Hook (`tools/hooks/no_future_annotations.py`)**: `main(argv: Sequence[str]) -> int` parses each `.py` argument via `ast.parse` and exits `1` if any imports `from __future__ import annotations`.

### Caller-to-Collaborator Integration Map

- `python -m vacpack` &rarr; `vacpack.__main__.run_cli` &rarr; `vacpack.cli.main` &rarr; `vacpack.{bundler,trailer,runtime_cache,targets}` &rarr; `vacpack.exceptions.VacpackError`.
- `make lint-py` &rarr; `ruff check` + `ruff format --check` + `zuban check src/py/vacpack tools` + `slotscheck -m vacpack` + `codespell`.
- `make docs` &rarr; `tools/docs/scan_public_docstrings.py` &rarr; `tools/docs/generate_cli_docs.py --check` &rarr; `zensical build --clean` &rarr; `tools/docs/postbuild.py` &rarr; `tools/docs/verify_docs_artifacts.py --site-dir site`.
- `.github/workflows/release.yml` &rarr; `make build-stubs` &rarr; `make build-wheel` &rarr; `tools/scripts/verify_wheels.py --require-stubs` &rarr; `tools/scripts/check_release.py` &rarr; `twine check --strict` &rarr; Release + PyPI.

### Failure Modes / Invariants

| Failure Mode | Trigger | Required Handling |
| --- | --- | --- |
| Stale `vacpack.errors` import | Leftover import in package, tests, docs, or `.agents/` knowledge/skills | `git grep -n -E "vacpack\.errors|errors\.py" -- src/py docs tools AGENTS.md .agents/bundles/product .agents/bundles/knowledge .agents/skills .agents/agents` returns zero matches |
| `zuban` rejects Python 3.11 typing | Unsupported syntax or untyped defs | `[tool.zuban]` pins `python_version = "3.11"` and `strict = true`; all `src/py/vacpack` and `tools` pass |
| Wheel leaks tests or adds runtime deps | Misconfigured `uv_build` exclude or dependency | `tools/scripts/verify_wheels.py` fails loudly (`exit 1`) on non-empty `Requires-Dist` or leaked paths |
| Offline sandbox during `uv lock` | `ch02:t01` adds new dev dependencies | Documented network step for `uv lock` + `uv sync --all-groups`; all subsequent checks use `uv run --no-sync` |
| Missing `go` binary on macOS | Running `make lint` or `make test` locally | `Makefile` skips Go commands with clear message; integration round-trip test skips cleanly via `pytest.skip` |
| Unpinned GitHub Action | New or edited workflow or composite action | `uv run --no-sync zizmor .github/workflows .github/actions` must exit `0` |

### Alternatives Considered

- **`exceptions.py` vs. `errors.py`**: Chose `exceptions.py` (user confirmed) to match `sqlspec`, `litestar-queues`, `litestar-vite`, and `advanced-alchemy`.
- **`zuban` vs. `mypy` + `pyright`**: Chose `zuban` (user confirmed) for single fast Rust-based mypy-compatible strict typechecking matching `trekster`.
- **`uv_build` vs. `hatchling`**: Kept `uv_build` since `vacpack` has zero custom Python build hooks and embeds prebuilt `_stubs/` cleanly.
- **Flat `src/go/launcher/` vs. `src/go/cmd/`**: Kept flat `src/go/launcher/` because it builds one static binary with zero external Go modules.

## 3. Documentation & OKF Knowledge Plan

Progress: `[15/15 files documented]`

- [x] `README.md` — Update commands (`make type-check`, `make docs`, `make check`) and docs links (`ch03:t01`)
- [x] `CHANGELOG.md` — Add initial changelog structure (`ch03:t01`)
- [x] `zensical.toml` & `docs/**` — Full Zensical docs site (`ch03:t01`)
- [x] `AGENTS.md` — Update Quick Commands for `zuban`, `type-check`, `docs`, `lint-all` while preserving `project-customization` (`ch03:t04`)
- [x] `.agents/bundles/product/product-guidelines.md` — Replace `mypy` with `zuban`, add `exceptions.py` rule (`ch03:t04`)
- [x] `.agents/bundles/product/tech-stack.md` — Update dev toolchain (`zuban`, `prek`, `slotscheck`, `zizmor`, `zensical`) (`ch03:t04`)
- [x] `.agents/bundles/knowledge/workflow.md` — Update host probe, fast check, and canonical `Makefile` targets (`ch03:t04`)
- [x] `.agents/bundles/knowledge/architecture/launcher-and-trailer.md` — Verify sources and module links (`ch03:t04`)
- [x] `.agents/bundles/knowledge/domains/packaging-and-runtime.md` — Update `errors.py` source to `exceptions.py` (`ch03:t04`)
- [x] `.agents/bundles/knowledge/patterns/python-and-go-conventions.md` — Update `mypy` -> `zuban` and Ruff `ALL` / `slotscheck` rules (`ch03:t04`)
- [x] `.agents/bundles/knowledge/testing/suite.md` — Update canonical test map to `src/py/tests/{unit,integration}/` (`ch03:t04`)
- [x] `.agents/skills/python-packager/SKILL.md` — Update scope (`exceptions.py`, `__metadata__.py`, `__main__.py`) and `zuban` (`ch03:t04`)
- [x] `.agents/skills/python-packager/references/modules-and-contracts.md` — Update `errors.py` -> `exceptions.py` and new modules (`ch03:t04`)
- [x] `.agents/skills/review-python-packager/SKILL.md` & `references/checklist.md` — Update `PY-04` to `zuban`, Ruff `ALL`, `slotscheck` (`ch03:t04`)
- [x] `.agents/agents/python-packager-{reviewer,specialist}.md` & Codex sync — Align check commands and re-run `flow agents sync --harness codex` (`ch03:t04`)

## 4. Requirement-to-Task Traceability Matrix

| Requirement | Chapter / Tasks | Verification Command |
| --- | --- | --- |
| R1 (`errors.py` &rarr; `exceptions.py`) | `ch01:t01` | `uv run --no-sync pytest src/py/tests -q --tb=short` |
| R2 (`py.typed`, `__metadata__`, `__main__`, `__all__`) | `ch01:t01`, `ch01:t02` | `uv run --no-sync pytest src/py/tests/unit/test_cli.py -q --tb=short` |
| R3 (`unit/` + `integration/` test hierarchy) | `ch01:t03`, `ch01:t04` | `uv run --no-sync pytest src/py/tests/unit -q --tb=short` |
| R4 (`pyproject.toml` + `zuban` + Ruff `ALL`) | `ch02:t01`, `ch02:t04` | `uv run --no-sync zuban check src/py/vacpack tools` |
| R5 (`prek` + `tools/{hooks,scripts}/`) | `ch02:t02`, `ch02:t04` | `uv run --no-sync pytest src/py/tests/unit/test_tools.py -q --tb=short` |
| R6 (Rodete-aware `Makefile`) | `ch02:t03` | `make help && make lint-py && make test-unit` |
| R7 (Ruff `ALL` / `zuban` / `slotscheck` remediation) | `ch02:t04` | `uv run --no-sync ruff check src/py tools && uv run --no-sync slotscheck -m vacpack` |
| R8 (Zensical docs + `tools/docs/`) | `ch03:t01`, `ch03:t02` | `make docs` |
| R9 (Hardened GitHub Actions + `zizmor`) | `ch03:t03` | `uv run --no-sync zizmor .github/workflows .github/actions` |
| R10 (`AGENTS.md` + `.agents/` OKF & Codex sync) | `ch03:t04` | `flow okf validate --json && flow catalog lint --json && flow setup audit --json` |

## 5. Implementation Plan

- [x] [c3af897] `ch01-package-and-tests` — Python Package Hygiene & Canonical Test Layout (chapters/ch01-package-and-tests/spec.md)
  - Fast Chapter Check: `uv run --no-sync ruff check src/py && uv run --no-sync pytest src/py/tests/unit -q --tb=short`
- [x] [ed92e1a] `ch02-tooling-and-quality` — Zuban Quality Stack, Tools & Rodete Makefile (chapters/ch02-tooling-and-quality/spec.md)
  - Fast Chapter Check: `uv run --no-sync ruff check src/py tools && uv run --no-sync zuban check src/py/vacpack tools && uv run --no-sync slotscheck -m vacpack && uv run --no-sync pytest src/py/tests/unit -q --tb=short`
- [x] [d86cd43] `ch03-docs-and-ci` — Zensical Docs, Hardened CI & OKF Knowledge Sync (chapters/ch03-docs-and-ci/spec.md)
  - Fast Chapter Check: `uv run --no-sync python tools/docs/scan_public_docstrings.py && uv run --no-sync python tools/docs/generate_cli_docs.py --check && uv run --no-sync zensical build --clean && uv run --no-sync python tools/docs/postbuild.py && uv run --no-sync python tools/docs/verify_docs_artifacts.py --site-dir site && uv run --no-sync zizmor .github/workflows .github/actions && flow okf validate --json`

## 6. Current State & Remaining Plan Snapshot

- **State**: `completed` (`status: stable`, `plan_revision: 2`, anchored at `9305321`, reviewed through `d86cd43`).
- **Completed Chapters**: `3/3` (`ch01-package-and-tests` `[c3af897]`, `ch02-tooling-and-quality` `[ed92e1a]`, `ch03-docs-and-ci` `[d86cd43]`), plus zero-dependency Python 3.9–3.15 runtime extension (`72f3867`).
- **Remaining Chapters**: None.
- **Next Action**: Ready for `/flow finish project-structure-alignment` or PR creation on `feat/scaffolding`.

[^pyproject]: `pyproject.toml`
[^makefile]: `Makefile`
[^pkg_init]: `src/py/vacpack/__init__.py`
[^pkg_errors]: `src/py/vacpack/exceptions.py`
[^pkg_bundler]: `src/py/vacpack/bundler.py::assemble_onefile`
[^pkg_cli]: `src/py/vacpack/cli.py::main`
[^go_main]: `src/go/launcher/main.go::readTrailer`
[^ci_yml]: `.github/workflows/ci.yml`
[^release_yml]: `.github/workflows/release.yml`
[^agents_md]: `AGENTS.md`
