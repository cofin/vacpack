# Getting Started

`vacpack` is a zero-dependency Python 3.9 to 3.15 package. It builds relocatable `.tar.gz` archives and single-file executables for Linux (glibc and musl), macOS, and Windows.

Configure builds in `[tool.vacpack]`, extend them with `VacpackPlugin` or `hatch build -t onefile`, stage `bun` or `node` companion runtimes, and sign native executables.

- [Installation](installation.md): Install `vacpack` and optional extras.
- [Quickstart](quickstart.md): Configure `PackConfig`, build a onefile executable, and verify its `VACPCK01` trailer.
- [CLI Guide](cli.md): Run `vacpack` or `python -m vacpack` from the shell.
