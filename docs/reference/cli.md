# CLI Reference

Generated from `CliApp.build_parser()`. Regenerate with:

```bash
uv run --no-sync python tools/docs/generate_cli_docs.py
```

## `vacpack`

```text
usage: vacpack [-h] {pack,verify,sign,runtime,launcher} ...

Build standalone Python executables and relocatable archives.

positional arguments:
  {pack,verify,sign,runtime,launcher}
    pack                Build a standalone executable, relocatable archive, or unpacked directory
                        from a project or package.
    verify              Verify a standalone executable's integrity and metadata, or extract its
                        archive.
    sign                Sign a standalone executable or release artifact.
    runtime             Inspect or prune extracted runtime caches.
    launcher            Inspect or pre-fetch pinned native launcher binaries.

options:
  -h, --help            show this help message and exit
```

## `vacpack pack`

```text
usage: vacpack pack [-h] [--config CONFIG] [--project PROJECT] [--package PACKAGE] [--wheel WHEEL]
                    [--requirements REQUIREMENTS] [--name NAME] [--entry-point ENTRY_POINT]
                    [--module MODULE] [--script SCRIPT] [--command COMMAND] [--target TARGET]
                    [--python PYTHON_VERSION] [--output OUTPUT] [--archive ARCHIVE]
                    [--directory DIRECTORY] [--compression {gzip,zstd}]
                    [--compression-level LEVEL] [--prune-python {none,standard,minimal}]
                    [--tauri-sidecar] [--offline] [--wheels-dir DIR] [--no-pypi]
                    [--require-hashes] [--assets-cmd ASSETS_CMD] [--assets-mount ASSETS_MOUNT]
                    [--runtime RUNTIME] [--runtime-path RUNTIME_PATH]
                    [--python-build PYTHON_BUILD] [--python-url PYTHON_URL]
                    [--python-sha256 PYTHON_SHA256] [--custom-launcher CUSTOM_LAUNCHER]
                    [--bundle-dir BUNDLE_DIR] [--wheel-platform WHEEL_PLATFORM]
                    [--max-glibc MAX_GLIBC]
                    [--compile-bytecode {none,checked-hash,unchecked-hash}]
                    [--env-prefix ENV_PREFIX] [--skip-compat-check]

options:
  -h, --help            show this help message and exit

Project & Inputs:
  --config CONFIG       Path to pyproject.toml or project directory.
  --project PROJECT     Local Python project directory to build and bundle.
  --package PACKAGE     PyPI package specification to install via uv (repeatable).
  --wheel WHEEL         Prebuilt .whl file to install into the bundle.
  --requirements REQUIREMENTS
                        Requirements file to install via uv.
  --name NAME           Application name (defaults to project or package name).
  --entry-point ENTRY_POINT
                        Callable entry point in module:func form (auto-inferred from
                        [project.scripts]).
  --module MODULE       Python module executed via python -m at startup.
  --script SCRIPT       Relative Python script inside the bundle to run.
  --command COMMAND     Relative executable inside the bundle to run directly.

Target & Outputs:
  --target TARGET       Target OS/arch alias or triple (defaults to active host).
  --python PYTHON_VERSION
                        Bundled CPython version (for example 3.13 or 3.14t).
  --output OUTPUT       Output standalone executable path.
  --archive ARCHIVE     Output relocatable .tar.gz or .tar.zst archive path.
  --directory DIRECTORY
                        Output unpacked runtime directory path.
  --compression {gzip,zstd}
                        Archive compression format (default: gzip, or zstd for .tar.zst and .tzst
                        archives).
  --compression-level LEVEL
                        Archive compression level (1-9 for gzip, 1-19 for zstd).
  --prune-python {none,standard,minimal}
                        Trim unused files from staged CPython builds (default: standard).
  --tauri-sidecar       Format default output filename as a Tauri externalBin.

Offline & Verification:
  --offline             Disable network downloads and pass --offline to uv.
  --wheels-dir DIR      Local directory of .whl files (repeatable; auto-disables PyPI when paired
                        with --offline).
  --no-pypi             Ignore PyPI and resolve wheels only from --wheels-dir.
  --require-hashes      Require SHA-256 hashes for --requirements installs.

Assets & Companion Runtimes:
  --assets-cmd ASSETS_CMD
                        Frontend asset build command (repeatable).
  --assets-mount ASSETS_MOUNT
                        Static asset mount in SRC:DEST form (repeatable).
  --runtime RUNTIME     Companion runtime to bundle (for example bun or node).
  --runtime-path RUNTIME_PATH
                        Local companion runtime in NAME=PATH form (repeatable).

Advanced / Custom Provenance:
  --python-build PYTHON_BUILD
                        Local custom Python build directory or archive.
  --python-url PYTHON_URL
                        Custom HTTPS URL for a Python build archive.
  --python-sha256 PYTHON_SHA256
                        Expected SHA-256 for --python-build or --python-url.
  --custom-launcher CUSTOM_LAUNCHER
                        Advanced: override vacpack's built-in executable wrapper (only for source-
                        verified builds).
  --bundle-dir BUNDLE_DIR
                        Pre-assembled runtime directory to seal.
  --wheel-platform WHEEL_PLATFORM
                        Override uv wheel platform tag.
  --max-glibc MAX_GLIBC
                        Override Linux glibc ceiling (for example 2.34).
  --compile-bytecode {none,checked-hash,unchecked-hash}
                        Optional .pyc precompilation mode.
  --env-prefix ENV_PREFIX
                        Prefix for runtime env vars like MYAPP_RUNTIME_HOME.
  --skip-compat-check   Skip binary architecture and ABI compatibility checks (emits a warning).
```

## `vacpack verify`

```text
usage: vacpack verify [-h] [--extract-archive EXTRACT_ARCHIVE] [--check-signature] [--key KEY]
                      [--certificate-identity CERTIFICATE_IDENTITY]
                      [--certificate-oidc-issuer CERTIFICATE_OIDC_ISSUER] [--json]
                      binary

positional arguments:
  binary                Path to the standalone executable.

options:
  -h, --help            show this help message and exit
  --extract-archive EXTRACT_ARCHIVE
                        Write the embedded .tar.gz or .tar.zst archive to this path.
  --check-signature     Also verify the native or detached signature.
  --key KEY             Public key path or URI for detached cosign .sig verification (requires
                        --check-signature).
  --certificate-identity CERTIFICATE_IDENTITY
                        Expected certificate identity for keyless cosign checks (requires --check-
                        signature).
  --certificate-oidc-issuer CERTIFICATE_OIDC_ISSUER
                        Expected OIDC issuer for keyless cosign verification (requires --check-
                        signature).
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
usage: vacpack runtime [-h] --name NAME [--env-prefix ENV_PREFIX] [--dry-run] {status,prune}

positional arguments:
  {status,prune}

options:
  -h, --help            show this help message and exit
  --name NAME           Application name owning the runtime cache.
  --env-prefix ENV_PREFIX
                        Override the environment variable prefix.
  --dry-run             Preview cache deletions without removing files.
```

## `vacpack launcher`

```text
usage: vacpack launcher [-h] [--target TARGET] [--all] [--cache-dir CACHE_DIR] [--offline]
                        {status,fetch}

positional arguments:
  {status,fetch}

options:
  -h, --help            show this help message and exit
  --target TARGET       Target OS/arch alias or triple to fetch (repeatable; defaults to active
                        host).
  --all                 Fetch all 6 supported native launchers.
  --cache-dir CACHE_DIR
                        Override the launcher download cache directory.
  --offline             Verify bundled or cached launchers without downloading.
```
