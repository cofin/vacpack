# CLI Overview

Invoke the CLI via the installed `vacpack` console script or as a module:

```bash
vacpack --help
python -m vacpack --help
```

## Core Commands

- `vacpack pack`: Stage a Python distribution (pinned `python-build-standalone` or local `--python-dist`), dependencies, assets, and optional `bun`/`node` companion runtimes into a relocatable `.tar.gz` archive, directory, and/or standalone executable. Reads `[tool.vacpack]` when `--config` is passed.
- `vacpack verify`: Verify a standalone executable's `VACPCK01` trailer and SHA-256 digest, check its native or detached signature (`--check-signature`), or extract its embedded `.tar.gz` archive.
- `vacpack sign`: Sign a standalone executable or archive using macOS `codesign` (with optional notarization), Windows `signtool`/`osslsigncode`, or Linux `cosign`/`gpg`.
- `vacpack runtime status` / `vacpack runtime prune`: Inspect or clean extracted content-addressed runtime caches.

See the generated [CLI Reference](../reference/cli.md) for every flag and option.
