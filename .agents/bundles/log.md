# Lifecycle Log

## 2026-12-22

- 2026-12-22 `review`: Ran 4-reviewer `bb-review` over `origin/main..60d5fdc` (conformance, quality, simplify, repo-review-python-packager); fixed `file://` UNC/host validation, requirements option parsing and offline URL checks, `pip --abi` and 3.13+ free-threaded detection, `uv` `MACOSX_DEPLOYMENT_TARGET` support, URL credential and timeout `__context__` redaction, `--requirements` lockfile export reuse, `uv` workspace segment globs, notarization path validation, `download` CLI defaults, corrupt wheel handling, docs, and OKF citations.
- 2026-12-22 `archive`: simple-project-packaging (Simple Project Packaging and Multi-Tool Support (0.2.0)) — 19 task(s) closed; removed from specs/
- 2026-12-22 `sync`: Closed 0 task(s), recorded 0 commit(s), freed 0 claim(s), updated 1 file(s).
- 2026-12-22 `spec`: Created simple-project-packaging (Simple Project Packaging and Multi-Tool Support (0.2.0)).
- 2026-12-22 `archive`: smaller-payloads (Reduce vacpack Package and Output Payload Sizes) — 7 task(s) closed; removed from specs/
- 2026-12-22 `spec`: Created smaller-payloads (Reduce vacpack Package and Output Payload Sizes).

## 2026-12-20

- 2026-12-20 `review`: Ran 5-reviewer `bb-review` over `54ade0f..5e009ad` (3 critical, 17 unique important, 10 minor groups, and 14 equivalent simplify cuts). Promoted `branding-and-readme-conventions` into `knowledge/` and refreshed bundle hygiene.
- 2026-12-20 `setup`: Aligned OKF v0.3 bundle (`normalized_setup_state`, `updated_bundle_index`, `updated_gitignore`).
- **archive**: `cross-platform-api-and-signing` — Cross-Platform Packaging, Standalone API, Companion Runtimes & Binary Signing.
- **review**: Completed full-flow independent review (`code-reviewer`, `quality-reviewer`, `go-launcher-reviewer`). Adopted valid CI, Mach-O closed-form signature sizing, docs accuracy, and spec-sync findings.
- Approved and locked `specs/cross-platform-api-and-signing/spec.md` (`plan_revision: 3`, `status: stable`, `state: planned`). Added downstream standalone-packaging refinements (offline wheelhouse, `PackConfig.directory`, `exec_relpath`/`python_script`, `${BUNDLE_ROOT}` expansion, loader env scrubbing, `3.14t`/`3.15t` handling, sorted tar walks) and target overrides (`uv_platform`, `max_glibc`).
- Drafted 4-chapter, 15-task specification `specs/cross-platform-api-and-signing/spec.md` covering 8-target cross-platform packaging (Linux gnu/musl, macOS, Windows) and OS-standard runtime caches. Included `PackSpec`/`Packer`/`VacpackPlugin`, lazy Hatchling builders, pinned PBS/`--python-build`/`uv` staging, asset hooks, opt-in `bun`/`node` runtimes, cross-platform Go launcher, and Mach-O/PE/Linux signing.
- **archive**: `project-structure-alignment` — Project Structure, Naming, Zuban Quality Stack, Docs & CI Alignment.
- Finished `project-structure-alignment`: Full Release Check passed (`make check`, `make verify-wheels`, `make release-smoke`, `make docs`, `make zizmor`, `no_future_annotations.py`). Recorded ADR-002 and captured `uv_build` root-anchored `source-exclude` and `SHA256SUMS` gotchas.
- Completed `project-structure-alignment:ch03-docs-and-ci`: added Zensical docs site and `tools/docs/` verifiers, and extended zero-dependency runtime support to Python 3.9–3.15. Verified `.github/` workflows (`zizmor` clean) and synced `AGENTS.md`, OKF knowledge, skills, and subagents.
- Completed `project-structure-alignment:ch02-tooling-and-quality`: upgraded `pyproject.toml` to `zuban`, Ruff `ALL`, `slotscheck`, `codespell`, `prek`, `zizmor`, `twine`, and `zensical`. Added `tools/{hooks,scripts}/` and `Makefile`, fixed root-anchored `uv_build` excludes, and verified `make lint-py`, `make test-unit`, `make verify-wheels`, and `make release-smoke`.
- Completed `project-structure-alignment:ch01-package-and-tests`: renamed `errors.py` to `exceptions.py`, exported `check_staged_glibc`, added `py.typed`/`__metadata__.py`/`__main__.py`, and organized unit and integration tests.
- Created 3-chapter, 12-task specification `specs/project-structure-alignment/spec.md` covering package/test hygiene (`exceptions.py`), `zuban`/`ruff`/`prek` quality checks, Zensical docs, and checked GitHub Actions.
- Added open research brief `research/project-structure-and-naming_20261220.md` auditing 15 sibling repositories and proposing folder structure and naming conventions for `vacpack`.
- Aligned bundle setup: synced `knowledge/workflow.md` checks, added domain/pattern/gotcha/ADR knowledge chapters, enriched skill references and checklists, and upgraded `.agents/agents/*.md` with `skills:` lists.
- Initialized OKF v0.3 bundle, skills, and paired subagents.
