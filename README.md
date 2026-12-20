<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-inline-dark.svg">
    <img alt="vacpack" src="docs/assets/banner-inline-light.svg" width="440">
  </picture>
  <p><strong>Hermetic standalone Python executables and relocatable archives for Linux, macOS, and Windows.</strong></p>
</div>

`vacpack` bundles a Python runtime, locked dependencies, static assets, and optional companion runtimes (`bun` or `node`) into a reproducible `.tar.gz` archive and single-file executable.

## Install

```bash
uv add vacpack
```

Or with `pip` (add `vacpack[toml]` on Python 3.9–3.10 when reading `pyproject.toml`, or `vacpack[hatch]` for `hatch build -t onefile`):

```bash
pip install vacpack
```

## Pack an app

Configure `[tool.vacpack]` in `pyproject.toml` and run:

```bash
vacpack pack --config pyproject.toml --onefile dist/myapp
```

Or build directly via Hatch:

```bash
hatch build -t onefile
```

Or call the Python API:

```python
from vacpack import PackConfig, pack

result = pack(PackConfig.from_pyproject())
```

Verify or sign an assembled executable:

```bash
vacpack verify --check-signature dist/myapp
vacpack sign dist/myapp --mode sign --identity "Developer ID Application: Example"
```

## How it works

- **8 cross-platform targets**: Linux (`x86_64`/`aarch64`, glibc & musl), macOS (`x86_64`/`aarch64`), and Windows (`x86_64`/`aarch64`).
- **Self-verifying single-file executables**: Seals the archive, launch config JSON, and 48-byte `VACPCK01` SHA-256 trailer into native ELF, Mach-O (`__VACPACK`/`__payload`), or Authenticode-safe PE containers.
- **OS-standard runtime cache**: Extracts once per digest into the OS cache directory (`~/.cache`, `~/Library/Caches`, `%LOCALAPPDATA%`) with `vacpack runtime status` and `vacpack runtime prune`.

[Documentation](https://calderous.github.io/vacpack/) · [Quickstart](https://calderous.github.io/vacpack/getting-started/quickstart/) · [CLI](https://calderous.github.io/vacpack/getting-started/cli/) · [License](LICENSE)
