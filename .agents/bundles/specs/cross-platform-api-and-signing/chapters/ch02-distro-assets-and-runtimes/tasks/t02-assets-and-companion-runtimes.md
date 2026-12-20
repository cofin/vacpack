---
type: Task
id: "ch02:t02"
chapter_id: ch02-distro-assets-and-runtimes
title: "Add asset build/mount stage and bun/node companion runtimes"
description: "Implement frontend asset build commands with filtered static mounts and opt-in bun/node/custom companion runtime staging."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: full
depends_on:
  - "ch01:t02"
read_set:
  - src/py/vacpack/spec.py
  - src/py/vacpack/targets.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/exceptions.py
files:
  - src/py/vacpack/assets.py
  - src/py/vacpack/runtimes.py
tests:
  - src/py/tests/unit/test_assets.py
  - src/py/tests/unit/test_runtimes.py
estimated_loc: 260
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "29c860fd801ed4f2f0e8b465e45538c9cd5b4422"
sources:
  - id: ch02
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch02-distro-assets-and-runtimes/spec.md"
    title: "Chapter 2 specification"
  - id: root_spec
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/spec.md"
    title: "Root specification companion runtime constraints"
tags:
  - assets
  - js-runtimes
  - bun
  - node
---

# Task t02: Add asset build/mount stage and bun/node companion runtimes

## Objective & Scope Boundary

Create `src/py/vacpack/assets.py` for build-time frontend asset commands and filtered static mounts, and `src/py/vacpack/runtimes.py` for opt-in `bun`, `node`, and custom companion runtime staging into `<staging_dir>/runtimes/<name>/`.[^ch02][^root_spec]

## Bounded Read Manifest

- `src/py/vacpack/spec.py`
- `src/py/vacpack/targets.py`
- `src/py/vacpack/bundler.py`
- `src/py/vacpack/exceptions.py`

## Symbol & Signature Contracts

- `src/py/vacpack/assets.py`:
  - `run_asset_stage(assets: AssetSpec, staging_dir: Path, *, project_root: Path) -> list[Path]`: runs each argv tuple in `assets.build_commands` with `shell=False`, then copies each `(src_dir, dest_rel)` in `assets.mounts` into `staging_dir / dest_rel` skipping files matching `assets.exclude_patterns` (default `*.map`, `hot`, `.vite/hot`).
- `src/py/vacpack/runtimes.py`:
  - `SUPPORTED_JS_RUNTIMES: Final[tuple[str, ...]] = ("bun", "node")` (Deno is intentionally excluded).
  - `resolve_runtime_pin(name: str, target: TargetSpec, *, version: Optional[str] = None, sha256: Optional[str] = None) -> ArtifactPin`: resolves curated pinned default `bun` (all 6 primary targets including `bun-windows-aarch64.zip` + Linux musl) or `node` (all 6 primary targets) archive pins with verified SHA-256 digests; when a caller requests an unpinned `version` without an explicit `sha256`, raises `VacpackError` requiring `sha256` or `local_path` (no unverified downloads).
  - `stage_companion_runtimes(runtimes: Sequence[RuntimeSpec], target: TargetSpec, staging_dir: Path, *, cache_dir: Optional[Path] = None) -> list[str]`: extracts/copies each runtime into `staging_dir / "runtimes" / runtime.name`, verifies binary exists, and returns ordered relative `path_prepend` directories.

## Edge Cases & Error Semantics

- Non-zero exit from an asset build command raises `VacpackError` including command argv and stderr snippet.
- Mount destinations escaping `staging_dir` (`..` or absolute paths) or source paths escaping `project_root` via symlinks raise `VacpackIntegrityError`.
- Passing `name="deno"` without `local_path` raises `VacpackError` explaining that Deno is not a built-in runtime and custom archives can be passed via `local_path`.
- Unsupported target/runtime combination (for example official `node` on Linux `musl` without `local_path`/`url`) raises `VacpackError` suggesting `bun` or a custom `local_path`.

## Public-Seam Test Blueprint

- `src/py/tests/unit/test_assets.py`: run a real Python command via `AssetSpec.build_commands` writing assets into `tmp_path`, verify `.map` and `hot` files are excluded, and verify traversal/escape rejection.
- `src/py/tests/unit/test_runtimes.py`: verify `resolve_runtime_pin` across all 6 primary targets for `bun` and `node` plus Linux musl for `bun`, verify `deno` rejection, and test `stage_companion_runtimes` with local binary/archive fixtures returning expected `path_prepend` entries.

## Verification

```bash
uv run --no-sync ruff check src/py/vacpack/assets.py src/py/vacpack/runtimes.py src/py/tests/unit/test_assets.py src/py/tests/unit/test_runtimes.py && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync pytest src/py/tests/unit/test_assets.py src/py/tests/unit/test_runtimes.py -q --tb=short
```

## Acceptance Criteria

- Static SPA asset builds produce 0 MB runtime overhead when `runtimes=()`.
- Companion `bun`/`node`/custom runtimes stage cleanly under `runtimes/<name>/` and return validated relative `path_prepend` paths.
- Zero third-party dependencies.

## Notes & Discoveries

Share confined extraction helper from `src/py/vacpack/distro.py` or keep a small shared helper to avoid duplicating tar/zip extraction.

[^ch02]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch02-distro-assets-and-runtimes/spec.md`
[^root_spec]: `.agents/bundles/specs/cross-platform-api-and-signing/spec.md`
