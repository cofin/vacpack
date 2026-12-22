# Changelog

All notable changes to `vacpack` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-22

### Added

- Publish six platform-tagged wheels (each containing only its host launcher and `SHA256SUMS`), a binary-free `py3-none-any` fallback wheel, and a clean source distribution carrying `src/go/launcher/` without compiled binaries.
- Add pinned on-demand cross-target launcher resolution in `OnefileBundler.resolve_launcher` and `resolve_launcher_binary`, plus `OnefileBundler.load_launcher_manifest`, `OnefileBundler.launcher_status`, `LauncherStatus`, `VACPACK_LAUNCHER_BASE_URL`, and `vacpack launcher {status,fetch}`.
- Add `zstd` archive compression and extraction (`CompressionMode`, `PackConfig.compression`, `PackConfig.compression_level`, `PackConfig.resolve_compression`, `--compression`, `--compression-level`, and optional `vacpack[zstd]` extra using `backports.zstd` on Python 3.10 to 3.13). Both `OnefileBundler.assemble` and the Go launcher enforce an 8 MiB `zstd` window limit (including single-segment `Frame_Content_Size`).
- Add staged CPython runtime pruning (`PruneMode`, `PythonConfig.prune`, `--prune-python` with `none`, `standard`, and `minimal`) through `DistributionStager.prune_preinstalled_pip`, `DistributionStager.prune_python`, and `DistributionStager.prune_unused_libpython`.
- Add `ElfInspector.extract_needed` and `ElfInspector.has_section_headers` for `DT_NEEDED` inspection on Linux ELF64 binaries.
- Add `tools/scripts/build_wheels.py` (`manifest` and `stamp`), `verify_sdist`, `verify_distribution_set`, and `--require-full-set` in `tools/scripts/verify_wheels.py`.

### Changed

- **Breaking**: Offline cross-target builds now require a pre-warmed cache (`vacpack launcher fetch`) or `--custom-launcher`. Native host builds continue to work offline from the platform wheel.
- **Breaking**: Raise `TargetSpec.min_macos_version` and macOS wheel tags to `13.0` (`macosx_13_0_x86_64`, `macosx_13_0_arm64`) to match Go 1.27's `LC_BUILD_VERSION` header.
- Default `PythonConfig.prune` to `standard` for staged Python builds while leaving caller-supplied `bundle_dir` inputs untouched.
- Shrink the static Go launcher by replacing `encoding/json`, `debug/macho`, and `debug/pe` with direct `encoding/binary` header parsing and a reflection-free RFC 8259 `LaunchConfig` decoder, vendor Go 1.27.4's BSD-3-Clause `src/internal/zstd` decoder verbatim under `src/go/launcher/internal/zstd/`, and set the PEP 639 `license` expression to `MIT AND BSD-3-Clause`.
- Build launchers with `-trimpath -buildvcs=false -ldflags="-s -w -buildid="` and emit reproducible `.gz` copies alongside `SHA256SUMS`.
- Default the Hatch `archive` target in `HatchBuildRunner.run` to `.tar.zst` when `compression = "zstd"`.
- Resolve the target launcher in `Packer.run` before staging Python when producing an executable.

### Fixed

- Pass an explicit `compresslevel` (default `9`) to `gzip.GzipFile` in `OnefileBundler.archive` so Python 3.15 matches Python 3.9 to 3.14.
- Copy caller-supplied `bundle_dir` inputs before compiling bytecode in `Packer` so `compile_bytecode` never mutates `bundle_dir` in place.
- Skip all files under `/vacpack/_launchers/` in `CompatibilityChecker.verify_staged` across ELF, Mach-O, and PE targets.
- Detect `zstd` tar payloads by leading magic bytes in `ArchiveExtractor.extract` and support `backports.zstd` before falling back to the `zstd` CLI.
- Convert `urllib.error.URLError` failures in `ArchiveExtractor.download_verified` and launcher downloads into `VacpackError`.
- Pass `--no-cache` during `tools/scripts/check_release.py` `--find-links` smoke installs so rebuilt wheels at the same version are never served from cache.
- Normalize symlink targets with `as_posix()` in `ArchiveExtractor` when checking extracted symlinks on Windows, and install SHA-256-pinned Go 1.27.5 on macOS runners in `.github/actions/setup-go/action.yml`.

## [0.1.1] - 2026-12-20

### Fixed

- Pass `--python` instead of `--python-version` to `uv pip install` for free-threaded Python targets (`3.14t`, `3.15t`) so `uv` does not reject the trailing `t` suffix ([#5](https://github.com/cofin/vacpack/issues/5)).
- Split `uv pip install` into hash-verified requirements installation followed by `--no-deps --no-index` local wheel/project installation when `require_hashes=True` ([#6](https://github.com/cofin/vacpack/issues/6)).
- Strip staging directory prefixes (`-s <staging_dir>`) during bytecode compilation, exclude stdlib `test/` fixtures, tolerate third-party syntax fixtures while remaining strict on user/plugin code, and run bytecode compilation after `plugin.after_stage` ([#7](https://github.com/cofin/vacpack/issues/7)).
- Detect `python/install/` layouts in full `python-build-standalone` archives during `DistributionStager._locate_extracted_python_root` ([#8](https://github.com/cofin/vacpack/issues/8)).

### Changed

- Align `[tool.bumpversion]` and `make release` / `make pre-release` targets with the shared pre-release and offline lockfile workflow.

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
