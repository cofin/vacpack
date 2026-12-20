# API & CLI Reference

Public Python modules and generated CLI documentation for `vacpack`:

- [Bundler](bundler.md) — `OnefileBundler`, `archive_distribution`, `assemble_onefile`, `check_staged_glibc`, `resolve_launcher_binary`, `verify_file_sha256`
- [Trailer](trailer.md) — `LaunchConfig`, `TrailerCodec`, `TrailerInfo`, `encode_trailer`, `verify_onefile_trailer`, `extract_payload_archive`
- [ELF Inspection](elf.md) — `ElfInspector`, `extract_elf_glibc_versions`, `extract_elf_machine`, `extract_elf_interp`, `extract_elf_runpaths`, `verify_elf_glibc_ceiling`
- [Targets](targets.md) — `ArtifactPin`, `TargetSpec`, `TARGET_SPECS`, `TARGET_ALIASES`, `guess_target`, `resolve_target`
- [Runtime Cache](runtime-cache.md) — `RuntimeCache`, `RuntimeCacheEntry`, `RuntimeEnvironmentReport`, `RuntimePruneReport`, `default_runtime_base`, `inspect_runtime_environment`, `prune_runtime_cache`
- [Exceptions](exceptions.md) — `VacpackError`, `VacpackIntegrityError`
- [CLI Reference](cli.md) — Generated from `vacpack.cli._build_parser()`

Additional high-level modules exported from top-level `vacpack`:

- `vacpack.config`: `TomlReader`, `PackConfig`, `TargetOverride`, `PythonConfig`, `AssetConfig`, `RuntimeConfig`, `SignConfig`, `PackResult`, `load_pack_config`, `format_tauri_sidecar_name`
- `vacpack.packer` & `vacpack.plugins`: `Packer`, `pack`, `VacpackPlugin`, `BaseVacpackPlugin`, `PackContext`, `PluginRegistry`, `discover_plugins`
- `vacpack.distro`, `vacpack.assets`, `vacpack.runtimes`, `vacpack.compat`: `DistributionStager`, `ArchiveExtractor`, `AssetStager`, `RuntimeStager`, `CompatibilityChecker`
- `vacpack.macho`, `vacpack.pe`, `vacpack.signing`: `MachOBinary`, `PEBinary`, `ArtifactSigner`, `SignatureReport`

Optional build-tool extensions (loaded lazily via entry points, not imported from top-level `vacpack`):

- `vacpack.extensions.hatch`: `HatchBuildRunner`, `hatch_register_builder` (`hatch build -t onefile` / `hatch build -t vacpack`)
