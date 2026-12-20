---
type: Spec
flow_id: cross-platform-api-and-signing
title: "Cross-Platform Packaging, Standalone API, Companion Runtimes & Binary Signing"
description: "Extend vacpack to Linux (gnu/musl), macOS, and Windows with a layered Python API, Hatch builder target, opt-in bun/node companion runtimes, and native binary signing."
status: stable
state: active
has_chapters: true
chapters:
  - ch01-api-config-and-targets
  - ch02-distro-assets-and-runtimes
  - ch03-cross-platform-launcher
  - ch04-signing-and-ci
current_chapter: ch02-distro-assets-and-runtimes
last_reviewed_chapter: ch01-api-config-and-targets
planning_quality: standard
planning_degraded_reason: null
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
current_task: null
last_verified_checkpoint: "d195c3c138f93f4339061b4b3b480282d8086eec"
last_reviewed_commit: "d195c3c138f93f4339061b4b3b480282d8086eec"
generated:
  by: "agent:flow-spec"
  at: "2026-12-20T20:22:00Z"
verified:
  - by: "human:user"
    at: "2026-12-20T20:43:00Z"
    commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
sources:
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "vacpack manifest, zero-dependency constraint, and Python 3.9–3.15 tooling"
  - id: targets
    resource: "repo:src/py/vacpack/targets.py::TARGET_SPECS"
    title: "Existing Linux target registry"
  - id: bundler
    resource: "repo:src/py/vacpack/bundler.py::assemble_onefile"
    title: "Existing archive and onefile assembly primitives"
  - id: trailer
    resource: "repo:src/py/vacpack/trailer.py::LaunchConfig"
    title: "Existing VACPCK01 trailer and LaunchConfig wire format"
  - id: cache
    resource: "repo:src/py/vacpack/runtime_cache.py::inspect_runtime_environment"
    title: "Existing runtime cache inspection and pruning"
  - id: launcher
    resource: "repo:src/go/launcher/main.go::readTrailer"
    title: "Existing static Go launcher stub"
  - id: arch_doc
    resource: "repo:.agents/bundles/knowledge/architecture/launcher-and-trailer.md"
    title: "Launcher and VACPCK01 trailer architecture reference"
tags:
  - cross-platform
  - python-api
  - signing
  - launcher
  - packaging
  - plugins
---

# Cross-Platform Packaging, Standalone API, Companion Runtimes & Binary Signing

<!-- truth: start -->
- Supports 8 targets (Linux x86_64/aarch64 gnu and musl, macOS x86_64/aarch64, Windows x86_64/aarch64) using 6 prebuilt static Go launchers (`CGO_ENABLED=0`; Linux binaries serve both gnu and musl) and Python 3.9–3.15 with zero runtime dependencies (`dependencies = []`).
- Standardizes runtime caches with 1:1 Python/Go `os.UserCacheDir()` parity (`$XDG_CACHE_HOME`/`~/.cache/<app>/runtime`, `~/Library/Caches/<app>/runtime`, `%LOCALAPPDATA%\<app>\runtime`) with `<PREFIX>_RUNTIME_HOME` override and `<PREFIX>_RUNTIME_DIR` export.
- Exposes a 3-layer API: low-level primitives, high-level `PackSpec`/`Packer`/`pack()`/`PackResult` with `[tool.vacpack]` loading, `VacpackPlugin` protocol (`vacpack.plugins` entry points), and a zero-runtime-dep Hatch builder plugin (`hatch build -t onefile` / `hatch build -t vacpack`).
- Adds base Python distribution staging (`python-build-standalone` `3.11`–`3.15` including `3.14t`/`3.15t` or local `--python-dist` + `uv` wheels), build-time asset hooks, and opt-in `bun`/`node` companion runtimes wired via `LaunchConfig.path_prepend` (Deno excluded due to October 2026 Cloudflare sunset).
- Implements native signing across all OSes: pure-Python Mach-O `__VACPACK`/`__payload` injection + `codesign` / cross-host ad-hoc `LC_CODE_SIGNATURE`, PE `DataDirectory[4]` Authenticode-aware trailer parsing + `signtool`/`osslsigncode`, and Linux detached `cosign`/`gpg`.
<!-- truth: end -->

