# vacpack — Agent Instructions

vacpack builds hermetic standalone Python executables and relocatable archives using a reusable static Go launcher stub (`src/go/launcher/`) and a zero-dependency Python packager (`src/py/vacpack/`).

## Flow Operational Rule

Read `.agents/setup-state.json`, [`.agents/bundles/index.md`](.agents/bundles/index.md), [`.agents/bundles/knowledge/workflow.md`](.agents/bundles/knowledge/workflow.md), and [`.agents/skills/index.md`](.agents/skills/index.md) before modifying code. Keep specs, chapters, and task worksheets synchronized in place in present tense with zero standalone `---` body rules and frontmatter-free subdirectory `index.md` files.

## Entry Points

- [Bundle Index](.agents/bundles/index.md) — OKF v0.3 root index for product, knowledge, specs, and research
- [Product Definition](.agents/bundles/product/product.md) — Purpose, artifacts, and scope
- [Tech Stack](.agents/bundles/product/tech-stack.md) — Python 3.9–3.15 runtime (`uv_build`, `zuban`, Ruff `ALL`), Go 1.24+ stdlib, Zensical docs, and GitHub Actions
- [Workflow](.agents/bundles/knowledge/workflow.md) — Verified setup, lint, typecheck, test, and build commands
- [Skills & Agents Index](.agents/skills/index.md) — Project-local domain skills, review skills, and subagents

<!-- project-customization: start -->
Commits remain local unless the user explicitly asks to push. Never create, move, or delete Git tags without explicit request. Never commit or push directly to `main`; work on feature/fix branches.
<!-- project-customization: end -->

## Quick Commands

```bash
make install       # Sync virtualenv via uv (all dependency groups)
make lint          # Ruff ALL + format check + zuban + slotscheck + codespell + go vet
make lint-all      # lint + prek + zizmor
make type-check    # Strict zuban on src/py/vacpack (3.9) and tools (3.11)
make test          # Pytest (unit + integration) + go test (skips go when absent)
make docs          # Build and verify Zensical docs site
make build-launchers # Cross-compile static native launchers, .gz copies, and SHA256SUMS
make build-wheel   # Build py3-none-any wheel, sdist, and (when launchers exist) 6 platform wheels
make verify-wheels # Verify wheel and sdist metadata, RECORD, py.typed, and absence of leaks
make check         # lint + test
```
