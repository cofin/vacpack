# CLI Overview

Run the CLI with the `vacpack` console script or as a Python module:

```bash
vacpack --help
python -m vacpack --help
```

## Core Commands

- `vacpack pack`: Bundle a local project (`--project .` or zero-arg inside a repo with `pyproject.toml`), PyPI package (`--package`), or wheel with a pinned or custom (`--python-build`) Python runtime. It detects your project lockfile and `.python-version` automatically, and supports optional extras, static assets, and companion runtimes. Output can be a standalone executable, a `.tar.gz` or `.tar.zst` archive, or an unpacked directory.
- `vacpack download`: Download the launcher, Python build, companion runtimes, and target dependency wheels for offline builds into the shared cache or `--cache-dir`. Pass `--launchers` (with `--target` or `--all`) to fetch only launchers, or `--status` to inspect bundled, cached, and missing launchers as JSON.
- `vacpack verify`: Verify a standalone executable's `VACPCK01` trailer and SHA-256 digest, emit JSON (`--json`), or extract its embedded `.tar.gz` or `.tar.zst` archive. Pass `--check-signature` to check native or detached signatures and exit non-zero when unsigned or unverified.
- `vacpack sign`: Sign a standalone executable or archive by using macOS `codesign` (with optional notarization), Windows `signtool` or `osslsigncode`, Linux `cosign` or `gpg`, or a custom `--sign-command`. When `--target` is omitted, it detects the target from Mach-O, PE, or ELF headers and refreshes an existing `.sha256` sidecar after in-place signing.
- `vacpack runtime status` and `vacpack runtime prune`: Inspect or clean extracted content-addressed runtime caches.

See the generated [CLI Reference](../reference/cli.md) for every flag and option.