## 1. Specification, Context & Provenance

`vacpack` currently packs pre-staged Linux `x86_64`/`aarch64` glibc directories into `.tar.gz` archives and EOF-appended onefile executables, caching runtimes under `~/.<app>/runtime`.[^targets][^bundler][^cache] Downstream Python frameworks and applications (Litestar/Vite fullstack apps, Vertebra builds, and enterprise CLI tools) need one zero-dependency packager that runs natively on Linux, macOS, and Windows, stages base Python distributions and wheels without requiring Rust or Go at package time, integrates cleanly with frontend asset builds and optional SSR JS runtimes, and produces signed binaries that pass Apple Silicon code signing and Windows Authenticode checks.[^pyproject][^arch_doc]

## 2. Requirements, Concrete Contracts & Architecture

### Functional Requirements

- **R1 (8-Target Registry & OS-Standard Caches)**: Support `x86_64-unknown-linux-gnu`, `aarch64-unknown-linux-gnu`, `x86_64-unknown-linux-musl`, `aarch64-unknown-linux-musl`, `x86_64-apple-darwin`, `aarch64-apple-darwin`, `x86_64-pc-windows-msvc`, and `aarch64-pc-windows-msvc` with friendly aliases, native `guess_target()`, and OS-standard `default_runtime_base()` matching Go `os.UserCacheDir()`.[^targets][^cache]
- **R2 (Layered Python API, `[tool.vacpack]`, Plugins & Hatch Target)**: Provide `PackSpec`, `TargetOverride`, `PythonDistSpec`, `AssetSpec`, `RuntimeSpec`, `SignConfig`, `PackContext`, `PackResult`, `Packer`, and `pack()` (including per-project and per-target `uv_platform`/`max_glibc` overrides, offline wheelhouse flags, optional `dir_output`, and optional bytecode precompilation), declarative `[tool.vacpack]` loading (Python 3.9–3.15 without runtime deps), `VacpackPlugin` protocol with `vacpack.plugins` entry-point discovery, Tauri sidecar naming (`<name>-<target_triple>[.exe]`), and `[project.entry-points.hatch]` builder targets (`onefile`, `vacpack`).[^pyproject][^bundler]
- **R3 (Base Distribution, Assets & Companion Runtimes)**: Stage pinned `python-build-standalone` (`3.11`–`3.15`, `3.14t`/`3.15t`) or local `--python-dist` directories/archives, install wheels/projects/requirements via `uv`, execute build-time asset hooks and filtered static mounts, stage opt-in `bun`/`node` (or custom) runtimes under `runtimes/<name>/`, and enforce pure-Python ELF/Mach-O/PE compatibility checks.[^targets][^bundler]
- **R4 (Cross-Platform Static Go Launcher)**: Keep Go 1.24+ stdlib-only (`CGO_ENABLED=0`), add Windows `LockFileEx` locking, Job Object child management, rename retry, Windows tar confinement, case-insensitive Windows env handling, dual POSIX/Windows `certifi` fallback, `LaunchConfig.path_prepend` and `extra_env` wiring, and format-aware trailer reading using `debug/macho` and `debug/pe`.[^launcher][^trailer]
- **R5 (Native Binary Containers, Signing & Multi-OS CI)**: Embed macOS payloads in Mach-O `__VACPACK`/`__payload` before `__LINKEDIT` with `codesign` and pure-Python cross-host ad-hoc `LC_CODE_SIGNATURE`, parse PE Authenticode `DataDirectory[4]` by probing `pad` in `0..7` zero alignment bytes for the `VACPCK01` magic, expose `sign_artifact()` / `verify_signature()` / `vacpack sign` / `vacpack verify --check-signature`, build all 6 launchers in `Makefile` and multi-OS CI, and sync docs and OKF knowledge.[^bundler][^trailer]

