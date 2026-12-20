# Python Packager Review Checklist

- `PY-01`: Trailer byte layout (`config JSON + uint32 LE + <8sQ32s VACPCK01`) matches `src/go/launcher/main.go::readTrailer`.
- `PY-02`: No runtime third-party dependencies added to `pyproject.toml`.
- `PY-03`: Python 3.11–3.15 compatible syntax only (no 3.12+ syntax like PEP 695 `type` aliases).
- `PY-04`: Strict `mypy` and Ruff pass without inline `#` comments or suppressed errors.
- `PY-05`: Tests exercise real files in `tmp_path` rather than mocked I/O.
- `PY-06`: `assemble_onefile` promotes via atomic temp-file write + cleanup, and `archive_distribution` preserves reproducible gzip/tar mtime normalization.
