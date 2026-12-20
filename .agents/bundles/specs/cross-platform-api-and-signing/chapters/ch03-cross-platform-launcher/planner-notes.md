## Files Written

- `chapters/ch03-cross-platform-launcher/spec.md`
- `chapters/ch03-cross-platform-launcher/tasks/t01-platform-cache-and-env.md`
- `chapters/ch03-cross-platform-launcher/tasks/t02-windows-lock-exec-and-tar.md`
- `chapters/ch03-cross-platform-launcher/tasks/t03-format-aware-trailer-reader.md`

## Task Summaries

- `t01`: Switch cache defaults to `os.UserCacheDir()`, add Unix/Windows platform helpers, and wire `path_prepend`, `env`, `<PREFIX>_RUNTIME_DIR`, and dual `certifi` fallback.
- `t02`: Implement `lock_windows.go` (`LockFileEx`, Job Object exec, rename retry) and harden `tar_extract.go` against Windows path-escape vectors.
- `t03`: Implement stdlib `debug/macho` and `debug/pe` Authenticode-aware trailer bounds in `trailer_format.go`.

## Root Spec Issues

None

## Open Questions

None