### Shared Cross-Chapter Contracts

- **Python 3.9–3.15 Typing & Zero-Dep Invariant**: All modules under `src/py/vacpack/` use `Optional[T]` and `Union[A, B]` from `typing`, PEP 585 generic builtins, quoted strings only for forward references, zero `from __future__ import annotations`, zero inline `#` comments, and `dependencies = []` in `pyproject.toml`.[^pyproject]
- **`LaunchConfig` Wire Compatibility (`VACPCK01`)**: Retain the 48-byte `VACPCK01` trailer and `<I` length-prefixed JSON config; add optional `path_prepend`, `extra_env` (with `${BUNDLE_ROOT}` expansion), `python_script`, `exec_relpath`, `working_dir`, and `python_path` (all omitted when empty so existing v1 payloads decode identically).[^trailer][^launcher]
- **Mach-O & PE Payload Placement**: Linux ELF appends `[archive][config][trailer]` at EOF; Windows PE appends at EOF before Authenticode Certificate Table (`DataDirectory[4]`); macOS Mach-O stores `[archive][config][trailer]` inside `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` immediately before `__LINKEDIT`.[^arch_doc]

### Non-Goals / Out-of-Scope

- Bundling Deno as a built-in companion runtime (Deno joined Cloudflare in October 2026 and entered its final maintenance sunset; users can still pass any custom archive via `RuntimeSpec(local_path=...)`).
- Replacing frontend JS bundlers (Vite/Bun/Rolldown); `vacpack` invokes project build commands and mounts compiled outputs.
- Adding C/C++/Rust build dependencies (`LIEF`, `cargo`, `zig`) to `vacpack`'s Python wheel or runtime dependencies.
- Generating macOS `.app` GUI bundles or Windows MSI/NSIS installers (single-file executables and `.tar.gz` archives remain the deliverables).

### Failure Modes / Invariants

| Invariant | Failure Mode Prevented | Owning Chapter |
| :--- | :--- | :--- |
| Zero runtime dependencies (`dependencies = []`) | Breaking minimal Python 3.9–3.15 wheel installs | `ch01-api-config-and-targets` |
| Python/Go cache path 1:1 parity (`os.UserCacheDir()`) | `vacpack runtime prune` inspecting a different directory than the launcher | `ch01-api-config-and-targets`, `ch03-cross-platform-launcher` |
| `__LINKEDIT` stays final Mach-O segment; ad-hoc/DevID signature valid | macOS Apple Silicon `SIGKILL (137)` or `codesign --verify` rejection | `ch04-signing-and-ci` |
| PE `DataDirectory[4]` checked with 0–7 zero padding trim | Signed Windows `.exe` failing `VACPCK01` trailer lookup | `ch03-cross-platform-launcher`, `ch04-signing-and-ci` |
| Windows tar confinement & `LockFileEx` + rename retry | Path escape via drive/UNC/device names or Defender rename failure | `ch03-cross-platform-launcher` |
| No Go/stub terminology in Python API, CLI, or user docs | Leaky internal launcher implementation details in Python land | All chapters |

## 3. Documentation & OKF Knowledge Plan

Checklist (`[0/18 files documented]`):

- [ ] `README.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `docs/index.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `docs/getting-started/installation.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `docs/getting-started/cli.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `docs/usage/onefile.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `docs/reference/index.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `docs/reference/cli.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `docs/examples/pack_and_verify.py` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `tools/docs/generate_cli_docs.py` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `.agents/bundles/product/product.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `.agents/bundles/product/tech-stack.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `.agents/bundles/knowledge/architecture/launcher-and-trailer.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `.agents/bundles/knowledge/domains/packaging-and-runtime.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `.agents/bundles/knowledge/gotchas/binary-and-runtime.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `.agents/bundles/knowledge/testing/suite.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `.agents/bundles/knowledge/workflow.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `.agents/skills/python-packager/references/modules-and-contracts.md` (`ch04-signing-and-ci` / `ch04:t04`)
- [ ] `.agents/skills/go-launcher/references/launcher-internals.md` (`ch04-signing-and-ci` / `ch04:t04`)

