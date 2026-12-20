# Changelog

All notable changes to `vacpack` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- PEP 561 `py.typed` marker, `vacpack.__metadata__` (`__project__`, `__version__`), and `python -m vacpack` (`__main__.py`).
- `src/py/tests/{unit,integration}/` test layout with synthetic ELF64 `SHT_GNU_VERNEED` tests, CLI tests, and Go round-trip integration tests.
- Zensical documentation site (`zensical.toml`, `docs/`, `tools/docs/`), `prek` hooks, wheel/release verification scripts, and `zizmor`-hardened GitHub Actions workflows.

### Changed

- Extended runtime compatibility to Python 3.9–3.15 so legacy hosts can `pip install vacpack` and pack newer standalone Linux runtimes.
- Renamed `vacpack.errors` to `vacpack.exceptions` (clean pre-1.0 break) and exported `check_staged_glibc` in `vacpack.bundler.__all__`.
- Standardized static typechecking on `zuban` alongside Ruff `ALL`, `slotscheck`, and `codespell`.

## [0.1.0] - 2026-12-20

### Added

- Initial `vacpack` Python packager (`bundler`, `trailer`, `elf`, `targets`, `runtime_cache`, `cli`) and static `CGO_ENABLED=0` Go launcher stub (`VACPCK01` trailer format).
