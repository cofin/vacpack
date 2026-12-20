# Native Launcher

The native launcher (`src/go/launcher/`) is a stdlib-only Go 1.24+ binary compiled with `CGO_ENABLED=0` and `-trimpath -ldflags="-s -w"` for Linux (`amd64`/`arm64`), macOS (`amd64`/`arm64`), and Windows (`amd64`/`arm64`).

```mermaid
flowchart TD
    Open["Open Self Executable"] --> Parse["Locate Container & Parse VACPCK01"]
    Parse --> Lock["Acquire Exclusive Lock (flock / LockFileEx)"]
    Lock --> Cache{"<sha256>/.complete exists?"}
    Cache -->|No| Extract["Verify SHA-256 & Confined Tar Extract"]
    Extract --> Exec["Scrub Env, Wire Paths & Exec Target"]
    Cache -->|Yes| Exec
```

## Cross-Platform Execution

- **Container-aware trailer reading**: Inspects Mach-O (`debug/macho`) `__VACPACK`/`__payload`, PE (`debug/pe`) `DataDirectory[4]` with 0–7 zero-pad magic probing, or ELF EOF.
- **OS-native cache & locking**: Resolves `<PREFIX>_RUNTIME_HOME` or `os.UserCacheDir()/<app>/runtime`, serializes cold extraction with Unix `flock` or Win32 `LockFileEx`, and retries Windows directory promotion across antivirus scans.
- **Process handoff**: Uses `syscall.Exec` on Unix and a Windows Job Object child process on Windows so child processes terminate cleanly with the launcher.
- **Runtime environment wiring**: Prepends `LaunchConfig.path_prepend` (for companion runtimes such as `bun` or `node`), expands `${BUNDLE_ROOT}` in `LaunchConfig.env`, exports `<PREFIX>_RUNTIME_DIR`, and launches via `entry_point` (`module:callable`), `-m <module>`, `<python_script>`, or `<exec_relpath>`.

Because `LaunchConfig` travels inside the trailer, one prebuilt launcher per OS/architecture launches any Python application without recompiling at package time.
