# Single-File Executables

`assemble_onefile` writes `<launcher> + <archive.tar.gz> + <launch_config_json> + <config_len_u32> + <48-byte VACPCK01 trailer>` atomically via a temporary sibling file and `os.replace`, and optionally emits `<output>.sha256`.

```python
from pathlib import Path
from vacpack import LaunchConfig, assemble_onefile

cfg = LaunchConfig(
    app_name="myapp",
    python_module="myapp.cli",
    python_minor="3.13",
)
binary_path, digest = assemble_onefile(
    Path("dist/myapp-linux-amd64.tar.gz"),
    Path("dist/myapp"),
    cfg,
    target="x86_64-unknown-linux-gnu",
)
```

Do not run `strip` or `objcopy` on the assembled executable — those tools discard appended bytes after ELF sections.
