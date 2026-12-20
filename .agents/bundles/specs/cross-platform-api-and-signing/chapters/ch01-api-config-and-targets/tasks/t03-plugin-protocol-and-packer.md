---
type: Task
id: "ch01:t03"
chapter_id: ch01-api-config-and-targets
title: "Add VacpackPlugin protocol, discovery, and Packer API"
description: "Implement VacpackPlugin protocol, vacpack.plugins entry-point discovery, PackContext, Packer, and top-level pack() entrypoint."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: full
depends_on:
  - "ch01:t02"
read_set:
  - src/py/vacpack/spec.py
  - src/py/vacpack/config.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/__init__.py
files:
  - src/py/vacpack/plugins.py
  - src/py/vacpack/packer.py
  - src/py/vacpack/__init__.py
tests:
  - src/py/tests/unit/test_plugins.py
  - src/py/tests/unit/test_packer.py
estimated_loc: 260
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "d195c3c138f93f4339061b4b3b480282d8086eec"
sources:
  - id: ch01
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch01-api-config-and-targets/spec.md"
    title: "Chapter 1 specification"
  - id: init
    resource: "repo:src/py/vacpack/__init__.py"
    title: "Public package exports"
tags:
  - plugins
  - packer
  - python-api
---

# Task t03: Add VacpackPlugin protocol, discovery, and Packer API

## Objective & Scope Boundary

Implement the drop-in plugin contract (`VacpackPlugin`, `PackContext`, `discover_plugins`) in `src/py/vacpack/plugins.py`, the high-level orchestrator (`Packer`, `pack()`) in `src/py/vacpack/packer.py`, and re-export the public API in `src/py/vacpack/__init__.py`.[^ch01][^init]

## Bounded Read Manifest

- `src/py/vacpack/spec.py`
- `src/py/vacpack/config.py`
- `src/py/vacpack/bundler.py`
- `src/py/vacpack/__init__.py`

## Symbol & Signature Contracts

- `src/py/vacpack/plugins.py`:
  - `PLUGIN_ENTRYPOINT_GROUP: Final[str] = "vacpack.plugins"`.
  - `PackContext` (slotted dataclass): `spec: PackSpec`, `target: TargetSpec`, `work_dir: Path`, `staging_dir: Path`, `site_packages: Optional[Path]`, `launch_config: Optional[LaunchConfig]`, `path_prepend: list[str]`, `extra_env: dict[str, str]`, `metadata: dict[str, object]`.
  - `VacpackPlugin(Protocol)` (`@runtime_checkable`): `name: str`, `configure(self, spec: PackSpec) -> PackSpec`, `before_stage(self, ctx: PackContext) -> None`, `after_stage(self, ctx: PackContext) -> None`, `after_pack(self, ctx: PackContext, result: PackResult) -> None`.
  - `BaseVacpackPlugin`: convenience no-op base class with `__slots__ = ()` so consumers only override the hooks they need.
  - `discover_plugins() -> tuple[VacpackPlugin, ...]`: handles both Python 3.9 `importlib.metadata.entry_points().get(group, ())` and 3.10+ `entry_points(group=group)`.
- `src/py/vacpack/packer.py`:
  - `Packer(spec: PackSpec, *, plugins: Optional[Sequence[VacpackPlugin]] = None)` with `.run() -> PackResult`.
  - Execution lifecycle: resolve target -> run `plugin.configure(spec)` in deterministic order -> prepare work dir / staging dir -> `plugin.before_stage(ctx)` -> stage (delegating to `--staging-dir` in Chapter 1; Chapter 2 adds distro/assets/runtimes hooks) -> `plugin.after_stage(ctx)` -> compat check -> archive -> optional onefile assembly -> `plugin.after_pack(ctx, result)` -> clean temporary work dir -> return `PackResult`.
  - `pack(spec: PackSpec, *, plugins: Optional[Sequence[VacpackPlugin]] = None) -> PackResult`.
- `src/py/vacpack/__init__.py`: export all new public types and functions with Google docstrings so `tools/docs/scan_public_docstrings.py` stays green.

## Edge Cases & Error Semantics

- Duplicate plugin names across discovered and explicit plugins are deduplicated with explicit plugins taking precedence.
- A plugin returning a non-`PackSpec` from `configure()` raises `VacpackError`.
- Entry-point factory callables (class or zero-arg function) are instantiated cleanly; broken entry points raise `VacpackError` identifying the entry-point name.
- Temporary work directories are always cleaned up on exception via `try/finally`.

## Public-Seam Test Blueprint

- `src/py/tests/unit/test_plugins.py`: verify `BaseVacpackPlugin`, `VacpackPlugin` runtime protocol check, monkeypatched Python 3.9 dict-style and 3.10+ selectable `entry_points()`, deduplication, and error propagation.
- `src/py/tests/unit/test_packer.py`: run `pack()` end-to-end with a real temp staging dir, custom plugin recording exact hook order (`configure -> before_stage -> after_stage -> after_pack`), `after_stage` mutating `ctx.staging_dir` and `ctx.path_prepend`, and Tauri sidecar output naming.

## Verification

```bash
uv run --no-sync ruff check src/py/vacpack/plugins.py src/py/vacpack/packer.py src/py/vacpack/__init__.py src/py/tests/unit/test_plugins.py src/py/tests/unit/test_packer.py && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync pytest src/py/tests/unit/test_plugins.py src/py/tests/unit/test_packer.py -q --tb=short
```

## Acceptance Criteria

- `Packer` executes plugin hooks in deterministic lifecycle order and cleans up temp dirs on failure.
- `discover_plugins()` works cleanly on Python 3.9 through 3.15 without external dependencies.
- All new `__all__` exports carry docstrings and pass `slotscheck` and `zuban`.

## Notes & Discoveries

Chapter 2 (`ch02:t04`) extends `Packer.run()` to invoke the distro, asset, and companion-runtime stagers.

[^ch01]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch01-api-config-and-targets/spec.md`
[^init]: `src/py/vacpack/__init__.py`
