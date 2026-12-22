# Configuration, Plugins & Hatch Extension

`vacpack` supports zero-config packing of local projects, declarative `[tool.vacpack]` settings in `pyproject.toml`, Python entry-point plugins, and optional Hatchling build targets. It keeps zero required runtime dependencies.

## Declarative `[tool.vacpack]` Configuration

Define build settings in `pyproject.toml` and run `uvx vacpack pack` inside your repository, or load them with `PackConfig.from_pyproject()`. When `[project.scripts]` is present, `vacpack` infers `name` and `entry_point`. `PackConfig` accepts exactly one entrypoint mode (`entry_point`, `module`, `script`, or `command`).

```toml
[tool.vacpack]
name = "myapp"
entry_point = "myapp.cli:main"
target = "linux-x64"
project = "."
output = "dist/myapp"
archive = "dist/myapp-linux-x64.tar.gz"
compression = "gzip"
compile_bytecode = "checked-hash"

[tool.vacpack.python]
version = "3.13"
prune = "standard"

[tool.vacpack.assets]
build_commands = [["npm", "run", "build"]]
mounts = { "frontend/dist" = "static" }

[[tool.vacpack.runtimes]]
name = "bun"
version = "1.5.0"

[tool.vacpack.sign]
mode = "adhoc"
```

On Python 3.11 and newer, `TomlReader` uses stdlib `tomllib`. On Python 3.9 and 3.10, install `vacpack[toml]`.

Set `compression = "zstd"` (with optional `compression_level` from 1 to 19, or 1 to 9 for `gzip`) to write `.tar.zst` payloads. Set `prune` under `[tool.vacpack.python]` to `"none"`, `"standard"` (default), or `"minimal"` to control staged CPython trimming.

## Packing a Local Full-Stack Web App (Not on PyPI)

Your application does not need to be published to PyPI. Here is an example `pyproject.toml` for a local Litestar and Vite web app:

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "my-webapp"
dependencies = ["litestar", "granian"]

[project.scripts]
my-webapp = "app.__main__:run_cli"

[tool.vacpack.assets]
build_commands = [["npm", "run", "build"]]
mounts = { "resources/dist" = "static" }
```

Run `uvx vacpack pack` inside the repository root. With `[build-system]` present, `vacpack` detects `project = "."` automatically. It builds your project wheel, installs dependencies into the bundled Python, mounts static assets, checks compatibility, and seals one executable.

## Plugins (`VacpackPlugin`)

Extend staging and assembly by subclassing `BaseVacpackPlugin` and registering an entry point under `[project.entry-points."vacpack.plugins"]`:

```python
from vacpack import BaseVacpackPlugin, PackContext


class StaticManifestPlugin(BaseVacpackPlugin):
    name = "static-manifest"

    def after_stage(self, context: PackContext) -> None:
        (context.staging_dir / "BUILD_READY").write_text("1\n", encoding="utf-8")
```

## Hatch Build Targets

Install `vacpack[hatch]` to expose `onefile` and `vacpack` build targets through Hatchling:

```bash
hatch build -t onefile
hatch build -t vacpack
```

`vacpack.extensions.hatch` loads lazily through Hatchling's `pluggy` entry point. Standalone `vacpack` never imports it. When `compression = "zstd"`, the default Hatch `archive` target writes a `.tar.zst` file instead of `.tar.gz`.

## Tauri Sidecar Naming

Use `format_tauri_sidecar_name(name, target)` (or `tauri_sidecar = true` in `[tool.vacpack]`) to emit Tauri sidecar filenames such as `myapp-aarch64-apple-darwin` or `myapp-x86_64-pc-windows-msvc.exe`.
