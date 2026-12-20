---
type: Task
id: "ch03:t01"
chapter_id: ch03-cross-platform-launcher
title: "Add OS cache parity, platform helpers, and PATH/env wiring"
description: "Update Go launcher to use os.UserCacheDir(), isolate Unix/Windows helpers, wire LaunchConfig.PathPrepend and Env, export RUNTIME_DIR, and handle Windows certifi and Python -P."
status: draft
state: pending
priority: high
verification_strategy: unit
worksheet_format: full
depends_on:
  - "ch01:t01"
read_set:
  - src/go/launcher/main.go
  - src/go/launcher/main_test.go
  - src/go/launcher/go.mod
files:
  - src/go/launcher/main.go
  - src/go/launcher/platform_unix.go
  - src/go/launcher/platform_windows.go
tests:
  - src/go/launcher/env_test.go
estimated_loc: 240
plan_revision: 2
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: null
sources:
  - id: ch03
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch03-cross-platform-launcher/spec.md"
    title: "Chapter 3 specification"
  - id: launcher_main
    resource: "repo:src/go/launcher/main.go::buildPythonEnv"
    title: "Existing Go environment builder"
tags:
  - go-launcher
  - env
  - cache
---

# Task t01: Add OS cache parity, platform helpers, and PATH/env wiring

## Objective & Scope Boundary

Update `src/go/launcher/main.go` and split OS-specific helpers into `platform_unix.go` and `platform_windows.go` so cache paths, environment scrubbing, `PATH` prepending, `certifi` fallback, and `-P` flag handling work identically across Linux, macOS, and Windows.[^ch03][^launcher_main]

## Bounded Read Manifest

- `src/go/launcher/main.go`
- `src/go/launcher/main_test.go`
- `src/go/launcher/go.mod`

## Symbol & Signature Contracts

- `launchConfig`: add `PathPrepend []string \`json:"path_prepend,omitempty"\`` and `Env map[string]string \`json:"env,omitempty"\`` with strict `normalize()` validation.
- `resolveRuntimeBase(cfg launchConfig, getenv func(string) string, userCacheDir func() (string, error), userHomeDir func() (string, error)) (string, error)`.
- `buildPythonEnv` exports `<PREFIX>_RUNTIME_DIR=<bundleRoot>`, scrubs Python keys case-insensitively on Windows, prepends resolved `PathPrepend` directories onto existing `Path`/`PATH` without duplicating keys, applies `cfg.Env`, and probes both `python/lib/python<minor>/site-packages/certifi/cacert.pem` and `python/Lib/site-packages/certifi/cacert.pem`.
- `buildPythonArgv(cfg launchConfig, pythonBin string, userArgs []string) []string`: includes `-P` when `cfg.PythonMinor >= 3.11`.
- `platform_unix.go` (`//go:build unix`) & `platform_windows.go` (`//go:build windows`): `isExecutableFile`, `isNotSymlinkOrDirErr`, `renameDirWithRetry`, `chmodExtractedFile`.

## Edge Cases & Error Semantics

- `PathPrepend` containing `..`, leading `/`, `\`, or NUL fails `normalize()` with a descriptive error.
- `<PREFIX>_RUNTIME_HOME` with `~`, `~/sub`, or `~\sub` expands via `userHomeDir`.
- On Windows when `userCacheDir()` fails because `%LocalAppData%` is unset, `resolveRuntimeBase` falls back to `filepath.Join(homeDir, "AppData", "Local", cfg.AppName, "runtime")` for 1:1 parity with Python `default_runtime_base`.
- Case-insensitive Windows `Path` / `PythonPath` handling updates `Path` in place and drops `PythonPath`.

## Public-Seam Test Blueprint

- `src/go/launcher/env_test.go`: unit tests for `resolveRuntimeBase` (`os.UserCacheDir` default + `~` overrides), `buildPythonEnv` (`PathPrepend`, `Env`, `<PREFIX>_RUNTIME_DIR`, Windows `certifi` path, case-insensitive key scrubbing), `launchConfig.normalize()` invalid `PathPrepend`, and `buildPythonArgv` for `3.9`/`3.10` vs `3.11`/`3.13`.

## Verification

```bash
cd src/go/launcher && go vet ./... && go test -race -v -run 'Test.*Env|Test.*RuntimeBase|Test.*Argv|Test.*LaunchConfig' ./...
```

## Acceptance Criteria

- `go test -race ./...` passes on Unix and cross-compiles cleanly for `darwin/arm64` and `windows/amd64`.
- Zero external Go dependencies added to `go.mod`.

## Notes & Discoveries

Keep `go.mod` at `go 1.24` stdlib only.

[^ch03]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch03-cross-platform-launcher/spec.md`
[^launcher_main]: `src/go/launcher/main.go::buildPythonEnv`
