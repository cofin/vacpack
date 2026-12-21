# Go Launcher Internals & Security Invariants

## Execution Pipeline (`src/go/launcher/`)

1. **Locate executable (`main.go::run`)**: `os.Executable()` followed by `filepath.EvalSymlinks` when resolvable.
2. **Locate format-aware trailer bounds (`trailer_format.go::locateTrailerBounds`)**:
   - **Mach-O 64-bit (`0xFEEDFACF`/`0xCFFAEDFE`)**: `debug/macho.NewFile(r)` locates section `("__VACPACK", "__payload")` and validates `uint64(sec.Offset) + sec.Size <= uint64(fileSize)`.
   - **PE32+ (`MZ`)**: `debug/pe.NewFile(r)` inspects `OptionalHeader64.DataDirectory[pe.IMAGE_DIRECTORY_ENTRY_SECURITY]`; when signed, validates `certOffset + certSize <= uint64(fileSize)` and probes `pad` in `0..7` requiring both all `0x00` padding bytes and `VACPCK01` magic at `certOffset - pad - 48` (preserving SHA-256 digests ending in `0x00`).
   - **ELF / raw**: uses `[0, fileSize)`.
3. **Parse trailer (`main.go::readTrailer`)**:
   - Verifies `"VACPCK01"`, `configSize`, and `PayloadSize` using overflow-safe `uint64` arithmetic strictly inside `[regionStart, regionEnd)`.
   - Normalizes `launchConfig` including optional `path_prepend`, `env`, `python_script`, `exec_relpath`, `working_dir`, and `python_path`.
4. **Resolve OS-standard runtime cache (`main.go::resolveRuntimeBase`)**:
   - Checks `<PREFIX>_RUNTIME_HOME` (expanding `~`, `~/`, `~\`), otherwise uses `os.UserCacheDir()` (`<cache>/<app>/runtime`) with Windows `%LocalAppData%` fallback (`~/AppData/Local/<app>/runtime`).
5. **Extract or warm-start (`main.go::ensureExtracted`)**:
   - Warm-start stats `.complete` and `targetBinaryPath` (`isExecutableFile` in `platform_*.go`).
   - Cold path acquires exclusive lock (`lock_unix.go` `flock` or `lock_windows.go` Win32 `LockFileEx`), verifies SHA-256, extracts via `tar_extract.go::extractTarSafely` (`os.OpenRoot`, Windows drive/UNC/reserved-device-name/trailing-dot-space checks, two-pass 40-hop `verifySymlinkWithin`), writes `.complete`, and promotes atomically via `renameDirWithRetry` (Defender backoff on Windows).
6. **Environment scrubbing & exec (`main.go::buildPythonEnvForOS`, `buildExecCommand`, `lock_*.go::execProcess`)**:
   - Scrubs host Python vars, `VIRTUAL_ENV`, `LD_*`/`DYLD_*` prefixes, and `<PREFIX>_RUNTIME_*` (case-insensitively on Windows), defaults `PYTHONDONTWRITEBYTECODE=1`, prepends `PathPrepend` in place on `PATH`/`Path`, expands `${BUNDLE_ROOT}` in `Env`, exports `<PREFIX>_RUNTIME_DIR`, probes both POSIX and Windows `certifi` paths, strips trailing `t` (`3.14t`) before `-P >= 3.11` check, and supports `ExecRelpath`, `PythonScript`, `WorkingDir`, and `PythonPath`.
   - Executes via `syscall.Exec` on Unix (`lock_unix.go`) or `os/exec` + Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) on Windows (`lock_windows.go`).

## Build & Platform Isolation Rules

- Keep `src/go/launcher/go.mod` at `go 1.24` with zero external modules.
- Cross-compile all 6 static launchers (`linux/{amd64,arm64}`, `darwin/{amd64,arm64}`, `windows/{amd64,arm64}`) with `CGO_ENABLED=0 -trimpath -ldflags="-s -w"`.
- Isolate OS-specific syscalls inside `//go:build unix` (`lock_unix.go`, `platform_unix.go`) and `//go:build windows` (`lock_windows.go`, `platform_windows.go`).
