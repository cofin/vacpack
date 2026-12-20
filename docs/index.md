---
title: vacpack
---

<h1 id="vacpack" class="vacpack-sr-only">vacpack</h1>

<div class="vacpack-hero">
  <div class="vacpack-hero-lockup">
    <img class="vacpack-hero-logo" src="assets/logo.svg" alt="vacpack Logo" width="68" height="68" />
    <div class="vacpack-hero-divider" aria-hidden="true"></div>
    <span class="vacpack-brand-text">VACPACK</span>
  </div>
  <p class="vacpack-hero-lead">
    Hermetic standalone Python executables and relocatable archives.
  </p>
</div>

`vacpack` bundles a staged Python runtime, locked dependencies, and application code into one reproducible `.tar.gz` archive and optionally seals that exact payload into a single-file executable.

## Key Capabilities

- **One payload, two formats**: Ship the same deterministic `.tar.gz` both as a relocatable archive and embedded inside a single-file executable.
- **Self-describing `VACPCK01` trailer**: Embeds compact JSON launch configuration (`app_name`, `python_module`, `env_prefix`, `python_minor`) alongside a raw 32-byte SHA-256 digest.
- **Pure-Python ELF64 GLIBC verification**: Enforces `manylinux_2_28` (`GLIBC <= 2.28`) ceilings before packaging with zero external dependencies.
- **Content-addressed runtime cache**: Extracts once into `<PREFIX>_RUNTIME_HOME/<sha256>` with exclusive locking, confined extraction, and `.complete` atomic swap.

## Next Steps

- [Getting Started](getting-started/index.md) — Install `vacpack` and pack your first bundle.
- [Binary Layout](architecture/binary-layout.md) — Understand the `VACPCK01` trailer wire format.
- [API & CLI Reference](reference/index.md) — Explore every public Python API and CLI subcommand.
