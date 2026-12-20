---
name: go-launcher
description: "Use when implementing or modifying the static Go launcher stub, trailer parser, locking layer, or confined tar extractor under src/go/launcher. Don't use for Python packager changes under src/py/vacpack (use python-packager)."
---

# Go Launcher

<!-- truth: start -->
- Go 1.24+ standard library only (`CGO_ENABLED=0`, zero external modules).
- All app-specific settings come from the trailer JSON config, never compile-time constants.
- Keep extraction confined via `os.OpenRoot` with two-pass symlink/hardlink escape checks and `flock` serialization.
- Compare `uint64` trailer sizes against remaining bytes before signed `int64` conversion.
<!-- truth: end -->

## Scope

- `src/go/launcher/{go.mod,main.go,lock_unix.go,main_test.go}`

## References

- [Launcher Internals](references/launcher-internals.md)
- [Architecture](../../bundles/knowledge/architecture/launcher-and-trailer.md)
- [Packaging & Runtime Domain](../../bundles/knowledge/domains/packaging-and-runtime.md)
- [Python & Go Conventions](../../bundles/knowledge/patterns/python-and-go-conventions.md)
- [Binary & Runtime Gotchas](../../bundles/knowledge/gotchas/binary-and-runtime.md)
- [Workflow](../../bundles/knowledge/workflow.md)

## Verification

Run `go vet ./...`, `go test -race -v ./...`, and `make build-stubs` when Go 1.24+ is installed (or in GitHub Actions).
