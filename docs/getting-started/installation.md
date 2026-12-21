# Installation

`vacpack` supports Python 3.9 to 3.15 and declares zero required runtime dependencies (`dependencies = []`).

=== "uv"

    ```bash
    uv add vacpack
    ```

=== "pip"

    ```bash
    pip install vacpack
    ```

=== "pdm"

    ```bash
    pdm add vacpack
    ```

=== "poetry"

    ```bash
    poetry add vacpack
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

## Prebuilt Native Launchers

Release wheels include prebuilt native launchers for Linux (`amd64`/`arm64`), macOS (`amd64`/`arm64`), and Windows (`amd64`/`arm64`). When developing from source, build all six launchers:

```bash
make build-launchers
```
