# Binary Signing & Verification

`vacpack` supports native binary signing across macOS, Windows, and Linux through `ArtifactSigner`, `vacpack sign`, and `vacpack verify --check-signature`.

Signing `vacpack`'s own launcher binaries does not sign your application. Every `vacpack pack` run embeds your payload into the launcher, which replaces or invalidates any earlier signature. Sign the final built executable (and inner native binaries when needed) with your own publisher certificate.

| Platform | Identity | Common options | What removes warnings |
| :--- | :--- | :--- | :--- |
| macOS | Developer ID Application | Apple Developer Program (paid membership) | Hardened Runtime, timestamp, and Apple notarization |
| Windows | Public-trust Authenticode (RSA recommended) | Azure Artifact Signing (paid subscription), SignPath Foundation (free for qualifying OSS), or CA with HSM | SHA-256 signature, RFC 3161 timestamp, and SmartScreen reputation |
| Linux | `cosign` or `gpg` key | Keyless OIDC, local key, or GPG keyring | Detached `.sig` or `.asc` verification |

## Per-Target Signing Configuration

Configure signing per platform with `[tool.vacpack.targets.<name>.sign]` using short target names. A per-target table replaces the top-level `[tool.vacpack.sign]` table for that target.

```toml
[tool.vacpack.targets.macos-arm64.sign]
mode = "sign"
identity = "Developer ID Application: Example Corp (TEAMID1234)"
entitlements = "entitlements.plist"
sign_inner_macho = true
notarize = true
notary_profile = "example-notary"

[tool.vacpack.targets.windows-x64.sign]
mode = "sign"
sign_inner_pe = true
command = [
    "signtool", "sign", "/fd", "SHA256",
    "/tr", "http://timestamp.acs.microsoft.com", "/td", "SHA256",
    "/dlib", "Azure.CodeSigning.Dlib.dll", "/dmdf", "metadata.json",
    "{file}",
]
```

For local development builds, override a CI signing configuration with `--sign-mode` on `vacpack pack`. Passing `--sign-mode adhoc` or `--sign-mode none` also disables `notarize` for that run.

```bash
vacpack pack --target macos-arm64 --sign-mode adhoc
```

## macOS Signing and Notarization

By default, `vacpack` embeds an Apple-format ad-hoc `LC_CODE_SIGNATURE` so Apple Silicon runs the binary without `SIGKILL (137)`. To pass Gatekeeper on downloaded binaries, sign with a Developer ID Application certificate, enable Hardened Runtime with a secure timestamp, and notarize with Apple.

### What you need from Apple

You need a paid Apple Developer Program membership. Free Apple ID accounts cannot issue Developer ID certificates or submit notarizations. Creating a new Developer ID certificate also requires the Account Holder role.

| Item | Purpose | Where to get it |
| :--- | :--- | :--- |
| Developer ID Application certificate | Signs executables, `.dylib`, `.so`, `.app`, and `.dmg` files | Apple Developer portal (Certificates) or Xcode Settings |
| Developer ID Installer certificate | Signs `.pkg` installers (only needed if you ship a `.pkg`) | Apple Developer portal (Certificates) or Xcode Settings |
| Developer ID G2 intermediate CA | Completes the certificate chain on fresh CI runners | Apple PKI (`DeveloperIDG2CA.cer`) |
| Signing identity and Team ID | Identifies the certificate passed to `codesign` | `security find-identity -v -p codesigning` |
| App Store Connect API key (`.p8`) | Authenticates `xcrun notarytool` without an Apple ID password | App Store Connect (Integrations, Developer or App Manager role) |

1. Create a **Developer ID Application** certificate in Xcode (**Settings > Accounts > Manage Certificates > +**) or in the Apple Developer portal under **Certificates** with a certificate signing request from Keychain Access. Create a **Developer ID Installer** certificate only if you package a `.pkg` installer.
2. Open **Keychain Access**, select the **Developer ID Application** certificate and its attached private key, and export them as a `.p12` file with a strong password. Back up the `.p12` file and password securely, because Apple limits active Developer ID certificates per team.
3. For CI runners, base64-encode the `.p12` file (`base64 -i dev-id.p12 | tr -d '\n'`) and download Apple's intermediate certificate (`https://www.apple.com/certificateauthority/DeveloperIDG2CA.cer`).
4. Run `security find-identity -v -p codesigning` on your Mac to copy the exact identity string, including the 10-character Team ID (for example `Developer ID Application: Example Corp (TEAMID1234)`).
5. In App Store Connect, open **Users and Access > Integrations > App Store Connect API**, create a key with the **Developer** or **App Manager** role, and download `AuthKey_<KEY_ID>.p8`. Apple lets you download the `.p8` file only once. Record the **Key ID** and the **Issuer ID** UUID, and base64-encode the `.p8` file for CI.

