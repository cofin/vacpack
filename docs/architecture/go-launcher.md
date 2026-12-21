# Native Launcher

The native launcher (`src/go/launcher/`) is a stdlib-only Go 1.24+ binary. It builds with `CGO_ENABLED=0` and `-trimpath -ldflags="-s -w"` for Linux (`amd64`/`arm64`), macOS (`amd64`/`arm64`), and Windows (`amd64`/`arm64`).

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

- **Container-aware trailer reading**: Reads Mach-O (`debug/macho`) `__VACPACK`/`__payload`, PE (`debug/pe`) `DataDirectory[4]` with 0 to 7 zero-pad magic probing, or ELF EOF.
- **OS-native cache and locking**: Checks `<sha256>/.complete` before locking so warm starts skip lock acquisition. On cache miss, it acquires Unix `flock` or Win32 `LockFileEx`, rechecks `.complete`, verifies SHA-256, and retries Windows directory rename across antivirus scans.
- **Process handoff**: Uses `syscall.Exec` on Unix and a Windows Job Object child process on Windows so child processes exit with the launcher.
- **Runtime environment wiring**: Scrubs all `LD_*` and `DYLD_*` keys, host `PYTHON*` keys, `VIRTUAL_ENV`, and internal `<PREFIX>_RUNTIME_*` keys while keeping `<PREFIX>_RUNTIME_HOME`. It prepends `LaunchConfig.path_prepend`, expands `${BUNDLE_ROOT}` in `LaunchConfig.extra_env` (JSON key `env`), and exports fresh `<PREFIX>_RUNTIME_*` keys that `extra_env` cannot override. It launches via `entry_point`, `-m <module>`, `python_script`, or `exec_relpath`.

Because `LaunchConfig` travels inside the trailer, one prebuilt launcher per OS and architecture runs any Python app without recompiling at package time.
