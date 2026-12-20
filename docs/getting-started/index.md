# Getting Started

`vacpack` is a zero-dependency Python 3.9–3.15 package that builds hermetic relocatable `.tar.gz` archives and single-file executables for Linux (glibc and musl), macOS, and Windows. Configure builds declaratively in `[tool.vacpack]`, extend them with `VacpackPlugin` or `hatch build -t onefile`, stage optional `bun` or `node` companion runtimes, and sign native executables.

- [Installation](installation.md) — Install `vacpack` and optional extras with `uv` or `pip`.
- [Quickstart](quickstart.md) — Configure `PackConfig`, build a onefile executable, and verify its `VACPCK01` trailer.
- [CLI Guide](cli.md) — Use `vacpack` or `python -m vacpack` from the shell.
