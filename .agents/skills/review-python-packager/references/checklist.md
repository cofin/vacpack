# Python Packager Review Checklist

- `PY-01`: Trailer byte layout (`config JSON + uint32 LE + <8sQ32s VACPCK01`) matches `src/go/launcher/main.go::readTrailer`.
- `PY-02`: No runtime third-party dependencies added to `pyproject.toml`.
- `PY-03`: Python 3.9–3.15 compatible runtime syntax only (no PEP 604 `X | Y`, `dataclass(slots=True)`, `from __future__ import annotations`, or PEP 695 `type` aliases).
- `PY-04`: Strict `zuban`, Ruff `ALL`, `slotscheck`, and `codespell` pass without inline `#` comments or suppressed errors in `src/py/vacpack/`.
- `PY-05`: Tests exercise real files in `tmp_path` rather than mocked I/O.
- `PY-06`: `assemble_onefile` promotes via atomic temp-file write + cleanup, and `archive_distribution` preserves reproducible gzip/tar mtime normalization.
