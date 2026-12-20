---
type: gotcha
title: "Binary & Runtime Gotchas"
description: "Non-obvious operational footguns in cross-platform onefile assembly, Mach-O/PE signing, tar confinement, and uv_build wheels."
status: stable
tags: [gotchas, binary, security, runtime, signing]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:flow-executor"
    at: "2026-12-20T21:30:00Z"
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
---

# Binary & Runtime Gotchas

<!-- truth: start -->
- Never run `strip` or `objcopy` on an assembled Linux ELF onefile binary; strip only the Go launcher via `-ldflags="-s -w"`.
- On macOS Apple Silicon (`darwin-arm64`), `__LINKEDIT` MUST remain the final Mach-O segment and a valid `LC_CODE_SIGNATURE` (ad-hoc or Developer ID) MUST be present or the kernel kills execution with `SIGKILL (137)`.
- On Windows Authenticode-signed PE binaries, never trim trailing `0x00` bytes blindly before `DataDirectory[4]`: a payload SHA-256 digest can end in `0x00`, so always probe `pad` in `0..7` checking both zero padding bytes and `VACPCK01` magic.
- `src/py/vacpack/_launchers/` is gitignored; local `assemble_onefile()` calls require `make build-launchers` or an explicit `launcher_path`.
- Anchor `uv_build` root `source-exclude` globs with `/` (`/.cache/**`, `/.agents/**`) and keep `**/SHA256SUMS` in `wheel-exclude`.
<!-- truth: end -->

## Footguns & Mitigations

- **Stripping assembled ELF executables destroys the trailer**: `strip` and `objcopy` discard bytes after EOF.[^readme] Strip the static launcher beforehand with `-ldflags="-s -w"` in `make build-launchers`.[^py_compile]
- **Mach-O `__LINKEDIT` and `CS_CodeDirectory` layout**: `MachOBinary.inject_payload` strips stale `LC_CODE_SIGNATURE`, inserts `__VACPACK`/`__payload` immediately before `__LINKEDIT`, shifts all 9 offset-bearing load commands by the page-aligned delta (`0x4000` arm64 / `0x1000` x86_64), computes the closed-form SuperBlob size (`_adhoc_signature_size`), and emits an 88-byte big-endian `CS_CodeDirectory` v`0x20400` header (`>IIIIIIIIIBBBBIIIIQQQQ`).[^py_macho]
- **Post-signing `.sha256` recomputation**: In-place signing (`codesign`, `signtool`, `osslsigncode`) mutates executable bytes. Always compute `onefile_sha256` and write `<binary>.sha256` after `ArtifactSigner.sign()` finishes (`Packer._emit_outputs`).[^py_macho]
- **Protocol class checks & wheel extra markers**: `isinstance(cls, VacpackPlugin)` evaluates `True` on a class object implementing the protocol methods; check `isinstance(loaded, type)` before `isinstance(loaded, VacpackPlugin)` in `PluginRegistry._instantiate`. In `verify_wheels.py`, match optional extras in combined markers (`python_full_version < '3.11' and extra == 'toml'`) with regex `\bextra\s*==` rather than `startswith("extra ==")`.[^pyproject]
- **Cross-OS GitHub Actions Go setup & fork PR cache cleanup**: On `windows-latest`, `python3` in Git Bash may point to the Microsoft Store stub before `setup-uv` runs, so `.github/actions/setup-go/action.yml` parses `go version` in pure Bash on macOS/Windows. Guard `cache-cleanup.yml` on `github.event.pull_request.head.repo.full_name == github.repository` so fork PR closures do not fail with `403 Forbidden`.[^py_compile]
- **PE Authenticode padding vs digests ending in `0x00`**: `PEBinary.find_trailer_end` and Go `locatePEBounds` check `pad` in `0..7` requiring both all `0x00` padding bytes and `VACPCK01` magic at `cert_offset - pad - 48`.[^py_pe]
- **Multi-hop relative symlink escapes & Windows tar hazards**: `extractTarSafely` rejects Windows drive letters, UNC paths, reserved device names (`CON`..`LPT9`), and trailing dots/spaces on ALL OSes, and runs two-pass `verifySymlinkWithin` (40-hop cap).[^go_extract]
- **`uv_build` unanchored `source-exclude` produces empty wheels from sdist**: Always anchor root-only excludes with a leading slash (`/.cache/**`, `/.agents/**`, `/.github/**`, `/docs/**`, `/tools/**`, `/site/**`) and keep `**/SHA256SUMS` in `wheel-exclude`.[^pyproject]

[^readme]: `README.md`
[^py_compile]: `Makefile`
[^py_macho]: `src/py/vacpack/macho.py::MachOBinary`
[^py_pe]: `src/py/vacpack/pe.py::PEBinary`
[^go_extract]: `src/go/launcher/tar_extract.go::extractTarSafely`
[^pyproject]: `pyproject.toml`
