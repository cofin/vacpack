# CLI Overview

Invoke the CLI via the installed `vacpack` console script or as a module:

```bash
vacpack --help
python -m vacpack --help
```

## Core Commands

- `vacpack pack`: Archive a staged runtime directory and optionally assemble a onefile executable.
- `vacpack verify`: Validate a onefile executable's `VACPCK01` trailer and SHA-256 digest, or extract its embedded `.tar.gz`.
- `vacpack build-stub`: Cross-compile a static `CGO_ENABLED=0` Go launcher stub.
- `vacpack runtime status` / `vacpack runtime prune`: Inspect or prune content-addressed runtime caches.

See the generated [CLI Reference](../reference/cli.md) for every flag and option.
