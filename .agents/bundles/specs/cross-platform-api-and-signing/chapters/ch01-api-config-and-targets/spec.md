---
type: Spec
parent_flow: cross-platform-api-and-signing
chapter_id: ch01-api-config-and-targets
title: "Chapter 1: 8-Target Registry, OS Caches, Layered API, Plugins & Hatch Target"
description: "Expand target and cache resolution to Linux (gnu/musl), macOS, and Windows and introduce the PackSpec/Packer API, [tool.vacpack] loader, VacpackPlugin protocol, and Hatch builder target."
status: stable
state: completed
planning_status: complete
depends_on_chapters: []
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
  - id: root_spec
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/spec.md"
    title: "Root specification"
  - id: targets
    resource: "repo:src/py/vacpack/targets.py::TargetSpec"
    title: "Existing TargetSpec and TARGET_SPECS"
  - id: cache
    resource: "repo:src/py/vacpack/runtime_cache.py::RuntimeCache"
    title: "Existing runtime cache base resolution"
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Package metadata and entry-point configuration"
tags:
  - targets
  - python-api
  - plugins
  - hatch
  - cache
---

# Chapter 1: 8-Target Registry, OS Caches, Layered API, Plugins & Hatch Target

<!-- truth: start -->
- Expands `TARGET_SPECS` to 8 targets (`linux/{x86_64,aarch64}` gnu and musl, `darwin/{x86_64,aarch64}`, `windows/{x86_64,aarch64}`), adds `TARGET_ALIASES`, and enables native `guess_target()` on Linux, macOS, and Windows.
- Adds `default_runtime_base(app_name, *, env_prefix=None)` matching Go `os.UserCacheDir()` across Linux (`XDG_CACHE_HOME`/`~/.cache`), macOS (`~/Library/Caches`), and Windows (`%LOCALAPPDATA%`).
- Introduces class-first `TargetSpec`, `RuntimeCache`, `TomlReader`, `PackSpec`, `PythonDistSpec`, `AssetSpec`, `RuntimeSpec`, `SignConfig`, `PackContext`, `PackResult`, `[tool.vacpack]` loading (stdlib `tomllib` on Python 3.11+ or optional `vacpack[toml]` on 3.9–3.10), `VacpackPlugin` protocol (`vacpack.plugins` entry points), `Packer`/`pack()`, and Tauri sidecar output naming.
- Registers a zero-runtime-dep Hatch builder extension (`src/py/vacpack/extensions/hatch.py`, `[project.entry-points.hatch]`) enabling `hatch build -t onefile` and `hatch build -t vacpack`.
<!-- truth: end -->

## 1. Specification, Context & Provenance

This chapter establishes the public Python API and cross-platform metadata foundation consumed by Chapters 2, 3, and 4 as well as downstream libraries (`litestar-vite`, `vertebra`, and standalone Python apps).[^root_spec][^targets]

## 2. Requirements, Concrete Contracts & Architecture

### Concrete Public Contracts

- **`src/py/vacpack/targets.py`**:
  - `TargetSpec` (frozen, `__slots__`): `target_triple: str`, `os_name: Literal["linux", "darwin", "windows"]`, `arch: Literal["x86_64", "aarch64"]`, `abi: Literal["gnu", "musl", "apple", "msvc"]`, `uv_platform: str`, `go_os: Literal["linux", "darwin", "windows"]`, `go_arch: Literal["amd64", "arm64"]`, `exe_suffix: str`, `python_relpath: str`, `max_glibc: Optional[tuple[int, int]]`, `min_macos_version: Optional[tuple[int, int]]`, `site_packages_relpath: str`, `pbs_pin: ArtifactPin`, plus `@property launcher_filename -> str` (`f"vacpack-launcher-{self.go_os}-{self.go_arch}{self.exe_suffix}"`).
  - `TARGET_SPECS`: 8 canonical triples; `TARGET_ALIASES`: static friendly shorthands (`linux-x86_64`, `linux-x64`, `linux-arm64`, `linux-aarch64`, `linux-x86_64-musl`, `linux-arm64-musl`, `linux-aarch64-musl`, `darwin-x86_64`, `darwin-arm64`, `darwin-aarch64`, `macos-x86_64`, `macos-arm64`, `macos-aarch64`, `windows-x64`, `windows-x86_64`, `windows-arm64`, `windows-aarch64`); dynamic `"host"` and `"native"` values are resolved inside `resolve_target()`; `TargetSpec.site_packages_relpath_for(python_version: str) -> str` supports `3.14t`/`3.15t` and Windows `Lib/site-packages`.
  - `guess_target() -> str` detects Linux, macOS, and Windows `x86_64`/`aarch64` hosts cleanly.
