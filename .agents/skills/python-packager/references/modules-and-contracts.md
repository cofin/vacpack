# Python Packager Modules & Contracts

## Public Module Map (Class-First Architecture)

- `src/py/vacpack/targets.py`: `TargetSpec`, `ArtifactPin`, `TARGET_SPECS` (8 triples: Linux gnu/musl, macOS, Windows x x86_64/aarch64), `TARGET_ALIASES`, `guess_target`, `resolve_target`.
- `src/py/vacpack/runtime_cache.py`: `RuntimeCache` (including `RuntimeCache.default_download_root` with `VACPACK_CACHE_DIR` override), `RuntimeCacheEntry`, `RuntimeEnvironmentReport`, `RuntimePruneReport`, `default_runtime_base`, `inspect_runtime_environment`, `prune_runtime_cache`. Matches Go `os.UserCacheDir()` across Linux, macOS, and Windows with `<PREFIX>_RUNTIME_HOME` override.
- `src/py/vacpack/config.py`: `TomlReader` (`tomllib` on 3.11+ or optional `vacpack[toml]` on 3.9–3.10), `TargetOverride`, `PythonConfig`, `PythonSize`, `InstallerMode`, `BuilderMode`, `AssetConfig`, `RuntimeConfig`, `SignConfig`, `PackConfig`, `PackResult`, `DownloadResult`, `load_pack_config`, `load_toml_file`, `parse_glibc_version`, `parse_macos_version`, `format_tauri_sidecar_name`.
- `src/py/vacpack/plugins.py` & `src/py/vacpack/packer.py`: `PackContext`, `VacpackPlugin`, `BaseVacpackPlugin`, `PluginRegistry`, `discover_plugins`, `Packer`, `pack`, `download`.
- `src/py/vacpack/extensions/hatch.py`: `HatchBuildRunner`, `hatch_register_builder` (decorated with Hatch's `pluggy` `hatch_impl` marker; lazy-imports `hatchling` so `dependencies = []` stays zero-dep).
- `src/py/vacpack/distro.py`, `_markers.py`, `_tooling.py`: `ArchiveExtractor` (confined `.tar.gz`/`.zip`/`.tar.zst` on Python 3.9–3.15), `DependencyRunResult`, `DistributionStager` (56 verified PBS `20260807` SHA-256 digests across `3.11`–`3.15t`, local `--python-build`, lockfile detection/export/readers, multi-tool builders, `uv` and `pip` installers, PEP 440 versions and PEP 508/751 markers, and bytecode compilation).
- `src/py/vacpack/assets.py`: `AssetStager`, `run_asset_stage` (`shell=False` build commands + confined filtered mounts).
- `src/py/vacpack/runtimes.py`: `RuntimeStager`, `SUPPORTED_JS_RUNTIMES = ("bun", "node")` (verified Bun `v1.5.0` & Node `v22.14.0` pins; Deno excluded, custom archives via `RuntimeConfig.path` (`path` or `url` + `sha256`)).
- `src/py/vacpack/elf.py` & `src/py/vacpack/compat.py`: `ElfInspector` (`extract_machine`, `extract_interp`, `extract_runpaths`, `extract_glibc_versions`, `verify_glibc_ceiling`) and `CompatibilityChecker` (ELF64, Mach-O 64-bit/fat per-slice, PE machine, host-path leak checks).
- `src/py/vacpack/macho.py`, `src/py/vacpack/pe.py`, `src/py/vacpack/signing.py`: `MachOBinary` (`__VACPACK`/`__payload` injection before `__LINKEDIT` + pure-Python big-endian ad-hoc `LC_CODE_SIGNATURE`), `PEBinary` (`DataDirectory[4]` `pad in 0..7` + `VACPCK01` probe, `has_signature`, `strip_signature`), `SignatureReport`, `ArtifactSigner` (`codesign`/notarytool, `signtool`/`osslsigncode`, `cosign`/`gpg`, custom `SignConfig.command`), `sign_staged_pe_binaries`.
- `src/py/vacpack/trailer.py` & `src/py/vacpack/bundler.py`: `LaunchConfig` (v1 + optional `path_prepend`, `extra_env`, `python_script`, `exec_relpath`, `working_dir`, `python_path`), `TrailerInfo`, `TrailerCodec` (format-aware ELF/Mach-O/PE), `OnefileBundler` (deterministic `sorted()` archiving, POSIX `0o755` exec bits, Windows symlink rejection, Mach-O/EOF assembly).
- `src/py/vacpack/cli.py`: `CliApp`, `main(argv)` with `pack`, `download`, `verify`, `sign`, and `runtime {status,prune}`. Catches `VacpackError`, prints to stderr, returns `1`.

## Anti-Patterns to Avoid

- Do not add runtime dependencies to `pyproject.toml` (`dependencies = []`; only optional extras `hatch`, `toml`, and `zstd`).
- Use Python 3.9 stdlib `Optional[T]` and `Union[A, B]` alongside PEP 585 generic builtins (`list[str]`, `tuple[int, int]`), reserving quoted string annotations for forward references. Do not use PEP 604 `X | Y` or `"X | Y"`, `dataclass(slots=True)`, parenthesized `with`, PEP 695 `type` aliases, `from __future__ import annotations`, or inline `#` comments in `src/py/vacpack/*.py`.
- Avoid `"stub"` and Go-in-Python-land phrasing in Python CLI help, Python API names, and user guides; Go references are permitted in architecture and source-build docs covering `src/go/launcher/`.
- Do not mock filesystem I/O in `src/py/tests/`; use real files in `tmp_path` and `monkeypatch.setenv`.
