---
type: Task
id: "ch01:t02"
chapter_id: ch01-api-config-and-targets
title: "Add PackSpec dataclasses and zero-dep TOML loader"
description: "Create PackSpec, PythonDistSpec, AssetSpec, RuntimeSpec, SignConfig, PackResult, Tauri sidecar naming, and [tool.vacpack] pyproject.toml loader."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: full
depends_on:
  - "ch01:t01"
read_set:
  - src/py/vacpack/targets.py
  - src/py/vacpack/trailer.py
  - src/py/vacpack/exceptions.py
  - pyproject.toml
files:
  - src/py/vacpack/config.py
  - pyproject.toml
tests:
  - src/py/tests/unit/test_config.py
estimated_loc: 280
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "d195c3c138f93f4339061b4b3b480282d8086eec"
sources:
  - id: ch01
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch01-api-config-and-targets/spec.md"
    title: "Chapter 1 specification"
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Python 3.9 zero-dependency constraints"
tags:
  - spec-models
  - config
  - toml
---

# Task t02: Add PackSpec dataclasses and zero-dep TOML loader

## Objective & Scope Boundary

Define the declarative packaging value objects and the `[tool.vacpack]` TOML loader (`TomlReader`, `PackSpec`, `PackResult`) in `src/py/vacpack/config.py`, backed by stdlib `tomllib` (Python 3.11+) and the optional `vacpack[toml]` (`tomli`) extra on Python 3.9–3.10.[^ch01][^pyproject]

## Bounded Read Manifest

- `src/py/vacpack/targets.py`
- `src/py/vacpack/trailer.py`
- `src/py/vacpack/exceptions.py`
- `pyproject.toml`

## Symbol & Signature Contracts

- `src/py/vacpack/spec.py`:
  - `PythonDistSpec`: `version: str = "3.13"`, `local_path: Optional[Path] = None`, `url: Optional[str] = None`, `sha256: Optional[str] = None`, `cache_dir: Optional[Path] = None`, `refresh: bool = False`.
  - `AssetSpec`: `build_commands: tuple[tuple[str, ...], ...] = ()`, `cwd: Optional[Path] = None`, `mounts: tuple[tuple[Path, str], ...] = ()`, `exclude_patterns: tuple[str, ...] = ("*.map", "hot", ".vite/hot")`.
  - `RuntimeSpec`: `name: str`, `version: Optional[str] = None`, `local_path: Optional[Path] = None`, `url: Optional[str] = None`, `sha256: Optional[str] = None`, `bin_relpath: Optional[str] = None`.
  - `SignConfig`: `mode: Literal["auto", "adhoc", "sign", "none"] = "auto"`, `identity: Optional[str] = None`, `tool: Optional[str] = None`, `entitlements: Optional[Path] = None`, `notarize: bool = False`, `notary_profile: Optional[str] = None`, `sign_inner_macho: bool = False`, `timestamp_url: Optional[str] = None`.
  - `TargetOverride`: `uv_platform: Optional[str] = None`, `max_glibc: Optional[tuple[int, int]] = None`.
  - `PackSpec`: `app_name: str`, `module: str = ""`, `target: Optional[Union[str, TargetSpec]] = None`, `staging_dir: Optional[Path] = None`, `project_dir: Optional[Path] = None`, `wheel: Optional[Path] = None`, `requirements: Optional[Path] = None`, `python: PythonDistSpec = PythonDistSpec()`, `assets: Optional[AssetSpec] = None`, `runtimes: tuple[RuntimeSpec, ...] = ()`, `dir_output: Optional[Path] = None`, `archive_output: Optional[Path] = None`, `onefile_output: Optional[Path] = None`, `launcher_path: Optional[Path] = None`, `env_prefix: str = ""`, `extra_env: tuple[tuple[str, str], ...] = ()`, `path_prepend: tuple[str, ...] = ()`, `python_script: str = ""`, `exec_relpath: str = ""`, `working_dir: str = ""`, `python_path: tuple[str, ...] = ()`, `sign: SignConfig = SignConfig()`, `verify_compat: bool = True`, `tauri_sidecar: bool = False`, `discover_plugins: bool = True`, `allow_source: bool = False`, `find_links: tuple[Path, ...] = ()`, `offline: bool = False`, `no_index: bool = False`, `require_hashes: bool = False`, `compile_bytecode: Literal["none", "checked-hash", "unchecked-hash"] = "none"`, `index_url: Optional[str] = None`, `extra_index_urls: tuple[str, ...] = ()`, `uv_platform: Optional[str] = None`, `max_glibc: Optional[tuple[int, int]] = None`, `target_overrides: tuple[tuple[str, TargetOverride], ...] = ()`; helper `effective_target_settings(target: TargetSpec) -> tuple[str, Optional[tuple[int, int]]]`.
  - `PackResult` (frozen, `__slots__`): `app_name: str`, `target: TargetSpec`, `dir_path: Optional[Path]`, `archive_path: Optional[Path]`, `archive_sha256: Optional[str]`, `onefile_path: Optional[Path]`, `onefile_sha256: Optional[str]`, `signature_path: Optional[Path]`, `signed: bool`.
  - `format_tauri_sidecar_name(app_name: str, target: TargetSpec) -> str` (rejects unsafe chars and Windows reserved device names `CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`).