Store these values as CI secrets on your macOS release job:

| Secret | Value |
| :--- | :--- |
| `MACOS_CERT_P12_BASE64` | Base64-encoded `.p12` certificate bundle |
| `MACOS_CERT_PASSWORD` | Export password for the `.p12` file |
| `MACOS_SIGN_IDENTITY` | Exact identity string with 10-character Team ID |
| `MACOS_KEYCHAIN_PASSWORD` | Random password for the temporary CI keychain |
| `NOTARY_API_KEY_BASE64` | Base64-encoded `AuthKey_<KEY_ID>.p8` file |
| `NOTARY_KEY_ID` | App Store Connect API Key ID |
| `NOTARY_ISSUER_ID` | App Store Connect API Issuer ID (UUID) |

On a macOS CI runner, import the certificate and intermediate CA into a temporary keychain, store the notary profile there, and delete all temporary files when the job exits:

```bash
KEYCHAIN="$RUNNER_TEMP/vacpack-build.keychain-db"
cleanup() {
  security delete-keychain "$KEYCHAIN" >/dev/null 2>&1 || true
  rm -f "$RUNNER_TEMP/dev-id.p12" "$RUNNER_TEMP/DeveloperIDG2CA.cer" "$RUNNER_TEMP/notary.p8"
}
trap cleanup EXIT

printf '%s' "$MACOS_CERT_P12_BASE64" | base64 --decode > "$RUNNER_TEMP/dev-id.p12"
printf '%s' "$NOTARY_API_KEY_BASE64" | base64 --decode > "$RUNNER_TEMP/notary.p8"
curl -fsSLo "$RUNNER_TEMP/DeveloperIDG2CA.cer" \
  https://www.apple.com/certificateauthority/DeveloperIDG2CA.cer

security create-keychain -p "$MACOS_KEYCHAIN_PASSWORD" "$KEYCHAIN"
security set-keychain-settings -lut 21600 "$KEYCHAIN"
security unlock-keychain -p "$MACOS_KEYCHAIN_PASSWORD" "$KEYCHAIN"
security import "$RUNNER_TEMP/DeveloperIDG2CA.cer" -k "$KEYCHAIN" -T /usr/bin/codesign
security import "$RUNNER_TEMP/dev-id.p12" -k "$KEYCHAIN" -P "$MACOS_CERT_PASSWORD" \
  -T /usr/bin/codesign -T /usr/bin/security
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$MACOS_KEYCHAIN_PASSWORD" "$KEYCHAIN"
security list-keychains -d user -s "$KEYCHAIN" login.keychain-db

xcrun notarytool store-credentials "example-notary" \
  --key "$RUNNER_TEMP/notary.p8" \
  --key-id "$NOTARY_KEY_ID" \
  --issuer "$NOTARY_ISSUER_ID" \
  --keychain "$KEYCHAIN"
```

Pass `--notary-keychain "$KEYCHAIN"` (or set `notary_keychain` in `[tool.vacpack.sign]`) when signing and notarizing with that profile.

### Universal macOS binaries

When building with `--target macos-universal`, configure one shared `[tool.vacpack.sign]` table (or matching per-target tables for `macos-arm64` and `macos-x64`). `vacpack` rejects conflicting per-target signing tables on universal builds. It signs inner Mach-O files for each architecture when `sign_inner_macho = true`, combines the two thin executables into a FAT Mach-O binary, signs the combined executable once with `codesign`, and submits both architectures' inner Mach-O files together during notarization.

If you build and sign thin binaries separately and merge them with `vacpack combine`, each slice keeps its own signature. You can also sign or re-sign the merged binary afterward with `vacpack sign --target macos-universal`.

### Inner Mach-O binaries and entitlements

At runtime, `vacpack` extracts `python3` and native extensions into `~/Library/Caches/<app>/runtime/<sha>/`. Set `sign_inner_macho = true` to sign inner Mach-O files deepest first before sealing, so `python3`, `.dylib`, and `.so` files share your Team ID. Read-only file modes are restored after signing, and `entitlements` is applied only to Mach-O executables (`MH_EXECUTE`).

`vacpack` does not attach exception entitlements automatically. When signing with a Developer ID identity and no `entitlements` file (without a custom `sign.command`), it warns in two cases:

