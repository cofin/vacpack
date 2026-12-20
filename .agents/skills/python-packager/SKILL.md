---
name: python-packager
description: "Use when implementing or modifying Python packaging, trailer encoding, ELF glibc checks, runtime cache inspection, or CLI code under src/py/vacpack."
---

# Python Packager

<!-- truth: start -->
Zero runtime dependencies; Python 3.11–3.15 compatible.
Strict `mypy`, Ruff formatting/linting, Google docstrings, PEP 585/604 types, no inline `#` comments.
Keep `VACPCK01` trailer framing identical to `src/go/launcher/main.go`.
<!-- truth: end -->

## Scope

- `src/py/vacpack/{bundler,cli,elf,errors,runtime_cache,targets,trailer}.py`
- `src/py/tests/`

## References

- [Architecture](../../bundles/knowledge/architecture/launcher-and-trailer.md)
- [Testing](../../bundles/knowledge/testing/suite.md)
- [Workflow](../../bundles/knowledge/workflow.md)

## Verification

Run `make check` after edits (Ruff, strict `mypy`, and `pytest`).
