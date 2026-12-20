# Targets & Compatibility Verification

`vacpack.targets` defines pinned `TargetSpec` entries for all 8 supported cross-platform triples, along with friendly aliases (`TARGET_ALIASES`) and native host detection (`guess_target()`):

| Target Triple | Aliases | OS / Arch | Compatibility Rules |
| :--- | :--- | :--- | :--- |
| `x86_64-unknown-linux-gnu` | `linux-x64`, `linux-amd64`, `linux-x86_64` | Linux / x86_64 | ELF64 `EM_X86_64`, `GLIBC <= 2.28`, glibc interpreter |
| `aarch64-unknown-linux-gnu` | `linux-arm64`, `linux-aarch64` | Linux / aarch64 | ELF64 `EM_AARCH64`, `GLIBC <= 2.28`, glibc interpreter |
| `x86_64-unknown-linux-musl` | `linux-x64-musl`, `linux-x86_64-musl` | Linux / x86_64 | ELF64 `EM_X86_64`, musl interpreter |
| `aarch64-unknown-linux-musl` | `linux-arm64-musl`, `linux-aarch64-musl` | Linux / aarch64 | ELF64 `EM_AARCH64`, musl interpreter |
| `x86_64-apple-darwin` | `macos-x64`, `macos-x86_64`, `darwin-x64` | macOS / x86_64 | Mach-O `x86_64`, `min_macos <= 10.15`, relocatable dylibs |
| `aarch64-apple-darwin` | `macos-arm64`, `macos-aarch64`, `darwin-arm64` | macOS / arm64 | Mach-O `arm64`, `min_macos <= 11.0`, relocatable dylibs |
| `x86_64-pc-windows-msvc` | `windows-x64`, `windows-amd64`, `windows-x86_64` | Windows / x86_64 | PE32+ `AMD64` (`0x8664`) |
| `aarch64-pc-windows-msvc` | `windows-arm64`, `windows-aarch64` | Windows / arm64 | PE32+ `ARM64` (`0xAA64`) |

## Pure-Python Compatibility Checks

Before archiving, `CompatibilityChecker` (and `verify_staged_compat(staging_dir, target)`) inspects every staged binary in pure Python without external tools:

- **Linux ELF**: Verifies ELF64 machine type, `SHT_GNU_VERNEED` `GLIBC` symbol versions against `max_glibc` (default `(2, 28)`), musl vs. glibc interpreter, and host-path `RUNPATH`/`RPATH` leaks.
- **macOS Mach-O**: Verifies per-slice architecture in thin and fat binaries, minimum macOS deployment target (`LC_BUILD_VERSION` / `LC_VERSION_MIN_MACOSX`), and rejects non-system absolute dylib paths (`/opt/homebrew`, `/usr/local`, `/Users`).
- **Windows PE**: Verifies PE32+ machine type (`AMD64` or `ARM64`).

## Per-Project & Per-Target Overrides

Override `max_glibc` or `uv_platform` in `[tool.vacpack]` or `[tool.vacpack.targets.<triple>]` when targeting newer Linux distributions:

```toml
[tool.vacpack]
max_glibc = "2.31"

[tool.vacpack.targets."x86_64-unknown-linux-gnu"]
uv_platform = "x86_64-manylinux_2_31"
```
