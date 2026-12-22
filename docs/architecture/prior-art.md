# Prior Art & Inspiration

Standalone Python packaging draws on years of work across the ecosystem. These projects shaped the ideas behind single-file Python distribution:

| Project | Approach | Notable Ideas |
| :--- | :--- | :--- |
| **[PyApp](https://ofek.dev/pyapp/)** | Compiles a Rust bootstrapper per application that embeds or downloads a Python distribution into a local cache | Self-bootstrapping single-file UX, content-addressed runtime caches, and CLI distribution |
| **[Nuitka](https://nuitka.net/)** | Ahead-of-time compiles Python to C/C++ with `--standalone` and `--onefile` build modes | Standalone and onefile workflows, explicit dependency collection, and target binary verification |
| **[PyInstaller](https://pyinstaller.org/)** | Bundles bytecode and shared libraries into a single-file bootloader across Linux, macOS, and Windows | Cross-platform single-file executable model for Python applications |
| **[scie-jump](https://github.com/a-scie/jump) / [PEX](https://docs.pex-tool.org/) / [Shiv](https://shiv.readthedocs.io/)** | Self-extracting content-addressed archives and isolated Python zipapps | Content-addressed extraction keys, isolated Python flags (`-P -s`), and scrubbed host `PYTHON*` variables |
| **[python-build-standalone](https://gregoryszorc.com/docs/python-build-standalone/main/) & [uv](https://docs.astral.sh/uv/)** | Relocatable CPython distributions and cross-platform wheel resolution | SHA-256-pinned CPython builds and reproducible cross-platform wheel installation |

## Where `vacpack` Fits

`vacpack` combines these ideas around a narrow set of trade-offs:

- **No compiler at package time**: Each platform wheel bundles the matching static launcher, and cross-target launchers (`linux`, `darwin`, `windows` across `amd64`/`arm64`) download on demand with SHA-256 verification. A `VACPCK01` JSON trailer configures each binary, so packing needs only Python 3.9+ and `uv` or `pip`.
- **Native container signing**: On macOS, payloads sit inside `LC_SEGMENT_64(__VACPACK)` before `__LINKEDIT` with an Apple-format ad-hoc `LC_CODE_SIGNATURE`. On Windows, trailers sit ahead of Authenticode `DataDirectory[4]`.
- **Cached extraction**: Bundles extract once per SHA-256 digest into the OS user cache directory with exclusive locking. Later runs skip extraction.
- **Built on `python-build-standalone` and standard Python tooling**: Uses pinned `python-build-standalone` runtimes, detects existing lockfiles (`uv.lock`, `pylock.toml`, `pdm.lock`, `poetry.lock`, `Pipfile.lock`, `requirements.lock`, and `requirements.txt`), builds wheels with your project's tool, and installs through `uv` or `pip`. Custom source-built Python distributions work through `--python-build`.
