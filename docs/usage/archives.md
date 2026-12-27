# Relocatable Archives

`vacpack` produces reproducible `.tar.gz` and `.tar.zst` archives. It writes archives atomically with `0o644` permissions on POSIX, sorts directory walks, normalizes directory and executable tar modes to `0o755` and regular files to `0o644`, sets `uid=0` and `gid=0`, clears owner and group names, zeros gzip header timestamps, and sets `mtime` to `SOURCE_DATE_EPOCH` or `0`. Extracted archives work read-only under non-root accounts even when built under a restrictive umask.

## High-Level API (`PackConfig` / `pack`)

```python
from pathlib import Path

from vacpack import PackConfig, pack

config = PackConfig(
    name="myapp",
    entry_point="myapp.cli:main",
    target="linux-x64",
    bundle_dir=Path("build/bundle"),
    archive=Path("dist/myapp-linux-x64.tar.gz"),
)
result = pack(config)
print(result.archive_path, result.archive_sha256)
```

Expected output:

```text
/path/to/dist/myapp-linux-x64.tar.gz <64-hex-sha256>
```

## Low-Level Primitive (`archive_distribution`)

```python
from pathlib import Path

from vacpack import archive_distribution

archive_path, sha256_hex = archive_distribution(
    Path("build/staging"),
    Path("dist/myapp-x86_64-unknown-linux-gnu.tar.gz"),
    root_name="myapp",
)
print(archive_path, sha256_hex)
```

Expected output:

```text
/path/to/dist/myapp-x86_64-unknown-linux-gnu.tar.gz <64-hex-sha256>
```

Because archive bytes are reproducible, identical staged inputs yield the same SHA-256 cache key across builds.

## Relocatable entrypoint wrapper

When `vacpack` stages Python and you request `--archive` or `--directory` (without `--verify-only`), it writes `bin/<name>` on POSIX (`0o755`) or `bin/<name>.cmd` on Windows unless that file already exists. The wrapper resolves the extracted folder relative to its own path, scrubs host `PYTHON*`, `VIRTUAL_ENV`, dynamic loader (`LD_*` and `DYLD_*` on POSIX), and stale runtime cache variables, defaults `SSL_CERT_FILE` and `PYTHONDONTWRITEBYTECODE=1`, and sets:

- `<PREFIX>_RUNTIME_MODE=relocatable-archive`
- `<PREFIX>_RUNTIME_BASE=<bundle_root>`
- `<PREFIX>_RUNTIME_DIR=<bundle_root>`

When your application runs in `relocatable-archive` mode, `RuntimeCache` reports the bundle root, clears `active_hash` and `runtime_binary`, and skips pruning so files inside the extracted directory are never removed.

## Compression Formats and Levels

| Format | Default level | Allowed range | Encoder |
| :--- | :--- | :--- | :--- |
| `gzip` (default) | 9 | 1 to 9 | Python stdlib `gzip` (explicit level 9 on Python 3.9 to 3.15) |
| `zstd` | 19 | 1 to 19 | `compression.zstd` (3.14+), `backports.zstd` (`vacpack[zstd]`), or `zstd` CLI |

When `compression` is omitted, `PackConfig.from_mapping()` and `vacpack pack` infer `zstd` for `archive` paths ending in `.tar.zst` or `.tzst`. Mismatched suffixes such as `.tar.gz` with `compression = "zstd"` raise `VacpackError`.

Pass `compression="zstd"` and an optional `compression_level` to `archive_distribution()` or `OnefileBundler.archive()`. Zstd encoding runs single-threaded with content checksums enabled. When embedding a prebuilt `.tar.zst` archive with `assemble_onefile()`, `vacpack` rejects frames whose window (including single-segment `Frame_Content_Size`) exceeds 8 MiB, so avoid `--ultra` and `--long`.
