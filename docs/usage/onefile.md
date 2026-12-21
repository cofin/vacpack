# Single-File Executables

`vacpack` builds standalone executables across Linux, macOS, and Windows. Use the high-level `PackConfig` and `pack()` API, or the low-level `OnefileBundler` and `assemble_onefile()` primitives.

## High-Level API (`[tool.vacpack]` or `PackConfig`)

```python
from pathlib import Path

from vacpack import PackConfig, pack

config = PackConfig.from_pyproject(Path("."))
result = pack(config)
print(result.output_path, result.signed, result.warnings)
```

Expected output:

```text
/path/to/dist/myapp False ()
```

## Low-Level Assembly

```python
from pathlib import Path

from vacpack import LaunchConfig, assemble_onefile

cfg = LaunchConfig(
    app_name="myapp",
    python_module="myapp.cli",
    python_minor="3.13",
    path_prepend=("runtimes/bun",),
    extra_env=(("APP_ENV", "production"),),
)
binary_path, digest = assemble_onefile(
    Path("dist/myapp-x86_64-unknown-linux-gnu.tar.gz"),
    Path("dist/myapp"),
    cfg,
    target="x86_64-unknown-linux-gnu",
)
print(binary_path, digest)
```

Expected output:

```text
/path/to/dist/myapp <64-hex-sha256>
```

## Native Container & Signing Notes

- **Linux (ELF)**: Payload and `VACPCK01` trailer sit at EOF. Do not run `strip` or `objcopy` on the assembled executable. Sign with detached `cosign` or `gpg` signatures using `vacpack sign`.
- **macOS (Mach-O)**: Payload and `VACPCK01` trailer sit in `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` before `__LINKEDIT`. Assembly adds an Apple-format ad-hoc `LC_CODE_SIGNATURE` for Apple Silicon. Re-sign with Developer ID using `vacpack sign --mode sign --identity ...`.
- **Windows (PE32+)**: Payload and `VACPCK01` trailer sit before the Authenticode Certificate Table (`DataDirectory[4]`). Signing with `signtool` or `osslsigncode` preserves payload verification.
