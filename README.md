# vacpack

Hermetic standalone Python executables and relocatable archives.

## Design

A single zero-dependency Python packaging pipeline produces two artifacts from the same bytes:

1. A **relocatable `.tar.gz` archive** containing a pinned CPython runtime (`python-build-standalone`), locked dependencies, application wheel, and a POSIX shim.
2. A **single-file executable** created by appending that exact `.tar.gz`, a compact JSON launch configuration, and a 48-byte `VACPCK01` trailer to a prebuilt static Go stub (`CGO_ENABLED=0`).

Because launch configuration lives in the trailer rather than compile-time constants, one prebuilt Go stub per OS/architecture works for any Python application without recompiling Go at package time.

## Binary Layout

```text
+-----------------------------------+
| Go launcher stub (static ELF)     |
+-----------------------------------+
| payload: <app>-<target>.tar.gz    |  byte-identical to the standalone archive
+-----------------------------------+
| launch config JSON (UTF-8)        |  app_name, module, env_prefix, python_minor, ...
+-----------------------------------+
| config_size (uint32 LE, 4 bytes)  |
+-----------------------------------+
| trailer (48 bytes)                |
|   magic        "VACPCK01"   8 B   |  EOF - 48
|   payload_size uint64 LE    8 B   |  EOF - 40
|   sha256       raw digest  32 B   |  EOF - 32
+-----------------------------------+
```

Do not run `strip` or `objcopy` on assembled onefile binaries; those tools remove trailing bytes after ELF sections. Strip the Go stub beforehand with `-ldflags="-s -w"`.

## Repository Layout

```text
src/
├── go/launcher/        # Reusable static Go launcher (stdlib only, Go 1.24+)
└── py/
    ├── vacpack/        # Zero-dependency Python packer, trailer framing, ELF glibc checker, cache CLI
    └── tests/          # unit/ and integration/ test suites
tools/
├── docs/               # Docstring, CLI reference, llms.txt, and built-site artifact verifiers
├── hooks/              # Local prek hooks (no_future_annotations)
└── scripts/            # Rodete env setup, wheel verification, and offline release smoke test
docs/                   # Zensical documentation site
.github/
├── actions/setup-go/   # SHA-256-pinned Go installer action
└── workflows/          # Hardened CI, docs, PR title, and release workflows
```

## Development

```bash
make install       # Sync virtualenv via uv (all dependency groups)
make lint          # Ruff ALL + format check + zuban + slotscheck + codespell + go vet
make type-check    # Strict zuban typechecking
make test          # Pytest (unit + integration) + go test
make docs          # Build and verify Zensical documentation site
make build-stubs   # Cross-compile static Go stubs for linux/amd64 and linux/arm64
make build-wheel   # Build Python wheel and sdist into dist/
make verify-wheels # Verify wheel metadata, py.typed, and absence of leaks
make check         # Full lint + test suite
```

## Documentation

Read the full documentation at [calderous.github.io/vacpack](https://calderous.github.io/vacpack/) or build locally with `make docs`.

## License

MIT. See [LICENSE](LICENSE).
