# Security Model

`vacpack` enforces defense-in-depth invariants across both build time (Python) and launch time (native launcher):

```mermaid
flowchart LR
    Build["Build: ELF/Mach-O/PE Checks & SHA-256"] --> Trailer["Wire: Overflow-Safe Trailer & Signing"]
    Trailer --> Extract["Extract: Confined Tar + Symlink Checks"]
    Extract --> Exec["Exec: Env Scrubbing & Isolated Mode"]
```

- **Build-time binary compatibility**: Pure-Python checks validate ELF64 architecture/glibc ceiling/musl interpreter and `RUNPATH` leaks, Mach-O architecture/min-macOS/relocatable dylibs, and Windows PE32+ machine types before archiving.
- **Overflow-safe framing & native signing**: Both `vacpack.trailer` and the native launcher guard every unsigned `uint64` size bound before signed offset arithmetic. macOS binaries carry valid `LC_CODE_SIGNATURE` headers, Windows binaries preserve Authenticode `DataDirectory[4]` signatures, and Linux binaries support detached `cosign`/`gpg` signatures.
- **Confined extraction**: The extractor rejects path traversal (`..`), absolute paths, UNC paths, Windows drive letters, Windows reserved device names (`CON`..`LPT9`), trailing dots/spaces, escaping symlinks/hardlinks (two-pass resolution with 40-hop cap), and special device/FIFO entries, extracting into a temporary sibling directory via `os.OpenRoot` before atomic promotion and `.complete` creation.
- **Environment scrubbing**: Before process launch, the launcher strips host Python environment keys (`PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONINSPECT`, `PYTHONUSERBASE`, `PYTHONEXECUTABLE`, `PYTHONPLATLIBDIR`, `PYTHONOPTIMIZE`, `PYTHONBREAKPOINT`), `VIRTUAL_ENV`, `LD_*`, `DYLD_*`, and internal `<PREFIX>_RUNTIME_*` keys (case-insensitively on Windows), launches Python with `-P -s` (Python 3.11+) and `PYTHONDONTWRITEBYTECODE=1`, and exports fresh `<PREFIX>_RUNTIME_*` metadata.
- **Auditable source builds**: Teams that require end-to-end build provenance can compile both the static launcher (`src/go/launcher/`) and a custom CPython runtime from verified source tarballs and pack completely offline; see [Custom Python & Build Provenance](../usage/custom-python-and-provenance.md).
