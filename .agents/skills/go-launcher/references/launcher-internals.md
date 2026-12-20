# Go Launcher Internals & Security Invariants

## Execution Pipeline (`src/go/launcher/main.go::run`)

1. **Locate executable**: `os.Executable()` followed by `filepath.EvalSymlinks` when resolvable.
2. **Parse trailer (`readTrailer`)**:
   - Rejects files smaller than `trailerSize + configLenSize` (`52` bytes).
   - Verifies magic `"VACPCK01"` at `EOF - 48`, reads `uint64 LE` `PayloadSize` and 32-byte raw `SHA256`.
   - Reads `uint32 LE` `configSize` at `EOF - 52`; validates `0 < configSize <= 65536` and `configSize <= uint64(configLenStart)` before converting to `int64`.
   - Unmarshals and normalizes `launchConfig` (`app_name`, `python_module`, `python_minor`, defaulted `env_prefix`, `python_relpath`, `extension_subdir`).
   - Validates `0 < PayloadSize <= uint64(configStart)` before computing `PayloadOffset = configStart - int64(PayloadSize)`.
3. **Resolve runtime cache base (`resolveRuntimeBase`)**:
   - Uses `<ENV_PREFIX>_RUNTIME_HOME` (expanding `~` and `~/`) or defaults to `~/.<app_name>/runtime`.
4. **Extract or warm-start (`ensureExtracted`)**:
   - Warm-start fast path: `isCacheReady` stats `<targetDir>/.complete` (regular file) and `<targetDir>/<app_name>/<python_relpath>` (regular executable) without re-hashing.
   - Cold path: creates `baseDir` (`0o700`), acquires exclusive `flock` via `lock_unix.go::withExclusiveLock` on `<hexHash>.lock`, re-checks `isCacheReady` (double-checked locking), verifies payload SHA-256 via `io.NewSectionReader`, removes incomplete target/orphan `.extract-<hexHash>-*` dirs, extracts into `os.MkdirTemp`, writes `.complete`, verifies `isCacheReady`, and promotes atomically via `os.Rename`.
5. **Confined tar extraction (`extractTarSafely`)**:
   - Opens canonicalized staging dir with `os.OpenRoot(realDest)`.
   - `safeJoinWithin` rejects empty names, NUL bytes, backslashes, absolute paths, and `..` segments.
   - `ensureRealDirWithin` rejects symlink directory components.
   - Regular files are created via `rootHandle.OpenFile(relSlash, os.O_CREATE|os.O_WRONLY|os.O_EXCL, mode)`.
   - Symlinks reject absolute/backslash/NUL targets and run `verifySymlinkWithin` (40-hop cap) both on creation and in a second pass over `createdSymlinks` after the tar loop.
   - Hardlinks verify both target and link paths stay within `realDest`; unsupported tar entry types fail immediately.
6. **Environment scrubbing & exec (`buildPythonEnv`, `lock_unix.go::execProcess`)**:
   - Scrubs host Python vars (`PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONINSPECT`, `PYTHONUSERBASE`, `PYTHONEXECUTABLE`, `PYTHONPLATLIBDIR`, `PYTHONOPTIMIZE`, `PYTHONBREAKPOINT`) and `<PREFIX>_RUNTIME_{MODE,HASH,BASE,BINARY}`.
   - Sets default `SSL_CERT_FILE` (5 Linux system CA paths, then bundled `certifi/cacert.pem`) and `<PREFIX>_EXTENSION_PATH` when unset/empty.
   - Injects `<PREFIX>_RUNTIME_MODE=go-onefile`, `_RUNTIME_HASH`, `_RUNTIME_BASE`, `_RUNTIME_BINARY`.
   - Replaces process with `syscall.Exec(pythonBin, [pythonBin, "-P", "-s", "-m", module, ...args], env)`.

## Build & Platform Isolation Rules

- Keep `src/go/launcher/go.mod` at `go 1.24` with zero external modules.
- Compile static stubs with `CGO_ENABLED=0 -trimpath -ldflags="-s -w"`.
- Isolate Unix-specific `flock` and `syscall.Exec` inside `//go:build unix` (`lock_unix.go`).
