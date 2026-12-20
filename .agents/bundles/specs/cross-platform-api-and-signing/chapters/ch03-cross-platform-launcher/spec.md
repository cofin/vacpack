---
type: Spec
parent_flow: cross-platform-api-and-signing
chapter_id: ch03-cross-platform-launcher
title: "Chapter 3: Cross-Platform Static Go Launcher & Format-Aware Trailer"
description: "Extend the Go 1.24+ stdlib-only launcher for Linux, macOS, and Windows with OS-standard cache paths, Windows locking and Job Object execution, tar confinement, PATH/env wiring, and Mach-O/PE trailer reading."
status: stable
state: completed
planning_status: complete
depends_on_chapters:
  - ch01-api-config-and-targets
planning_quality: standard
planning_degraded_reason: null
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
current_task: null
last_verified_checkpoint: "125c52a215703a91e44769c65146bf0c65f4c85b"
last_reviewed_commit: "125c52a215703a91e44769c65146bf0c65f4c85b"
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
  - id: launcher_main
    resource: "repo:src/go/launcher/main.go::readTrailer"
    title: "Existing Go launcher main implementation"
  - id: lock_unix
    resource: "repo:src/go/launcher/lock_unix.go"
    title: "Existing Unix flock and syscall.Exec implementation"
  - id: launcher_doc
    resource: "repo:.agents/skills/go-launcher/references/launcher-internals.md"
    title: "Go launcher internals reference"
tags:
  - go-launcher
  - windows
  - macos
  - security
  - trailer
---

# Chapter 3: Cross-Platform Static Go Launcher & Format-Aware Trailer

<!-- truth: start -->
- Keeps `src/go/launcher/` Go 1.24+ stdlib-only (`CGO_ENABLED=0`) and cross-compilable for `linux/{amd64,arm64}`, `darwin/{amd64,arm64}`, and `windows/{amd64,arm64}`.
- Switches default runtime cache resolution to `os.UserCacheDir()` (`<cache>/<app>/runtime`), exports `<PREFIX>_RUNTIME_DIR`, handles case-insensitive Windows environment keys, wires `LaunchConfig.PathPrepend` onto `PATH` and `LaunchConfig.Env`, supports POSIX and Windows `certifi` paths, and guards Python `-P` for `>= 3.11`.
- Adds `lock_windows.go` (Win32 `LockFileEx`, atomic rename retry for Defender locks, `exec.Command` + Win32 Job Object + Ctrl+C exit forwarding) and Windows tar confinement (drive letters, UNC, reserved device names, trailing dots/spaces).
- Adds format-aware `readTrailer` using Go stdlib `debug/macho` (`__VACPACK`/`__payload`), `debug/pe` (Authenticode `DataDirectory[4]` with 0–7 zero padding trim), and ELF EOF fallback.
<!-- truth: end -->

## 1. Specification, Context & Provenance

`src/go/launcher/` currently compiles only on Unix (`lock_unix.go`, `syscall.Exec`, `syscall.Flock`, POSIX execute-bit checks, Unix `syscall.EINVAL`/`ENOTDIR`, and EOF-only `readTrailer`).[^launcher_main][^lock_unix] This chapter makes the static Go launcher run cleanly and securely across Linux, macOS, and Windows while preserving zero third-party Go dependencies.[^root_spec][^launcher_doc]

## 2. Requirements, Concrete Contracts & Architecture

### Concrete Public Contracts

- **Extended `launchConfig` JSON struct (`src/go/launcher/main.go`)**:
  - Adds `PathPrepend []string \`json:"path_prepend,omitempty"\`` and `Env map[string]string \`json:"env,omitempty"\``.
  - `normalize()` validates every `PathPrepend` entry is relative, slash-separated, non-empty, without `..`, leading `/`, `\`, or NUL, and rejects empty env keys.
- **Platform abstraction (`platform_unix.go`, `platform_windows.go`)**:
  - `isExecutableFile(info fs.FileInfo) bool`: POSIX checks `info.Mode().Perm()&0o111 != 0`; Windows checks `info.Mode().IsRegular()`.
  - `isNotSymlinkOrDirErr(err error) bool`: isolates Unix `syscall.EINVAL`/`ENOTDIR` vs Windows error codes.
  - `renameDirWithRetry(src, dst string) error`: single `os.Rename` on Unix; bounded exponential backoff retry on Windows for transient antivirus/Defender `ERROR_ACCESS_DENIED`/`ERROR_SHARING_VIOLATION` locks.
- **OS-standard cache & environment (`main.go`)**:
  - `resolveRuntimeBase(cfg, getenv, userCacheDir, userHomeDir)` uses `os.UserCacheDir()` -> `filepath.Join(cacheDir, cfg.AppName, "runtime")` unless `<PREFIX>_RUNTIME_HOME` is set (expanding `~`, `~/`, and `~\` via `userHomeDir`).
  - `buildPythonEnv` normalizes key comparisons case-insensitively on Windows, updates existing `Path`/`PATH` in place with resolved `<bundleRoot>/<rel>` entries from `cfg.PathPrepend`, applies `cfg.Env` defaults, exports `<PREFIX>_RUNTIME_DIR=<bundleRoot>`, and checks both `python/lib/python<minor>/site-packages/certifi/cacert.pem` and `python/Lib/site-packages/certifi/cacert.pem`.
  - Passes `-P` to Python only when parsed `cfg.PythonMinor >= 3.11` (always passing `-s -m <module>`).
- **Windows locking & execution (`lock_windows.go`)**:
  - `withExclusiveLock(lockPath string, fn func() error) error` using `golang`-free stdlib `syscall.NewLazyDLL("kernel32.dll")` `LockFileEx` / `UnlockFileEx`.
  - `execProcess(pythonBin string, argv []string, env []string) error` launching via `os/exec`, assigning child to a Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), forwarding stdin/stdout/stderr and Ctrl+C signals, and propagating the child exit code via `os.Exit(code)`.
- **Tar extraction confinement (`tar_extract.go`)**:
  - `safeJoinWithin` rejects Windows drive prefixes (`C:...`), UNC paths (`//...`), reserved Windows device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`, with or without extensions), and trailing dots/spaces on path segments.
