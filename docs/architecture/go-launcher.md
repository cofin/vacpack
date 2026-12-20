# Go Launcher Stub

The launcher (`src/go/launcher/`) is a stdlib-only Go 1.24+ binary compiled with `CGO_ENABLED=0` and `-trimpath -ldflags="-s -w"`.

```mermaid
flowchart TD
    Open["Open /proc/self/exe"] --> Parse["Parse VACPCK01 Trailer"]
    Parse --> Lock["Acquire flock on <sha256>.lock"]
    Lock --> Cache{"<sha256>/.complete exists?"}
    Cache -->|No| Extract["Verify SHA-256 & Confined Tar Extract"]
    Extract --> Exec["Scrub Env & execve python3 -m <module>"]
    Cache -->|Yes| Exec
```

Because `LaunchConfig` travels inside the trailer, one prebuilt Go stub per OS/architecture launches any Python application without recompiling Go at package time.
