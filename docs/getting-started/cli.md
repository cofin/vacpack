# CLI Overview

Invoke the CLI via the installed `vacpack` console script or as a module:

```bash
vacpack --help
python -m vacpack --help
```

## Core Commands

- `vacpack pack`: Bundle a local Python project (`--project .` or zero-arg inside a repo with `pyproject.toml`), PyPI package (`--package`), or wheel alongside a pinned or custom (`--python-build`) Python runtime, static assets, and optional companion runtimes into a standalone executable, `.tar.gz` archive, or unpacked directory.
- `vacpack verify`: Verify a standalone executable's `VACPCK01` trailer and SHA-256 digest, check its native or detached signature (`--check-signature`), emit JSON (`--json`), or extract its embedded `.tar.gz` archive.
- `vacpack sign`: Sign a standalone executable or archive using macOS `codesign` (with optional notarization), Windows `signtool`/`osslsigncode`, or Linux `cosign`/`gpg`.
- `vacpack runtime status` / `vacpack runtime prune`: Inspect or clean extracted content-addressed runtime caches.

See the generated [CLI Reference](../reference/cli.md) for every flag and option.
