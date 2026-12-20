# Chapters: Project Structure, Naming, Zuban Quality Stack, Docs & CI Alignment

- [ch01 — Python Package Hygiene & Canonical Test Layout](ch01-package-and-tests/spec.md) — `[completed]` (`c3af897`) Rename `errors.py` to `exceptions.py`, add `py.typed`/`__metadata__.py`/`__main__.py`, fix `bundler.__all__`, and migrate tests into `unit/` + `integration/`.
- [ch02 — Zuban Quality Stack, Tools & Rodete Makefile](ch02-tooling-and-quality/spec.md) — `[completed]` (`ed92e1a`) Upgrade `pyproject.toml` (`zuban`, Ruff `ALL`, `prek`, `slotscheck`, `zizmor`, `bump-my-version`, `twine`), add `tools/` hooks/scripts, upgrade `Makefile`, and resolve lint/type findings.
- [ch03 — Zensical Docs, Hardened CI & OKF Knowledge Sync](ch03-docs-and-ci/spec.md) — `[completed]` (`d86cd43`) Scaffold Zensical docs + `tools/docs/` verifiers, extend zero-dependency runtime to Python 3.9–3.15, harden GitHub Actions workflows (`zizmor`-clean), and synchronize `AGENTS.md` and `.agents/` knowledge/skills.
