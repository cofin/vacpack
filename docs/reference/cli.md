# CLI Reference

Generated from `CliApp.build_parser()`. Regenerate with:

```bash
uv run --no-sync python tools/docs/generate_cli_docs.py
```

## `vacpack`

```text
usage: vacpack [-h] {pack,download,verify,combine,sign,runtime} ...

Build standalone Python executables and relocatable archives.

positional arguments:
  {pack,download,verify,combine,sign,runtime}
    pack                Build a standalone executable, relocatable archive, or unpacked folder
                        from a project or package.
    download            Download launchers, Python, runtimes, and wheels for offline builds.
    verify              Verify a standalone executable's integrity and metadata, or extract its
                        archive.
    combine             Combine prebuilt thin macOS executables into one universal executable.
    sign                Sign a standalone executable or release artifact.
    runtime             Inspect or prune extracted runtime caches.

options:
  -h, --help            show this help message and exit
```

## `vacpack pack`

```text
usage: vacpack pack [-h] [--config CONFIG] [--project PROJECT] [--package PACKAGE] [--wheel WHEEL]
                    [--requirements REQUIREMENTS] [--lockfile PATH] [--no-lock] [--extra NAME]
                    [--all-extras] [--group NAME] [--name NAME] [--entry-point ENTRY_POINT]
                    [--module MODULE] [--script SCRIPT] [--command COMMAND] [--target TARGET]
                    [--python PYTHON_VERSION] [--output OUTPUT] [--archive ARCHIVE]
                    [--directory DIRECTORY] [--compression {gzip,zstd}]
                    [--compression-level LEVEL] [--python-size {full,standard,minimal}]
                    [--tauri-sidecar] [--offline] [--cache-dir DIR] [--wheels-dir DIR] [--no-pypi]
                    [--index-url URL] [--extra-index-url URL] [--require-hashes] [--verify-only]
                    [--assets-cmd ASSETS_CMD] [--assets-mount ASSETS_MOUNT] [--runtime RUNTIME]
                    [--runtime-path RUNTIME_PATH] [--python-build PYTHON_BUILD]
                    [--python-url PYTHON_URL] [--python-sha256 PYTHON_SHA256]
                    [--custom-launcher CUSTOM_LAUNCHER] [--wheel-platform WHEEL_PLATFORM]
                    [--max-glibc MAX_GLIBC] [--min-macos VERSION] [--installer {auto,uv,pip}]
                    [--builder {auto,uv,pip,pdm,poetry,hatch,build}] [--bundle-dir BUNDLE_DIR]
                    [--compile-bytecode {none,checked-hash,unchecked-hash}]
                    [--env-prefix ENV_PREFIX] [--sign-mode {auto,adhoc,sign,none}]
                    [--skip-compat-check]

options:
  -h, --help            show this help message and exit

Project & Inputs:
  --config CONFIG       Path to pyproject.toml or project folder.
  --project PROJECT     Local Python project folder to build and bundle.
  --package PACKAGE     Package to install, like 'myapp' or 'myapp[extra]' (repeatable).
  --wheel WHEEL         Prebuilt .whl file to install into the bundle.
  --requirements REQUIREMENTS
                        Requirements file to install.
  --lockfile PATH       Use this lockfile instead of auto-detecting.
  --no-lock             Ignore lockfiles and resolve from pyproject.toml.
  --extra NAME          Include an optional extra (repeatable).
  --all-extras          Include all optional extras.
  --group NAME          Include a dependency group (repeatable).
  --name NAME           Application name (defaults to project or package name).
  --entry-point ENTRY_POINT
                        Callable entry point in module:func form (read from project scripts when
                        omitted).
  --module MODULE       Python module run with python -m at startup.
  --script SCRIPT       Relative Python script inside the bundle to run.
  --command COMMAND     Relative executable inside the bundle to run directly.

Target & Outputs:
  --target TARGET       Target platform like linux-x64, macos-universal, or windows-x64 (defaults
                        to this machine).
  --python PYTHON_VERSION
                        Bundled Python version, like 3.13 or 3.14t.
  --output OUTPUT       Output standalone executable path.
  --archive ARCHIVE     Output relocatable .tar.gz or .tar.zst archive path.
  --directory DIRECTORY
                        Output unpacked runtime folder path.
  --compression {gzip,zstd}
                        Archive compression format (default: gzip, or zstd for .tar.zst and .tzst
                        archives).
  --compression-level LEVEL
                        Archive compression level (1-9 for gzip, 1-19 for zstd).
  --python-size {full,standard,minimal}
                        How much of Python to keep (default: standard).
  --tauri-sidecar       Format default output filename as a Tauri externalBin.

Offline & Verification:
  --offline             Use only cached or local files without network access.
  --cache-dir DIR       Folder for all downloaded files (or set VACPACK_CACHE_DIR).
  --wheels-dir DIR      Local folder of .whl files (repeatable; skips PyPI when paired with
                        --offline).
  --no-pypi             Skip PyPI and use --wheels-dir (plus the pip wheel cache for pip).
  --index-url URL       Custom package index URL.
  --extra-index-url URL
                        Extra package index URL (repeatable).
  --require-hashes      Require SHA-256 hashes for installed dependencies.
  --verify-only         Stage, validate, and check compatibility without writing output files.

Assets & Companion Runtimes:
  --assets-cmd ASSETS_CMD
                        Frontend asset build command (repeatable).
  --assets-mount ASSETS_MOUNT
                        Static asset mount in SRC:DEST form (repeatable).
  --runtime RUNTIME     Companion runtime to bundle, like bun or node.
  --runtime-path RUNTIME_PATH
                        Local companion runtime in NAME=PATH form (repeatable).

Advanced:
  --python-build PYTHON_BUILD
                        Local custom Python build folder or archive.
  --python-url PYTHON_URL
                        Custom URL for a Python build archive.
  --python-sha256 PYTHON_SHA256
                        Expected SHA-256 for --python-build or --python-url.
  --custom-launcher CUSTOM_LAUNCHER
                        Use your own launcher binary instead of the built-in one.
  --wheel-platform WHEEL_PLATFORM
                        Override the target wheel platform tag.
  --max-glibc MAX_GLIBC
                        Maximum Linux glibc version, like 2.34.
  --min-macos VERSION   Minimum macOS version to target, like 15.0.
  --installer {auto,uv,pip}
                        Choose which tool installs wheels (default: auto).
  --builder {auto,uv,pip,pdm,poetry,hatch,build}
                        Choose which tool builds your wheel (default: auto).
  --bundle-dir BUNDLE_DIR
                        Pre-assembled runtime folder to pack.
  --compile-bytecode {none,checked-hash,unchecked-hash}
                        Optional .pyc precompilation mode.
  --env-prefix ENV_PREFIX
                        Prefix for runtime env vars like MYAPP_RUNTIME_HOME.
  --sign-mode {auto,adhoc,sign,none}
                        Override the signing mode from pyproject.toml for this run.
  --skip-compat-check   Skip binary architecture and OS compatibility checks (prints a warning).
```