- If `bun`, `node`, or `wasmtime` is detected in the staged bundle, it warns to add `com.apple.security.cs.allow-jit` (and `com.apple.security.cs.disable-library-validation` when `sign_inner_macho` is `false`) in `[tool.vacpack.sign].entitlements`.
- Otherwise, if `sign_inner_macho = true`, it emits a general reminder that Python `ctypes` or JIT code may need an `entitlements.plist` under Hardened Runtime.

It also warns when `notarize = true` runs without `sign_inner_macho`. Save only the entitlements your app needs in `entitlements.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <!-- Needed by Python ctypes and libraries that allocate executable memory -->
  <key>com.apple.security.cs.allow-unsigned-executable-memory</key>
  <true/>
  <!-- Needed by JIT runtimes such as bun, node, or wasmtime -->
  <key>com.apple.security.cs.allow-jit</key>
  <true/>
  <!-- Needed only if your app loads plugins signed by another Team ID -->
  <key>com.apple.security.cs.disable-library-validation</key>
  <true/>
</dict>
</plist>
```

### Notarization and offline first run

Store App Store Connect API credentials in the keychain once, then pass the profile name with `notary_profile` (and `notary_keychain` or `--notary-keychain` for a temporary CI keychain):

```bash
xcrun notarytool store-credentials "example-notary" \
  --key AuthKey_XXXXXXXXXX.p8 \
  --key-id XXXXXXXXXX \
  --issuer 00000000-0000-0000-0000-000000000000 \
  --keychain build.keychain-db

vacpack sign dist/myapp \
  --mode sign \
  --identity "Developer ID Application: Example Corp (TEAMID1234)" \
  --entitlements entitlements.plist \
  --notarize \
  --notary-profile example-notary \
  --notary-keychain build.keychain-db
```

`vacpack` rejects notarization on ad-hoc signatures. During `pack()` with `sign_inner_macho = true`, it zips both the outer binary and the signed inner Mach-O files by using `ditto -c -k` (falling back to `zipfile` when `ditto` is absent). It runs `xcrun notarytool submit --output-format json --wait`, requires `status` equal to `Accepted`, and fetches `notarytool log <id>` on failure.

Apple cannot staple a notarization ticket to a bare Mach-O executable. On first run, macOS checks Apple's servers online and caches the ticket. For air-gapped machines, wrap the signed binary in a signed `.dmg` or `.pkg` (using a Developer ID Installer certificate for `.pkg`), notarize that container, and run `xcrun stapler staple`.

Inspect the signature and Gatekeeper readiness on macOS:

```bash
codesign -dvv dist/myapp
syspolicy_check distribution dist/myapp
```

## Windows Authenticode Signing

Public-trust certificate authorities no longer issue downloadable `.pfx` files. Keys must live in a hardware token, a cloud HSM, or a managed service such as Azure Artifact Signing. Azure Artifact Signing issues 3-day certificates, so always include an RFC 3161 timestamp such as `http://timestamp.acs.microsoft.com`.

Microsoft removed the automatic SmartScreen bypass for EV certificates. Signing with OV, EV, or Azure Artifact Signing replaces "Unknown publisher" with your verified publisher name. New releases can still show a SmartScreen prompt until download reputation builds.

### Smart App Control and inner PE binaries

`python-build-standalone` and most PyPI `.pyd` and `.dll` files are unsigned. On Windows 11 with Smart App Control (or enterprise WDAC and AppLocker), set `sign_inner_pe = true` to sign unsigned 64-bit PE files before sealing. `vacpack` skips already-signed files, `/vacpack/_launchers/`, and packaging template `.exe` files under `distlib` and `setuptools`, and it batches `signtool` calls in groups of 50. Prefer RSA keys for broad Smart App Control and WDAC compatibility.

### `signtool` and `osslsigncode`

On Windows, `vacpack` checks `PATH` for `signtool` and then searches the newest installed Windows 10/11 SDK under `Windows Kits\10\bin`. It chooses the `signtool` flag from `identity`:

- Paths ending in `.pfx` or `.p12` pass `/f` (for local, test, or enterprise PKI bundles).
- 40-character hexadecimal strings pass `/sha1` (certificate thumbprint in the Windows store).
- All other values pass `/n` (certificate subject name).

Set `VACPACK_SIGN_PASSWORD` when signing with a password-protected `.pfx` or `.p12` file. `vacpack` redacts the `/p` value from `signtool` error messages, and passes it to `osslsigncode` through a `0o600` temporary file with `-readpass`.

