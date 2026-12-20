# Python Packager Modules & Contracts

## Public Module Map

- `src/py/vacpack/trailer.py`: `LaunchConfig`, `TrailerInfo`, `encode_trailer`, `verify_onefile_trailer`, `extract_payload_archive`.
  - Binary trailer layout at EOF: `[.tar.gz payload][UTF-8 LaunchConfig JSON][uint32 LE config_size][8B "VACPCK01" + uint64 LE payload_size + 32B raw SHA-256]`.
  - `MAX_CONFIG_SIZE = 64 * 1024`; `CONFIG_LEN_STRUCT = struct.Struct("<I")`; `TRAILER_STRUCT = struct.Struct("<8sQ32s")`.
  - `LaunchConfig.normalized()` rejects empty or `/` / `\` / whitespace `app_name`, empty or whitespace `python_module`, and empty `python_minor`. Defaults `env_prefix` to `app_name.replace("-", "_").upper()`, `python_relpath` to `"python/bin/python3"`, and `extension_subdir` to `"python/share/<app_name>/extensions"`.
- `src/py/vacpack/bundler.py`: `PackConfig`, `archive_distribution`, `assemble_onefile`, `resolve_launcher_binary`, `check_staged_glibc`, `verify_file_sha256`.
  - `archive_distribution` produces deterministic `.tar.gz` archives (`gzip.GzipFile(filename="", mtime=0)`, `uid=0`, `gid=0`, `uname=""`, `gname=""`, `mtime = SOURCE_DATE_EPOCH or 0`).
  - `assemble_onefile` writes `.<name>.tmp`, sets `0o755`, atomically replaces `output_path`, cleans up `.tmp` on failure, and optionally writes `<output_path>.sha256`.
  - `resolve_launcher_binary` checks explicit `--launcher` first, then `src/py/vacpack/_launchers/vacpack-launcher-<go_os>-<go_arch>`.
- `src/py/vacpack/elf.py`: `extract_elf_glibc_versions`, `verify_elf_glibc_ceiling`.
  - Pure-Python ELF64 `SHT_GNU_VERNEED` (`0x6FFFFFFE`) parser enforcing `TargetSpec.max_glibc` (`(2, 28)` for `manylinux_2_28`). Ignores non-ELF64 files and symlinks.
- `src/py/vacpack/targets.py`: `TARGET_SPECS`, `TargetSpec`, `ArtifactPin`, `guess_target`, `resolve_target`.
  - Supported Linux triples: `x86_64-unknown-linux-gnu` (`amd64`) and `aarch64-unknown-linux-gnu` (`arm64`), pinned to CPython `3.13.15` (`PBS_RELEASE_TAG = "20260807"`).
  - `guess_target()` intentionally raises `VacpackError` on non-Linux hosts; pass an explicit target triple on macOS.
- `src/py/vacpack/runtime_cache.py`: `inspect_runtime_environment`, `prune_runtime_cache`, `RuntimeCacheEntry`, `RuntimeEnvironmentReport`, `RuntimePruneReport`.
  - Resolves `<PREFIX>_RUNTIME_HOME` or `~/.<app_name>/runtime`. Prunes inactive `runtime-cas`, inactive `.lock`, and `.extract-*` entries while keeping active hashes and `other` files.
- `src/py/vacpack/__metadata__.py`: `__project__ = "vacpack"`, `__version__ = "0.1.0"` (synced by `bump-my-version` alongside `pyproject.toml` and `uv.lock`).
- `src/py/vacpack/__main__.py`: `run_cli() -> NoReturn` powering `python -m vacpack`.
- `src/py/vacpack/py.typed`: PEP 561 typed package marker.
- `src/py/vacpack/exceptions.py`: `VacpackError(RuntimeError)` and `VacpackIntegrityError(VacpackError)`.
- `src/py/vacpack/cli.py`: `main(argv)` with subcommands `pack`, `verify`, and `runtime {status,prune}`. Catches `VacpackError`, prints to stderr, and returns `1`.

## Anti-Patterns to Avoid

- Do not add runtime dependencies to `pyproject.toml` (`dependencies = []`).
- Use Python 3.9 stdlib `Optional[T]` and `Union[A, B]` alongside PEP 585 generic builtins (`list[str]`, `tuple[int, int]`), reserving quoted string annotations for forward references such as `"LaunchConfig"`. Do not use PEP 604 `X | Y` or `"X | Y"`, `dataclass(slots=True)`, parenthesized `with`, PEP 695 `type` aliases, `from __future__ import annotations`, or inline `#` comments in `src/py/vacpack/*.py`.
- Do not write directly to the final onefile output path without atomic temp-file replacement.
- Do not mock filesystem I/O in `src/py/tests/`; use real files in `tmp_path` and `monkeypatch.setenv`.
