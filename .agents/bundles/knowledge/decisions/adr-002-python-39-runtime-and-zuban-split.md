---
type: decision
title: "ADR-002: Zero-Dependency Python 3.9–3.15 Runtime with Split Zuban Tooling"
description: "Support Python 3.9–3.15 in src/py/vacpack with zero runtime dependencies while keeping dev, docs, and build tooling on Python 3.11+."
status: stable
tags: [decision, adr, python-39, zuban, packaging]
generated:
  by: "flow/finish"
  at: "2026-12-20T19:41:00Z"
verified:
  - by: "agent:flow-executor"
    at: "2026-12-20T19:41:00Z"
    commit: "fa1dd2c"
sources:
  - id: pyproject
    resource: "repo:pyproject.toml"
    title: "Python >=3.9 manifest, marker-gated dev groups, and zuban/Ruff config"
  - id: makefile
    resource: "repo:Makefile"
    title: "Split zuban check targets for src/py/vacpack (3.9) and tools (3.11)"
  - id: bundler
    resource: "repo:src/py/vacpack/config.py::PackConfig"
    title: "Defaulted frozen configuration dataclass"
  - id: trailer
    resource: "repo:src/py/vacpack/trailer.py::TrailerInfo"
    title: "Non-defaulted frozen dataclass with explicit __slots__"
---

# ADR-002: Zero-Dependency Python 3.9–3.15 Runtime with Split Zuban Tooling

<!-- truth: start -->
- `src/py/vacpack/` targets Python 3.9–3.15 with zero runtime dependencies (`dependencies = []`, no `typing-extensions`) so legacy Linux hosts can `pip install vacpack` and pack modern standalone Python 3.13+ runtimes.
- Runtime annotations use Python 3.9 stdlib `Optional`/`Union` and PEP 585 built-in generics (with quoted strings reserved for forward references such as `"LaunchConfig"`) and zero `from __future__ import annotations`.
- Non-defaulted frozen dataclasses define explicit `__slots__`; defaulted dataclasses (`LaunchConfig`, `PackContext`, `TargetOverride`, `PythonConfig`, `AssetConfig`, `RuntimeConfig`, `SignConfig`, `PackConfig`) omit `slots=True` (excluded in `[tool.slotscheck]`) because Python rejects manual `__slots__` alongside class-level field defaults.
- Dev, docs, and build dependency groups (`zuban`, `zensical`, `zizmor`, `prek`, `twine`) are marker-gated to `python_version >= '3.11'`, and `zuban` typechecks `src/py/vacpack` at `3.9` and `tools` at `3.11`.
<!-- truth: end -->

## Context

`vacpack` decouples the host Python running the packager from the `python-build-standalone` CPython embedded inside the output archive or onefile executable. Operators on legacy enterprise Linux distributions (RHEL 8/9, Rocky 9, Debian 11, Ubuntu 20.04) frequently have system Python 3.9 installed and want to `pip install vacpack` without bootstrapping a newer host Python first.[^pyproject]

At the same time, repository conventions forbid `from __future__ import annotations` (enforced by `tools/hooks/no_future_annotations.py`) and standardize contributor tooling (`zuban`, `zensical`, `zizmor`, `tools/docs/` using stdlib `tomllib`) on Python 3.11+.

## Decision

1. **Zero-dependency Python 3.9–3.15 package**: Set `requires-python = ">=3.9"` with `dependencies = []` (no `typing-extensions` needed because `Final`, `Literal`, `NoReturn`, `Optional`, `Union`, and PEP 585 generics are all in Python 3.9 stdlib).[^pyproject]
2. **Python 3.9-safe dataclasses and context managers**: Use explicit `__slots__` on non-defaulted frozen dataclasses (`ArtifactPin`, `TargetSpec`, `TrailerInfo`, `PackResult`, `SignatureReport`, `RuntimeCacheEntry`, `RuntimeEnvironmentReport`, `RuntimePruneReport`), plain `@dataclass` on defaulted dataclasses (`LaunchConfig`, `PackContext`, `TargetOverride`, `PythonConfig`, `AssetConfig`, `RuntimeConfig`, `SignConfig`, `PackConfig`) with an explicit `[tool.slotscheck] exclude-classes` entry, and `contextlib.ExitStack` instead of Python 3.10 parenthesized multi-line `with`.[^bundler][^trailer]
3. **Marker-gated dev tooling and split `zuban` checks**: Gate `lint`, `doc`, and `build` dependency groups with `; python_version >= '3.11'` so `uv lock` resolves cleanly across `>=3.9`, set `[tool.zuban] python_version = "3.9"` and `[tool.ruff] target-version = "py39"`, and run `zuban check src/py/vacpack` (3.9) plus `zuban check --python-version 3.11 tools` in `Makefile` and CI.[^pyproject][^makefile]

## Consequences

- **Positive**: Legacy Python 3.9 hosts install a single zero-dependency `py3-none-any` wheel and pack modern standalone Linux binaries; `zuban` statically prevents accidental 3.10+/3.11+ syntax or stdlib leaks into `src/py/vacpack/`; `tools/docs/` keeps clean stdlib `tomllib` usage.
- **Trade-off**: Contributors must use `Optional[T]` / `Union[A, B]` instead of `T | None` or `"T | None"` in `src/py/vacpack/`, `tests/`, and `tools/`, and defaulted config dataclasses carry a standard `__dict__` (negligible since they are instantiated once per pack invocation).

## Rejected Alternatives

- **Keep `requires-python = ">=3.11"`**: Rejected because it blocks direct `pip install vacpack` on legacy RHEL/Debian/Ubuntu hosts whose system Python is 3.9.
- **Add `typing-extensions` as a runtime dependency**: Rejected because all required typing primitives already exist in Python 3.9 stdlib and adding a dependency breaks the zero-dependency wheel invariant.
- **Enable `from __future__ import annotations`**: Rejected because repository policy forbids stringified annotations via `tools/hooks/no_future_annotations.py`.
- **Branch `@dataclass(frozen=True, slots=True)` on `sys.version_info >= (3, 10)`**: Rejected because duplicating class definitions hurts readability and static typechecking for zero practical memory gain on one-shot config objects.

[^pyproject]: `pyproject.toml`
[^makefile]: `Makefile`
[^bundler]: `src/py/vacpack/config.py::PackConfig`
[^trailer]: `src/py/vacpack/trailer.py::TrailerInfo`
