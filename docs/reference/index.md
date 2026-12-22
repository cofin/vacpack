# API & CLI Reference

Public Python modules, optional build extensions, and generated CLI documentation for `vacpack`:

- [Configuration](config.md): `TomlReader`, `PackConfig`, `TargetOverride`, `PythonConfig`, `AssetConfig`, `RuntimeConfig`, `SignConfig`, `PackResult`, `DownloadResult`, `load_pack_config`, `parse_glibc_version`, `parse_macos_version`, `format_tauri_sidecar_name`
- [Packer & Plugins](packer.md): `Packer`, `pack`, `download`, `VacpackPlugin`, `BaseVacpackPlugin`, `PackContext`, `PluginRegistry`, `discover_plugins`
- [Staging & Compatibility](staging.md): `DistributionStager`, `ArchiveExtractor`, `AssetStager`, `RuntimeStager`, `CompatibilityChecker`
- [Binary Containers & Signing](signing.md): `ArtifactSigner`, `SignatureReport`, `MachOBinary`, `PEBinary`, `sign_staged_macho_binaries`, `sign_staged_pe_binaries`
- [Bundler](bundler.md): `OnefileBundler`, `archive_distribution`, `assemble_onefile`, `check_staged_glibc`, `resolve_launcher_binary`, `verify_file_sha256`
- [Trailer](trailer.md): `LaunchConfig`, `TrailerCodec`, `TrailerInfo`, `encode_trailer`, `verify_onefile_trailer`, `extract_payload_archive`
- [ELF Inspection](elf.md): `ElfInspector`, `extract_elf_glibc_versions`, `extract_elf_machine`, `extract_elf_interp`, `extract_elf_runpaths`, `verify_elf_glibc_ceiling`
- [Targets](targets.md): `ArtifactPin`, `TargetSpec`, `TARGET_SPECS`, `TARGET_ALIASES`, `guess_target`, `resolve_target`
- [Runtime Cache](runtime-cache.md): `RuntimeCache`, `RuntimeCacheEntry`, `RuntimeEnvironmentReport`, `RuntimePruneReport`, `default_runtime_base`, `inspect_runtime_environment`, `prune_runtime_cache`
- [Build Extensions](extensions.md): Optional lazy Hatchling extension (`vacpack.extensions.hatch`: `HatchBuildRunner`, `hatch_register_builder`)
- [Exceptions](exceptions.md): `VacpackError`, `VacpackIntegrityError`
- [CLI Reference](cli.md): Generated from the `vacpack` CLI parser
