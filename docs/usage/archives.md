# Relocatable Archives

`vacpack` produces reproducible `.tar.gz` archives. It sorts directory walks, sets `uid=0` and `gid=0`, clears owner and group names, zeros gzip header timestamps, and sets `mtime` to `SOURCE_DATE_EPOCH` or `0`.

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
