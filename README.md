<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-inline-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/banner-inline-light.svg">
    <img alt="vacpack" src="docs/assets/banner-inline-light.svg" width="440">
  </picture>
  <p><strong>Seal any Python app into one standalone executable for Linux, macOS, and Windows.</strong></p>
  <p>
    <a href="https://cofin.github.io/vacpack/">Documentation</a> ·
    <a href="https://cofin.github.io/vacpack/getting-started/quickstart/">Quickstart</a> ·
    <a href="https://cofin.github.io/vacpack/getting-started/cli/">CLI</a> ·
    <a href="https://cofin.github.io/vacpack/reference/">API Reference</a>
  </p>
</div>

Ship Python apps without worrying what Python is installed in any environment. `vacpack` bundles a pinned Python runtime, locked dependencies, and static assets into a single signed executable or deterministic archive—with zero runtime dependencies.

## Pack

Pack any local project or PyPI package straight from the CLI with `uvx`:

```bash
# Pack any local Python app (no PyPI publishing required)
uvx vacpack pack --project . --output dist/myapp

# Or try it immediately with any package
uvx vacpack pack --package pyfiglet --output ./pyfiglet
./pyfiglet -f ansi_shadow -c blue "vacpack"
```

<p align="center">
  <img alt="Packing and running a standalone pyfiglet executable with vacpack" src="docs/assets/demos/pack-demo.gif" width="840">
</p>

Prefer declarative `[tool.vacpack]` config, Hatch, or Python directly? Use `hatch build -t onefile`, `vacpack.pack()`, or see [Installation](https://cofin.github.io/vacpack/getting-started/installation/) and [Configuration & Plugins](https://cofin.github.io/vacpack/usage/configuration-and-plugins/).

## Built to ship

- **Cross-platform out of the box** — 8 targets spanning Linux (`x86_64`/`aarch64`, glibc & musl), macOS (`x86_64`/`aarch64`), and Windows (`x86_64`/`aarch64`), with pure-Python compatibility checks.
- **Signed native binaries** — Ad-hoc and Developer ID Mach-O signing for Apple Silicon, Authenticode-safe Windows executables, and detached Linux signatures.
- **Drop-in project integration** — Build hooks for static assets, `VacpackPlugin` entry points, Hatch build targets, and Tauri sidecar naming.
- **Fast, isolated runs** — Self-verifying SHA-256 extraction cached once per build in the OS cache directory with a scrubbed environment.

[Documentation](https://cofin.github.io/vacpack/) · [Signing](https://cofin.github.io/vacpack/usage/signing/) · [Prior Art](https://cofin.github.io/vacpack/architecture/prior-art/) · [License](LICENSE)
