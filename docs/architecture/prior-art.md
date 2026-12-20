# Prior Art & Inspiration

Standalone Python packaging stands on decades of engineering across the ecosystem. These projects shaped the ideas and conventions behind modern single-file Python distribution:

| Project | Approach | Notable Ideas |
| :--- | :--- | :--- |
| **[PyApp](https://ofek.dev/pyapp/)** | Compiles a Rust bootstrapper per application that embeds or downloads a Python distribution into a local cache | Self-bootstrapping single-file UX, content-addressed runtime caches, and zero-config CLI distribution |
| **[Nuitka](https://nuitka.net/)** | Ahead-of-time compiles Python to C/C++ with `--standalone` and `--onefile` build modes | Ergonomic standalone/onefile packaging workflows, explicit dependency collection, and target binary verification |
| **[PyInstaller](https://pyinstaller.org/)** | Bundles bytecode and shared libraries into a single-file bootloader across Linux, macOS, and Windows | Popularized the cross-platform single-file executable mental model for Python applications |
| **[scie-jump](https://github.com/a-scie/jump) / [PEX](https://docs.pex-tool.org/) / [Shiv](https://shiv.readthedocs.io/)** | Self-extracting content-addressed archives and isolated Python zipapps | Content-addressed extraction keys, hermetic Python flags (`-P -s`), and scrubbing host `PYTHON*` environment variables |
| **[python-build-standalone](https://gregoryszorc.com/docs/python-build-standalone/main/) & [uv](https://docs.astral.sh/uv/)** | Relocatable CPython distributions and fast cross-platform wheel resolution | Curated SHA-256-pinned CPython builds and deterministic cross-platform wheel installation |

## Where `vacpack` Fits

`vacpack` combines several of these ideas around a specific set of trade-offs:

- **No compiler at package time**: Instead of compiling a launcher per app, `vacpack` bundles six prebuilt static native launchers (`linux`, `darwin`, `windows` across `amd64`/`arm64`) parameterized by a `VACPCK01` JSON trailer, so packing requires only Python 3.9+ and `uv`.
- **Native container signing first**: On macOS, payloads live inside `LC_SEGMENT_64(__VACPACK)` before `__LINKEDIT` with an Apple-format ad-hoc `LC_CODE_SIGNATURE` for Apple Silicon; on Windows, trailers sit ahead of Authenticode `DataDirectory[4]`.
- **Fast warm starts**: Bundles extract once per SHA-256 digest into the OS user cache directory with exclusive locking, skipping extraction on subsequent runs.
- **Built on `python-build-standalone` and `uv`**: Uses pinned `python-build-standalone` runtimes and `uv` wheel resolution by default, while supporting fully custom source-built Python distributions via `--python-dist`.
