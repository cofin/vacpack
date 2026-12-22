---
type: gotcha
title: "Binary & Runtime Gotchas"
description: "Non-obvious operational footguns in cross-platform onefile assembly, Mach-O/PE signing, tar confinement, and uv_build wheels."
status: stable
tags: [gotchas, binary, security, runtime, signing]
generated:
  by: "tool:bb-setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:bb-review"
    at: "2026-12-22T15:05:00Z"
    commit: "60d5fdc"
sources:
  - id: readme
    resource: "repo:README.md"
    title: "Binary layout and usage"
  - id: py_compile
    resource: "repo:Makefile"
    title: "Static 6-launcher build flags in Makefile"
  - id: py_macho
    resource: "repo:src/py/vacpack/macho.py::MachOBinary"
    title: "Mach-O __LINKEDIT and ad-hoc signing invariants"
  - id: py_pe
    resource: "repo:src/py/vacpack/pe.py::PEBinary"
    title: "PE Authenticode 0-7 zero-pad probe"
  - id: go_extract
    resource: "repo:src/go/launcher/tar_extract.go::extractTarSafely"
    title: "Two-pass symlink and Windows tar confinement"
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "uv_build source-exclude and wheel-exclude configuration"
  - id: py_tooling
    resource: "repo:src/py/vacpack/_tooling.py::DependencyRunner"
    title: "Lockfile export, multi-tool builders, and uv/pip installer flows"
  - id: py_distro
    resource: "repo:src/py/vacpack/distro.py::DistributionStager"
    title: "Python runtime staging and marker version normalization"
  - id: py_signing
    resource: "repo:src/py/vacpack/signing.py::ArtifactSigner"
    title: "Cross-platform signing, notarization, and verification"
---

# Binary & Runtime Gotchas

<!-- truth: start -->
- Never run `strip` or `objcopy` on an assembled Linux ELF onefile binary; strip only the Go launcher via `-ldflags="-s -w"`.
- On macOS Apple Silicon (`darwin-arm64`), `__LINKEDIT` MUST remain the final Mach-O segment and a valid `LC_CODE_SIGNATURE` (ad-hoc or Developer ID) MUST be present or the kernel kills execution with `SIGKILL (137)`.
- On Windows Authenticode-signed PE binaries, never trim trailing `0x00` bytes blindly before `DataDirectory[4]`: a payload SHA-256 digest can end in `0x00`, so always probe `pad` in `0..7` checking both zero padding bytes and `VACPCK01` magic.
- `src/py/vacpack/_launchers/` is gitignored; local `assemble_onefile()` calls require `make build-launchers` or an explicit `launcher_path`.
- Anchor `uv_build` root `source-exclude` globs with `/` (`/.cache/**`, `/.agents/**`, `/src/py/vacpack/_launchers/vacpack-launcher-*`). Keep `SHA256SUMS` out of `wheel-exclude` so every wheel and sdist carries the pinned manifest, and exclude `/src/go/launcher/**` from wheels only.
<!-- truth: end -->

## Footguns & Mitigations

