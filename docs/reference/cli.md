# CLI Reference

Generated from `vacpack.cli._build_parser()`. Regenerate with:

```bash
uv run --no-sync python tools/docs/generate_cli_docs.py
```

## `vacpack`

```text
usage: vacpack [-h] {pack,verify,build-stub,runtime} ...

Hermetic standalone Python packager.

positional arguments:
  {pack,verify,build-stub,runtime}
    pack                Pack a staged directory into an archive and optional
                        onefile executable.
    verify              Verify a vacpack onefile executable trailer and
                        SHA-256.
    build-stub          Compile a static Go launcher stub for a target triple.
    runtime             Inspect or prune vacpack runtime caches.

options:
  -h, --help            show this help message and exit
```

## `vacpack pack`

```text
usage: vacpack pack [-h] --staging-dir STAGING_DIR --app-name APP_NAME
                    --module MODULE [--python-minor PYTHON_MINOR]
                    [--env-prefix ENV_PREFIX] [--target TARGET] [--stub STUB]
                    --archive-output ARCHIVE_OUTPUT [--output OUTPUT]
                    [--skip-glibc-check]

options:
  -h, --help            show this help message and exit
  --staging-dir STAGING_DIR
                        Directory to archive.
  --app-name APP_NAME   Application directory and default cache name.
  --module MODULE       Python module executed with -m.
  --python-minor PYTHON_MINOR
                        Bundled CPython major.minor version.
  --env-prefix ENV_PREFIX
                        Environment variable prefix (defaults to uppercased
                        app name).
  --target TARGET       Target triple (defaults to active host).
  --stub STUB           Explicit path to a prebuilt Go launcher stub.
  --archive-output ARCHIVE_OUTPUT
                        Output .tar.gz path.
  --output OUTPUT       Output onefile executable path.
  --skip-glibc-check    Skip ELF glibc symbol ceiling inspection.
```

## `vacpack verify`

```text
usage: vacpack verify [-h] [--extract-archive EXTRACT_ARCHIVE] binary

positional arguments:
  binary                Path to the onefile executable.

options:
  -h, --help            show this help message and exit
  --extract-archive EXTRACT_ARCHIVE
                        Extract embedded .tar.gz to this path.
```

## `vacpack build-stub`

```text
usage: vacpack build-stub [-h] --launcher-dir LAUNCHER_DIR --target TARGET
                          --output OUTPUT

options:
  -h, --help            show this help message and exit
  --launcher-dir LAUNCHER_DIR
                        Directory containing go.mod and main.go.
  --target TARGET       Target triple (e.g. x86_64-unknown-linux-gnu).
  --output OUTPUT       Destination path for the stub binary.
```

## `vacpack runtime`

```text
usage: vacpack runtime [-h] --app-name APP_NAME [--env-prefix ENV_PREFIX]
                       [--dry-run]
                       {status,prune}

positional arguments:
  {status,prune}

options:
  -h, --help            show this help message and exit
  --app-name APP_NAME   Application name owning the cache.
  --env-prefix ENV_PREFIX
                        Optional environment prefix override.
  --dry-run             Preview prune deletions without removing files.
```
