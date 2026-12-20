<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-inline-dark.svg">
    <img alt="vacpack" src="docs/assets/banner-inline-light.svg" width="440">
  </picture>
  <p><strong>Hermetic standalone Python executables and relocatable archives.</strong></p>
</div>

`vacpack` bundles a staged Python runtime, dependencies, and application into one reproducible `.tar.gz` archive and optionally seals that exact payload into a single-file executable.

## Install

```bash
uv add vacpack
```

Or with `pip`:

```bash
pip install vacpack
```

## Pack an app

```bash
vacpack pack \
  --staging-dir dist/staging \
  --app-name myapp \
  --module myapp.cli \
  --archive-output dist/myapp.tar.gz \
  --output dist/myapp
```

Verify an assembled executable or inspect its metadata:

```bash
vacpack verify dist/myapp
```

## How it works

- **Deterministic `.tar.gz` archive**: Packs a staged Python runtime with normalized metadata and verifies ELF `GLIBC` ceilings before bundling.
- **Self-verifying single-file executable**: Appends the archive, launch config JSON, and a 48-byte `VACPCK01` SHA-256 trailer to a prebuilt native launcher.
- **Content-addressed runtime cache**: Extracts once per digest into `<PREFIX>_RUNTIME_HOME/<sha256>` and manages old entries with `vacpack runtime status` and `vacpack runtime prune`.

[Documentation](https://calderous.github.io/vacpack/) · [Quickstart](https://calderous.github.io/vacpack/getting-started/quickstart/) · [CLI](https://calderous.github.io/vacpack/getting-started/cli/) · [License](LICENSE)