- `src/py/vacpack/config.py`:
  - `TomlReader.load(path)` / `TomlReader.loads(content)` and `load_toml_file(path)`: use stdlib `tomllib` on Python 3.11+ or optional `tomli` (`pip install 'vacpack[toml]'`) on Python 3.9–3.10.
  - `load_pack_spec(path: Optional[Path] = None, *, overrides: Optional[Mapping[str, object]] = None) -> PackSpec`: resolves `pyproject.toml` (falling back to `[project].name` and `[project.scripts]` module when omitted in `[tool.vacpack]`).

## Edge Cases & Error Semantics

- Unknown keys under `[tool.vacpack]` or its subtables raise `VacpackError` naming the unknown key.
- Specifying both `staging_dir` and `python.local_path` or `requirements` raises `VacpackError` in `PackSpec.validated()`.
- Missing both `archive_output` and `onefile_output` defaults to `dist/<app_name>-<target_triple><exe_suffix>` (or Tauri sidecar name when `tauri_sidecar=True`).
- Update `[tool.slotscheck] exclude-classes` in `pyproject.toml` to include the defaulted frozen dataclasses in `vacpack.spec` (`PythonDistSpec`, `AssetSpec`, `RuntimeSpec`, `SignConfig`, `PackSpec`) while keeping explicit `__slots__` on non-defaulted `PackResult`.

## Public-Seam Test Blueprint

- `src/py/tests/unit/test_spec.py`: validate `PackSpec.validated()` combinations, `format_tauri_sidecar_name` on Linux/macOS/Windows, and invalid field rejections.
- `src/py/tests/unit/test_config.py`: parse representative `[tool.vacpack]` configs (including `[tool.vacpack.python]`, `[tool.vacpack.assets]`, `[[tool.vacpack.runtimes]]`, `[tool.vacpack.sign]`), test the fallback subset TOML parser directly, test `[project]` fallback inference, and verify unknown-key errors.

## Verification

```bash
uv run --no-sync ruff check src/py/vacpack/spec.py src/py/vacpack/config.py src/py/tests/unit/test_spec.py src/py/tests/unit/test_config.py && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync slotscheck -m vacpack && uv run --no-sync pytest src/py/tests/unit/test_spec.py src/py/tests/unit/test_config.py -q --tb=short
```

## Acceptance Criteria

- `load_pack_spec` produces an identical `PackSpec` under `tomllib` and the Python 3.9 fallback parser.
- `PackSpec` validates mutually exclusive input modes cleanly with `VacpackError`.
- Zero third-party runtime imports.

## Notes & Discoveries

Ensure `slotscheck` passes for all new dataclasses in `spec.py`.

[^ch01]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch01-api-config-and-targets/spec.md`
[^pyproject]: `pyproject.toml`
