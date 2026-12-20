# Go Launcher Review Checklist

- `GO-01`: `go.mod` carries zero third-party dependencies and builds with `CGO_ENABLED=0`.
- `GO-02`: Trailer bounds checks compare `uint64` sizes before signed `int64` conversion.
- `GO-03`: Extraction rejects absolute paths, `..` traversal, escaping symlinks/hardlinks, and unsupported tar entry types.
- `GO-04`: Host Python env vars and internal launcher env vars are scrubbed before `exec`.
- `GO-05`: Platform-specific lock/exec calls stay isolated in build-tagged files (`lock_unix.go`).
- `GO-06`: `extractTarSafely` creates regular files via `os.OpenRoot` with `O_EXCL` and validates symlinks in both creation and post-extraction `verifySymlinkWithin` passes.
