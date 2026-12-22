# CLI Overview

Run the CLI with the `vacpack` console script or as a Python module:

```bash
vacpack --help
python -m vacpack --help
```

## Core Commands

- `vacpack pack`: Bundle a local project (`--project .` or zero-arg inside a repo with `pyproject.toml`), PyPI package (`--package`), or wheel with a pinned or custom (`--python-build`) Python runtime. Optionally include static assets and companion runtimes. Output can be a standalone executable, a `.tar.gz` or `.tar.zst` archive, or an unpacked directory.
- `vacpack verify`: Verify a standalone executable's `VACPCK01` trailer and SHA-256 digest, emit JSON (`--json`), or extract its embedded `.tar.gz` or `.tar.zst` archive. Pass `--check-signature` to check native or detached signatures and exit non-zero when unsigned or unverified.
- `vacpack sign`: Sign a standalone executable or archive using macOS `codesign` (with optional notarization), Windows `signtool` or `osslsigncode`, or Linux `cosign` or `gpg`.
- `vacpack runtime status` and `vacpack runtime prune`: Inspect or clean extracted content-addressed runtime caches.
- `vacpack launcher status` and `vacpack launcher fetch`: Inspect bundled, cached, or missing native launchers, or pre-fetch pinned launchers for offline cross-target builds.

See the generated [CLI Reference](../reference/cli.md) for every flag and option.
