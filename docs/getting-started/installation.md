# Installation

`vacpack` supports Python 3.9 to 3.15 and declares zero required runtime dependencies (`dependencies = []`). Install it as a development dependency unless your application imports `vacpack` at runtime.

=== "uv"

    ```bash
    uv add --dev vacpack
    ```

=== "pip"

    ```bash
    pip install vacpack
    ```

=== "pdm"

    ```bash
    pdm add -d vacpack
    ```

=== "poetry"

    ```bash
    poetry add --group dev vacpack
    ```

## Optional Extras

### Hatch Build Targets

Install the `hatch` extra to enable `hatch build -t onefile` and `hatch build -t vacpack`.

=== "uv"

    ```bash
    uv add "vacpack[hatch]"
    ```

=== "pip"

    ```bash
    pip install "vacpack[hatch]"
    ```

=== "pdm"

    ```bash
    pdm add "vacpack[hatch]"
    ```

=== "poetry"

    ```bash
    poetry add "vacpack[hatch]"
    ```

### TOML Parsing on Python 3.9 and 3.10

Python 3.11 and newer use stdlib `tomllib`. On Python 3.9 and 3.10, install the `toml` extra to read `pyproject.toml`.

=== "uv"

    ```bash
    uv add "vacpack[toml]"
    ```

=== "pip"

    ```bash
    pip install "vacpack[toml]"
    ```

=== "pdm"

    ```bash
    pdm add "vacpack[toml]"
    ```

=== "poetry"

    ```bash
    poetry add "vacpack[toml]"
    ```

### Zstd Compression on Python 3.10 to 3.13

Python 3.14 and newer use stdlib `compression.zstd`. On Python 3.10 to 3.13, install the `zstd` extra for `backports.zstd` support. Python 3.9 hosts, and environments without the extra, fall back to the `zstd` CLI on `PATH` or use `gzip`.

=== "uv"

    ```bash
    uv add --dev "vacpack[zstd]"
    ```

=== "pip"

    ```bash
    pip install "vacpack[zstd]"
    ```

=== "pdm"

    ```bash
    pdm add -d "vacpack[zstd]"
    ```

=== "poetry"

    ```bash
    poetry add --group dev "vacpack[zstd]"
    ```

## Prebuilt Native Launchers

PyPI publishes six platform-tagged wheels covering Linux (`x86_64` and `aarch64`, both `manylinux` and `musllinux`), macOS 13+ (`x86_64` and `arm64`), and Windows (`amd64` and `arm64`). Each platform wheel bundles only the matching host launcher and a pinned `SHA256SUMS` manifest, so native host builds work offline.

Hosts on macOS 12 or older, or on other architectures, install the `py3-none-any` fallback wheel. It contains zero compiled launchers and still includes `SHA256SUMS`. The source distribution also omits compiled launchers and includes the Go source under `src/go/launcher/`.

When you target another platform, `vacpack` downloads that launcher from the matching GitHub Release and verifies both the `.gz` download and the uncompressed binary against `SHA256SUMS`. Set `VACPACK_LAUNCHER_URL` to the full version path of an internal mirror, such as `https://mirror.example.com/vacpack/v0.2.0` or `file:///srv/vacpack/v0.2.0`. Downloads prefer the `.gz` archive and fall back to the raw launcher binary only when the `.gz` file returns HTTP 404 or is missing on disk.

Inspect launchers or download files ahead of offline cross-target builds:

```bash
vacpack download --status
vacpack download --launchers --target macos-arm64
vacpack download --launchers --all
vacpack download --target windows-x64 --cache-dir ./cache
```

When developing from source, build all six launchers, their `.gz` copies, and `SHA256SUMS`:

```bash
make build-launchers
```
