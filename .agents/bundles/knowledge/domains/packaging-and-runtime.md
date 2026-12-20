---
type: domain
title: "Packaging & Runtime Domain"
description: "Shared entity glossary, target pins, runtime CAS layout, and error contracts across Python and Go."
status: stable
tags: [domain, glossary, invariants, runtime-cache]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:flow-setup"
    at: "2026-12-20T18:45:00Z"
    commit: "9305321"
sources:
  - id: py_launch
    resource: "repo:src/py/vacpack/trailer.py::LaunchConfig"
    title: "Python LaunchConfig dataclass"
  - id: go_launch
    resource: "repo:src/go/launcher/main.go::launchConfig"
    title: "Go launchConfig struct"
  - id: py_targets
    resource: "repo:src/py/vacpack/targets.py::TargetSpec"
    title: "TargetSpec and pinned CPython metadata"
  - id: py_cache
    resource: "repo:src/py/vacpack/runtime_cache.py::inspect_runtime_environment"
    title: "Runtime cache inspector"
  - id: go_base
    resource: "repo:src/go/launcher/main.go::resolveRuntimeBase"
    title: "Go runtime base resolver"
  - id: py_errors
    resource: "repo:src/py/vacpack/exceptions.py::VacpackIntegrityError"
    title: "Vacpack exception hierarchy"
  - id: py_cli
    resource: "repo:src/py/vacpack/cli.py::main"
    title: "CLI error exit contract"
---

# Packaging & Runtime Domain

<!-- truth: start -->
- `LaunchConfig` is normalized identically in Python and Go (`MAX_CONFIG_SIZE = 65536` bytes, `env_prefix` defaults to uppercased `app_name` with `-` replaced by `_`).
- Supported targets are `x86_64-unknown-linux-gnu` (`amd64`) and `aarch64-unknown-linux-gnu` (`arm64`), both targeting `manylinux_2_28` (`max_glibc=(2, 28)`) and CPython `3.13.15` (`PBS_RELEASE_TAG = "20260807"`).
- Runtime extraction uses a SHA-256 content-addressed cache under `<PREFIX>_RUNTIME_HOME` or `~/.<app_name>/runtime` with `.complete` markers, `.lock` files, and `.extract-<sha256>-*` staging folders.
- `VacpackIntegrityError` subclasses `VacpackError`; the CLI maps any `VacpackError` to stderr and exit code `1`.
<!-- truth: end -->

## Glossary & Invariants

| Concept | Definition & Invariants | Sources |
| --- | --- | --- |
| `LaunchConfig` | `app_name` (no `/`, `\`, or whitespace), `python_module` (no whitespace), non-empty `python_minor` (default `"3.13"`), `env_prefix` (default `app_name.replace("-", "_").upper()`), `python_relpath` (default `"python/bin/python3"`), `extension_subdir` (default `"python/share/<app_name>/extensions"`), encoded UTF-8 JSON `<= 64 KiB`. | [^py_launch][^go_launch] |
| `TargetSpec` / `ArtifactPin` | Maps each supported Linux target triple to `uv_platform`, `go_os`, `go_arch`, `max_glibc=(2, 28)`, `site_packages_relpath`, and SHA-256-pinned `python-build-standalone` `3.13.15` (`20260807`) archive. | [^py_targets] |
| Runtime CAS Layout | Base dir resolved from `<PREFIX>_RUNTIME_HOME` (expands `~` and `~/`) or `~/.<app_name>/runtime`. Contains `<64-hex-sha256>/` (`runtime-cas`), `<64-hex-sha256>.lock` (`lock`), `.complete` marker, and `.extract-<sha256>-*` temporary staging dirs. | [^py_cache][^go_base] |
| `RuntimeMode` & Env Keys | Modes: `go-onefile`, `relocatable-archive`, `venv-or-system`. Launcher injects `<PREFIX>_RUNTIME_MODE`, `_RUNTIME_HASH`, `_RUNTIME_BASE`, `_RUNTIME_BINARY`, plus default `SSL_CERT_FILE` and `<PREFIX>_EXTENSION_PATH` when unset. | [^py_cache][^go_base] |
| Error Hierarchy | `VacpackError(RuntimeError)` for packaging/stub/target failures; `VacpackIntegrityError(VacpackError)` for digest, magic, or config validation failures. CLI catches `VacpackError`, prints to stderr, and returns `1`. | [^py_errors][^py_cli] |

[^py_launch]: `src/py/vacpack/trailer.py::LaunchConfig`
[^go_launch]: `src/go/launcher/main.go::launchConfig`
[^py_targets]: `src/py/vacpack/targets.py::TargetSpec`
[^py_cache]: `src/py/vacpack/runtime_cache.py::inspect_runtime_environment`
[^go_base]: `src/go/launcher/main.go::resolveRuntimeBase`
[^py_errors]: `src/py/vacpack/exceptions.py::VacpackIntegrityError`
[^py_cli]: `src/py/vacpack/cli.py::main`
