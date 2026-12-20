# False-Positive Suppressions

- `FP-PY-01`: Pure-Python ELF64, Mach-O, and PE parsing in `src/py/vacpack/{elf,compat,macho,pe}.py` intentionally avoids `readelf`/`pyelftools`/`LIEF` to keep zero runtime dependencies. DO NOT FLAG as reinventing the wheel.
- `FP-PY-02`: `uv_build` backend configuration in `pyproject.toml` intentionally excludes `__pycache__`, `.DS_Store`, and `**/SHA256SUMS` while anchoring root excludes with `/`. DO NOT FLAG missing Hatchling build-backend config.
- `FP-PY-03`: `src/py/vacpack/extensions/hatch.py` intentionally lazy-imports `hatchling` and `TomlReader` intentionally falls back to optional `tomli` (`vacpack[toml]`) on Python 3.9–3.10 so `dependencies = []` holds. DO NOT FLAG as missing top-level imports or undeclared dependencies.
