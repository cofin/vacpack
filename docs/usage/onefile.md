# Single-File Executables

`vacpack` builds standalone executables across Linux, macOS, and Windows using the high-level `PackConfig` / `pack()` API or the low-level `OnefileBundler` / `assemble_onefile()` primitives.

## High-Level API (`[tool.vacpack]` or `PackConfig`)

```python
from pathlib import Path
from vacpack import PackConfig, pack

config = PackConfig.from_pyproject(Path("."))
result = pack(config)
print(result.output_path, result.signed, result.warnings)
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
```

## Native Container & Signing Notes

- **Linux (ELF)**: Payload and `VACPCK01` trailer are appended at EOF. Do not run `strip` or `objcopy` on the assembled executable. Sign with detached `cosign` or `gpg` signatures via `vacpack sign`.
- **macOS (Mach-O)**: Payload and `VACPCK01` trailer are injected into `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` immediately before `__LINKEDIT`, with an Apple-format ad-hoc `LC_CODE_SIGNATURE` embedded automatically for Apple Silicon compatibility. Re-sign with Developer ID via `vacpack sign --mode sign --identity ...`.
- **Windows (PE32+)**: Payload and `VACPCK01` trailer are appended before the Authenticode Certificate Table (`DataDirectory[4]`), so signing with `signtool` or `osslsigncode` preserves payload verification.
