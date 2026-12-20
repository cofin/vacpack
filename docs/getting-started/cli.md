# CLI Overview

Invoke the CLI via the installed `vacpack` console script or as a module:

```bash
vacpack --help
python -m vacpack --help
```

## Core Commands

- `vacpack pack`: Bundle a staged Python runtime directory into a relocatable `.tar.gz` archive and optional standalone executable.
- `vacpack verify`: Verify a standalone executable's `VACPCK01` trailer and SHA-256 digest, or extract its embedded `.tar.gz` archive.
- `vacpack runtime status` / `vacpack runtime prune`: Inspect or clean extracted content-addressed runtime caches.

See the generated [CLI Reference](../reference/cli.md) for every flag and option.
