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

Pass `--verify-only` on `vacpack pack` (or set `verify_only = true`) to stage, install, validate the entrypoint, and run compatibility checks without resolving a launcher or writing output files.

## Universal macOS executables

Build a single FAT Mach-O executable that contains both `aarch64-apple-darwin` and `x86_64-apple-darwin` slices:

```bash
vacpack pack --project . --target macos-universal --output dist/myapp
```

A universal executable embeds a full runtime payload for each architecture, so it is roughly twice the size of a single-architecture binary. Because `macos-universal` writes one FAT Mach-O executable, it rejects `--archive`, `--directory`, and `--custom-launcher`. Configure per-target overrides under `[tool.vacpack.targets.macos-arm64]` and `[tool.vacpack.targets.macos-x64]`.

If you build thin macOS executables on separate CI jobs, combine them afterward with `vacpack combine` (or `combine_universal()` in Python):

```bash
vacpack combine dist/myapp-arm64 dist/myapp-x64 -o dist/myapp
vacpack verify dist/myapp
vacpack verify --arch arm64 --extract-archive dist/myapp-arm64.tar.gz dist/myapp
```

`vacpack download --target macos-universal` expands to both `aarch64-apple-darwin` and `x86_64-apple-darwin`. `vacpack verify` checks every slice in a universal binary and reports all slices under `slices` in JSON output when `--arch` is omitted.

## Native Container & Signing Notes

- **Linux (ELF)**: Payload and `VACPCK01` trailer sit at EOF. Do not run `strip` or `objcopy` on the assembled executable. Sign with detached `cosign` or `gpg` signatures using `vacpack sign`.
- **macOS (Mach-O)**: Payload and `VACPCK01` trailer sit in `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` before `__LINKEDIT`. Assembly adds an Apple-format ad-hoc `LC_CODE_SIGNATURE` for Apple Silicon. Universal (`macos-universal`) executables pack both 16 KiB-aligned thin slices in a FAT Mach-O header (`FAT_MAGIC_64` is used automatically past 4 GiB). Re-sign with Developer ID using `vacpack sign --mode sign --identity ...`.
- **Windows (PE32+)**: Payload and `VACPCK01` trailer sit before the Authenticode Certificate Table (`DataDirectory[4]`). Signing with `signtool` or `osslsigncode` preserves payload verification.