## `vacpack download`

```text
usage: vacpack download [-h] [--target TARGET] [--python PYTHON_VERSION] [--launchers] [--all]
                        [--status] [--config CONFIG] [--project PROJECT] [--package PACKAGE]
                        [--wheel WHEEL] [--requirements REQUIREMENTS] [--lockfile PATH]
                        [--no-lock] [--extra NAME] [--all-extras] [--group NAME] [--name NAME]
                        [--offline] [--cache-dir DIR] [--wheels-dir DIR] [--no-pypi]
                        [--index-url URL] [--extra-index-url URL] [--require-hashes]
                        [--runtime RUNTIME] [--runtime-path RUNTIME_PATH]
                        [--python-build PYTHON_BUILD] [--python-url PYTHON_URL]
                        [--python-sha256 PYTHON_SHA256] [--custom-launcher CUSTOM_LAUNCHER]
                        [--wheel-platform WHEEL_PLATFORM] [--max-glibc MAX_GLIBC]
                        [--min-macos VERSION] [--installer {auto,uv,pip}]
                        [--builder {auto,uv,pip,pdm,poetry,hatch,build}]

options:
  -h, --help            show this help message and exit

Target & Mode:
  --target TARGET       Target platform like windows-x64 or macos-universal (repeatable; defaults
                        to this machine).
  --python PYTHON_VERSION
                        Python version to download, like 3.13 or 3.14t.
  --launchers           Download only launchers without needing a project.
  --all                 Download all 6 launchers (use with --launchers).
  --status              Print JSON showing bundled, cached, or missing launchers.

Project & Inputs:
  --config CONFIG       Path to pyproject.toml or project folder.
  --project PROJECT     Local Python project folder to build and bundle.
  --package PACKAGE     Package to install, like 'myapp' or 'myapp[extra]' (repeatable).
  --wheel WHEEL         Prebuilt .whl file to install into the bundle.
  --requirements REQUIREMENTS
                        Requirements file to install.
  --lockfile PATH       Use this lockfile instead of auto-detecting.
  --no-lock             Ignore lockfiles and resolve from pyproject.toml.
  --extra NAME          Include an optional extra (repeatable).
  --all-extras          Include all optional extras.
  --group NAME          Include a dependency group (repeatable).
  --name NAME           Application name (defaults to project or package name).

Offline & Verification:
  --offline             Use only cached or local files without network access.
  --cache-dir DIR       Folder for all downloaded files (or set VACPACK_CACHE_DIR).
  --wheels-dir DIR      Local folder of .whl files (repeatable; skips PyPI when paired with
                        --offline).
  --no-pypi             Skip PyPI and use --wheels-dir (plus the pip wheel cache for pip).
  --index-url URL       Custom package index URL.
  --extra-index-url URL
                        Extra package index URL (repeatable).
  --require-hashes      Require SHA-256 hashes for installed dependencies.

Companion Runtimes:
  --runtime RUNTIME     Companion runtime to download, like bun or node.
  --runtime-path RUNTIME_PATH
                        Local companion runtime in NAME=PATH form (repeatable).

Advanced:
  --python-build PYTHON_BUILD
                        Local custom Python build folder or archive.
  --python-url PYTHON_URL
                        Custom URL for a Python build archive.
  --python-sha256 PYTHON_SHA256
                        Expected SHA-256 for --python-build or --python-url.
  --custom-launcher CUSTOM_LAUNCHER
                        Use your own launcher binary instead of the built-in one.
  --wheel-platform WHEEL_PLATFORM
                        Override the target wheel platform tag.
  --max-glibc MAX_GLIBC
                        Maximum Linux glibc version, like 2.34.
  --min-macos VERSION   Minimum macOS version to target, like 15.0.
  --installer {auto,uv,pip}
                        Choose which tool installs wheels (default: auto).
  --builder {auto,uv,pip,pdm,poetry,hatch,build}
                        Choose which tool builds your wheel (default: auto).
```

