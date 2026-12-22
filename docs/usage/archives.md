# Relocatable Archives

`vacpack` produces reproducible `.tar.gz` and `.tar.zst` archives. It sorts directory walks, sets `uid=0` and `gid=0`, clears owner and group names, zeros gzip header timestamps, and sets `mtime` to `SOURCE_DATE_EPOCH` or `0`.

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

## Compression Formats and Levels

| Format | Default level | Allowed range | Encoder |
| :--- | :--- | :--- | :--- |
| `gzip` (default) | 9 | 1 to 9 | Python stdlib `gzip` (explicit level 9 on Python 3.9 to 3.15) |
| `zstd` | 19 | 1 to 19 | `compression.zstd` (3.14+), `backports.zstd` (`vacpack[zstd]`), or `zstd` CLI |

When `compression` is omitted, `PackConfig.from_mapping()` and `vacpack pack` infer `zstd` for `archive` paths ending in `.tar.zst` or `.tzst`. Mismatched suffixes such as `.tar.gz` with `compression = "zstd"` raise `VacpackError`.

Pass `compression="zstd"` and an optional `compression_level` to `archive_distribution()` or `OnefileBundler.archive()`. Zstd encoding runs single-threaded with content checksums enabled. When embedding a prebuilt `.tar.zst` archive with `assemble_onefile()`, `vacpack` rejects frames whose window (including single-segment `Frame_Content_Size`) exceeds 8 MiB, so avoid `--ultra` and `--long`.
