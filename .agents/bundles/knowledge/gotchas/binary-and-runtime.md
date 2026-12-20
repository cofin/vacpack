---
type: gotcha
title: "Binary & Runtime Gotchas"
description: "Non-obvious operational footguns in onefile assembly, cross-host target detection, and launcher extraction."
status: stable
tags: [gotchas, binary, security, runtime]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:flow-setup"
    at: "2026-12-20T18:45:00Z"
    commit: "9305321"
sources:
  - id: readme
    resource: "repo:README.md"
    title: "Binary layout and strip warning"
  - id: py_compile
    resource: "repo:src/py/vacpack/bundler.py::compile_go_launcher"
    title: "Go stub stripping flags"
  - id: py_guess
    resource: "repo:src/py/vacpack/targets.py::guess_target"
    title: "Linux-only host target detection"
  - id: py_stub
    resource: "repo:src/py/vacpack/bundler.py::resolve_stub_binary"
    title: "Bundled stub lookup"
  - id: go_extract
    resource: "repo:src/go/launcher/main.go::extractTarSafely"
    title: "Two-pass symlink confinement"
  - id: go_ssl
    resource: "repo:src/go/launcher/main.go::resolveDefaultSSLCertFile"
    title: "CA bundle fallback order"
  - id: py_prune
    resource: "repo:src/py/vacpack/runtime_cache.py::prune_runtime_cache"
    title: "Cache prune retention rules"
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "uv_build source-exclude and wheel-exclude configuration"
---

# Binary & Runtime Gotchas

<!-- truth: start -->
- Never run `strip` or `objcopy` on an assembled onefile binary; strip only the Go stub via `-ldflags="-s -w"`.
- `guess_target()` raises `VacpackError` on macOS and non-Linux hosts; pass an explicit Linux target triple in tests and cross-builds.
- `src/py/vacpack/_stubs/` is gitignored; local `assemble_onefile()` calls require `make build-stubs` or an explicit `stub_path`.
- `extractTarSafely` validates symlinks both on creation and again after extraction finishes to block chained relative escapes.
- `resolveDefaultSSLCertFile` falls back to bundled `certifi/cacert.pem` only when `SSL_CERT_FILE` is unset/empty and no system CA path exists.
- Anchor `uv_build` root `source-exclude` globs with `/` (`/.cache/**`, `/.agents/**`) and keep `**/SHA256SUMS` in `wheel-exclude`; unanchored `.cache/**` matches `~/.cache/uv/sdists-v11/` and produces an empty wheel from sdist.
<!-- truth: end -->

## Footguns & Mitigations

- **Stripping assembled executables destroys the trailer**: `strip` and `objcopy` rewrite ELF sections and discard bytes appended after EOF, corrupting the `.tar.gz` payload and `VACPCK01` trailer.[^readme] Strip the Go stub beforehand with `-ldflags="-s -w"` in `compile_go_launcher` or `make build-stubs`.[^py_compile]
- **Host target detection fails on macOS**: `guess_target()` intentionally requires `platform.system().lower() == "linux"`.[^py_guess] On macOS workstations, always pass `target="x86_64-unknown-linux-gnu"` or `target="aarch64-unknown-linux-gnu"` to `resolve_target` and `assemble_onefile`.
- **Missing bundled stubs in local checkouts**: `src/py/vacpack/_stubs/` is gitignored and built during release packaging; `resolve_stub_binary` raises `VacpackError` unless `make build-stubs` has populated `_stubs/` or the caller passes `explicit_stub` / `--stub`.[^py_stub]
- **Multi-hop relative symlink escapes**: A relative symlink created early in a tar stream can point through a later symlink outside the staging root. `extractTarSafely` runs `verifySymlinkWithin` immediately on creation and again in a post-loop pass over `createdSymlinks` (capped at 40 hops).[^go_extract]
- **TLS CA bundle precedence**: `buildPythonEnv` preserves a non-empty caller `SSL_CERT_FILE`. Otherwise `resolveDefaultSSLCertFile` probes five Linux system CA paths first and falls back to bundled `certifi/cacert.pem` only if none exist.[^go_ssl]
- **Cache pruning preserves unknown entries**: `prune_runtime_cache` removes inactive `runtime-cas` directories, inactive `.lock` files, and `.extract-*` orphan directories, while leaving unrecognized (`other`) entries intact.[^py_prune]
- **`uv_build` unanchored `source-exclude` produces empty wheels from sdist**: When `uv build` unpacks an sdist into `~/.cache/uv/sdists-v11/`, an unanchored `source-exclude` pattern such as `.cache/**` matches the temp build root and drops every module from the wheel. Always anchor root-only excludes with a leading slash (`/.cache/**`, `/.agents/**`, `/.github/**`, `/docs/**`, `/tools/**`, `/site/**`), and keep `**/SHA256SUMS` in `wheel-exclude` so stub checksum files downloaded in `release.yml` never leak into the wheel.[^pyproject]

[^readme]: `README.md`
[^py_compile]: `src/py/vacpack/bundler.py::compile_go_launcher`
[^py_guess]: `src/py/vacpack/targets.py::guess_target`
[^py_stub]: `src/py/vacpack/bundler.py::resolve_stub_binary`
[^go_extract]: `src/go/launcher/main.go::extractTarSafely`
[^go_ssl]: `src/go/launcher/main.go::resolveDefaultSSLCertFile`
[^py_prune]: `src/py/vacpack/runtime_cache.py::prune_runtime_cache`
[^pyproject]: `pyproject.toml`
