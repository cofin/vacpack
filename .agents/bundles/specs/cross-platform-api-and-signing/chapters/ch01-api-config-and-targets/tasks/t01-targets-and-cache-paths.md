---
type: Task
id: "ch01:t01"
chapter_id: ch01-api-config-and-targets
title: "Expand 8-target registry and OS-standard cache paths"
description: "Add Linux musl, macOS, and Windows targets with aliases, native host detection, and OS-standard runtime cache resolution."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: full
depends_on: []
read_set:
  - src/py/vacpack/targets.py
  - src/py/vacpack/runtime_cache.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/exceptions.py
  - src/py/tests/unit/test_runtime_cache.py
files:
  - src/py/vacpack/targets.py
  - src/py/vacpack/runtime_cache.py
  - src/py/vacpack/bundler.py
tests:
  - src/py/tests/unit/test_targets.py
  - src/py/tests/unit/test_runtime_cache.py
estimated_loc: 220
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "d195c3c138f93f4339061b4b3b480282d8086eec"
sources:
  - id: ch01
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch01-api-config-and-targets/spec.md"
    title: "Chapter 1 specification"
  - id: targets
    resource: "repo:src/py/vacpack/targets.py::TARGET_SPECS"
    title: "Current target registry"
  - id: cache
    resource: "repo:src/py/vacpack/runtime_cache.py::_resolve_base"
    title: "Current runtime cache resolver"
tags:
  - targets
  - cache
  - cross-platform
---

# Task t01: Expand 8-target registry and OS-standard cache paths

## Objective & Scope Boundary

Expand `src/py/vacpack/targets.py` from 2 Linux targets to all 8 supported targets (`linux/{x86_64,aarch64}` gnu and musl, `darwin/{x86_64,aarch64}`, `windows/{x86_64,aarch64}`) with aliases and native host detection, and switch `src/py/vacpack/runtime_cache.py` to OS-standard cache paths matching Go `os.UserCacheDir()`.[^ch01][^targets][^cache]

## Bounded Read Manifest

- `src/py/vacpack/targets.py`
- `src/py/vacpack/runtime_cache.py`
- `src/py/vacpack/exceptions.py`
- `src/py/tests/unit/test_runtime_cache.py`

## Symbol & Signature Contracts

- `TargetSpec` in `src/py/vacpack/targets.py`: add fields `os_name`, `arch`, `abi`, `exe_suffix`, `python_relpath`, `min_macos_version: Optional[tuple[int, int]]`; widen `max_glibc` to `Optional[tuple[int, int]]`; keep explicit `__slots__`; add `@property launcher_filename -> str`.
- `TARGET_SPECS`: all 8 canonical triples; `TARGET_ALIASES: Final[dict[str, str]]` mapping friendly aliases (`linux-x86_64`, `linux-x64`, `linux-arm64`, `linux-aarch64`, `linux-x86_64-musl`, `linux-arm64-musl`, `linux-aarch64-musl`, `darwin-x86_64`, `darwin-arm64`, `darwin-aarch64`, `macos-x86_64`, `macos-arm64`, `macos-aarch64`, `windows-x64`, `windows-x86_64`, `windows-arm64`, `windows-aarch64`); `TargetSpec.site_packages_relpath_for(python_version: str) -> str` for POSIX (`python/lib/python<ver>/site-packages`, including `3.14t`/`3.15t`) and Windows (`python/Lib/site-packages`).
- `guess_target() -> str`: detect `linux` (default `gnu`), `darwin`, and `windows` on `x86_64`/`aarch64`.
- `resolve_target(target: Optional[str] = None) -> TargetSpec`: handle `None`, `"host"`, `"native"`, aliases, and canonical triples.
- `src/py/vacpack/bundler.py`: guard `if spec.max_glibc is not None:` inside `check_staged_glibc` before calling `verify_elf_glibc_ceiling` so non-glibc targets (`darwin`, `windows`, Linux `musl`) typecheck cleanly under strict `zuban`.
- `default_runtime_base(app_name: str, *, env_prefix: Optional[str] = None, platform_name: Optional[str] = None) -> Path` in `src/py/vacpack/runtime_cache.py`, wired into `_resolve_base`.

## Edge Cases & Error Semantics

- Unknown target or unsupported host CPU raises `VacpackError` listing supported triples.
- Empty `XDG_CACHE_HOME` on Linux falls back to `~/.cache/<app_name>/runtime`; relative `XDG_CACHE_HOME` is ignored per XDG spec (falls back to `~/.cache`).
- Empty `LOCALAPPDATA` on Windows falls back to `Path.home() / "AppData" / "Local" / app_name / "runtime"`.
- `<PREFIX>_RUNTIME_HOME` overrides OS defaults on all platforms and expands `~`, `~/`, and `~\`.

## Public-Seam Test Blueprint

- `src/py/tests/unit/test_targets.py`: verify all 8 `TARGET_SPECS` entries, `launcher_filename`, `exe_suffix`, `python_relpath`, `TARGET_ALIASES`, `"host"`/`"native"`, monkeypatched `guess_target()` on Linux/macOS/Windows `x86_64`/`arm64`, and unknown target errors.
- `src/py/tests/unit/test_runtime_cache.py`: verify `default_runtime_base` across `linux` (with/without `XDG_CACHE_HOME`), `darwin`, `win32` (with/without `LOCALAPPDATA`), `<PREFIX>_RUNTIME_HOME` override, and existing inspect/prune invariants.

## Verification

```bash
uv run --no-sync ruff check src/py/vacpack/targets.py src/py/vacpack/runtime_cache.py src/py/tests/unit/test_targets.py src/py/tests/unit/test_runtime_cache.py && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync pytest src/py/tests/unit/test_targets.py src/py/tests/unit/test_runtime_cache.py -q --tb=short
```

## Acceptance Criteria

- All 8 targets and aliases resolve deterministically with valid `python_relpath` and `launcher_filename`.
- `default_runtime_base` matches Go `os.UserCacheDir()` semantics on Linux, macOS, and Windows.
- Zero PEP 604 unions, zero `from __future__ import annotations`, and `slotscheck` passes.

## Notes & Discoveries

Preserve `Optional[T]` and `Union[A, B]` syntax for Python 3.9 compatibility.

[^ch01]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch01-api-config-and-targets/spec.md`
[^targets]: `src/py/vacpack/targets.py::TARGET_SPECS`
[^cache]: `src/py/vacpack/runtime_cache.py::_resolve_base`
