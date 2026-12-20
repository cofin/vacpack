# Binary Signing & Verification

`vacpack` supports native binary signing across macOS, Windows, and Linux through `ArtifactSigner`, `vacpack sign`, and `vacpack verify --check-signature`.

## Signing Commands

Sign an assembled executable from the CLI:

```bash
# macOS ad-hoc (or Developer ID with --identity and optional --notarize)
vacpack sign dist/myapp --mode ad-hoc
vacpack sign dist/myapp --mode sign --identity "Developer ID Application: Example"

# Windows Authenticode (signtool on Windows, osslsigncode cross-host)
vacpack sign dist/myapp.exe --mode sign --certificate cert.pfx --timestamp-url http://timestamp.digicert.com

# Linux detached signature (cosign or gpg)
vacpack sign dist/myapp --mode sign --tool cosign
```

Verify both the embedded `VACPCK01` trailer digest and the platform signature:

```bash
vacpack verify --check-signature dist/myapp
```

## Platform Details

- **macOS (Mach-O)**: Assembling a macOS onefile executable automatically injects the payload into `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` before `__LINKEDIT` and embeds a valid Apple-format ad-hoc `LC_CODE_SIGNATURE` so Apple Silicon binaries execute without `SIGKILL (137)`. Re-signing with `codesign` preserves the embedded payload.
- **Windows (PE32+)**: Payloads and trailers sit before the Authenticode Certificate Table (`DataDirectory[4]`). Signing with `signtool` or `osslsigncode` appends the signature without invalidating trailer lookup.
- **Linux (ELF)**: Signing produces detached `.sig` / `.asc` signatures via `cosign` or `gpg` because modifying ELF sections after assembly would invalidate the EOF trailer.

When `Packer` runs signing during `pack()`, it recomputes `PackResult.onefile_sha256` and writes `<binary>.sha256` **after** in-place signing completes so checksum sidecars always match the final distributed binary.