```bash
VACPACK_SIGN_PASSWORD="$PFX_PASSWORD" vacpack sign dist/myapp.exe \
  --mode sign \
  --identity cert.pfx \
  --timestamp-url http://timestamp.digicert.com
```

If you assemble onto a pre-signed PE `--custom-launcher`, `vacpack` strips its trailing Authenticode certificate table and zeros the PE checksum before appending the payload.

## Custom Signing Commands (`sign.command`)

Use `sign.command` (or `--sign-command` on `vacpack sign`) for HSMs, cloud signers, or cross-host tools. Pass a string or a list of arguments containing `{file}`. `vacpack` runs the command without a shell for both inner and outer binaries, and it cannot be combined with `sign.tool`.

Cross-sign a Windows executable from Linux or macOS with `jsign`:

```toml
[tool.vacpack.targets.windows-x64.sign]
mode = "sign"
command = [
    "jsign",
    "--storetype", "TRUSTEDSIGNING",
    "--keystore", "eus.codesigning.azure.net",
    "--alias", "account/profile",
    "--tsaurl", "http://timestamp.acs.microsoft.com",
    "{file}",
]
```

Cross-sign a macOS executable with `rcodesign`:

```toml
[tool.vacpack.targets.macos-arm64.sign]
mode = "sign"
command = ["rcodesign", "sign", "--p12-file", "dev-id.p12", "--code-signature-flags", "runtime", "{file}"]
```

## Isolated CI Signing Workflow

When an isolated signing runner or GitHub Action signs files outside `vacpack`, stage first, sign inner binaries, seal, and then sign the outer binary:

```bash
vacpack pack --target windows-x64 --sign-mode none --directory ./stage
# Run your external signer on unsigned binaries inside ./stage
vacpack pack --target windows-x64 --bundle-dir ./stage --name myapp --entry-point myapp.cli:main --sign-mode none --output dist/myapp.exe
vacpack sign dist/myapp.exe --mode sign --sign-command "my-signer {file}"
```

When `--target` is omitted, `vacpack sign` detects the target from Mach-O, PE, or ELF headers and falls back to the host target for archives. After in-place signing, it refreshes an existing `<artifact>.sha256` sidecar.

## Linux Signing and Verification

Sign a Linux executable with a detached `cosign` or `gpg` signature:

```bash
vacpack sign dist/myapp --mode sign --tool cosign
vacpack sign dist/myapp --mode sign --tool gpg --identity release@example.com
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

On Windows, `vacpack verify --check-signature` runs `signtool verify /pa` (using the same Windows SDK lookup). Off-host Windows inspection stays `static-inspect` (`verified: false`) because Linux TLS root stores do not reliably include Microsoft code-signing roots. To verify a Windows binary off-host against your own root bundle, run `osslsigncode` directly:

```bash
osslsigncode verify -CAfile roots.pem -in dist/myapp.exe
```

## `SignatureReport` Contract

`SignatureReport` separates signature presence from cryptographic verification:

- `signed`: records whether a signature or certificate table is present.
- `verified`: records whether a native verifier (`codesign`, `signtool`, `gpg`, or `cosign verify-blob`) cryptographically verified it.

On macOS, `verify()` also runs `codesign -dvv` so `details` distinguishes ad-hoc signatures from Developer ID `Authority` and `TeamIdentifier` values. Without `--key` or certificate flags, a detached Linux `.sig` reports `signed: true, verified: false` (`static-inspect`). Off-host macOS and Windows inspection without `codesign` or `signtool` also sets `verified: false`.

`vacpack verify --check-signature` exits `1` whenever `signed` or `verified` is `false`.

## Platform Details

- **macOS (Mach-O)**: Assembly places the payload in `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` before `__LINKEDIT` and adds an Apple-format ad-hoc `LC_CODE_SIGNATURE`. Apple Silicon executes the binary without `SIGKILL (137)`. Re-signing with `codesign` preserves the payload. On universal (FAT Mach-O) binaries, static inspection checks that every architecture slice has a non-empty `LC_CODE_SIGNATURE`.
- **Windows (PE32+)**: Payloads and trailers sit before the Authenticode Certificate Table (`DataDirectory[4]`). Signing with `signtool`, `osslsigncode`, or `jsign` appends the signature without breaking trailer lookup.
- **Linux (ELF)**: Signing creates detached `.sig` or `.asc` signatures with `cosign` or `gpg`. Modifying ELF sections after assembly invalidates the EOF trailer.

When `Packer` signs in place during `pack()`, it always recomputes `PackResult.output_sha256` and writes `<binary>.sha256` after signing finishes. Checksum sidecars match the final binary.
