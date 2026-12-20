# Security Model

`vacpack` enforces defense-in-depth invariants across both build time (Python) and launch time (Go):

```mermaid
flowchart LR
    Build["Build: ELF64 GLIBC <= 2.28 & SHA-256"] --> Trailer["Wire: Overflow-Safe Trailer Verification"]
    Trailer --> Extract["Extract: Confined Tar + Symlink Checks"]
    Extract --> Exec["Exec: Env Scrubbing & Isolated Mode"]
```

- **Overflow-safe framing**: Both `vacpack.trailer` and `src/go/launcher/main.go` guard every offset subtraction and size bound before reading.
- **Confined extraction**: The Go extractor rejects path traversal (`..`), absolute paths, escaping symlinks/hardlinks, and special device/FIFO entries, extracting into a temporary sibling directory before atomic `os.Rename` and `.complete` creation.
- **Environment scrubbing**: Before `execve`, the launcher removes `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `VIRTUAL_ENV`, `LD_PRELOAD`, and `LD_LIBRARY_PATH`, sets `PYTHONNOUSERSITE=1`, and exports `<PREFIX>_RUNTIME_*` metadata.
