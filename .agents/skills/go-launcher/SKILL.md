---
name: go-launcher
description: "Use when implementing or modifying the static Go launcher stub, trailer parser, locking layer, or confined tar extractor under src/go/launcher."
---

# Go Launcher

<!-- truth: start -->
Go 1.24+ standard library only (`CGO_ENABLED=0`, zero external modules).
All app-specific settings come from the trailer JSON config, never compile-time constants.
Keep extraction confined via `os.OpenRoot` with symlink/hardlink escape checks and `flock` serialization.
<!-- truth: end -->

## Scope

- `src/go/launcher/{go.mod,main.go,lock_unix.go,main_test.go}`

## References

- [Architecture](../../bundles/knowledge/architecture/launcher-and-trailer.md)
- [Workflow](../../bundles/knowledge/workflow.md)

## Verification

Run `go vet ./...`, `go test -race -v ./...`, and `make build-stubs` when Go 1.24+ is installed (or in GitHub Actions).
