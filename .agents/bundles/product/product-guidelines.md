---
type: guidelines
title: "Product & Engineering Guidelines"
description: "Design principles, deep module boundaries, public-interface TDD, ADR criteria, and prose rules for vacpack."
status: stable
tags: [guidelines, architecture, style]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:45:00Z"
verified:
  - by: "agent:flow-setup"
    at: "2026-12-20T18:45:00Z"
    commit: "9305321"
sources:
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Project configuration"
  - id: trailer
    resource: "repo:src/py/vacpack/trailer.py"
    title: "Trailer framing module"
  - id: pkg_init
    resource: "repo:src/py/vacpack/__init__.py"
    title: "Public Python package exports"
---

# Product & Engineering Guidelines

<!-- truth: start -->
- Zero runtime dependencies in both Python and Go.
- Python 3.11–3.15 compatibility with strict `mypy` and Ruff enforcement.
- One prebuilt launcher stub per OS/arch serves any Python app via trailer-embedded launch config.
- Never run `strip` or `objcopy` on assembled onefile binaries.
- Test through public interfaces with real temporary files; reject mocked I/O and mock-only tests.
<!-- truth: end -->

## Deep Modules & Interfaces

- **Zero runtime dependencies**: Both `src/py/vacpack/` and `src/go/launcher/` rely exclusively on their respective standard libraries.[^pyproject]
- **Explicit public surface**: Export stable Python APIs from `src/py/vacpack/__init__.py` and each module's `__all__` tuple, keeping binary parsing and filesystem mechanics behind small public functions.[^pkg_init]
- **Parameterized launcher**: App-specific values (`app_name`, `python_module`, `python_minor`, `env_prefix`) live in the JSON block before the 48-byte `VACPCK01` trailer, never as compile-time constants.[^trailer]

## Testing, ADRs & Documentation

- **Public-interface TDD**: Place unit tests in the canonical module test files (`src/py/tests/test_*.py`, `src/go/launcher/main_test.go`) exercising real files in `tmp_path` or `t.TempDir()` without mocking the module under test.
- **ADR filter**: Record a decision under `knowledge/decisions/` only when it is hard to reverse, surprising without context, and involves a genuine trade-off.
- **First-time reader prose**: Write present-tense, standalone documentation with Google-style docstrings, PEP 585/604 types, no inline `#` comments in Python, `[k/N files documented]` coverage in specs, and `4-6` node conceptual diagrams in `docs/`.
- **Conventional commits**: Use `<type>(<scope>): <summary>` on feature/fix branches; never commit directly to `main`.

[^pyproject]: `pyproject.toml`
[^trailer]: `src/py/vacpack/trailer.py`
[^pkg_init]: `src/py/vacpack/__init__.py`
