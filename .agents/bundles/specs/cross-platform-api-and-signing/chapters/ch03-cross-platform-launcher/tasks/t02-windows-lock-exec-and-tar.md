---
type: Task
id: "ch03:t02"
chapter_id: ch03-cross-platform-launcher
title: "Add Windows locking, Job Object exec, and tar confinement"
description: "Implement lock_windows.go using Win32 LockFileEx and Job Objects and extract/harden tar_extract.go against Windows path-escape and reserved-name vectors."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: full
depends_on:
  - "ch03:t01"
read_set:
  - src/go/launcher/main.go
  - src/go/launcher/lock_unix.go
  - src/go/launcher/platform_windows.go
files:
  - src/go/launcher/main.go
  - src/go/launcher/lock_unix.go
  - src/go/launcher/lock_windows.go
  - src/go/launcher/tar_extract.go
tests:
  - src/go/launcher/tar_extract_test.go
estimated_loc: 280
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "125c52a215703a91e44769c65146bf0c65f4c85b"
sources:
  - id: ch03
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch03-cross-platform-launcher/spec.md"
    title: "Chapter 3 specification"
  - id: lock_unix
    resource: "repo:src/go/launcher/lock_unix.go"
    title: "Existing Unix lock and exec implementation"
tags:
  - windows
  - locking
  - tar-security
---

# Task t02: Add Windows locking, Job Object exec, and tar confinement

## Objective & Scope Boundary

Implement `src/go/launcher/lock_windows.go` (`//go:build windows`) for Win32 `LockFileEx` exclusive extraction locking and Job Object child process execution, and move/harden tar extraction into `src/go/launcher/tar_extract.go` rejecting Windows drive letters, UNC paths, reserved device names, and trailing dots/spaces.[^ch03][^lock_unix]

## Bounded Read Manifest

- `src/go/launcher/main.go`
- `src/go/launcher/lock_unix.go`
- `src/go/launcher/platform_windows.go`

## Symbol & Signature Contracts

- `src/go/launcher/lock_windows.go` (`//go:build windows`):
  - `withExclusiveLock(lockPath string, fn func() error) error`: opens `lockPath`, acquires exclusive lock via `kernel32.dll` `LockFileEx` (`LOCKFILE_EXCLUSIVE_LOCK`), releases via `UnlockFileEx` in `defer`.
  - `execProcess(pythonBin string, argv []string, env []string) error`: runs `exec.Command(pythonBin, argv[1:]...)` with inherited stdio, assigns child handle to a Win32 Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, forwards `os.Interrupt`, and exits with the exact child exit code.
- `src/go/launcher/tar_extract.go`:
  - `validateTarSegment(seg string) error`: rejects drive letters (`:` in segment), reserved Windows device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`, case-insensitive, including with extensions like `NUL.txt`), and trailing `.` or space characters.
  - `extractTarSafely(tr *tar.Reader, destDir string) error`: preserves `os.OpenRoot` confinement and uses `chmodExtractedFile` from `platform_*.go`.

## Edge Cases & Error Semantics

- Concurrent first-run invocations on Windows serialize cleanly through `LockFileEx` without corrupting extraction.
- Tar entries named `C:/evil.txt`, `//server/share/x`, `pkg/CON.py`, `pkg/nul`, or `pkg/file. ` are rejected on ALL operating systems (so Linux/macOS tests catch Windows hazards too).
- Non-zero child exit codes on Windows propagate verbatim rather than collapsing to exit code `1`.

## Public-Seam Test Blueprint

- `src/go/launcher/tar_extract_test.go`: test `safeJoinWithin` and `extractTarSafely` against drive letters, UNC paths, `CON`/`NUL`/`COM1.txt`/`LPT9`, trailing dot/space segments, traversal `..`, and escaping symlinks/hardlinks; verify `GOOS=windows GOARCH=amd64` and `GOOS=windows GOARCH=arm64` cross-compilation.

## Verification

```bash
cd src/go/launcher && go vet ./... && go test -race -v ./... && GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -o /dev/null . && GOOS=windows GOARCH=arm64 CGO_ENABLED=0 go build -o /dev/null .
```

## Acceptance Criteria

- Both `windows/amd64` and `windows/arm64` launchers cross-compile with `CGO_ENABLED=0` and zero third-party Go modules.
- All Windows tar-escape vectors are rejected deterministically in unit tests.

## Notes & Discoveries

Use `syscall.NewLazyDLL("kernel32.dll")` so `go.mod` requires zero external packages (do not import `golang.org/x/sys/windows`).

[^ch03]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch03-cross-platform-launcher/spec.md`
[^lock_unix]: `src/go/launcher/lock_unix.go`
