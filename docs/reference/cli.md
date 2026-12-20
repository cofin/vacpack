# CLI Reference

Generated from `vacpack.cli._build_parser()`. Regenerate with:

```bash
uv run --no-sync python tools/docs/generate_cli_docs.py
```

## `vacpack`

```text
usage: vacpack [-h] {pack,verify,runtime} ...

Build standalone Python executables and relocatable archives.

positional arguments:
  {pack,verify,runtime}
    pack                Bundle a staged Python runtime into a relocatable
                        archive and optional standalone executable.
    verify              Verify a standalone executable's integrity and
                        metadata, or extract its archive.
    runtime             Inspect or prune extracted runtime caches.

options:
  -h, --help            show this help message and exit
```

## `vacpack pack`

```text
usage: vacpack pack [-h] --staging-dir STAGING_DIR --app-name APP_NAME
                    --module MODULE [--python-minor PYTHON_MINOR]
                    [--env-prefix ENV_PREFIX] [--target TARGET]
                    [--launcher LAUNCHER] --archive-output ARCHIVE_OUTPUT
                    [--output OUTPUT] [--skip-glibc-check]

options:
  -h, --help            show this help message and exit
  --staging-dir STAGING_DIR
                        Staged Python runtime directory to bundle.
  --app-name APP_NAME   Application name used for the archive root and runtime
                        cache.
  --module MODULE       Python module executed via -m at startup.
  --python-minor PYTHON_MINOR
                        Bundled CPython major.minor version.
  --env-prefix ENV_PREFIX
                        Environment variable prefix (defaults to uppercased
                        app name).
  --target TARGET       Target platform triple (defaults to active host).
  --launcher LAUNCHER   Path to a custom prebuilt native launcher binary.
  --archive-output ARCHIVE_OUTPUT
                        Output .tar.gz archive path.
  --output OUTPUT       Output standalone executable path.
  --skip-glibc-check    Skip ELF glibc compatibility check.
```

## `vacpack verify`

```text
usage: vacpack verify [-h] [--extract-archive EXTRACT_ARCHIVE] binary

positional arguments:
  binary                Path to the standalone executable.

options:
  -h, --help            show this help message and exit
  --extract-archive EXTRACT_ARCHIVE
                        Write the embedded .tar.gz archive to this path.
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
  --app-name APP_NAME   Application name owning the runtime cache.
  --env-prefix ENV_PREFIX
                        Override the environment variable prefix.
  --dry-run             Preview cache deletions without removing files.
```
