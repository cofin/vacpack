# Installation

`vacpack` requires Python 3.11 or newer and declares zero runtime dependencies.

## Using `uv`

```bash
uv add vacpack
```

## Using `pip`

```bash
pip install vacpack
```

## Building Go Stubs from Source

Release wheels embed prebuilt static Go stubs for `linux/amd64` and `linux/arm64`. When developing from source, install Go 1.24+ and run:

```bash
make build-stubs
```
