# Native Launcher

The native launcher (`src/go/launcher/`) is a Go 1.24+ binary with zero external modules. It builds with `CGO_ENABLED=0` and `-trimpath -buildvcs=false -ldflags="-s -w -buildid="` for Linux (`amd64`/`arm64`), macOS (`amd64`/`arm64`), and Windows (`amd64`/`arm64`).

```mermaid
flowchart TD
    Open["Open self executable"] --> Parse["Parse VACPCK01 trailer"]
    Parse --> Ready{"Cache ready?"}
    Ready -->|Yes| Exec["Scrub env and exec target"]
    Ready -->|No| Lock["Acquire exclusive lock"]
    Lock --> Extract["Verify SHA-256 and extract"]
    Extract --> Exec
```

## Cross-Platform Execution

- **Container-aware trailer reading**: Parses thin and FAT Mach-O 64-bit (`FAT_MAGIC`/`FAT_MAGIC_64` and byte-swapped variants, selecting the slice matching `runtime.GOARCH`) `__VACPACK`/`__payload`, PE32+ `DataDirectory[4]` with 0 to 7 zero-pad magic probing, and ELF EOF directly with `encoding/binary`. It avoids `debug/macho` and `debug/pe` to keep the stub small.
- **Reflection-free config decoding**: Decodes `LaunchConfig` JSON with a small RFC 8259 parser (`config_json.go`) instead of `encoding/json`. It validates UTF-8, escapes, and UTF-16 surrogate pairs, and skips unknown keys up to nesting depth 32.
- **Gzip and zstd extraction**: Detects `gzip` or `zstd` from payload magic bytes over a 64 KiB buffered reader. Zstd decoding uses a verbatim copy of Go 1.27's BSD-3-Clause `src/internal/zstd` package (`src/go/launcher/internal/zstd/`) and rejects frames whose window (including single-segment `Frame_Content_Size`) exceeds 8 MiB.
- **OS-native cache and locking**: Checks `<sha256>/.complete` before locking so warm starts skip lock acquisition. On cache miss, it acquires Unix `flock` or Win32 `LockFileEx`, rechecks `.complete`, verifies SHA-256, and retries Windows directory rename across antivirus scans.
- **Process handoff**: Uses `syscall.Exec` on Unix and a Windows Job Object child process on Windows so child processes exit with the launcher.
- **Runtime environment wiring**: Scrubs all `LD_*` and `DYLD_*` keys, host `PYTHON*` keys, `VIRTUAL_ENV`, and internal `<PREFIX>_RUNTIME_*` keys while keeping `<PREFIX>_RUNTIME_HOME`. It prepends `LaunchConfig.path_prepend`, expands `${BUNDLE_ROOT}` in `LaunchConfig.extra_env` (JSON key `env`), and exports fresh `<PREFIX>_RUNTIME_*` keys that `extra_env` cannot override. It launches via `entry_point`, `-m <module>`, `python_script`, or `exec_relpath`.

Because `LaunchConfig` travels inside the trailer, one prebuilt launcher per OS and architecture runs any Python app without recompiling at package time.
