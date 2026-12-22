# Vendored `internal/zstd`

The eight `.go` files in this directory are a verbatim copy of `src/internal/zstd` from Go `go1.27.4` under the BSD-3-Clause license (see `LICENSE`).

They are kept without modifications so the launcher builds with zero external modules. Remove this directory once the Go standard library provides `compress/zstd`.