- **`src/py/vacpack/runtime_cache.py`**:
  - `default_runtime_base(app_name: str, *, env_prefix: Optional[str] = None, platform_name: Optional[str] = None) -> Path`: checks `<PREFIX>_RUNTIME_HOME` (expanding `~`, `~/`, `~\`), then `~/Library/Caches/<app>/runtime` on `darwin`, `%LOCALAPPDATA%\<app>\runtime` on `win32`, or `$XDG_CACHE_HOME/<app>/runtime` (fallback `~/.cache/<app>/runtime`) on POSIX.[^cache]
- **`src/py/vacpack/config.py`**:
  - Frozen dataclasses: `TargetOverride`, `PythonDistSpec`, `AssetSpec`, `RuntimeSpec`, `SignConfig`, `PackSpec` (including top-level and per-target `uv_platform`/`max_glibc` overrides, offline wheelhouse flags, `dir_output`, `compile_bytecode`, and launcher invocation modes `python_script`/`exec_relpath`/`working_dir`/`python_path`), `PackResult`, and helper `format_tauri_sidecar_name(app_name: str, target: TargetSpec) -> str`.
  - `TomlReader` and `load_pack_spec(path: Optional[Path] = None, *, overrides: Optional[Mapping[str, object]] = None) -> PackSpec` read `[project]` and `[tool.vacpack]` from `pyproject.toml` using stdlib `tomllib` (3.11+) or optional `tomli` (`pip install 'vacpack[toml]'`) on Python 3.9–3.10.
- **`src/py/vacpack/plugins.py` & `src/py/vacpack/packer.py`**:
  - `PackContext` (mutable execution context holding `spec`, `target`, `work_dir`, `staging_dir`, `site_packages`, `launch_config`, `extra_env`, `path_prepend`, `metadata`).
  - `VacpackPlugin(Protocol)`: `name: str`, `configure(self, spec: PackSpec) -> PackSpec`, `before_stage(self, ctx: PackContext) -> None`, `after_stage(self, ctx: PackContext) -> None`, `after_pack(self, ctx: PackContext, result: PackResult) -> None`.
  - `PluginRegistry` and `discover_plugins() -> tuple[VacpackPlugin, ...]` load `importlib.metadata.entry_points(group="vacpack.plugins")` (handling Python 3.9 `entry_points().get(...)` and 3.10+ `entry_points(group=...)`).
  - `Packer(spec: PackSpec, *, plugins: Optional[Sequence[VacpackPlugin]] = None)` and `pack(spec: PackSpec, *, plugins: Optional[Sequence[VacpackPlugin]] = None) -> PackResult`.
- **`src/py/vacpack/extensions/hatch.py`**:
  - Lazy-imports `hatchling` inside `HatchBuildRunner` and decorates `hatch_register_builder()` with Hatch's `pluggy` `hatch_impl` marker so `vacpack` retains `dependencies = []` while registering `VacpackBuilder` (`PLUGIN_NAME = "vacpack"`) and `OnefileBuilder` (`PLUGIN_NAME = "onefile"`) under `[project.entry-points.hatch]` in `pyproject.toml`.[^pyproject]

### Non-Goals / Out-of-Scope

- Downloading PBS archives or invoking `uv` (implemented in Chapter 2 and wired into `Packer`).
- Go launcher changes (Chapter 3) or Mach-O/PE signing (Chapter 4).

### Failure Modes / Invariants

- Importing `vacpack` or running `vacpack` CLI never imports `hatchling` or `tomli`.
- `load_pack_spec` rejects unknown keys in `[tool.vacpack]` with `VacpackError` naming the offending key.
- Entry-point plugin load failures raise `VacpackError` with the failing plugin name unless `discover_plugins=False`.

## 3. Documentation & OKF Knowledge Plan

Documentation and OKF knowledge updates for all chapters are owned by `ch04:t04` (`[0/18 files documented]` tracked in the root spec).

## 4. Requirement-to-Task Traceability Matrix

| Contract | Task | Tests |
| :--- | :--- | :--- |
| 8-target registry, aliases, `guess_target()`, `default_runtime_base()` | `ch01:t01` | `test_targets.py`, `test_runtime_cache.py` |
| `PackSpec` dataclasses, Tauri naming, `[tool.vacpack]` TOML loader | `ch01:t02` | `test_config.py` |
| `VacpackPlugin`, entry-point discovery, `Packer`, `pack()`, exports | `ch01:t03` | `test_plugins.py`, `test_packer.py` |
| Hatch `onefile`/`vacpack` builder extension and entry points | `ch01:t04` | `extensions/test_hatch.py`, `test_tools.py` |

## 5. Implementation Plan

- [x] [`d195c3c`] `ch01:t01` — Expand target specs and OS-standard runtime cache paths (`tasks/t01-targets-and-cache-paths.md`)
- [x] [`d195c3c`] `ch01:t02` — Add `PackSpec` models and `[tool.vacpack]` TOML loader (`tasks/t02-toml-and-pack-spec.md`)
- [x] [`d195c3c`] `ch01:t03` — Add `VacpackPlugin` protocol, entry-point loader, and `Packer` (`tasks/t03-plugin-protocol-and-packer.md`)
- [x] [`d195c3c`] `ch01:t04` — Add lazy Hatchling builder extension (`tasks/t04-hatch-builder-integration.md`)

Fast chapter recovery check (`< 60s`):

```bash
uv run --no-sync ruff check src/py/vacpack src/py/tests && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync slotscheck -m vacpack && uv run --no-sync pytest src/py/tests/unit/test_targets.py src/py/tests/unit/test_runtime_cache.py src/py/tests/unit/test_config.py src/py/tests/unit/test_plugins.py src/py/tests/unit/test_packer.py src/py/tests/unit/extensions/test_hatch.py src/py/tests/unit/test_tools.py -q --tb=short
```

## 6. Current State & Remaining Plan Snapshot

Chapter 1 is complete, independently reviewed (`python-packager-reviewer`), and verified at commit `d195c3c138f93f4339061b4b3b480282d8086eec` (`41 passed`, `make lint-py`, `make build-wheel`, `make verify-wheels`).

[^root_spec]: `.agents/bundles/specs/cross-platform-api-and-signing/spec.md`
[^targets]: `src/py/vacpack/targets.py::TargetSpec`
[^cache]: `src/py/vacpack/runtime_cache.py::RuntimeCache`
[^pyproject]: `pyproject.toml`
