# CLI Reference

Generated from `vacpack.cli._build_parser()`. Regenerate with:

```bash
uv run --no-sync python tools/docs/generate_cli_docs.py
```

## `vacpack`

```text
usage: vacpack [-h] {pack,verify,sign,runtime} ...

Build standalone Python executables and relocatable archives.

positional arguments:
  {pack,verify,sign,runtime}
    pack                Build a standalone executable, relocatable archive, or staged directory
                        from a project or runtime.
    verify              Verify a standalone executable's integrity and metadata, or extract its
                        archive.
    sign                Sign a standalone executable or release artifact.
    runtime             Inspect or prune extracted runtime caches.

options:
  -h, --help            show this help message and exit
```

## `vacpack pack`

```text
usage: vacpack pack [-h] [--config CONFIG] [--staging-dir STAGING_DIR] [--project PROJECT]
                    [--wheel WHEEL] [--package PACKAGE] [--requirements REQUIREMENTS]
                    [--app-name APP_NAME] [--module MODULE] [--python PYTHON_VERSION]
                    [--python-dist PYTHON_DIST] [--python-url PYTHON_URL]
                    [--python-sha256 PYTHON_SHA256] [--env-prefix ENV_PREFIX] [--target TARGET]
                    [--platform UV_PLATFORM] [--max-glibc MAX_GLIBC] [--launcher LAUNCHER]
                    [--dir-output DIR_OUTPUT] [--archive-output ARCHIVE_OUTPUT] [--output OUTPUT]
                    [--tauri-sidecar] [--assets-cmd ASSETS_CMD] [--assets-mount ASSETS_MOUNT]
                    [--runtime RUNTIME] [--runtime-dist RUNTIME_DIST] [--find-links FIND_LINKS]
                    [--offline] [--no-index] [--require-hashes]
                    [--compile-bytecode {none,checked-hash,unchecked-hash}] [--skip-compat-check]

options:
  -h, --help            show this help message and exit
  --config CONFIG       Path to pyproject.toml or project directory.
  --staging-dir STAGING_DIR
                        Pre-staged runtime directory to bundle.
  --project PROJECT     Python project directory to build and stage.
  --wheel WHEEL         Prebuilt wheel to install into the bundle.
  --package PACKAGE     PyPI package specification to install via uv (repeatable).
  --requirements REQUIREMENTS
                        Requirements file to install via uv.
  --app-name APP_NAME   Application name for outputs and runtime cache.
  --module MODULE       Python module executed via -m at startup.
  --python, --python-minor PYTHON_VERSION
                        Bundled CPython version (for example 3.13 or 3.14t).
  --python-dist PYTHON_DIST
                        Local Python distribution directory or archive.
  --python-url PYTHON_URL
                        Custom HTTPS URL for a Python distribution archive.
  --python-sha256 PYTHON_SHA256
                        Expected SHA-256 for --python-dist or --python-url.
  --env-prefix ENV_PREFIX
                        Environment variable prefix.
  --target TARGET       Target triple or alias (defaults to active host).
  --platform UV_PLATFORM
                        Override uv wheel platform tag.
  --max-glibc MAX_GLIBC
                        Override Linux glibc ceiling (for example 2.34).
  --launcher LAUNCHER   Custom prebuilt native launcher binary.
  --dir-output DIR_OUTPUT
                        Write the staged runtime directory here.
  --archive-output ARCHIVE_OUTPUT
                        Output .tar.gz archive path.
  --output, --onefile OUTPUT
                        Output standalone executable path.
  --tauri-sidecar       Format default standalone filename as a Tauri externalBin.
  --assets-cmd ASSETS_CMD
                        Frontend asset build command (repeatable).
  --assets-mount ASSETS_MOUNT
                        Static asset mount in SRC:DEST form (repeatable).
  --runtime RUNTIME     Companion runtime to bundle (for example bun or node).
  --runtime-dist RUNTIME_DIST
                        Local companion runtime in NAME=PATH form (repeatable).
  --find-links FIND_LINKS
                        Local wheelhouse directory (repeatable).
  --offline             Pass --offline to uv when installing wheels.
  --no-index            Disable PyPI index lookups in uv.
  --require-hashes      Require hashes for requirements installs.
  --compile-bytecode {none,checked-hash,unchecked-hash}
                        Optional .pyc precompilation mode.
  --skip-compat-check, --skip-glibc-check
                        Skip binary architecture and ABI compatibility checks.
```

## `vacpack verify`

```text
usage: vacpack verify [-h] [--extract-archive EXTRACT_ARCHIVE] [--check-signature] [--json] binary

positional arguments:
  binary                Path to the standalone executable.

options:
  -h, --help            show this help message and exit
  --extract-archive EXTRACT_ARCHIVE
                        Write the embedded .tar.gz archive to this path.
  --check-signature     Also verify the native or detached signature.
  --json                Emit machine-readable JSON output.
```

## `vacpack sign`

```text
usage: vacpack sign [-h] [--target TARGET] [--mode {auto,adhoc,sign,none}] [--identity IDENTITY]
                    [--tool TOOL] [--entitlements ENTITLEMENTS] [--notarize]
                    [--notary-profile NOTARY_PROFILE] [--timestamp-url TIMESTAMP_URL]
                    artifact

positional arguments:
  artifact              Path to the executable or archive to sign.

options:
  -h, --help            show this help message and exit
  --target TARGET       Target triple or alias (defaults to active host).
  --mode {auto,adhoc,sign,none}
                        Signing mode.
  --identity IDENTITY   Signing identity, certificate name, or key path.
  --tool TOOL           Explicit signing tool (codesign, signtool, osslsigncode, cosign, gpg).
  --entitlements ENTITLEMENTS
                        macOS entitlements plist path.
  --notarize            Submit macOS binary to xcrun notarytool.
  --notary-profile NOTARY_PROFILE
                        Keychain profile name for notarytool.
  --timestamp-url TIMESTAMP_URL
                        RFC 3161 timestamp server URL.
```

## `vacpack runtime`

```text
usage: vacpack runtime [-h] --app-name APP_NAME [--env-prefix ENV_PREFIX] [--dry-run]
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
