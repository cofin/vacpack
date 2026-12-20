# Configuration, Plugins & Hatch Extension

`vacpack` supports declarative configuration in `pyproject.toml`, Python entry-point plugins, and optional Hatchling build targets while keeping zero required runtime dependencies.

## Declarative `[tool.vacpack]` Configuration

Define build settings in `pyproject.toml` and load them with `PackConfig.from_pyproject()` or `vacpack pack --config pyproject.toml`:

```toml
[tool.vacpack]
app_name = "myapp"
module = "myapp.cli"
target = "linux-x64"
project_dir = "."
onefile_output = "dist/myapp"
archive_output = "dist/myapp-linux-x64.tar.gz"
compile_bytecode = "checked-hash"

[tool.vacpack.python]
version = "3.13"

[tool.vacpack.assets]
build_commands = [["npm", "run", "build"]]
mounts = { "frontend/dist" = "static" }

[[tool.vacpack.runtimes]]
name = "bun"
version = "1.5.0"

[tool.vacpack.sign]
mode = "adhoc"
```

On Python 3.11+, `TomlReader` uses stdlib `tomllib`. On Python 3.9–3.10, install `vacpack[toml]` (`tomli`).

## Plugins (`VacpackPlugin`)

Extend the staging and assembly pipeline by subclassing `BaseVacpackPlugin` and registering an entry point under `[project.entry-points."vacpack.plugins"]`:

```python
from vacpack import BaseVacpackPlugin, PackContext


class StaticManifestPlugin(BaseVacpackPlugin):
    name = "static-manifest"

    def after_stage(self, context: PackContext) -> None:
        (context.staging_dir / "BUILD_READY").write_text("1\n", encoding="utf-8")
```

## Hatch Build Targets

Install `vacpack[hatch]` to expose `onefile` and `vacpack` build targets directly through Hatchling:

```bash
hatch build -t onefile
hatch build -t vacpack
```

`vacpack.extensions.hatch` loads lazily via Hatchling's `pluggy` entry point and is never imported when using `vacpack` standalone.

## Tauri Sidecar Naming

Use `format_tauri_sidecar_name(app_name, target)` (or `tauri_sidecar = true` in `[tool.vacpack]`) to emit Tauri-compatible sidecar filenames such as `myapp-aarch64-apple-darwin` or `myapp-x86_64-pc-windows-msvc.exe`.
