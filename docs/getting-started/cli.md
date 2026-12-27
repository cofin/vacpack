# CLI Overview

Run the CLI with the `vacpack` console script or as a Python module:

```bash
vacpack --help
python -m vacpack --help
```

## Core Commands

- `vacpack pack`: Bundle a local project (`--project .` or zero-arg inside a repo with `pyproject.toml`), PyPI package (`--package`), or wheel with a pinned or custom (`--python-build`) Python runtime. It detects your project lockfile and `.python-version` automatically, and supports optional extras, static assets, and companion runtimes. Output can be a standalone executable (including `--target macos-universal`), a `.tar.gz` or `.tar.zst` archive, or an unpacked directory. Pass `--verify-only` to validate staging and compatibility without writing outputs.
- `vacpack download`: Download the launcher, Python build, companion runtimes, and target dependency wheels for offline builds into the shared cache or `--cache-dir`. Passing `--target macos-universal` expands to both `macos-arm64` and `macos-x64`. Pass `--launchers` (with `--target` or `--all`) to fetch only launchers, or `--status` to inspect bundled, cached, and missing launchers as JSON.
- `vacpack verify`: Verify a standalone executable's `VACPCK01` trailer and SHA-256 digest, emit JSON (`--json`), or extract its embedded `.tar.gz` or `.tar.zst` archive. On universal macOS executables, it verifies every slice; pass `--arch arm64` or `--arch x86_64` to select one slice or extract its archive. Pass `--check-signature` to check native or detached signatures and exit non-zero when unsigned or unverified.
- `vacpack combine`: Combine two or more prebuilt thin macOS executables into one universal FAT Mach-O executable and write its `.sha256` sidecar.
- `vacpack sign`: Sign a standalone executable or archive by using macOS `codesign` (with optional notarization), Windows `signtool` or `osslsigncode`, Linux `cosign` or `gpg`, or a custom `--sign-command`. When `--target` is omitted, it detects the target from Mach-O, PE, or ELF headers and refreshes an existing `.sha256` sidecar after in-place signing.
- `vacpack runtime status` and `vacpack runtime prune`: Inspect or clean extracted content-addressed runtime caches.

See the generated [CLI Reference](../reference/cli.md) for every flag and option.
