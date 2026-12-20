# Installation

`vacpack` supports **Python 3.9–3.15** and declares zero runtime dependencies, allowing legacy systems (such as RHEL 8/9, Rocky 9, or Debian 11) to `pip install vacpack` and package modern standalone Linux runtimes. Contributor linting and documentation tooling require Python 3.11+.

## Using `uv`

```bash
uv add vacpack
```

## Using `pip`

```bash
pip install vacpack
```

## Building Native Launchers from Source

Release wheels embed prebuilt static native launchers for `linux/amd64` and `linux/arm64`. When developing from source, install Go 1.24+ and run:

```bash
make build-launchers
```