## `vacpack verify`

```text
usage: vacpack verify [-h] [--arch ARCH] [--extract-archive EXTRACT_ARCHIVE] [--check-signature]
                      [--key KEY] [--certificate-identity CERTIFICATE_IDENTITY]
                      [--certificate-oidc-issuer CERTIFICATE_OIDC_ISSUER] [--json]
                      binary

positional arguments:
  binary                Path to the standalone executable.

options:
  -h, --help            show this help message and exit
  --arch ARCH           Architecture to inspect or extract from a universal macOS executable
                        (arm64 or x86_64).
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

## `vacpack combine`

```text
usage: vacpack combine [-h] -o OUTPUT [--no-verify] inputs [inputs ...]

positional arguments:
  inputs               Thin macOS executables to combine.

options:
  -h, --help           show this help message and exit
  -o, --output OUTPUT  Output universal executable path.
  --no-verify          Skip verifying each input trailer before combining.
```

## `vacpack sign`

```text
usage: vacpack sign [-h] [--target TARGET] [--mode {auto,adhoc,sign,none}] [--identity IDENTITY]
                    [--tool TOOL] [--sign-command CMD] [--entitlements ENTITLEMENTS] [--notarize]
                    [--notary-profile NOTARY_PROFILE] [--notary-keychain PATH]
                    [--timestamp-url TIMESTAMP_URL]
                    artifact

positional arguments:
  artifact              Path to the executable or archive to sign.

options:
  -h, --help            show this help message and exit
  --target TARGET       Target platform (auto-detected from the file when omitted).
  --mode {auto,adhoc,sign,none}
                        Signing mode.
  --identity IDENTITY   Signing identity, certificate thumbprint, .pfx path, or key path.
  --tool TOOL           Explicit signing tool (codesign, signtool, osslsigncode, cosign, gpg).
  --sign-command CMD    Custom signing command containing {file}.
  --entitlements ENTITLEMENTS
                        macOS entitlements plist path.
  --notarize            Submit macOS binary to xcrun notarytool.
  --notary-profile NOTARY_PROFILE
                        Keychain profile name for notarytool.
  --notary-keychain PATH
                        Optional macOS keychain path holding the notary profile.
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
