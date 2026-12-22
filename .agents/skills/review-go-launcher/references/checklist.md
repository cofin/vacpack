# Go Launcher Review Checklist

- `GO-01`: `go.mod` carries zero third-party dependencies and builds with `CGO_ENABLED=0`.
- `GO-02`: Trailer bounds checks compare `uint64` sizes before signed `int64` conversion.
- `GO-03`: Extraction rejects absolute paths, `..` traversal, escaping symlinks/hardlinks, and unsupported tar entry types.
- `GO-04`: Host Python env vars, `VIRTUAL_ENV`, `LD_*`, `DYLD_*`, and internal launcher env vars are scrubbed before `exec` (case-insensitively on Windows).
- `GO-05`: Platform-specific lock/exec/fs calls stay isolated in build-tagged files (`lock_unix.go`, `lock_windows.go`, `platform_unix.go`, `platform_windows.go`).
- `GO-06`: `extractTarSafely` creates regular files via `os.OpenRoot` with `O_EXCL` and validates symlinks in both creation and post-extraction `verifySymlinkWithin` passes.
- `GO-07`: `safeJoinWithin` and `extractTarSafely` reject Windows drive letters, UNC paths, reserved device names (`CON`..`LPT9`), and trailing dots/spaces across all OSes.
- `GO-08`: `locateTrailerBounds` parses Mach-O 64-bit `(__VACPACK, __payload)` (matching both segment and section names) and PE32+ `DataDirectory[4]` directly with `encoding/binary` (no `debug/macho`, `debug/pe`, or `encoding/json` in non-test files) and uses a `0..7` zero-pad `VACPCK01` magic probe preserving `0x00`-ending SHA-256 digests.
