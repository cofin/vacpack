---
type: domain
title: "Packaging & Runtime Domain"
description: "Shared entity glossary, 8-target pins, OS-standard runtime CAS layout, signing, and error contracts across Python and Go."
status: stable
tags: [domain, glossary, invariants, runtime-cache, targets]
generated:
  by: "tool:bb-setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:bb-review"
    at: "2026-12-22T15:05:00Z"
    commit: "60d5fdc"
sources:
  - id: py_launch
    resource: "repo:src/py/vacpack/trailer.py::LaunchConfig"
    title: "Python LaunchConfig dataclass"
  - id: go_launch
    resource: "repo:src/go/launcher/main.go::launchConfig"
    title: "Go launchConfig struct"
  - id: py_targets
    resource: "repo:src/py/vacpack/targets.py::TargetSpec"
    title: "8-target registry and pinned CPython metadata"
  - id: py_cache
    resource: "repo:src/py/vacpack/runtime_cache.py::RuntimeCache"
    title: "OS-standard runtime cache inspector and pruner"
  - id: go_base
    resource: "repo:src/go/launcher/main.go::resolveRuntimeBase"
    title: "Go runtime base resolver"
  - id: py_errors
    resource: "repo:src/py/vacpack/exceptions.py::VacpackIntegrityError"
    title: "Vacpack exception hierarchy"
  - id: py_cli
    resource: "repo:src/py/vacpack/cli.py::CliApp"
    title: "CLI parser and error exit contract"
---

# Packaging & Runtime Domain

<!-- truth: start -->
- `LaunchConfig` is normalized identically in Python and Go (`MAX_CONFIG_SIZE = 65536` bytes), omitting empty v1-ext fields (`path_prepend`, `env`, `python_script`, `exec_relpath`, `working_dir`, `python_path`) for v1 wire parity.
- Supported targets span 8 triples (`linux/{x86_64,aarch64}` gnu & musl, `darwin/{x86_64,aarch64}`, `windows/{x86_64,aarch64}`) with 25 friendly aliases (accepted in both `--target` and `[tool.vacpack.targets.<name>]`, which rejects unknown keys, `host`, `native`, universal macOS aliases, and duplicates), plus `UNIVERSAL_DARWIN_TRIPLE` (`universal-apple-darwin`, aliases `macos-universal`, `darwin-universal`, `universal2-apple-darwin`) for FAT Mach-O executables. Pinned runtimes cover PBS `20260807` (`3.11`–`3.15t`), Bun `v1.5.0`, and Node `v26.15.1` (7 targets including `x86_64-unknown-linux-musl`; `aarch64-unknown-linux-musl` has no official Node tarball).
- Runtime extraction uses an OS-standard content-addressed cache matching Go `os.UserCacheDir()` (`$XDG_CACHE_HOME`/`~/.cache/<app>/runtime`, `~/Library/Caches/<app>/runtime`, `%LOCALAPPDATA%\<app>\runtime`) overridable via `<PREFIX>_RUNTIME_HOME`. In `relocatable-archive` mode, `RuntimeCache.default_base` honors `<PREFIX>_RUNTIME_BASE`, `inspect` clears `active_hash` and `runtime_binary`, and `prune` returns without deleting files unless `runtime_base` is passed explicitly.
- Build-time downloads resolve through `RuntimeCache.default_download_root()` (`--cache-dir`, then `VACPACK_CACHE_DIR`, then `<os-cache>/vacpack/downloads`), ignoring `VACPACK_RUNTIME_HOME`.
- `VacpackIntegrityError` subclasses `VacpackError`; the CLI (`pack`, `download`, `verify`, `combine`, `sign`, `runtime`) maps any `VacpackError` to stderr and exit code `1`.
- Platform wheels ship only the host launcher plus `SHA256SUMS`; `OnefileBundler.resolve_launcher` fetches missing cross-target launchers into `<download-root>/launchers/<version>/` (overridable via `VACPACK_LAUNCHER_URL` for `https://`, `http://`, and local `file://` mirrors), checks both `.gz` and raw SHA-256 digests, and falls back to the raw binary only on HTTP 404 or missing `file://` targets.
- `TargetSpec.min_macos_version` defaults to `(13, 0)` on both macOS targets to match Go 1.27's `LC_BUILD_VERSION` header, and is overridable via `min_macos_version` / `--min-macos`.
<!-- truth: end -->

## Glossary & Invariants

| Concept | Definition & Invariants | Sources |
| --- | --- | --- |
| `LaunchConfig` | `app_name`, at least one of `python_module`/`python_script`/`exec_relpath`, `python_minor`, `env_prefix`, `python_relpath`, `extension_subdir`, optional validated relative `path_prepend`/`python_path`/`working_dir`, and `extra_env` (`env` on wire), UTF-8 JSON `<= 64 KiB`. | [^py_launch][^go_launch] |
| `TargetSpec` / `ArtifactPin` | Maps all 8 canonical triples to `os_name`, `arch`, `abi`, `uv_platform`, `go_os`, `go_arch`, `exe_suffix`, `python_relpath`, `max_glibc`, `min_macos_version`, `site_packages_relpath_for()`, and `pbs_pin`. | [^py_targets] |
| Runtime CAS Layout | Base dir resolved from `<PREFIX>_RUNTIME_HOME` (expands `~`, `~/`, `~\`) or OS user cache dir (`RuntimeCache.default_base` / `os.UserCacheDir`). Contains `<64-hex-sha256>/`, `<64-hex-sha256>.lock`, `.complete`, and `.extract-<sha256>-*`. | [^py_cache][^go_base] |
| `RuntimeMode` & Env Keys | Modes: `onefile`, `relocatable-archive`, `venv-or-system`. Launcher injects `<PREFIX>_RUNTIME_{MODE,HASH,BASE,DIR,BINARY}`, `PYTHONDONTWRITEBYTECODE=1`, default `SSL_CERT_FILE` (POSIX & Windows `certifi`), and `<PREFIX>_EXTENSION_PATH`. | [^py_cache][^go_base] |
| Error Hierarchy | `VacpackError(RuntimeError)` for packaging/staging/signing/target failures; `VacpackIntegrityError(VacpackError)` for digest, magic, path-escape, or config validation failures. | [^py_errors][^py_cli] |
