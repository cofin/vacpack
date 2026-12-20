---
type: Task
id: "ch02:t01"
chapter_id: ch02-distro-assets-and-runtimes
title: "Stage python-build-standalone, local distros, and uv wheels"
description: "Implement pinned PBS download/cache, local --python-dist ingestion, safe archive extraction on Python 3.9–3.15, and uv wheel/project installation."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: full
depends_on:
  - "ch01:t02"
read_set:
  - src/py/vacpack/targets.py
  - src/py/vacpack/spec.py
  - src/py/vacpack/bundler.py
  - src/py/vacpack/exceptions.py
files:
  - src/py/vacpack/distro.py
tests:
  - src/py/tests/unit/test_distro.py
estimated_loc: 280
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "29c860fd801ed4f2f0e8b465e45538c9cd5b4422"
sources:
  - id: ch02
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch02-distro-assets-and-runtimes/spec.md"
    title: "Chapter 2 specification"
  - id: targets
    resource: "repo:src/py/vacpack/targets.py::ArtifactPin"
    title: "Pinned artifact metadata"
tags:
  - python-dist
  - uv
  - staging
---

# Task t01: Stage python-build-standalone, local distros, and uv wheels

## Objective & Scope Boundary

Create `src/py/vacpack/distro.py` to resolve and stage a base Python runtime from pinned `python-build-standalone` releases (`3.11`–`3.15`, `3.14t`/`3.15t`), an explicit URL, or a local `--python-dist` directory/archive, and install wheels/projects/requirements into target `site-packages` using `uv`.[^ch02][^targets]

## Bounded Read Manifest

- `src/py/vacpack/targets.py`
- `src/py/vacpack/spec.py`
- `src/py/vacpack/bundler.py`
- `src/py/vacpack/exceptions.py`

## Symbol & Signature Contracts

- `PBS_SUPPORTED_VERSIONS: Final[tuple[str, ...]] = ("3.11", "3.12", "3.13", "3.14", "3.14t", "3.15", "3.15t")`.
- `resolve_pbs_pin(target: TargetSpec, python_version: str) -> ArtifactPin`: looks up the pinned `(release_tag, full_version, sha256)` entry in the curated PBS pin table for `(target.target_triple, python_version)` (defaulting `3.13` to `PBS_RELEASE_TAG = "20260807"` and shipping verified SHA-256 entries for each published version/target pair; unsupported pairs or custom versions without an explicit `PythonDistSpec.url` + `PythonDistSpec.sha256` raise `VacpackError` directing the caller to pass `--python-dist` or `--python-url` + `--python-sha256`).
- `safe_extract_archive(archive_path: Path, dest_dir: Path) -> None`: supports `.tar.gz`, `.tgz`, `.zip`, and `.tar.zst` (using `compression.zstd` on 3.14+ or `tar --zstd` / `zstd` CLI fallback) with Python 3.9-compatible path traversal and symlink containment validation.
- `stage_python_distribution(spec: PythonDistSpec, target: TargetSpec, staging_dir: Path) -> tuple[Path, Path]`.
- `find_site_packages(python_root: Path, target: TargetSpec, python_version: str) -> Path`.
- `install_dependencies(site_packages: Path, target: TargetSpec, *, python_version: str, uv_platform: Optional[str] = None, python_executable: Optional[Path] = None, project_dir: Optional[Path] = None, wheel: Optional[Path] = None, requirements: Optional[Path] = None, allow_source: bool = False, find_links: tuple[Path, ...] = (), offline: bool = False, no_index: bool = False, require_hashes: bool = False, index_url: Optional[str] = None, extra_index_urls: tuple[str, ...] = ()) -> None` (rejects `allow_source=True` when `target != host`, checks non-pure project wheel tags against `target`, passes `--python <staged-python>` on native host, and enforces `PythonDistSpec.sha256` on local archive files too).
- `compile_staged_bytecode(python_exe: Path, staging_dir: Path, *, mode: Literal["none", "checked-hash", "unchecked-hash"] = "none") -> None`.

## Edge Cases & Error Semantics

- SHA-256 mismatch on downloaded or cached PBS archive deletes corrupt temp file and raises `VacpackIntegrityError`.
- Local `--python-dist` directory is copied cleanly into `staging_dir / "python"` preserving symlinks only on POSIX targets; missing `python_relpath` raises `VacpackError`.
- Missing `uv` on `PATH` when `project_dir`/`wheel`/`requirements` installation is requested raises `VacpackError` with clear install instructions.
- Archive members containing `..`, absolute paths, drive prefixes, or escaping symlinks raise `VacpackIntegrityError` before writing to disk.

## Public-Seam Test Blueprint

- `src/py/tests/unit/test_distro.py`: test `resolve_pbs_pin` across all 8 targets and supported versions (including `3.14t`), test `stage_python_distribution` from local directory, `.tar.gz`, and `.zip` fixtures, test traversal/symlink rejection in `safe_extract_archive`, test SHA-256 mismatch rejection, and test `uv` command construction with a stubbed `subprocess.run` on `project_dir`, `wheel`, and `requirements`.

## Verification

```bash
uv run --no-sync ruff check src/py/vacpack/distro.py src/py/tests/unit/test_distro.py && uv run --no-sync zuban check src/py/vacpack && uv run --no-sync pytest src/py/tests/unit/test_distro.py -q --tb=short
```

## Acceptance Criteria

- Stages both local directories/archives and verified cached PBS archives cleanly on Python 3.9–3.15.
- Resolves both POSIX (`lib/python<minor>/site-packages`) and Windows (`Lib/site-packages`) layouts.
- Zero external runtime dependencies.

## Notes & Discoveries

Use `verify_file_sha256` from `src/py/vacpack/bundler.py` for digest checks.

[^ch02]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch02-distro-assets-and-runtimes/spec.md`
[^targets]: `src/py/vacpack/targets.py::ArtifactPin`
