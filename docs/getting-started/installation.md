# Installation

`vacpack` supports **Python 3.9–3.15** and declares zero required runtime dependencies (`dependencies = []`).

## Using `uv`

```bash
uv add vacpack
```

## Using `pip`

```bash
pip install vacpack
```

## Optional Extras

- **Hatch build targets (`hatch build -t onefile` / `hatch build -t vacpack`)**:

```bash
pip install "vacpack[hatch]"
```

- **Reading `pyproject.toml` on Python 3.9–3.10** (Python 3.11+ uses stdlib `tomllib`):

```bash
pip install "vacpack[toml]"
```

## Prebuilt Native Launchers

Release wheels bundle prebuilt native launchers for Linux (`amd64`/`arm64`), macOS (`amd64`/`arm64`), and Windows (`amd64`/`arm64`). When developing from source, build all six launchers with:

```bash
make build-launchers
```
