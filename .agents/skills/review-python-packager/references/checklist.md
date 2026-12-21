# Python Packager Review Checklist

- `PY-01`: Trailer byte layout (`config JSON + uint32 LE + <8sQ32s VACPCK01`) matches `src/go/launcher/main.go::readTrailer`.
- `PY-02`: No runtime third-party dependencies added to `pyproject.toml` (`dependencies = []`; optional extras live under `[project.optional-dependencies]` in `pyproject.toml` and are emitted as `; extra ==` markers in wheel `METADATA`).
- `PY-03`: Python 3.9–3.15 compatible runtime syntax only (no PEP 604 `X | Y`, `dataclass(slots=True)`, `from __future__ import annotations`, or PEP 695 `type` aliases).
- `PY-04`: Strict `zuban`, Ruff `ALL`, `slotscheck`, and `codespell` pass without inline `#` comments or suppressed errors in `src/py/vacpack/`.
- `PY-05`: Tests exercise real files in `tmp_path` rather than mocked I/O.
- `PY-06`: `assemble_onefile` promotes via atomic temp-file write + cleanup, and `archive_distribution` preserves reproducible sorted gzip/tar mtime normalization.
- `PY-07`: Mach-O injection keeps `__LINKEDIT` as the final segment, shifts all 9 offset-bearing load commands, and emits a valid 88-byte big-endian `CS_CodeDirectory` ad-hoc signature.
- `PY-08`: PE Authenticode parsing probes `pad` in `0..7` checking both zero bytes and `VACPCK01` magic so payload SHA-256 digests ending in `0x00` are never corrupted.
- `PY-09`: `Packer._emit_outputs` computes `output_sha256` and writes `<binary>.sha256` after `ArtifactSigner.sign()` finishes so in-place signing never leaves stale checksums.
- `PY-10`: User-facing Python APIs, CLI help, and `docs/` use `*Config` names and avoid retired `build-stub` or Go-in-Python-land phrasing.
