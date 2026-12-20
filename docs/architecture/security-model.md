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
- **Environment scrubbing**: Before `execve`, the launcher removes host Python environment keys (`PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONINSPECT`, `PYTHONUSERBASE`, `PYTHONEXECUTABLE`, `PYTHONPLATLIBDIR`, `PYTHONOPTIMIZE`, `PYTHONBREAKPOINT`) plus internal `<PREFIX>_RUNTIME_*` keys, launches Python with `-P -s`, and exports fresh `<PREFIX>_RUNTIME_*` metadata.
