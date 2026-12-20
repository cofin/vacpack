---
name: python-packager
description: "Use when implementing or modifying Python packaging, trailer encoding, ELF glibc checks, runtime cache inspection, or CLI code under src/py/vacpack. Don't use for Go launcher changes under src/go/launcher (use go-launcher)."
---

# Python Packager

<!-- truth: start -->
- Zero runtime dependencies; Python 3.11–3.15 compatible.
- Strict `mypy`, Ruff formatting/linting, Google docstrings, PEP 585/604 types, no inline `#` comments.
- Keep `VACPCK01` trailer framing identical to `src/go/launcher/main.go`.
- Use `@dataclass(frozen=True, slots=True)`, explicit tuple `__all__`, and atomic temp-file writes.
<!-- truth: end -->

## Scope

- `src/py/vacpack/{__init__,bundler,cli,elf,errors,runtime_cache,targets,trailer}.py`
- `src/py/tests/`

## References

- [Modules & Contracts](references/modules-and-contracts.md)
- [Architecture](../../bundles/knowledge/architecture/launcher-and-trailer.md)
- [Packaging & Runtime Domain](../../bundles/knowledge/domains/packaging-and-runtime.md)
- [Python & Go Conventions](../../bundles/knowledge/patterns/python-and-go-conventions.md)
- [Binary & Runtime Gotchas](../../bundles/knowledge/gotchas/binary-and-runtime.md)
- [Testing](../../bundles/knowledge/testing/suite.md)
- [Workflow](../../bundles/knowledge/workflow.md)

## Verification

- **Fast Chapter Check**: `make lint && make typecheck && make test-py`
- **Full Release Check** (`/flow finish` or CI): `make check`