## 4. Requirement-to-Task Traceability Matrix

| Requirement | Owning Chapter | Owning Task(s) | Verification |
| :--- | :--- | :--- | :--- |
| R1 (8 targets, aliases, OS cache dirs) | `ch01-api-config-and-targets` | `ch01:t01` | `test_targets.py`, `test_runtime_cache.py` |
| R2 (API, `[tool.vacpack]`, plugins, Hatch) | `ch01-api-config-and-targets` | `ch01:t02`, `ch01:t03`, `ch01:t04` | `test_config.py`, `test_spec.py`, `test_plugins.py`, `test_packer.py`, `test_hatch_integration.py` |
| R3 (Python distro, `uv`, assets, `bun`/`node`, compat) | `ch02-distro-assets-and-runtimes` | `ch02:t01`, `ch02:t02`, `ch02:t03`, `ch02:t04` | `test_distro.py`, `test_assets.py`, `test_runtimes.py`, `test_compat.py`, `test_cli.py` |
| R4 (Cross-platform Go launcher) | `ch03-cross-platform-launcher` | `ch03:t01`, `ch03:t02`, `ch03:t03` | `go test -race ./...` (`env_test.go`, `tar_extract_test.go`, `trailer_format_test.go`) |
| R5 (Mach-O, PE, signing, multi-OS CI, docs) | `ch04-signing-and-ci` | `ch04:t01`, `ch04:t02`, `ch04:t03`, `ch04:t04` | `test_macho.py`, `test_pe.py`, `test_signing.py`, `test_tools.py`, `make docs`, `flow okf validate` |

## 5. Implementation Plan

- [x] [`d195c3c`] `ch01-api-config-and-targets` — Targets, OS cache paths, `[tool.vacpack]`, `PackSpec`/`Packer`, `VacpackPlugin`, Hatch extension (`t01`–`t04`)
- [ ] `ch02-distro-assets-and-runtimes` — PBS/`--python-dist`/`uv` staging, asset hooks, `bun`/`node` runtimes, ELF/Mach-O/PE checks, CLI (`t01`–`t04`, parallel with `ch03`)
- [ ] `ch03-cross-platform-launcher` — Go `UserCacheDir`, Windows lock/Job Object/tar confinement, `debug/macho` & `debug/pe` trailer reader (`t01`–`t03`, parallel with `ch02`)
- [ ] `ch04-signing-and-ci` — Mach-O `__VACPACK` injector + cross-host ad-hoc signing, PE parser, signing facade, 6-launcher CI, docs & OKF sync (`t01`–`t04`)

Fast chapter recovery check (`< 60s`):

```bash
uv run --no-sync ruff check src/py tools && uv run --no-sync pytest src/py/tests/unit -q --tb=short
```

## 6. Current State & Remaining Plan Snapshot

Chapter 1 (`ch01-api-config-and-targets`) is complete and reviewed at `d195c3c138f93f4339061b4b3b480282d8086eec`. `ch02-distro-assets-and-runtimes` is the active chapter, followed by `ch03-cross-platform-launcher` and `ch04-signing-and-ci`.

[^pyproject]: `pyproject.toml`
[^targets]: `src/py/vacpack/targets.py::TARGET_SPECS`
[^bundler]: `src/py/vacpack/bundler.py::assemble_onefile`
[^trailer]: `src/py/vacpack/trailer.py::LaunchConfig`
[^cache]: `src/py/vacpack/runtime_cache.py::inspect_runtime_environment`
[^launcher]: `src/go/launcher/main.go::readTrailer`
[^arch_doc]: `.agents/bundles/knowledge/architecture/launcher-and-trailer.md`
