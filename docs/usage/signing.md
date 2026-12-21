# Binary Signing & Verification

`vacpack` supports native binary signing across macOS, Windows, and Linux through `ArtifactSigner`, `vacpack sign`, and `vacpack verify --check-signature`.

## Signing Commands

Sign an assembled executable from the CLI:

```bash
# macOS ad-hoc (or Developer ID with --identity and optional --notarize)
vacpack sign dist/myapp --mode adhoc
vacpack sign dist/myapp --mode sign --identity "Developer ID Application: Example"

# Windows Authenticode (signtool on Windows, osslsigncode cross-host)
vacpack sign dist/myapp.exe --mode sign --identity cert.pfx --timestamp-url http://timestamp.digicert.com

# Linux detached signature (cosign or gpg)
vacpack sign dist/myapp --mode sign --tool cosign
```

Verify both the embedded `VACPCK01` trailer digest and the platform signature:

```bash
vacpack verify --check-signature dist/myapp
```

For detached Linux `cosign` signatures (`.sig`), pass either `--key` or both `--certificate-identity` and `--certificate-oidc-issuer`:

```bash
vacpack verify --check-signature --key cosign.pub dist/myapp
vacpack verify --check-signature \
  --certificate-identity https://github.com/example/app/.github/workflows/release.yml@refs/tags/v1.0.0 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  dist/myapp
```

## `SignatureReport` Contract

`SignatureReport` separates signature presence from cryptographic verification:

- `signed`: records whether a signature or certificate table is present.
- `verified`: records whether a native verifier (`codesign`, `signtool`, `gpg`, or `cosign verify-blob`) cryptographically verified it.

Without `--key` or certificate flags, a detached Linux `.sig` reports `signed: true, verified: false` (`static-inspect`). Off-host macOS and Windows inspection without `codesign` or `signtool` also sets `verified: false`.

`vacpack verify --check-signature` exits `1` whenever `signed` or `verified` is `false`.

## Platform Details

- **macOS (Mach-O)**: Assembly places the payload in `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` before `__LINKEDIT` and adds an Apple-format ad-hoc `LC_CODE_SIGNATURE`. Apple Silicon executes the binary without `SIGKILL (137)`. Re-signing with `codesign` preserves the payload.
- **Windows (PE32+)**: Payloads and trailers sit before the Authenticode Certificate Table (`DataDirectory[4]`). Signing with `signtool` or `osslsigncode` appends the signature without breaking trailer lookup.
- **Linux (ELF)**: Signing creates detached `.sig` or `.asc` signatures with `cosign` or `gpg`. Modifying ELF sections after assembly would invalidate the EOF trailer.

When `Packer` signs during `pack()`, it recomputes `PackResult.output_sha256` and writes `<binary>.sha256` after signing finishes. Checksum sidecars always match the final binary.
