# Configuration, Plugins & Hatch Extension

`vacpack` supports zero-config packing of local projects (not published to PyPI), declarative `[tool.vacpack]` configuration in `pyproject.toml`, Python entry-point plugins, and optional Hatchling build targets while keeping zero required runtime dependencies.

## Declarative `[tool.vacpack]` Configuration

Define build settings in `pyproject.toml` and run `uvx vacpack pack` directly inside your repository (or load via `PackConfig.from_pyproject()`). If `[project.scripts]` is defined, `vacpack` automatically infers `name` and `entry_point`:

```toml
[tool.vacpack]
name = "myapp"
entry_point = "myapp.cli:main"
target = "linux-x64"
project = "."
output = "dist/myapp"
archive = "dist/myapp-linux-x64.tar.gz"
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

## Packing a Local Full-Stack Web App (Not on PyPI)

Your application never needs to be published to PyPI. For a local web app such as a Litestar + Vite SPA (`pyproject.toml` + local Python package + frontend assets):

```toml
[project]
name = "my-webapp"
dependencies = ["litestar", "granian"]

[project.scripts]
my-webapp = "app.__main__:run_cli"

[tool.vacpack.assets]
build_commands = [["npm", "run", "build"]]
mounts = { "resources/dist" = "static" }
```

Run `uvx vacpack pack` inside the repository root. `vacpack` builds your local project wheel, installs its dependencies into the bundled Python, builds and mounts the frontend static assets, verifies entrypoint and binary compatibility, and seals one signed executable.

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

Use `format_tauri_sidecar_name(name, target)` (or `tauri_sidecar = true` in `[tool.vacpack]`) to emit Tauri-compatible sidecar filenames such as `myapp-aarch64-apple-darwin` or `myapp-x86_64-pc-windows-msvc.exe`.
