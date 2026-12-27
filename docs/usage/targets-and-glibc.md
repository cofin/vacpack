# Targets & Compatibility Verification

`vacpack.targets` defines pinned `TargetSpec` entries for 8 cross-platform targets, 25 aliases (`TARGET_ALIASES`), and host detection (`guess_target()`). Both `--target` and `[tool.vacpack.targets.<name>]` accept short names, aliases, and full triples:

| Short Name | Other Aliases | Full Triple | Compatibility Rules |
| :--- | :--- | :--- | :--- |
| `linux-x64` | `linux-amd64`, `linux-x86_64` | `x86_64-unknown-linux-gnu` | ELF64 `EM_X86_64`, `GLIBC <= 2.28`, rejects musl interpreter |
| `linux-arm64` | `linux-aarch64` | `aarch64-unknown-linux-gnu` | ELF64 `EM_AARCH64`, `GLIBC <= 2.28`, rejects musl interpreter |
| `linux-x64-musl` | `linux-amd64-musl`, `linux-x86_64-musl` | `x86_64-unknown-linux-musl` | ELF64 `EM_X86_64`, musl interpreter, rejects `GLIBC_*` symbols |
| `linux-arm64-musl` | `linux-aarch64-musl` | `aarch64-unknown-linux-musl` | ELF64 `EM_AARCH64`, musl interpreter, rejects `GLIBC_*` symbols |
| `macos-x64` | `macos-amd64`, `macos-x86_64`, `darwin-x64`, `darwin-amd64`, `darwin-x86_64` | `x86_64-apple-darwin` | Mach-O `x86_64`, `min_macos <= 13.0`, relocatable dylibs |
| `macos-arm64` | `macos-aarch64`, `darwin-arm64`, `darwin-aarch64` | `aarch64-apple-darwin` | Mach-O `arm64`, `min_macos <= 13.0`, relocatable dylibs |
| `windows-x64` | `windows-amd64`, `windows-x86_64` | `x86_64-pc-windows-msvc` | PE32+ `AMD64` (`0x8664`) |
| `windows-arm64` | `windows-aarch64` | `aarch64-pc-windows-msvc` | PE32+ `ARM64` (`0xAA64`) |

For a single macOS executable that runs natively on both Apple Silicon and Intel Macs, pass `--target macos-universal` (aliases: `darwin-universal`, `universal-apple-darwin`, and `universal2-apple-darwin`). See [Single-File Executables](onefile.md#universal-macos-executables).

## Pure-Python Compatibility Checks

Before archiving, `CompatibilityChecker` (and `verify_staged_compat(staging_dir, target)`) inspects every staged binary in pure Python without external tools:

- **Linux ELF**: Checks ELF64 machine type and `RUNPATH`/`RPATH` leaks for `/Users/`, `/home/`, `/opt/homebrew/`, and `/usr/local/Cellar/`. On `gnu` targets, checks `SHT_GNU_VERNEED` `GLIBC` versions against `max_glibc` (default `(2, 28)`) and rejects binaries with a `musl` interpreter. On `musl` targets, rejects non-musl interpreters and ELF64 shared objects carrying `GLIBC_*` symbols.
- **macOS Mach-O**: Checks each architecture in thin and fat binaries, minimum macOS deployment target (`LC_BUILD_VERSION` or `LC_VERSION_MIN_MACOSX`), and dylib paths starting with `/Users/`, `/home/`, `/opt/homebrew/`, or `/usr/local/Cellar/`. The `13.0` target floor matches the Go 1.27 launcher's `LC_BUILD_VERSION` header. Relocatable archives that do not use the launcher can still run on older macOS versions when their Python runtime and wheels target a lower version.
- **Windows PE**: Checks PE32+ machine type (`AMD64` or `ARM64`).
- **Bundled launcher templates**: Skips `.exe` files inside `distlib` and `setuptools`, and skips all files under `/vacpack/_launchers/` so packing `vacpack` itself or keeping `size = "full"` does not trigger cross-platform errors.

## Per-Project & Per-Target Overrides

Override `max_glibc`, `wheel_platform`, `min_macos_version`, `extras`, or `sign` in `[tool.vacpack]` or `[tool.vacpack.targets.<name>]`. Short names do not need quotes in TOML:

```toml
[tool.vacpack]
max_glibc = "2.31"

[tool.vacpack.targets.linux-x64]
wheel_platform = "x86_64-manylinux_2_31"

[tool.vacpack.targets.macos-arm64]
min_macos_version = "15.0"
```

Keys inside `[tool.vacpack.targets]` reject unknown names, `host`, `native`, universal macOS aliases (configure `macos-arm64` and `macos-x64` separately), and duplicates that resolve to the same target (such as `linux-x64` alongside `x86_64-unknown-linux-gnu`). On `--target`, `host`, `native`, and `macos-universal` remain valid. Default output filenames and `--tauri-sidecar` keep full target triples (including `universal-apple-darwin`).

Use `min_macos_version` (or `--min-macos`) when a dependency wheel targets a newer macOS release such as `15.0`. `vacpack` passes `MACOSX_DEPLOYMENT_TARGET` to `uv` alongside `--python-platform` (and matching `--platform` tags to `pip`) on both native and cross-target macOS builds. Setting `min_macos_version` below 13.0 emits a warning on executable builds because the built-in macOS launcher requires macOS 13.0 or newer.

## Upstream Release & Linux Compatibility Monitoring

`vacpack` runs a weekly workflow (`.github/workflows/update-runtimes.yml`) backed by `tools/scripts/sync_upstream_releases.py` and `.github/upstream-watch.json`:

- **Pinned runtime sync**: Tracks `astral-sh/python-build-standalone`, `oven-sh/bun`, and `nodejs/node` LTS releases. It verifies every SHA-256 digest from official `SHA256SUMS` or `SHASUMS256.txt` manifests before editing files, runs `ruff` and unit tests, and opens a pull request.
- **Linux LTS & `manylinux` watch**: Tracks `pypa/manylinux` releases and major enterprise Linux cycles (`ubuntu`, `debian`, `rhel`, `alpine`) against the `max_glibc` (`2.28`) baseline so milestones surface as PR advisories.
- **Local check**: Preview pending updates with `uv run --no-sync python tools/scripts/sync_upstream_releases.py --check`.

Need to compile your own CPython runtime and prove the build chain from source? See [Custom Python & Build Provenance](custom-python-and-provenance.md).
