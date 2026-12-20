---
type: guidelines
title: "Product & Engineering Guidelines"
description: "Design principles, deep module boundaries, prose rules, and dependency discipline for vacpack."
status: stable
tags: [guidelines, architecture, style]
generated:
  by: "flow/setup"
  at: "2026-12-20T18:36:00Z"
verified:
  - by: "flow/setup"
    at: "2026-12-20T18:36:00Z"
sources:
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Project configuration"
  - id: trailer
    resource: "repo:src/py/vacpack/trailer.py"
    title: "Trailer framing module"
---

# Product & Engineering Guidelines

<!-- truth: start -->
Zero runtime dependencies in both Python and Go.
Python 3.11–3.15 compatibility with strict `mypy` and Ruff enforcement.
One prebuilt launcher stub per OS/arch serves any Python app via trailer-embedded launch config.
Never run `strip` or `objcopy` on assembled onefile binaries.
<!-- truth: end -->

## Engineering Standards

- **Zero runtime dependencies**: Both `src/py/vacpack/` and `src/go/launcher/` rely exclusively on their respective standard libraries.[^pyproject]
- **Parameterized launcher**: App-specific values (`app_name`, `python_module`, `python_minor`, `env_prefix`) live in the JSON block before the 48-byte `VACPCK01` trailer, never as compile-time constants.[^trailer]
- **Present-tense, direct prose**: Use Google-style docstrings, PEP 585/604 types, no inline `#` comments in Python, and standalone clarity in docs and specs.
- **Conventional commits**: Use `<type>(<scope>): <summary>` on feature/fix branches; never commit directly to `main`.

[^pyproject]: `pyproject.toml`
[^trailer]: `src/py/vacpack/trailer.py`
