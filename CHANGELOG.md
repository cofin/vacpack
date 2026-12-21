# Changelog

All notable changes to `vacpack` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-20

Initial release merged in [#1](https://github.com/cofin/vacpack/pull/1).

### Added

- Zero-dependency Python 3.9 to 3.15 packager (`PackConfig`, `Packer`, `pack`, `TomlReader`, `DistributionStager`, `AssetStager`, `RuntimeStager`, `CompatibilityChecker`, `OnefileBundler`, `TrailerCodec`, `ElfInspector`, `TargetSpec`, `RuntimeCache`, `ArtifactSigner`, `MachOBinary`, `PEBinary`, and `vacpack.extensions.hatch`).
- Static `CGO_ENABLED=0` Go 1.24+ native launcher (`src/go/launcher/`) with `VACPCK01` trailer parsing across ELF EOF, Mach-O `__VACPACK`/`__payload`, and PE `DataDirectory[4]`. Includes OS cache locking, confined `os.OpenRoot` extraction, and scrubbed process handoff.
- PEP 561 `py.typed` marker, `vacpack.__metadata__` (`__project__`, `__version__`), `python -m vacpack` (`__main__.py`), and `check_staged_glibc` in `vacpack.bundler.__all__`.
- Unit and integration tests under `src/py/tests/` and `src/go/launcher/*_test.go`, including synthetic ELF64 `SHT_GNU_VERNEED` tests, CLI tests, and Go round-trip tests.
- Zensical documentation site (`zensical.toml`, `docs/`, `tools/docs/`), wheel and release verification scripts, `prek` hooks, and `zizmor`-checked GitHub Actions workflows.
- Static checks configured with `zuban`, Ruff `ALL`, `slotscheck`, and `codespell`.

### Fixed

- Add cryptographic verification reporting (`SignatureReport.verified`), detached `cosign` verification flags on `vacpack verify --check-signature`, and non-zero exit when unsigned or unverified.
- Reject `GLIBC_*` shared objects on `musl` targets and `musl` interpreters on `gnu` targets in pure-Python compatibility checks.
- Scrub all `LD_*` and `DYLD_*` variables at launch and prevent `extra_env` from overriding launcher-owned `<PREFIX>_RUNTIME_*` keys.
- Align documentation with current CLI flags, `PackResult.output_sha256`, `LaunchConfig.extra_env`, and compatibility check behavior.
- Make GitHub Release workflow publishing repository-aware and idempotent with non-cancelling concurrency.