- **Stripping assembled ELF executables destroys the trailer**: `strip` and `objcopy` discard bytes after EOF.[^readme] Strip the static launcher beforehand with `-ldflags="-s -w"` in `make build-launchers`.[^py_compile]
- **Mach-O `__LINKEDIT` and `CS_CodeDirectory` layout**: `MachOBinary.inject_payload` strips stale `LC_CODE_SIGNATURE`, inserts `__VACPACK`/`__payload` immediately before `__LINKEDIT`, shifts all 9 offset-bearing load commands by the page-aligned delta (`0x4000` arm64 / `0x1000` x86_64), computes the closed-form SuperBlob size (`_adhoc_signature_size`), and emits an 88-byte big-endian `CS_CodeDirectory` v`0x20400` header (`>IIIIIIIIIBBBBIIIIQQQQ`).[^py_macho]
- **Post-signing `.sha256` recomputation**: In-place signing (`codesign`, `signtool`, `osslsigncode`) mutates executable bytes. Always compute `output_sha256` and write `<binary>.sha256` after `ArtifactSigner.sign()` finishes (`Packer._emit_outputs`). `SignatureReport.verified` separates signature presence from cryptographic verification.[^py_macho]
- **Protocol class checks & wheel extra markers**: `isinstance(cls, VacpackPlugin)` evaluates `True` on a class object implementing the protocol methods; check `isinstance(loaded, type)` before `isinstance(loaded, VacpackPlugin)` in `PluginRegistry._instantiate`. In `verify_wheels.py`, match optional extras in combined markers (`python_full_version < '3.11' and extra == 'toml'`) with regex `\bextra\s*==` rather than `startswith("extra ==")`.[^pyproject]
- **Cross-OS GitHub Actions Go setup & fork PR cache cleanup**: On `windows-latest`, `python3` in Git Bash may point to the Microsoft Store stub before `setup-uv` runs, so `.github/actions/setup-go/action.yml` parses `go version` in pure Bash on macOS/Windows. Guard `cache-cleanup.yml` on `github.event.pull_request.head.repo.full_name == github.repository` so fork PR closures do not fail with `403 Forbidden`.[^py_compile]
- **PE Authenticode padding vs digests ending in `0x00`**: `PEBinary.find_trailer_end` and Go `locatePEBounds` check `pad` in `0..7` requiring both all `0x00` padding bytes and `VACPCK01` magic at `cert_offset - pad - 48`.[^py_pe]
- **Multi-hop relative symlink escapes & Windows tar hazards**: `extractTarSafely` rejects Windows drive letters, UNC paths, reserved device names (`CON`..`LPT9`), and trailing dots/spaces on ALL OSes, and runs two-pass `verifySymlinkWithin` (40-hop cap).[^go_extract]
- **`uv_build` unanchored `source-exclude` produces empty wheels from sdist**: Always anchor root-only excludes with a leading slash (`/.cache/**`, `/.agents/**`, `/.github/**`, `/docs/**`, `/tools/**`, `/site/**`, `/src/py/vacpack/_launchers/vacpack-launcher-*`). Because `uv_build` applies `source-exclude` to both sdist and wheel, compiled launchers stay out of both base artifacts while `SHA256SUMS` ships in both. In `verify_wheels.py`, forbid `entry.startswith("src/go/")` rather than `"/src/go/" in entry` because PEP 639 places `license-files` at `.dist-info/licenses/src/go/launcher/internal/zstd/LICENSE`.[^pyproject]
- **`gzip.GzipFile` default level changed on Python 3.15**: Python 3.9 to 3.14 default `compresslevel` to `9`, while Python 3.15 defaults to `6`. Always pass an explicit `compresslevel` (default `9`) in `OnefileBundler.archive`.[^pyproject]
- **`zstd` 8 MiB window limit and multi-frame caveat**: The vendored Go 1.27.4 `internal/zstd` decoder clamps `windowSize` to 8 MiB (RFC 8878). Both `OnefileBundler.assemble` and Go `openPayloadReader` inspect the first standard frame (after any leading skippable frames) and reject frames whose window (or single-segment `Frame_Content_Size`) exceeds 8 MiB. Later concatenated frames in a multi-frame stream are not rejected up front and fail during extraction with `offset past window` if a back-reference exceeds 8 MiB; avoid `--ultra` and `--long`. Also note `internal/zstd` was copied from `go1.27.4` and verified on Go 1.27 (`go.mod` stays `go 1.24`, not yet tested on an older Go 1.24 toolchain).[^py_compile]
- **`minimal` CPython pruning caveats**: `prune_unused_libpython` scans ELF64 `DT_NEEDED` entries (excluding `python/lib/libpython*` themselves because `libpython3.so` references `libpython3.X.so.1.0`) and fails safe if any ELF lacks section headers. It cannot detect native code that loads `libpython` solely through `dlopen`. Removing `share/terminfo` relies on host terminfo databases (`/etc/terminfo`, `/lib/terminfo`, `/usr/share/terminfo`), so `curses` apps in distroless containers without host terminfo should stay on `standard`.[^pyproject]
- **`uv pip install --find-links` cache and Python 3.9 syntax in `tools/`**: Pass `--no-cache` in `check_release.py` so `uv` does not serve a stale cached wheel rebuilt at the same version. Keep `tools/scripts/build_wheels.py` and `verify_wheels.py` Python 3.9-safe (no parenthesized multi-line `with (...)`) because `test_tools.py` runs on Python 3.9 and `release.yml`'s `build-launchers` job runs `python3` without `uv`.[^py_compile]
- **Multi-tool lockfile, installer, and cache limits**: Unlocked cross-target `pip` resolution walks `Requires-Dist` with `--no-deps` and narrows combined bounds, without full backtracking (so a downgraded wheel does not drop transitive wheels or bounds pulled in by the earlier version); conflicts fail and suggest adding a lockfile or installing `uv`. On macOS targets, `uv` defaults `--python-platform` to macOS 13.0 and honors `MACOSX_DEPLOYMENT_TARGET` (verified on `uv` 0.14.0 for 12.0 through 15.0), so `DependencyRunner` always passes `--python-platform` with `MACOSX_DEPLOYMENT_TARGET` set to `min_macos_version`. Portable `--cache-dir` folders store `uv` data under `uv/` and `pip` wheels under `wheels/`, so reuse the same installer across machines. `DistributionStager._marker_full_version` strips pre-release suffixes (for example `3.15.0rc1` to `3.15.0`) because PEP 440 evaluates both `>= '3.15'` and `< '3.15'` as `False` for `3.15.0rc1`.[^py_tooling][^py_distro]
- **Signing and notarization caveats**: `xcrun notarytool submit --wait` exits `0` on `Invalid` and `Rejected`, so `ArtifactSigner` parses `--output-format json` and requires `status == "Accepted"`. Bare Mach-O binaries cannot be stapled; wrap in a signed `.dmg` or `.pkg` for offline first run. Off-host Windows `verify()` stays `static-inspect` (`verified: false`) because Linux TLS root stores lack Microsoft code-signing roots (run `osslsigncode verify -CAfile <roots.pem> -in <file>` directly). `OnefileBundler.assemble` strips trailing Authenticode signatures from pre-signed PE launchers via `PEBinary.strip_signature`.[^py_signing][^py_pe]
- **Unverified paths and stubbed CLIs**: Native `macos-15` (`codesign --verify --strict` and `codesign --force --options=runtime --sign -`), `windows-latest` (Go `python.exe` stub execution and temporary self-signed `signtool` round-trip), and the full Python 3.9 to 3.15 matrix run in `.github/workflows/ci-full.yml` via the `full-ci` PR label. `pdm`, `poetry`, `pipenv`, `notarytool`, and `osslsigncode` CLI invocations are tested via unit-test stubs (pure-Python lockfile readers run on real TOML/JSON fixtures). Live Apple Developer ID notarization and public-trust Windows Authenticode signing require real publisher certificates and cannot run in open CI. Live `vacpack download` against GitHub Releases is verified only after publishing a tagged release; unit and local E2E checks cover `urllib` fakes plus local `file://` and HTTP mirrors. Also, `.agents/agents/go-launcher-specialist.md` lacks write/shell tool declarations when spawned directly.[^py_compile]
