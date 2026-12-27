# Changelog

All notable changes to `vacpack` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2026-12-27

### Added

- Add macOS universal (FAT Mach-O) executable support across `targets`, `macho`, `trailer`, `signing`, `bundler`, `config`, `packer`, `cli`, `distro`, and `HatchBuildRunner`, including `UNIVERSAL_DARWIN_TRIPLE`, `UNIVERSAL_DARWIN_ALIASES` (`macos-universal`, `darwin-universal`, `universal-apple-darwin`, `universal2-apple-darwin`), `UNIVERSAL_DARWIN_SLICES`, `TargetSpec.is_universal_darwin`, and `TargetSpec.universal_darwin` ([#13](https://github.com/cofin/vacpack/issues/13), [#15](https://github.com/cofin/vacpack/pull/15)).
- Add `FatSlice`, `is_fat_macho`, `MachOBinary.read_fat_slices`, `MachOBinary.find_payload_regions`, and `MachOBinary.create_fat_binary` (`create_fat_macho`) with 16 KiB slice alignment, automatic `FAT_MAGIC_64` fallback past 32-bit offsets, atomic streaming writes, and Java `.class` rejection ([#13](https://github.com/cofin/vacpack/issues/13), [#15](https://github.com/cofin/vacpack/pull/15)).
- Parse `FAT_MAGIC`, `FAT_CIGAM`, `FAT_MAGIC_64`, and `FAT_CIGAM_64` slices matching `runtime.GOARCH` in the static Go launcher (`src/go/launcher/trailer_format.go`) ([#13](https://github.com/cofin/vacpack/issues/13), [#15](https://github.com/cofin/vacpack/pull/15)).
- Add `vacpack combine` (`OnefileBundler.combine_universal` and `combine_universal`), `TrailerCodec.verify_all`, and `vacpack verify --arch` ([#13](https://github.com/cofin/vacpack/issues/13), [#15](https://github.com/cofin/vacpack/pull/15)).
- Warn when signing macOS outputs with a Developer ID identity (outside a custom `sign.command`) and no `entitlements` file while `bun`, `node`, or `wasmtime` is staged, naming `com.apple.security.cs.allow-jit` (and `com.apple.security.cs.disable-library-validation` when `sign_inner_macho` is disabled) ([#14](https://github.com/cofin/vacpack/issues/14), [#15](https://github.com/cofin/vacpack/pull/15)).
- Add `--verify-only` (`PackConfig.verify_only`) to run staging, dependency installation, plugins, entrypoint validation, and compatibility checks without resolving a launcher or writing output files ([#15](https://github.com/cofin/vacpack/pull/15)).
- Emit `bin/<name>` (POSIX) and `bin/<name>.cmd` (Windows) entrypoint wrappers via `OnefileBundler.render_relocatable_shim` for staged Python `--archive` and `--directory` outputs when the file does not already exist, scrubbing host Python, `VIRTUAL_ENV`, dynamic loader, and runtime cache variables and setting `<PREFIX>_RUNTIME_MODE=relocatable-archive` ([#15](https://github.com/cofin/vacpack/pull/15)).
- Document Apple Developer certificates, App Store Connect API keys, CI secrets, temporary keychain setup, and universal binary signing in `docs/usage/signing.md` ([#15](https://github.com/cofin/vacpack/pull/15)).

### Changed

- Bump `NODE_DEFAULT_VERSION` in `src/py/vacpack/runtimes.py` to `26.15.1` (Node.js 26 Active LTS) with verified `SHASUMS256.txt` digests across 7 targets, adding `x86_64-unknown-linux-musl` ([#12](https://github.com/cofin/vacpack/issues/12), [#15](https://github.com/cofin/vacpack/pull/15)).
- Update `RuntimeCache` to honor `<PREFIX>_RUNTIME_BASE`, clear `active_hash` and `runtime_binary`, and skip `prune()` in `relocatable-archive` mode unless `runtime_base` is explicitly set ([#15](https://github.com/cofin/vacpack/pull/15)).
- Update `ArtifactSigner.verify` to classify FAT Mach-O binaries as `darwin` and `MachOBinary.has_code_signature` to require a non-empty `LC_CODE_SIGNATURE` on every slice ([#13](https://github.com/cofin/vacpack/issues/13), [#15](https://github.com/cofin/vacpack/pull/15)).
- Write archives atomically with `0o644` permissions on POSIX, normalize tar member modes to `0o755` (directories and executables) and `0o644` (regular files), and call `os.fsync` before renaming assembled executables in `OnefileBundler.assemble` ([#15](https://github.com/cofin/vacpack/pull/15)).
- Upgrade locked development dependencies in `uv.lock` (`bracex`, `docutils`, `markdown-it-py`, `platformdirs`, `pymdown-extensions`, `pyyaml`, `urllib3`, `wcmatch`, `zensical`, and `zensical-ui`) ([#15](https://github.com/cofin/vacpack/pull/15)).
- Update `.github/workflows/update-runtimes.yml` to keep `chore/upstream-runtime-updates` as a single rolling pull request against the base branch, skip force-pushes when the parent commit and tree are unchanged, close the pull request and delete its branch after a full run when the base branch already matches upstream, check Bun and Node.js on scheduled runs, and run `zuban check` before committing ([#15](https://github.com/cofin/vacpack/pull/15)).
- Remove `.venv` caching from `.github/workflows/ci.yml` and `.github/workflows/docs.yml`, add `run_quality` and docs-only sync checks plus `twine check --strict` to `ci.yml`, pass `--prerelease` for hyphenated tags in `release.yml`, and install `--extra zstd` on macOS and Windows jobs in `ci-full.yml` ([#15](https://github.com/cofin/vacpack/pull/15)).

### Fixed

- Report `stagingDir` in the Go launcher missing-executable error message ([#15](https://github.com/cofin/vacpack/pull/15)).
- Switch `check_linux_releases` in `tools/scripts/sync_upstream_releases.py` from `pypa/manylinux` GitHub Releases to `quay.io` `manylinux_2_28_x86_64` tags ([#15](https://github.com/cofin/vacpack/pull/15)).
- Open relocatable wrapper files with `open(..., newline=...)` instead of `Path.write_text(..., newline=...)` in `Packer` for Python 3.9 compatibility, and normalize CLI help option formatting in `tools/docs/generate_cli_docs.py` across Python 3.9 to 3.15 ([#15](https://github.com/cofin/vacpack/pull/15)).

## [0.2.0] - 2026-12-22

### Added

- Publish six platform-tagged wheels (each containing only its host launcher and `SHA256SUMS`), a binary-free `py3-none-any` fallback wheel, and a clean source distribution carrying `src/go/launcher/` without compiled binaries.
- Add pinned on-demand cross-target launcher resolution in `OnefileBundler.resolve_launcher` (with `copy_bundled`) and `resolve_launcher_binary`, plus `OnefileBundler.load_launcher_manifest`, `OnefileBundler.launcher_status`, `LauncherStatus`, and `VACPACK_LAUNCHER_URL` (supporting `https://`, `http://`, and local `file://` mirrors, with `.gz` to raw fallback on HTTP 404 or missing files only).
- Add `vacpack download` (with repeatable `--target`, `--launchers`, `--all`, `--status`, and `--offline`), `Packer.download`, `download`, `DownloadResult`, `DistributionStager.download_python`, `DistributionStager.download_dependencies`, `DistributionStager.detect_lockfile`, `RuntimeStager.download_all`, and `RuntimeCache.default_download_root` (`--cache-dir` and `VACPACK_CACHE_DIR`).
- Add automatic lockfile detection (including parent `[tool.uv.workspace]` roots), tool-backed exporters, and pure-Python readers for `uv.lock`, `pylock.toml` (PEP 751), `pdm.lock`, `poetry.lock` 2.1, `Pipfile.lock`, `requirements.lock`, and `requirements.txt`, plus `--lockfile` and `--no-lock`.
- Add multi-tool wheel building (`BuilderMode`, `--builder`: `auto`, `uv`, `pip`, `pdm`, `poetry`, `hatch`, `build`) and wheel installation (`InstallerMode`, `--installer`: `auto`, `uv`, `pip`) with pure-Python PEP 440/508/751 target marker evaluation, full `pip --platform` tag expansion, unlocked cross-target `pip` resolution, `--index-url`, and `--extra-index-url`.
- Add optional dependency and group selection (`--extra`, `--all-extras`, `--group`, `PackConfig.extras`, `PackConfig.all_extras`, `PackConfig.groups`, `TargetOverride.extras`, `PackConfig.effective_extras`), `.python-version` reading (`PythonConfig.normalize_version`, `PythonConfig.read_version_file`), `[tool.poetry]` metadata fallback (`PackConfig.extract_project_table`), and non-package project skipping.
- Add `linux-amd64-musl`, `macos-amd64`, and `darwin-amd64` aliases to `TARGET_ALIASES`, short-name and alias support in `[tool.vacpack.targets.<name>]`, and configurable `min_macos_version` (`parse_macos_version`, `PackConfig.effective_min_macos`, `TargetOverride.min_macos_version`, `--min-macos`, `MACOSX_DEPLOYMENT_TARGET` forwarding to `uv`, and `CompatibilityChecker.verify_staged`).
- Add per-target `[tool.vacpack.targets.<name>.sign]` (`TargetOverride.sign`, `PackConfig.effective_sign`), `SignConfig.command` (`--sign-command`), `SignConfig.sign_inner_pe`, `SignConfig.notary_keychain` (`--notary-keychain`), `vacpack pack --sign-mode`, `ArtifactSigner.sign_staged_pe` (`sign_staged_pe_binaries`), `ArtifactSigner.collect_staged_macho`, `ArtifactSigner.find_signtool`, `ArtifactSigner.detect_target`, `MachOBinary.is_executable`, `PEBinary.has_signature`, and `PEBinary.strip_signature`.
- Write `<archive>.sha256` sidecar files alongside `--archive` outputs in `Packer.run`.
- Add `zstd` archive compression and extraction (`CompressionMode`, `PackConfig.compression`, `PackConfig.compression_level`, `PackConfig.resolve_compression`, `--compression`, `--compression-level`, and optional `vacpack[zstd]` extra using `backports.zstd` on Python 3.10 to 3.13). Both `OnefileBundler.assemble` and the Go launcher enforce an 8 MiB `zstd` window limit (including single-segment `Frame_Content_Size`).
- Add staged CPython runtime sizing (`PythonSize`, `PythonConfig.size`, `--python-size` with `full`, `standard`, and `minimal`) through `DistributionStager.prune_preinstalled_pip`, `DistributionStager.prune_python`, and `DistributionStager.prune_unused_libpython`.
- Add `ElfInspector.extract_needed` and `ElfInspector.has_section_headers` for `DT_NEEDED` inspection on Linux ELF64 binaries.
- Add `tools/scripts/build_wheels.py` (`manifest` and `stamp`), `verify_sdist`, `verify_distribution_set`, and `--require-full-set` in `tools/scripts/verify_wheels.py`.

### Changed

- **Breaking**: Offline cross-target builds now require a pre-warmed cache (`vacpack download`) or `--custom-launcher`. Native host builds continue to work offline from the platform wheel.
- **Breaking**: Raise `TargetSpec.min_macos_version` and macOS wheel tags to `13.0` (`macosx_13_0_x86_64`, `macosx_13_0_arm64`) to match Go 1.27's `LC_BUILD_VERSION` header.
- Default `PythonConfig.size` to `standard` for staged Python builds while leaving caller-supplied `bundle_dir` inputs untouched.
- Reject unknown keys, `host`, `native`, and duplicate aliases in `[tool.vacpack.targets]`, and list the eight short target names in `TargetSpec.resolve` errors.
- Keep `RuntimeCache.default_download_root` independent of `VACPACK_RUNTIME_HOME`, and scale the `zstd` CLI timeout with uncompressed tar size.
- Simplify CLI help text and shorten the `Advanced / Custom Provenance` option group heading to `Advanced`.
- Shrink the static Go launcher by replacing `encoding/json`, `debug/macho`, and `debug/pe` with direct `encoding/binary` header parsing and a reflection-free RFC 8259 `LaunchConfig` decoder, vendor Go 1.27.4's BSD-3-Clause `src/internal/zstd` decoder verbatim under `src/go/launcher/internal/zstd/`, and set the PEP 639 `license` expression to `MIT AND BSD-3-Clause`.
- Build launchers with `-trimpath -buildvcs=false -ldflags="-s -w -buildid="` and emit reproducible `.gz` copies alongside `SHA256SUMS`.
- Default the Hatch `archive` target in `HatchBuildRunner.run` to `.tar.zst` when `compression = "zstd"`.
- Resolve the target launcher in `Packer.run` before staging Python when producing an executable.

### Fixed

- Pass an explicit `compresslevel` (default `9`) to `gzip.GzipFile` in `OnefileBundler.archive` so Python 3.15 matches Python 3.9 to 3.14.
- Copy caller-supplied `bundle_dir` inputs before compiling bytecode or signing inner Mach-O/PE binaries in `Packer` so `bundle_dir` is never mutated in place.
- Check `xcrun notarytool submit --output-format json --wait` for `status == "Accepted"`, fetch `notarytool log` on failure, reject ad-hoc notarization, and include signed inner Mach-O files in the notarization archive when `sign_inner_macho` is enabled.
- Update `ArtifactSigner.sign_staged_macho` to honor `mode="adhoc"`, sign deepest paths first, restore read-only modes, and pass `--entitlements` only to `MH_EXECUTE` binaries.
- Support `signtool` `/f` (`.pfx`/`.p12`), `/sha1` (40-hex thumbprint), Windows SDK lookup, and `VACPACK_SIGN_PASSWORD` (redacted on `signtool`, `0o600` `-readpass` file on `osslsigncode`), with `stdin=DEVNULL` on signing subprocesses.
- Auto-detect binary targets in `vacpack sign`, refresh existing `<artifact>.sha256` sidecars after in-place signing, report `codesign -dvv` authority details in `ArtifactSigner.verify`, always recompute `PackResult.output_sha256` after in-place signing, and strip trailing Authenticode signatures from pre-signed PE launchers in `OnefileBundler.assemble`.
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
