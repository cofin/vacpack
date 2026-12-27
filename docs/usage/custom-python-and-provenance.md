# Custom Python & Build Provenance

By default, `vacpack` stages SHA-256-pinned `python-build-standalone` runtimes and uses the prebuilt static host launcher from its platform wheel. Cross-target launchers are fetched on demand and checked against the wheel's `SHA256SUMS` manifest. Teams with supply-chain policies (SLSA, FedRAMP, FIPS OpenSSL, air-gapped builds, or custom `glibc` baselines) can build every input from audited source tarballs.

`vacpack` supports offline packing with `python-build-standalone` and source-built, air-gapped builds without changing your application code.

## Offline Runtime vs. Offline Build

- **Offline runtime**: Every `vacpack` executable and relocatable archive is self-contained on end-user machines. Target wheels are installed into the bundled `site-packages` at build time, so end users do not need `uv`, `pip`, Python, or network access, and dependencies stay isolated inside the bundle folder.
- **Offline build**: You do not need to compile CPython to pack offline. Run `vacpack download --target <target>` (optionally with `--cache-dir ./cache`) to save the launcher, Python archive, companion runtimes, and target wheels, then run `vacpack pack --target <target> --offline` (repeating `--cache-dir ./cache` when used). Choosing `uv` or `pip` affects only the build machine: `pip` saves plain `.whl` files under `cache/wheels/`, while `uv` saves its reusable cache under `cache/uv/`. You can also pass a downloaded archive with `--python-build` and `--python-sha256`, or pass `--custom-launcher`. Native host launchers ship in the platform wheel. With `--offline`, `vacpack` fails if a required archive, wheel, or launcher is missing from cache.

## Expected Python Runtime Layout

Unpacked directories passed to `--python-build` or `[tool.vacpack.python].path` must be the Python root itself, containing `bin/python3` or `python.exe` directly. Archives (`.tar.gz`, `.tar.zst`, or `.zip`) passed through `--python-build`, `python.path`, or `python.url` (archives only) may root files under `python/` or at the archive root.

| Platform | Interpreter Path (in archive) | `site-packages` Path | What `CompatibilityChecker` Enforces |
| :--- | :--- | :--- | :--- |
| Linux (`gnu` / `musl`) | `python/bin/python3` | `python/lib/pythonX.Y/site-packages` | ELF64 arch, `GLIBC <= max_glibc` (default `2.28`), glibc vs. musl interpreter, musl `.so` files without `GLIBC_*` symbols, and no `/Users/`, `/home/`, `/opt/homebrew/`, or `/usr/local/Cellar/` `RUNPATH`/`RPATH` |
| macOS (`x86_64` / `arm64`) | `python/bin/python3` | `python/lib/pythonX.Y/site-packages` | Thin and fat Mach-O arch, deployment target `<= min_macos_version` (default `13.0`, configurable with `--min-macos`), and no `/Users/`, `/home/`, `/opt/homebrew/`, or `/usr/local/Cellar/` dylib paths |
| Windows (`x86_64` / `arm64`) | `python/python.exe` | `python/Lib/site-packages` | PE32+ machine type (`AMD64` or `ARM64`); does not verify standard library or DLL completeness |

`CompatibilityChecker` runs automatically before sealing your archive or executable. It checks only the four host-path prefixes listed above, not `/tmp/` or arbitrary `/usr/local/lib/` paths.

Recommended relocatability practices beyond those checks:

- Linux: keep `RUNPATH` set to `$ORIGIN/../lib` with no `/tmp/` or `/usr/local/lib/` paths.
- macOS: point bundled dylibs at `@executable_path/../lib` or `@loader_path`.
- Windows: bundle a complete `Lib/` standard library, `python3X.dll`, and `DLLs/`.

## Option 1: Rebuild `python-build-standalone` from Source