- **Format-aware trailer reader (`trailer_format.go`)**:
  - `locateTrailerBounds(r io.ReaderAt, fileSize int64) (regionStart int64, regionEnd int64, err error)`:
    - Mach-O (`0xFEEDFACF` / `0xCFFAEDFE`): uses `debug/macho.NewFile(r)` to locate section `("__VACPACK", "__payload")` and returns `(int64(sec.Offset), int64(sec.Offset)+int64(sec.Size), nil)`.
    - PE (`MZ`): uses `debug/pe.NewFile(r)` to inspect `OptionalHeader64.DataDirectory[pe.IMAGE_DIRECTORY_ENTRY_SECURITY]`; if `VirtualAddress > 0 && Size > 0`, probes padding lengths `pad` in `0..7` before `VirtualAddress` requiring both that all `pad` bytes in `[VirtualAddress - pad, VirtualAddress)` are `0x00` and that bytes `[VirtualAddress - pad - 48, VirtualAddress - pad - 40)` equal `VACPCK01` (preventing truncation of SHA-256 digests ending in `0x00`), returning `(0, VirtualAddress - pad, nil)`; otherwise `(0, fileSize, nil)`.
    - ELF / raw: returns `(0, fileSize, nil)`.
  - `readTrailer` validates `VACPCK01`, `configSize`, and `PayloadSize` using overflow-safe `uint64` bounds strictly inside `[regionStart, regionEnd)`.

### Non-Goals / Out-of-Scope

- Adding any external Go module dependencies (`go.mod` stays stdlib-only).
- Writing Mach-O or PE files from Go (handled in Python in Chapter 4).

### Failure Modes / Invariants

- All `uint64` trailer sizes are checked against remaining region bytes before signed `int64` subtraction (preserving overflow safety).
- `os.OpenRoot` confinement remains enforced on all platforms.
- `CGO_ENABLED=0 GOOS=windows GOARCH=amd64 go build ./...` and `GOOS=darwin GOARCH=arm64 go build ./...` compile cleanly without cgo.

## 3. Documentation & OKF Knowledge Plan

Launcher internals documentation (`.agents/skills/go-launcher/references/launcher-internals.md` and `.agents/bundles/knowledge/architecture/launcher-and-trailer.md`) is updated in `ch04:t04`.

## 4. Requirement-to-Task Traceability Matrix

| Contract | Task | Tests |
| :--- | :--- | :--- |
| `os.UserCacheDir()`, platform helpers, `path_prepend`/`env`, `certifi`, `-P` guard | `ch03:t01` | `env_test.go` |
| `lock_windows.go` (`LockFileEx`, Job Object, rename retry), Windows tar confinement | `ch03:t02` | `tar_extract_test.go` |
| `debug/macho` & `debug/pe` Authenticode-aware `readTrailer` | `ch03:t03` | `trailer_format_test.go`, `main_test.go` |

## 5. Implementation Plan

- [x] [`125c52a`] `ch03:t01` — Add OS-standard cache resolution, platform helpers, and `PATH`/env wiring (`tasks/t01-platform-cache-and-env.md`)
- [x] [`125c52a`] `ch03:t02` — Add Windows `LockFileEx`, Job Object exec, rename retry, and tar confinement (`tasks/t02-windows-lock-exec-and-tar.md`)
- [x] [`125c52a`] `ch03:t03` — Add `debug/macho` and `debug/pe` format-aware trailer reader (`tasks/t03-format-aware-trailer-reader.md`)

Fast chapter recovery check (`< 60s`):

```bash
cd src/go/launcher && go vet ./... && go test -race -v ./... && GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -o /dev/null . && GOOS=darwin GOARCH=arm64 CGO_ENABLED=0 go build -o /dev/null .
```

## 6. Current State & Remaining Plan Snapshot

Chapter 3 is complete and independently approved (`go-launcher-reviewer`, 0 Critical / 0 Important) at commit `125c52a215703a91e44769c65146bf0c65f4c85b`.

[^root_spec]: `.agents/bundles/specs/cross-platform-api-and-signing/spec.md`
[^launcher_main]: `src/go/launcher/main.go::readTrailer`
[^lock_unix]: `src/go/launcher/lock_unix.go`
[^launcher_doc]: `.agents/skills/go-launcher/references/launcher-internals.md`
