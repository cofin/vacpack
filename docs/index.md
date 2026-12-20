# vacpack

**Hermetic standalone Python executables and relocatable archives.**

`vacpack` pairs a zero-dependency Python packager (`src/py/vacpack/`) with a single reusable static Go launcher stub (`CGO_ENABLED=0`) so one stub binary per OS/architecture can launch any Python application without recompiling Go at package time.

## Key Capabilities

- **One payload, two formats**: Ship the same deterministic `.tar.gz` both as a relocatable archive and embedded inside a single-file binary.
- **Self-describing `VACPCK01` trailer**: Embeds compact JSON launch configuration (`app_name`, `python_module`, `env_prefix`, `python_minor`) alongside a raw 32-byte SHA-256 digest.
- **Pure-Python ELF64 GLIBC verification**: Enforces `manylinux_2_28` (`GLIBC <= 2.28`) ceilings before packaging with zero external dependencies.
- **Content-addressed runtime cache**: Extracts once into `<PREFIX>_RUNTIME_HOME/<sha256>` with `flock` locking, confined tar extraction, and `.complete` atomic swap.

## Next Steps

- [Getting Started](getting-started/index.md) — Install `vacpack` and pack your first bundle.
- [Binary Layout](architecture/binary-layout.md) — Understand the `VACPCK01` trailer wire format.
- [API & CLI Reference](reference/index.md) — Explore every public Python API and CLI subcommand.
