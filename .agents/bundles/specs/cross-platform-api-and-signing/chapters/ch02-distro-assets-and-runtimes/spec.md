---
type: Spec
parent_flow: cross-platform-api-and-signing
chapter_id: ch02-distro-assets-and-runtimes
title: "Chapter 2: Python Distros, Asset Hooks, Companion JS Runtimes & CLI"
description: "Add pinned python-build-standalone and local --python-dist staging with uv wheel installation, asset build/mount integration, opt-in bun/node companion runtimes, cross-platform binary compatibility checks, and updated vacpack pack CLI."
status: stable
state: completed
planning_status: complete
depends_on_chapters:
  - ch01-api-config-and-targets
planning_quality: standard
planning_degraded_reason: null
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
current_task: null
last_verified_checkpoint: "29c860fd801ed4f2f0e8b465e45538c9cd5b4422"
last_reviewed_commit: "29c860fd801ed4f2f0e8b465e45538c9cd5b4422"
generated:
  by: "agent:flow-spec"
  at: "2026-12-20T20:22:00Z"
verified:
  - by: "human:user"
    at: "2026-12-20T20:43:00Z"
    commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
sources:
  - id: root_spec
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/spec.md"
    title: "Root specification"
  - id: bundler
    resource: "repo:src/py/vacpack/bundler.py::archive_distribution"
    title: "Existing archive and assembly routines"
  - id: elf
    resource: "repo:src/py/vacpack/elf.py::verify_elf_glibc_ceiling"
    title: "Existing ELF64 glibc verification"
  - id: trailer
    resource: "repo:src/py/vacpack/trailer.py::LaunchConfig"
    title: "Existing LaunchConfig wire format"
  - id: cli
    resource: "repo:src/py/vacpack/cli.py::_build_parser"
    title: "Existing vacpack CLI parser"
tags:
  - python-dist
  - assets
  - js-runtimes
  - compatibility
  - cli
---

# Chapter 2: Python Distros, Asset Hooks, Companion JS Runtimes & CLI

<!-- truth: start -->
- Adds `src/py/vacpack/distro.py` to download and SHA-256-verify pinned `python-build-standalone` (`3.11`–`3.15`, `3.14t`/`3.15t`) or ingest local `--python-dist` directories/archives and install wheels/projects/requirements via `uv`.
- Adds `src/py/vacpack/assets.py` for build-time frontend commands and filtered static mounts, plus `src/py/vacpack/runtimes.py` for opt-in `bun` and `node` (or custom) companion runtimes staged under `runtimes/<name>/` (Deno excluded).
- Adds `src/py/vacpack/compat.py` for pure-Python ELF64 (arch + glibc/musl), Mach-O 64-bit/fat (arch + min macOS), and Windows PE (`x86_64`/`aarch64`) compatibility checks.
- Extends `LaunchConfig` with backward-compatible `path_prepend` and `extra_env`, hardens POSIX tar archiving across Windows/macOS/Linux hosts, wires all stagers into `Packer`, and updates `vacpack pack` CLI.
<!-- truth: end -->

## 1. Specification, Context & Provenance

Today `vacpack pack` requires a pre-staged `--staging-dir` and only checks Linux ELF glibc ceilings.[^cli][^elf] This chapter delivers the complete staging pipeline so users can build onefile executables and relocatable archives directly from a project directory, wheel, requirements file, pinned `python-build-standalone` release, or local Python build, with optional frontend asset hooks and companion `bun`/`node` runtimes.[^root_spec][^bundler]

## 2. Requirements, Concrete Contracts & Architecture

### Concrete Public Contracts

- **`src/py/vacpack/distro.py`**:
  - `PBS_SUPPORTED_VERSIONS: Final[tuple[str, ...]] = ("3.11", "3.12", "3.13", "3.14", "3.14t", "3.15", "3.15t")`.
  - `resolve_pbs_pin(target: TargetSpec, python_version: str) -> ArtifactPin`: returns pinned `install_only_stripped` (or `freethreaded+pgo+lto` for `t` builds) URL, cache filename, and SHA-256.
  - `stage_python_distribution(spec: PythonDistSpec, target: TargetSpec, staging_dir: Path) -> tuple[Path, Path]`: downloads/caches/verifies or extracts local `--python-dist` (directory, `.tar.gz`, `.tar.zst`, `.zip`) into `staging_dir / "python"` and returns `(python_root, site_packages)`.
  - `install_dependencies(site_packages: Path, target: TargetSpec, *, python_version: str, project_dir: Optional[Path] = None, wheel: Optional[Path] = None, requirements: Optional[Path] = None, allow_source: bool = False, index_url: Optional[str] = None, extra_index_urls: tuple[str, ...] = ()) -> None`: builds project wheel if needed and installs into `site_packages` via `uv pip install --target ... --python-platform <target.uv_platform> --python-version <python_version>` (`--only-binary=:all:` unless `allow_source=True`).
- **`src/py/vacpack/assets.py` & `src/py/vacpack/runtimes.py`**:
  - `run_asset_stage(assets: AssetSpec, staging_dir: Path, *, project_root: Path) -> list[Path]`: executes `assets.build_commands` (no `shell=True`), copies declared `assets.mounts` into `staging_dir/<dest>` excluding `exclude_patterns`, and rejects path traversal outside `project_root` or `staging_dir`.
  - `SUPPORTED_JS_RUNTIMES: Final[tuple[str, ...]] = ("bun", "node")` (Deno intentionally excluded; custom archives supported via `RuntimeSpec(local_path=...)`).
  - `stage_companion_runtimes(runtimes: Sequence[RuntimeSpec], target: TargetSpec, staging_dir: Path, *, cache_dir: Optional[Path] = None) -> list[str]`: downloads/verifies or extracts each runtime into `staging_dir / "runtimes" / runtime.name`, verifies executable presence, and returns relative `path_prepend` directories (for example `"runtimes/bun/bin"` or `"runtimes/bun"`).
