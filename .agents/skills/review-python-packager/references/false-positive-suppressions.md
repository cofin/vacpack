# False-Positive Suppressions

- `FP-PY-01`: Pure-Python ELF64 parsing in `src/py/vacpack/elf.py` intentionally avoids `readelf`/`pyelftools` to keep zero dependencies. DO NOT FLAG as reinventing the wheel.
- `FP-PY-02`: `uv_build` backend configuration in `pyproject.toml` intentionally excludes `__pycache__` and `.DS_Store`. DO NOT FLAG missing Hatchling config.
