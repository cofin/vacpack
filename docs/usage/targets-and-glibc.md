# Targets & Compatibility Verification

`vacpack.targets` defines pinned `TargetSpec` entries for 8 cross-platform triples, plus aliases (`TARGET_ALIASES`) and host detection (`guess_target()`):

| Target Triple | Aliases | OS / Arch | Compatibility Rules |
| :--- | :--- | :--- | :--- |
| `x86_64-unknown-linux-gnu` | `linux-x64`, `linux-amd64`, `linux-x86_64` | Linux / x86_64 | ELF64 `EM_X86_64`, `GLIBC <= 2.28`, rejects musl interpreter |
| `aarch64-unknown-linux-gnu` | `linux-arm64`, `linux-aarch64` | Linux / aarch64 | ELF64 `EM_AARCH64`, `GLIBC <= 2.28`, rejects musl interpreter |
| `x86_64-unknown-linux-musl` | `linux-x64-musl`, `linux-x86_64-musl` | Linux / x86_64 | ELF64 `EM_X86_64`, musl interpreter, rejects `GLIBC_*` symbols |
| `aarch64-unknown-linux-musl` | `linux-arm64-musl`, `linux-aarch64-musl` | Linux / aarch64 | ELF64 `EM_AARCH64`, musl interpreter, rejects `GLIBC_*` symbols |
| `x86_64-apple-darwin` | `macos-x64`, `macos-x86_64`, `darwin-x64` | macOS / x86_64 | Mach-O `x86_64`, `min_macos <= 13.0`, relocatable dylibs |
| `aarch64-apple-darwin` | `macos-arm64`, `macos-aarch64`, `darwin-arm64` | macOS / arm64 | Mach-O `arm64`, `min_macos <= 13.0`, relocatable dylibs |
| `x86_64-pc-windows-msvc` | `windows-x64`, `windows-amd64`, `windows-x86_64` | Windows / x86_64 | PE32+ `AMD64` (`0x8664`) |
| `aarch64-pc-windows-msvc` | `windows-arm64`, `windows-aarch64` | Windows / arm64 | PE32+ `ARM64` (`0xAA64`) |

## Pure-Python Compatibility Checks

Before archiving, `CompatibilityChecker` (and `verify_staged_compat(staging_dir, target)`) inspects every staged binary in pure Python without external tools:

- **Linux ELF**: Checks ELF64 machine type and `RUNPATH`/`RPATH` leaks for `/Users/`, `/home/`, `/opt/homebrew/`, and `/usr/local/Cellar/`. On `gnu` targets, checks `SHT_GNU_VERNEED` `GLIBC` versions against `max_glibc` (default `(2, 28)`) and rejects binaries with a `musl` interpreter. On `musl` targets, rejects non-musl interpreters and ELF64 shared objects carrying `GLIBC_*` symbols.
- **macOS Mach-O**: Checks each architecture in thin and fat binaries, minimum macOS deployment target (`LC_BUILD_VERSION` or `LC_VERSION_MIN_MACOSX`), and dylib paths starting with `/Users/`, `/home/`, `/opt/homebrew/`, or `/usr/local/Cellar/`. The `13.0` target floor matches the Go 1.27 launcher's `LC_BUILD_VERSION` header. Relocatable archives that do not use the launcher can still run on older macOS versions when their Python runtime and wheels target a lower version.
- **Windows PE**: Checks PE32+ machine type (`AMD64` or `ARM64`).
- **Bundled launcher templates**: Skips `.exe` stubs inside `distlib` and `setuptools`, and skips all files under `/vacpack/_launchers/` so packing `vacpack` itself or keeping `prune = "none"` does not trigger cross-platform errors.

## Per-Project & Per-Target Overrides

Override `max_glibc` or `wheel_platform` in `[tool.vacpack]` or `[tool.vacpack.targets.<triple>]` when targeting newer Linux distributions:

```toml
[tool.vacpack]
max_glibc = "2.31"

[tool.vacpack.targets."x86_64-unknown-linux-gnu"]
wheel_platform = "x86_64-manylinux_2_31"
```

## Upstream Release & Linux Compatibility Monitoring

`vacpack` runs a weekly workflow (`.github/workflows/update-runtimes.yml`) backed by `tools/scripts/sync_upstream_releases.py` and `.github/upstream-watch.json`:

- **Pinned runtime sync**: Tracks `astral-sh/python-build-standalone`, `oven-sh/bun`, and `nodejs/node` LTS releases. It verifies every SHA-256 digest from official `SHA256SUMS` or `SHASUMS256.txt` manifests before editing files, runs `ruff` and unit tests, and opens a pull request.
- **Linux LTS & `manylinux` watch**: Tracks `pypa/manylinux` releases and major enterprise Linux cycles (`ubuntu`, `debian`, `rhel`, `alpine`) against the `max_glibc` (`2.28`) baseline so milestones surface as PR advisories.
- **Local check**: Preview pending updates with `uv run --no-sync python tools/scripts/sync_upstream_releases.py --check`.

Need to compile your own CPython runtime and prove the build chain from source? See [Custom Python & Build Provenance](custom-python-and-provenance.md).
