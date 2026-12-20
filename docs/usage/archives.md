# Relocatable Archives

`vacpack` produces deterministic `.tar.gz` archives by sorting directory walks, normalizing `uid=0`, `gid=0`, empty owner/group names, `mtime` (honoring `SOURCE_DATE_EPOCH` or `0`), and gzip header `mtime=0`.

## High-Level API (`PackConfig` / `pack`)

```python
from pathlib import Path
from vacpack import PackConfig, pack

config = PackConfig(
    app_name="myapp",
    python_module="myapp.cli",
    target="linux-x64",
    staging_dir=Path("build/staging"),
    archive_output=Path("dist/myapp-linux-x64.tar.gz"),
)
result = pack(config)
print(result.archive_path, result.archive_sha256)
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
```

Because archive bytes are deterministic, identical staged inputs yield the exact same SHA-256 cache key across builds.
