# Getting Started

`vacpack` is a zero-dependency Python 3.9–3.15 package that assembles hermetic relocatable `.tar.gz` archives and single-file executables from a staged runtime directory. Because the host Python running `vacpack` is decoupled from the bundled `python-build-standalone` runtime, legacy hosts on Python 3.9+ can pack modern standalone Linux executables.

- [Installation](installation.md) — Install with `uv` or `pip`.
- [Quickstart](quickstart.md) — Archive and assemble a onefile binary in Python.
- [CLI Guide](cli.md) — Use `vacpack` or `python -m vacpack` from the shell.
