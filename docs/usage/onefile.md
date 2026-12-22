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

Call `download(config)` to fetch and verify the launcher, Python build, companion runtimes, and dependency wheels before an offline `pack()` call. It returns a `DownloadResult` with the resolved cache paths. When `archive` is configured, `pack()` also writes `<archive>.sha256` alongside the archive, matching `<output>.sha256`.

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

## Compression and Runtime Pruning

Reduce executable size with `--compression` and `--python-size` on `vacpack pack`:

```bash
vacpack pack --project . --compression zstd --python-size minimal --output dist/myapp
```

- `full`: Keeps the full staged CPython distribution untouched.
- `standard` (default): Removes preinstalled `pip` and `ensurepip`, C headers, `config-*`, `pkgconfig`, static `libpython*.a`, Windows `libs/`, IDLE, `turtledemo`, stdlib tests, `_test*` modules, man pages, `__pycache__`, and nested `vacpack` launcher binaries (except when `name` is `vacpack`). Preinstalled `pip` is removed before installing dependencies, so explicit `pip` dependencies remain. Headers are removed after installation so source builds still compile.
- `minimal`: Applies `standard`, then removes `tkinter`, `turtle.py`, Tcl/Tk (keeping Windows `zlib1.dll`), and `share/terminfo`. On Linux, it also removes `python/lib/libpython*.so*` after plugin `after_stage` hooks when every staged ELF has readable section headers and none lists `libpython` in `DT_NEEDED`.

Pruning runs only when `vacpack` stages Python. Caller-supplied `bundle_dir` inputs stay untouched. Keep `standard` if your app uses `tkinter`, runs `curses` in containers without host terminfo, or loads `libpython` through `dlopen`.

For offline cross-target builds, run `vacpack download --target <target>` ahead of time (or pass `--launchers` for launchers only, or `--custom-launcher`).

## Native Container & Signing Notes

- **Linux (ELF)**: Payload and `VACPCK01` trailer sit at EOF. Do not run `strip` or `objcopy` on the assembled executable. Sign with detached `cosign` or `gpg` signatures using `vacpack sign`.
- **macOS (Mach-O)**: Payload and `VACPCK01` trailer sit in `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` before `__LINKEDIT`. Assembly adds an Apple-format ad-hoc `LC_CODE_SIGNATURE` for Apple Silicon. Re-sign with Developer ID using `vacpack sign --mode sign --identity ...`.
- **Windows (PE32+)**: Payload and `VACPCK01` trailer sit before the Authenticode Certificate Table (`DataDirectory[4]`). Signing with `signtool` or `osslsigncode` preserves payload verification.
