# Security Model

`vacpack` runs build-time checks in Python and launch-time checks in the native launcher:

```mermaid
flowchart LR
    Build["Build: ELF/Mach-O/PE Checks & SHA-256"] --> Trailer["Wire: Overflow-Safe Trailer & Signing"]
    Trailer --> Extract["Extract: Confined Tar + Symlink Checks"]
    Extract --> Exec["Exec: Env Scrubbing & Isolated Mode"]
```

- **Build-time compatibility checks**: Pure-Python checks inspect ELF64 architecture, glibc ceiling, musl vs. glibc interpreter, and `GLIBC_*` symbols on `musl` targets. They also inspect Mach-O architecture and minimum macOS version, Windows PE32+ machine types, and host-path leaks starting with `/Users/`, `/home/`, `/opt/homebrew/`, or `/usr/local/Cellar/`.
- **Pinned launcher downloads**: Cross-target launcher fetches verify against the `SHA256SUMS` manifest embedded in the wheel or sdist. When a `.gz` entry is pinned, `vacpack` checks both the compressed and uncompressed SHA-256 digests before atomic replacement. If the `.gz` file returns HTTP 404 or is missing on a local `file://` mirror, `vacpack` falls back to the raw launcher binary and still checks its SHA-256 digest. Checksum mismatches and connection errors never trigger that fallback. Local `file://` mirrors copy directly from disk without `urlopen` and reject remote hostnames. Missing manifests or missing entries fail closed, and `--offline` disables network access.
- **Overflow-safe framing and signing**: Both `vacpack.trailer` and the launcher guard unsigned `uint64` bounds before signed offset math. Both also reject `zstd` payloads whose first frame window (including single-segment `Frame_Content_Size`) exceeds the 8 MiB RFC 8878 limit. macOS binaries carry `LC_CODE_SIGNATURE` headers, Windows binaries preserve Authenticode `DataDirectory[4]` signatures, and Linux binaries support detached `cosign` or `gpg` signatures.
- **Confined extraction**: The extractor rejects `..` traversal, absolute paths, UNC paths, drive letters, and reserved Windows device names (`CON` to `LPT9`). It also blocks trailing dots or spaces, device or FIFO entries, and escaping links (two-pass check with a 40-hop cap). It extracts into a temporary sibling directory using `os.OpenRoot` before atomic rename and `.complete` creation.
- **Environment scrubbing**: Before launch, the launcher strips host `PYTHON*` keys (`PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONINSPECT`, `PYTHONUSERBASE`, `PYTHONEXECUTABLE`, `PYTHONPLATLIBDIR`, `PYTHONOPTIMIZE`, `PYTHONBREAKPOINT`) and `VIRTUAL_ENV`. It also strips all `LD_*` and `DYLD_*` keys and internal `<PREFIX>_RUNTIME_*` keys (case-insensitively on Windows), while preserving `<PREFIX>_RUNTIME_HOME`. It starts Python with `-P -s` (Python 3.11+) and `PYTHONDONTWRITEBYTECODE=1`, then exports fresh `<PREFIX>_RUNTIME_*` values.
- **Auditable source builds**: Teams needing build provenance can compile the static launcher (`src/go/launcher/`) and CPython runtime from verified source tarballs and pack offline. See [Custom Python & Build Provenance](../usage/custom-python-and-provenance.md).
