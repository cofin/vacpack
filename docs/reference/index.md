# API & CLI Reference

Public Python modules and generated CLI documentation for `vacpack`:

- [Bundler](bundler.md) — `PackConfig`, `archive_distribution`, `assemble_onefile`, `check_staged_glibc`, `compile_go_launcher`, `resolve_stub_binary`, `verify_file_sha256`
- [Trailer](trailer.md) — `LaunchConfig`, `TrailerInfo`, `encode_trailer`, `verify_onefile_trailer`, `extract_payload_archive`
- [ELF Inspection](elf.md) — `extract_elf_glibc_versions`, `verify_elf_glibc_ceiling`
- [Targets](targets.md) — `ArtifactPin`, `TargetSpec`, `TARGET_SPECS`, `guess_target`, `resolve_target`
- [Runtime Cache](runtime-cache.md) — `RuntimeCacheEntry`, `RuntimeEnvironmentReport`, `RuntimePruneReport`, `inspect_runtime_environment`, `prune_runtime_cache`
- [Exceptions](exceptions.md) — `VacpackError`, `VacpackIntegrityError`
- [CLI Reference](cli.md) — Generated from `vacpack.cli._build_parser()`
