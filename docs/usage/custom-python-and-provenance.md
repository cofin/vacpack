# Custom Python & Build Provenance

By default, `vacpack` stages SHA-256-pinned `python-build-standalone` runtimes and prebuilt static launchers. Organizations with strict supply-chain compliance requirements (SLSA, FedRAMP, FIPS-validated OpenSSL, air-gapped environments, or custom `glibc` baselines) often need to **prove the entire build from audited source tarballs**.

`vacpack` supports a 100% source-built, offline-verifiable packaging pipeline without changing your application code.

## Expected Python Runtime Layout

`--python-dist` (or `[tool.vacpack.python].local_path` / `url` + `sha256`) accepts either an unpacked directory or a `.tar.gz`, `.tar.zst`, or `.zip` archive containing a relocatable Python installation rooted at `python/` (or directly at the archive root):

| Platform | Interpreter Path | `site-packages` Path | Relocatability Requirements |
| :--- | :--- | :--- | :--- |
| **Linux** (`gnu` / `musl`) | `python/bin/python3` | `python/lib/pythonX.Y/site-packages` | `RUNPATH` uses `$ORIGIN/../lib` (no host `/tmp` or `/home` paths); ELF `GLIBC` symbols `<= max_glibc` (default `2.28`) or musl interpreter |
| **macOS** (`x86_64` / `arm64`) | `python/bin/python3` | `python/lib/pythonX.Y/site-packages` | Shared libraries use `@executable_path/../lib` or `@loader_path` (no `/opt/homebrew` or `/usr/local` dylibs); deployment target `<= 10.15` (`x86_64`) or `<= 11.0` (`arm64`) |
| **Windows** (`x86_64` / `arm64`) | `python/python.exe` | `python/Lib/site-packages` | PE32+ `AMD64` (`0x8664`) or `ARM64` (`0xAA64`) binaries with self-contained standard library and DLLs |

`CompatibilityChecker` automatically validates these invariants before sealing your archive or executable.

## Option 1: Rebuild `python-build-standalone` from Source

