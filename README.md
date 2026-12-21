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

Ship Python apps without worrying about which Python is installed on target machines. `vacpack` bundles a pinned Python runtime, locked dependencies, and static assets into a single signed executable or reproducible archive with zero runtime dependencies.

## Pack

Pack a local project or PyPI package from the CLI with `uvx`:

```bash
# Pack a local Python app (no PyPI publishing required)
uvx vacpack pack --project . --output dist/myapp

# Or try it with any package
uvx vacpack pack --package pyfiglet --output ./pyfiglet
./pyfiglet -f ansi_shadow -c blue "vacpack"
```

<p align="center">
  <img alt="Packing and running a standalone pyfiglet executable with vacpack" src="docs/assets/demos/pack-demo.gif" width="840">
</p>

Prefer declarative `[tool.vacpack]` config, Hatch, or Python directly? Use `hatch build -t onefile`, `vacpack.pack()`, or see [Installation](https://cofin.github.io/vacpack/getting-started/installation/) and [Configuration & Plugins](https://cofin.github.io/vacpack/usage/configuration-and-plugins/).

## Built to ship

- **Cross-platform targets**: 8 targets across Linux (`x86_64`/`aarch64`, glibc and musl), macOS (`x86_64`/`aarch64`), and Windows (`x86_64`/`aarch64`), with pure-Python compatibility checks.
- **Signed native binaries**: Ad-hoc and Developer ID Mach-O signing for Apple Silicon, Authenticode-safe Windows executables, and detached Linux signatures.
- **Project integration**: Build hooks for static assets, `VacpackPlugin` entry points, Hatch build targets, and Tauri sidecar naming.
- **Fast, isolated runs**: SHA-256 verified extraction cached once per build in the OS cache directory with a scrubbed environment.

[Documentation](https://cofin.github.io/vacpack/) · [Signing](https://cofin.github.io/vacpack/usage/signing/) · [Prior Art](https://cofin.github.io/vacpack/architecture/prior-art/) · [License](LICENSE)
