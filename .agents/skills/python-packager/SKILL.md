---
name: python-packager
description: "Use when implementing or modifying Python packaging, trailer encoding, ELF glibc checks, runtime cache inspection, or CLI code under src/py/vacpack. Don't use for Go launcher changes under src/go/launcher (use go-launcher)."
---

# Python Packager

<!-- truth: start -->
- Zero runtime dependencies; Python 3.9–3.15 compatible (Python 3.11+ dev tooling).
- Strict `zuban`, Ruff `ALL`, `slotscheck`, `codespell`, Google docstrings, Python 3.9-safe PEP 585 + `Optional`/`Union` types (zero `from __future__ import annotations`), no inline `#` comments.
- Keep `VACPCK01` trailer framing identical to `src/go/launcher/main.go`.
- Use `@dataclass(frozen=True)` with explicit `__slots__` on non-defaulted models, explicit tuple `__all__`, and atomic temp-file writes.
<!-- truth: end -->

## Scope

- `src/py/vacpack/{__init__,__main__,__metadata__,bundler,cli,elf,exceptions,runtime_cache,targets,trailer}.py`, `src/py/vacpack/py.typed`
- `src/py/tests/{unit,integration,fixtures}/`

## References

- [Modules & Contracts](references/modules-and-contracts.md)
- [Architecture](../../bundles/knowledge/architecture/launcher-and-trailer.md)
- [Packaging & Runtime Domain](../../bundles/knowledge/domains/packaging-and-runtime.md)
- [Python & Go Conventions](../../bundles/knowledge/patterns/python-and-go-conventions.md)
- [Binary & Runtime Gotchas](../../bundles/knowledge/gotchas/binary-and-runtime.md)
- [Testing](../../bundles/knowledge/testing/suite.md)
- [Workflow](../../bundles/knowledge/workflow.md)

## Verification

- **Fast Chapter Check**: `make lint-py && make test-unit`
- **Full Release Check** (`/flow finish` or CI): `make check`