Rebuilding [`astral-sh/python-build-standalone`](https://github.com/astral-sh/python-build-standalone) from a pinned commit gives you the closest parity with `vacpack` defaults (including PGO/LTO, static OpenSSL/SQLite/libffi, and `install_only_stripped` layout) while keeping every build input under your control:

```bash
git clone https://github.com/astral-sh/python-build-standalone.git
cd python-build-standalone
git checkout <pinned-commit-sha>

# Build a relocatable CPython distribution inside a clean container
./build-linux.py --python cpython-3.13 --target-triple x86_64-unknown-linux-gnu

# Inspect and hash the resulting install_only_stripped archive
sha256sum dist/cpython-3.13.*-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz
```

## Option 2: Compile CPython Directly from `python.org` Source

If your compliance policy requires compiling directly from upstream CPython release tarballs:

### Linux (Relocatable `manylinux_2_28` Build)

1. Download and verify the official CPython source tarball using [Sigstore](https://www.python.org/downloads/metadata/sigstore/) or GPG before building:

   ```bash
   curl -fsSLO https://www.python.org/ftp/python/3.13.15/Python-3.13.15.tgz
   curl -fsSLO https://www.python.org/ftp/python/3.13.15/Python-3.13.15.tgz.sigstore
   cosign verify-blob Python-3.13.15.tgz --bundle Python-3.13.15.tgz.sigstore \
     --certificate-identity-regexp '.*@python\.org$' \
     --certificate-oidc-issuer https://accounts.google.com
   ```

2. Build inside a clean `quay.io/pypa/manylinux_2_28_x86_64` (or Rocky Linux 8 / AlmaLinux 8) container so `GLIBC` symbols stay `<= 2.28` and `libpython` resolves relative to `$ORIGIN`:

   ```bash
   tar -xzf Python-3.13.15.tgz && cd Python-3.13.15
   ./configure \
     --prefix=/python \
     --enable-shared \
     --enable-optimizations \
     --with-ensurepip=install \
     LDFLAGS="-Wl,-rpath,'\$\$ORIGIN/../lib'"
   make -j"$(nproc)"
   make install DESTDIR=/tmp/cpython-stage

   # Strip debug symbols and create a deterministic archive
   find /tmp/cpython-stage/python -type f \( -name '*.so*' -o -path '*/bin/python3*' \) -exec strip --strip-unneeded {} + 2>/dev/null || true
   tar --sort=name --mtime='UTC 2020-01-01' --owner=0 --group=0 --numeric-owner \
     -C /tmp/cpython-stage -czf /tmp/cpython-3.13.15-linux-x86_64.tar.gz python
   sha256sum /tmp/cpython-3.13.15-linux-x86_64.tar.gz
   ```

   If you link against a custom FIPS OpenSSL or SQLite, place those `.so` files in `/tmp/cpython-stage/python/lib/` and ensure their `RUNPATH` is `$ORIGIN` so `CompatibilityChecker` confirms zero host-path leaks.

### macOS (Relocatable Build)

Set `MACOSX_DEPLOYMENT_TARGET` (`11.0` for Apple Silicon or `10.15` for Intel) and rewrite `libpython`'s install name to `@executable_path/../lib/...` so `otool -L` shows only system libraries and relative paths:

```bash
export MACOSX_DEPLOYMENT_TARGET=11.0
./configure --prefix=/python --enable-shared --with-ensurepip=install
make -j"$(sysctl -n hw.ncpu)"
make install DESTDIR=/tmp/cpython-stage

install_name_tool -id "@rpath/libpython3.13.dylib" /tmp/cpython-stage/python/lib/libpython3.13.dylib
install_name_tool -change "/python/lib/libpython3.13.dylib" "@executable_path/../lib/libpython3.13.dylib" \
  /tmp/cpython-stage/python/bin/python3.13
```

### Windows

Build from the verified CPython source tree using the official `PCbuild\build.bat -p x64` (or `-p ARM64`) workflow with pinned Visual Studio Build Tools, assemble the `python/` directory (`python.exe`, `python3X.dll`, `Lib/`, `DLLs/`), zip it deterministically, and record its SHA-256 digest.

## Proving the Entire Build Chain End to End

To eliminate every prebuilt binary from your release pipeline:

### 1. Build the Static Native Launcher from Source

The launcher under `src/go/launcher/` uses only the Go standard library (`zero` external Go modules):

```bash
(
  cd src/go/launcher
  CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \
    go build -trimpath -ldflags="-s -w" -o ../../dist/vacpack-launcher-linux-amd64 .
)
```

### 2. Mirror Wheels and Lock Dependencies Offline

Pre-populate an audited wheelhouse and hash-pinned `requirements.txt` so `vacpack pack` runs with zero network access (`--offline --no-index --require-hashes`):

```bash
uvx vacpack pack \
  --project . \
  --module myapp.cli \
  --target x86_64-unknown-linux-gnu \
  --python-dist /tmp/cpython-3.13.15-linux-x86_64.tar.gz \
  --python-sha256 <expected-64-hex-sha256> \
  --launcher dist/vacpack-launcher-linux-amd64 \
  --requirements requirements.txt \
  --find-links ./wheelhouse \
  --offline \
  --no-index \
  --require-hashes \
  --output dist/myapp
```

Or configure the internal mirror in `pyproject.toml`:

```toml
[tool.vacpack]
app_name = "myapp"
module = "myapp.cli"
launcher_path = "dist/vacpack-launcher-linux-amd64"
offline = true
no_index = true
require_hashes = true
find_links = ["wheelhouse"]

[tool.vacpack.python]
version = "3.13"
url = "https://artifacts.internal.example/python/cpython-3.13.15-linux-x86_64.tar.gz"
sha256 = "<expected-64-hex-sha256>"
```

### 3. Sign and Record Machine-Readable Verification Evidence

Sign the executable and capture `vacpack verify --check-signature --json` output alongside your SBOM or SLSA provenance attestation:

```bash
vacpack sign dist/myapp --mode sign --tool cosign --identity cosign.key
vacpack verify --check-signature --json dist/myapp > dist/myapp.verify.json
```

The JSON report records the exact `VACPCK01` payload offset, payload size, SHA-256 digest, embedded launch configuration, and signature verification result.