Rebuilding [`astral-sh/python-build-standalone`](https://github.com/astral-sh/python-build-standalone) from a pinned commit matches `vacpack` defaults (PGO/LTO, static OpenSSL/SQLite/libffi, and `install_only_stripped` layout) under your own build control:

```bash
git clone https://github.com/astral-sh/python-build-standalone.git
cd python-build-standalone
git checkout <pinned-commit-sha>

# Build a relocatable CPython distribution inside a clean container
./build-linux.py --python cpython-3.13 --target-triple x86_64-unknown-linux-gnu

# Hash the resulting install_only_stripped archive
sha256sum dist/cpython-3.13.*-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz
```

## Option 2: Compile CPython Directly from `python.org` Source

Use this path when policy requires compiling directly from upstream CPython release tarballs.

### Linux (Relocatable `manylinux_2_28` Build)

1. Download and verify the CPython source tarball with [Sigstore](https://www.python.org/downloads/metadata/sigstore/) or GPG before building:

   ```bash
   curl -fsSLO https://www.python.org/ftp/python/3.13.15/Python-3.13.15.tgz
   curl -fsSLO https://www.python.org/ftp/python/3.13.15/Python-3.13.15.tgz.sigstore
   cosign verify-blob Python-3.13.15.tgz --bundle Python-3.13.15.tgz.sigstore \
     --certificate-identity-regexp '.*@python\.org$' \
     --certificate-oidc-issuer https://accounts.google.com
   ```

2. Build inside a clean `quay.io/pypa/manylinux_2_28_x86_64` (or Rocky Linux 8 / AlmaLinux 8) container. This keeps `GLIBC` symbols at or below `2.28` and resolves `libpython` relative to `$ORIGIN`:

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

   # Strip debug symbols and write a reproducible archive (gzip -n omits timestamps)
   find /tmp/cpython-stage/python -type f \( -name '*.so*' -o -path '*/bin/python3*' \) -exec strip --strip-unneeded {} + 2>/dev/null || true
   tar --sort=name --mtime='UTC 2020-01-01' --owner=0 --group=0 --numeric-owner \
     -C /tmp/cpython-stage -I 'gzip -n' -cf /tmp/cpython-3.13.15-linux-x86_64.tar.gz python
   sha256sum /tmp/cpython-3.13.15-linux-x86_64.tar.gz
   ```

   If you link custom FIPS OpenSSL or SQLite libraries, place those `.so` files in `/tmp/cpython-stage/python/lib/` and set their `RUNPATH` to `$ORIGIN`.

### macOS (Relocatable Build)

Set `MACOSX_DEPLOYMENT_TARGET` to `13.0` or lower (for example `11.0` on Apple Silicon or `10.15` on Intel when sharing archives with older macOS hosts). Rewrite `libpython`'s install name to `@executable_path/../lib/...` so `otool -L` shows only system libraries and relative paths:

```bash
export MACOSX_DEPLOYMENT_TARGET=13.0
./configure --prefix=/python --enable-shared --with-ensurepip=install
make -j"$(sysctl -n hw.ncpu)"
make install DESTDIR=/tmp/cpython-stage

install_name_tool -id "@rpath/libpython3.13.dylib" /tmp/cpython-stage/python/lib/libpython3.13.dylib
install_name_tool -change "/python/lib/libpython3.13.dylib" "@executable_path/../lib/libpython3.13.dylib" \
  /tmp/cpython-stage/python/bin/python3.13
```

### Windows

Build from verified CPython source with `PCbuild\build.bat -p x64` (or `-p ARM64`) and pinned Visual Studio Build Tools. Assemble `python/` (`python.exe`, `python3X.dll`, `Lib/`, `DLLs/`), create a reproducible zip archive, and record its SHA-256 digest.

## Offline & Verification Flags Explained

By default, `vacpack` downloads dependencies from PyPI through `uv` (or `pip` when `uv` is not installed), including cross-platform target wheels. Use `--cache-dir`, `--wheels-dir`, or `--offline` for air-gapped builds or local `.whl` directories:

| Flag / TOML Key | Behavior |
| :--- | :--- |
| `--offline` (`offline = true`) | Disables downloads in `vacpack` and the package installer, including uncached `file://` mirrors. Fails if a required Python archive, companion runtime, wheel, or cross-target launcher is missing from cache. |
| `--cache-dir` (`cache_dir = ...`) | Single folder for downloaded launchers, Python archives, companion runtimes, and wheels. Also configurable with `VACPACK_CACHE_DIR` (independent of `VACPACK_RUNTIME_HOME`). Keep the same installer when reusing a cache folder, because `uv` writes to `uv/` and `pip` writes to `wheels/`. |
| `--wheels-dir` (`wheels_dir = ...`) | Local directory or list of directories holding `.whl` files. Automatically disables PyPI lookups when paired with `--offline`. |
| `--no-pypi` (`no_pypi = true`) | Ignores PyPI and cached index metadata. Resolves wheels from `--wheels-dir` and local `.whl` paths in a lockfile, plus the `pip` wheel cache when using `pip`. To reuse a `uv` cache from `vacpack download`, pass `--offline` without `--no-pypi`. |
| `--index-url` (`index_url = ...`) | Replaces the default package index URL when downloading wheels, or when building a project wheel with `uv` or `pip`. |
| `--extra-index-url` (`extra_index_urls = [...]`) | Adds one or more extra package index URLs (repeatable on the CLI). |
| `--require-hashes` (`require_hashes = true`) | Verifies every dependency in the lockfile or `requirements.txt` against pinned `--hash=sha256:...` digests. |
| `--verify-only` (`verify_only = true`) | Stages, installs dependencies, runs plugins, validates the entrypoint, and checks binary compatibility without resolving a launcher or writing output files. |

Project wheel builds forward `--offline`, `--no-pypi`, `--wheels-dir`, `--index-url`, and `--extra-index-url` only with the `uv` and `pip` builders. Setting `builder = "auto"` picks `uv` or `pip` automatically when those options are set. Explicit `pdm`, `poetry`, `hatch`, and `build` builders are rejected with `--offline` or `--no-pypi`.

## Proving the Entire Build Chain End to End

Follow these steps to remove prebuilt binaries from your release pipeline.

### 1. Build the Static Executable Wrapper from Source (Optional)

Each platform wheel ships the matching host wrapper, and the source distribution includes `src/go/launcher/` with no compiled binaries. To mirror prebuilt wrappers internally, set `VACPACK_LAUNCHER_URL` to the full version path of your mirror (such as `https://mirror.example.com/vacpack/v0.2.0` or `file:///srv/vacpack/v0.2.0`), and run `vacpack download` before packing with `--offline` (or pass `--custom-launcher`). If policy requires building the wrapper from source, `src/go/launcher/` has zero external Go modules:

```bash
mkdir -p dist
(
  cd src/go/launcher
  CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \
    go build -trimpath -buildvcs=false -ldflags="-s -w -buildid=" -o ../../../dist/vacpack-launcher-linux-amd64 .
)
```

### 2. Pack Completely Air-Gapped (`offline = true`)

Prepare a local `./wheels` directory and hash-pinned `requirements.txt`. Point `--python-build` at your source-built CPython archive or a cached `python-build-standalone` `.tar.gz`:

```bash
uvx vacpack pack \
  --project . \
  --target linux-x64 \
  --python-build ./artifacts/cpython-3.13.15-linux-x86_64.tar.gz \
  --python-sha256 <expected-64-hex-sha256> \
  --custom-launcher dist/vacpack-launcher-linux-amd64 \
  --requirements requirements.txt \
  --wheels-dir ./wheels \
  --offline \
  --require-hashes \
  --output dist/myapp
```

Equivalent `pyproject.toml` for an air-gapped build:

```toml
[tool.vacpack]
name = "myapp"
entry_point = "myapp.cli:main"
project = "."
target = "linux-x64"
output = "dist/myapp"
custom_launcher = "dist/vacpack-launcher-linux-amd64"
offline = true
require_hashes = true
requirements = "requirements.txt"
wheels_dir = "wheels"

[tool.vacpack.python]
version = "3.13"
path = "artifacts/cpython-3.13.15-linux-x86_64.tar.gz"
sha256 = "<expected-64-hex-sha256>"
```

If CI pulls verified archives from an internal artifact mirror instead of public PyPI:

```toml
[tool.vacpack]
name = "myapp"
entry_point = "myapp.cli:main"
project = "."
no_pypi = true
require_hashes = true
requirements = "requirements.txt"
wheels_dir = "wheels"

[tool.vacpack.python]
version = "3.13"
url = "https://artifacts.internal.example/python/cpython-3.13.15-linux-x86_64.tar.gz"
sha256 = "<expected-64-hex-sha256>"
```

Omitting `project` expects the app wheel or package to be listed inside `requirements.txt`.

### 3. Sign and Record Machine-Readable Verification Evidence

When `--target` is omitted, `vacpack sign` detects the target from Mach-O, PE, or ELF headers (pass `--target` for archives or to override detection). After in-place signing, it refreshes an existing `<artifact>.sha256` sidecar. Supply `--key` (or `--certificate-identity` and `--certificate-oidc-issuer`) so `vacpack verify --check-signature` verifies detached `cosign` signatures cryptographically:

```bash
vacpack sign dist/myapp --target linux-x64 --mode sign --tool cosign --identity cosign.key
vacpack verify --check-signature --json --key cosign.pub dist/myapp > dist/myapp.verify.json
```

Without `--key` or certificate flags, `.sig` checks and off-host `static-inspect` checks report presence only (`signed: true, verified: false`). In that case, `vacpack verify --check-signature` exits `1`.

You can also verify the detached signature directly with `cosign verify-blob --key cosign.pub --signature dist/myapp.sig dist/myapp`.

The JSON report records payload offset, payload size, SHA-256 digest, embedded launch configuration, and signature verification status.
