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
size = "standard"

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

Set `compression = "zstd"` (with optional `compression_level` from 1 to 19, or 1 to 9 for `gzip`) to write `.tar.zst` payloads. Set `size` under `[tool.vacpack.python]` to `"full"`, `"standard"` (default), or `"minimal"` to control staged CPython trimming.

When `[project]` is absent, `vacpack` falls back to `[tool.poetry]` for `name` and `scripts`, including `{ callable = "mod:fn" }` entries. When neither `--python` nor `python.version` is set, it reads `.python-version` and normalizes values such as `3.12.8`, `3.14.7t`, `cpython-3.13.15`, or `cpython-3.14.7+freethreaded`.

## Lockfiles, Builders, and Installers

When `requirements` and `no_lock` are omitted, `vacpack` detects the first matching lockfile in the project directory. For `uv.lock`, it also walks parent directories up to `.git` when a parent `pyproject.toml` defines `[tool.uv.workspace]`, and passes `--package` for the member project.

| File | With matching tool installed | Without matching tool |
| :--- | :--- | :--- |
| `uv.lock` | `uv export --frozen --no-default-groups --no-editable --no-emit-project` | Built-in Python reader |
| `pylock.toml` | Built-in PEP 751 reader | Built-in PEP 751 reader |
| `pdm.lock` | `pdm export -f requirements --no-extras` | Built-in Python reader |
| `poetry.lock` | `poetry export --format requirements.txt --without-urls --only main` | Built-in Python reader (2.1 format) |
| `Pipfile.lock` | `pipenv requirements --hash` | Built-in JSON reader |
| `requirements.lock` | Read directly as locked | Read directly as locked |
| `requirements.txt` | Read directly | Read directly |

Set `lockfile` (or `--lockfile`) to choose a specific file, or set `no_lock = true` (or `--no-lock`) to resolve from wheel metadata. When every exported line carries `--hash=`, hash checking turns on automatically. Extra `packages` install in a separate unhashed step unless `require_hashes = true` is set.

If Poetry 2 reports that `export` is missing, `vacpack` falls back to reading `poetry.lock` 2.1. Older `poetry.lock` files without `groups` require `poetry self add poetry-plugin-export`. Built-in readers skip `default-groups` in `pylock.toml` unless requested, and they reject unsupported VCS or local directory entries with a clear error.

Choose the wheel installer with `installer` (`"auto"`, `"uv"`, or `"pip"`). In `"auto"` mode, `vacpack` uses `uv` when installed and otherwise uses `pip`. On macOS targets, `vacpack` sets `MACOSX_DEPLOYMENT_TARGET` to `min_macos_version` when invoking `uv`.

Choose the project wheel builder with `builder` (`"auto"`, `"uv"`, `"pip"`, `"pdm"`, `"poetry"`, `"hatch"`, or `"build"`). When offline or custom index options are set, `"auto"` prefers `uv` or `pip` so those flags are honored. Projects with `[tool.uv] package = false`, `[tool.poetry] package-mode = false`, or `[tool.pdm] distribution = false` skip building a project wheel.

Set `cache_dir` (or `VACPACK_CACHE_DIR`) to keep downloaded launchers, Python archives, companion runtimes, and wheels in one portable folder. Use the same installer when copying a cache folder between machines, because `uv` stores packages under `uv/` and `pip` stores `.whl` files under `wheels/`.

## Optional Dependencies and Per-Target Overrides

Select optional dependencies with `extras` or `all_extras`, and select PEP 735 dependency groups, Poetry groups, PDM dev groups, or Pipenv categories with `groups`. Use short target names inside `[tool.vacpack.targets.<name>]` to override `extras`, `max_glibc`, `min_macos_version`, `wheel_platform`, or `sign` for one target:

```toml
[tool.vacpack]
name = "myapp"
entry_point = "myapp.cli:main"
project = "."
extras = ["postgres", "redis"]
groups = ["ops"]
cache_dir = ".vacpack-cache"
installer = "auto"
builder = "auto"

[tool.vacpack.targets.linux-arm64]
extras = ["postgres"]

[tool.vacpack.targets.macos-arm64]
min_macos_version = "15.0"
extras = []
```

Passing `--extra` or `--all-extras` on the CLI replaces both top-level and per-target `extras` for that run. Unknown extra names fail with a list of available extras, and `extras` are rejected with plain `requirements.txt`, `requirements.lock`, or `Pipfile.lock`. For PyPI packages passed through `--package`, keep standard bracket syntax such as `--package "myapp[postgres]"`.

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
