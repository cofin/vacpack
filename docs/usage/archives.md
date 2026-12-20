# Relocatable Archives

`archive_distribution(staging_dir, archive_path, *, root_name=None)` produces deterministic `.tar.gz` archives by normalizing `uid=0`, `gid=0`, empty owner/group names, `mtime` (honoring `SOURCE_DATE_EPOCH` or `0`), and gzip header `mtime=0`.

```python
from pathlib import Path
from vacpack import archive_distribution

archive_path, sha256_hex = archive_distribution(
    Path("build/staging"),
    Path("dist/myapp-linux-amd64.tar.gz"),
    root_name="myapp",
)
```

Because the archive bytes are deterministic, identical staged inputs yield the exact same SHA-256 cache key across builds.