- **`src/py/vacpack/compat.py`**:
  - `verify_staged_compat(staging_dir: Path, target: TargetSpec) -> list[str]`: dispatches pure-Python inspection by `target.os_name` — ELF64 `e_machine` + glibc ceiling (`gnu`) or musl interpreter check (`musl`); Mach-O 64-bit/fat `cputype` (`x86_64`/`arm64`) + `LC_BUILD_VERSION`/`LC_VERSION_MIN_MACOSX`; PE `IMAGE_FILE_HEADER.Machine` (`0x8664`/`0xAA64`).
- **`src/py/vacpack/trailer.py`, `bundler.py`, `packer.py`, `cli.py`**:
  - `LaunchConfig`: add optional `path_prepend: tuple[str, ...] = ()` and `extra_env: tuple[tuple[str, str], ...] = ()`; validate relative POSIX paths (no `..`, leading `/`, `\`, or NUL) and non-empty env keys; omit empty `path_prepend`/`env` from JSON wire bytes for full v1 backward compatibility.[^trailer]
  - `archive_distribution`: normalize archive paths to POSIX `/`, preserve executable modes on Windows hosts (for POSIX targets), and reject symlinks when targeting Windows (`target.os_name == "windows"`).
  - `vacpack pack`: support `--config`, `--staging-dir`, `--project`, `--wheel`, `--requirements`, `--python`, `--python-dist`, `--python-url`, `--assets-cmd`, `--assets-mount`, `--runtime`, `--runtime-dist`, `--target`, `--launcher`, `--archive-output`, `--output`/`--onefile`, `--tauri-sidecar`, `--skip-compat-check`.

### Non-Goals / Out-of-Scope

- Go launcher updates to consume `path_prepend` / `extra_env` (implemented in parallel in Chapter 3).
- Mach-O segment injection and OS code signing (implemented in Chapter 4).

### Failure Modes / Invariants

- Every remote download (PBS, Bun, Node) writes to a temp file and verifies SHA-256 before moving into the download cache; digest mismatch deletes the temp file and raises `VacpackIntegrityError`.
- Archive extraction of downloaded/local distros rejects path traversal (`..`, absolute paths, escaping symlinks) on all Python versions (`3.9`–`3.15`, without relying on 3.12-only `tarfile` `filter="data"`).
- Running `vacpack pack` without `--staging-dir` or any project/python source raises `VacpackError` with actionable usage guidance.

## 3. Documentation & OKF Knowledge Plan

Documentation and OKF knowledge updates are consolidated in `ch04:t04` (`[0/18 files documented]` tracked in the root spec).

## 4. Requirement-to-Task Traceability Matrix

| Contract | Task | Tests |
| :--- | :--- | :--- |
| PBS catalog, `--python-dist`, confined extraction, `uv` install | `ch02:t01` | `test_distro.py` |
| `AssetSpec` runner/mounts, `bun`/`node`/custom companion runtimes | `ch02:t02` | `test_assets.py`, `test_runtimes.py` |
| Pure-Python ELF/Mach-O/PE compatibility verification | `ch02:t03` | `test_compat.py` |
| `LaunchConfig` `path_prepend`/`extra_env`, tar normalization, `Packer` wiring, CLI | `ch02:t04` | `test_trailer.py`, `test_bundler.py`, `test_cli.py` |

## 5. Implementation Plan

- [x] [`29c860f`] `ch02:t01` — Implement Python distro resolver, local `--python-dist`, and `uv` installer (`tasks/t01-python-distro-and-uv-staging.md`)
- [x] [`29c860f`] `ch02:t02` — Implement asset build/mount stage and `bun`/`node` companion runtimes (`tasks/t02-assets-and-companion-runtimes.md`)
- [x] [`29c860f`] `ch02:t03` — Implement pure-Python ELF, Mach-O, and PE compatibility checks (`tasks/t03-cross-platform-compat-checks.md`)
- [x] [`29c860f`] `ch02:t04` — Extend `LaunchConfig`, harden archiving, wire `Packer`, and update `vacpack pack` CLI (`tasks/t04-trailer-v1-ext-and-cli.md`)

Fast chapter recovery check (`< 60s`):

```bash
uv run --no-sync ruff check src/py/vacpack src/py/tests && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync pytest src/py/tests/unit/test_distro.py src/py/tests/unit/test_assets.py src/py/tests/unit/test_runtimes.py src/py/tests/unit/test_compat.py src/py/tests/unit/test_trailer.py src/py/tests/unit/test_bundler.py src/py/tests/unit/test_cli.py -q --tb=short
```

## 6. Current State & Remaining Plan Snapshot

Chapter 2 is complete, independently reviewed (`python-packager-reviewer`), and verified at commit `29c860fd801ed4f2f0e8b465e45538c9cd5b4422` (`55 passed`, `make lint-py`, `scan_public_docstrings.py`).

[^root_spec]: `.agents/bundles/specs/cross-platform-api-and-signing/spec.md`
[^bundler]: `src/py/vacpack/bundler.py::archive_distribution`
[^elf]: `src/py/vacpack/elf.py::verify_elf_glibc_ceiling`
[^trailer]: `src/py/vacpack/trailer.py::LaunchConfig`
[^cli]: `src/py/vacpack/cli.py::_build_parser`
