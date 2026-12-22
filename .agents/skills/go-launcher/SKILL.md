---
name: go-launcher
description: "Use when implementing or modifying the static Go launcher, container-aware trailer parser, Unix/Windows locking layer, or confined tar extractor under src/go/launcher. Don't use for Python packager changes under src/py/vacpack (use python-packager)."
---

# Go Launcher

<!-- truth: start -->
- Go 1.24+ standard library only (`CGO_ENABLED=0`, zero external modules).
- All app-specific settings come from the trailer JSON config, never compile-time constants.
- Keep extraction confined via `os.OpenRoot` with two-pass symlink/hardlink escape checks, Windows reserved-name/drive/UNC rejection, and exclusive locking (`flock` on Unix, Win32 `LockFileEx` + Job Object + rename retry on Windows).
- Compare `uint64` trailer sizes against remaining bytes before signed `int64` conversion across ELF EOF, Mach-O `__VACPACK`/`__payload`, and PE `DataDirectory[4]` (0–7 zero-pad `VACPCK01` probe).
<!-- truth: end -->

## Scope

- `src/go/launcher/{go.mod,main.go,config_json.go,lock_unix.go,lock_windows.go,platform_unix.go,platform_windows.go,tar_extract.go,trailer_format.go}`
- `src/go/launcher/internal/zstd/` (verbatim Go 1.27.4 BSD-3-Clause decoder, `LICENSE`, `README.md`)
- `src/go/launcher/{main_test.go,config_json_test.go,lock_test.go,tar_extract_test.go,trailer_format_test.go}`

## References

- [Launcher Internals](references/launcher-internals.md)
- [Architecture](../../bundles/knowledge/architecture/launcher-and-trailer.md)
- [Packaging & Runtime Domain](../../bundles/knowledge/domains/packaging-and-runtime.md)
- [Python & Go Conventions](../../bundles/knowledge/patterns/python-and-go-conventions.md)
- [Binary & Runtime Gotchas](../../bundles/knowledge/gotchas/binary-and-runtime.md)
- [ADR-003: Native Containers & Signing](../../bundles/knowledge/decisions/adr-003-native-containers-and-signing.md)
- [Workflow](../../bundles/knowledge/workflow.md)

## Verification

Run `go vet ./...`, `go test -race -v ./...`, and `make build-launchers` when Go 1.24+ is installed (or in GitHub Actions).
