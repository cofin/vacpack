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
    Hermetic standalone Python executables and relocatable archives for Linux, macOS, and Windows.
  </p>
</div>

`vacpack` stages a pinned or local Python distribution, locked `uv` dependencies, static frontend assets, and optional companion runtimes (`bun` or `node`) into a deterministic `.tar.gz` archive and single-file executable.

## Key Capabilities

- **Cross-platform targets**: Supports Linux (`x86_64`/`aarch64` gnu and musl), macOS (`x86_64`/`aarch64`), and Windows (`x86_64`/`aarch64`) with zero runtime dependencies (`Python 3.9–3.15`).
- **Layered Python API & Hatch extension**: Configure via `[tool.vacpack]`, extend via `VacpackPlugin` (`vacpack.plugins` entry points), or build with `hatch build -t onefile`.
- **Native containers & signing**: Embeds macOS payloads in Mach-O `__VACPACK`/`__payload` with ad-hoc or Developer ID signing, preserves Windows Authenticode signatures, and supports Linux `cosign`/`gpg` signing.
- **Pure-Python compatibility checks**: Verifies ELF arch/glibc/musl, Mach-O arch/min-macOS/dylib relocatability, and Windows PE machine types before bundling.
- **OS-standard runtime cache**: Extracts once per digest into `$XDG_CACHE_HOME`/`~/.cache`, `~/Library/Caches`, or `%LOCALAPPDATA%` with `<PREFIX>_RUNTIME_HOME` override.

## Next Steps

- [Getting Started](getting-started/index.md) — Install `vacpack` and pack your first bundle.
- [Custom Python & Build Provenance](usage/custom-python-and-provenance.md) — Build your own CPython runtime and launcher from source for full build provenance.
- [Binary Layout](architecture/binary-layout.md) — Understand the `VACPCK01` trailer and native container layout.
- [Prior Art & Inspiration](architecture/prior-art.md) — See how `vacpack` builds on PyApp, Nuitka, PyInstaller, and `uv`.
- [API & CLI Reference](reference/index.md) — Explore every public Python API and CLI subcommand.
