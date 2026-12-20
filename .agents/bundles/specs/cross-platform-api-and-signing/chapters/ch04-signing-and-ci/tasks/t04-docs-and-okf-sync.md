---
type: Task
id: "ch04:t04"
chapter_id: ch04-signing-and-ci
title: "Sync docs, CLI reference, examples, and OKF knowledge"
description: "Update all 18 user docs, CLI reference, examples, OKF knowledge chapters, and project skills in present tense and verify with make docs and flow okf validate."
status: stable
state: completed
priority: medium
verification_strategy: docs
worksheet_format: compact
depends_on:
  - "ch04:t03"
read_set:
  - README.md
  - docs/index.md
  - docs/getting-started/installation.md
  - docs/getting-started/cli.md
  - docs/usage/onefile.md
  - docs/reference/index.md
  - docs/examples/pack_and_verify.py
  - tools/docs/generate_cli_docs.py
  - .agents/bundles/product/product.md
  - .agents/bundles/product/tech-stack.md
  - .agents/bundles/knowledge/architecture/launcher-and-trailer.md
  - .agents/bundles/knowledge/domains/packaging-and-runtime.md
  - .agents/bundles/knowledge/gotchas/binary-and-runtime.md
  - .agents/bundles/knowledge/testing/suite.md
  - .agents/bundles/knowledge/workflow.md
  - .agents/skills/python-packager/references/modules-and-contracts.md
  - .agents/skills/go-launcher/references/launcher-internals.md
files:
  - README.md
  - docs/index.md
  - docs/getting-started/installation.md
  - docs/getting-started/cli.md
  - docs/usage/onefile.md
  - docs/reference/index.md
  - docs/reference/cli.md
  - docs/examples/pack_and_verify.py
  - tools/docs/generate_cli_docs.py
  - .agents/bundles/product/product.md
  - .agents/bundles/product/tech-stack.md
  - .agents/bundles/knowledge/architecture/launcher-and-trailer.md
  - .agents/bundles/knowledge/domains/packaging-and-runtime.md
  - .agents/bundles/knowledge/gotchas/binary-and-runtime.md
  - .agents/bundles/knowledge/testing/suite.md
  - .agents/bundles/knowledge/workflow.md
  - .agents/skills/python-packager/references/modules-and-contracts.md
  - .agents/skills/go-launcher/references/launcher-internals.md
tests:
  - src/py/tests/unit/test_docs_sync.py
estimated_loc: 260
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "81e8e3afd6c4a5a6a1366743b990d9aeb0186b5d"
sources:
  - id: ch04
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch04-signing-and-ci/spec.md"
    title: "Chapter 4 specification"
  - id: root_spec
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/spec.md"
    title: "Root specification documentation checklist"
tags:
  - docs
  - okf
  - skills
---

# Task t04: Sync docs, CLI reference, examples, and OKF knowledge

## Objective & Scope Boundary

Synchronize all 18 user documentation files, regenerated CLI reference, runnable example, OKF product/knowledge chapters, and project-local skills in present tense so every new cross-platform feature, API layer, `[tool.vacpack]` config, `VacpackPlugin`, Hatch target (`hatch build -t onefile`), companion runtime (`bun`/`node`), and signing workflow is accurately documented.[^ch04][^root_spec]

## Bounded Read Manifest

- All 18 files listed in `files:` above.

## Contracts & Edge Cases

- Regenerate `docs/reference/cli.md` via `uv run --no-sync python tools/docs/generate_cli_docs.py` covering `pack`, `verify`, `sign`, and `runtime`.
- Keep `README.md` minimalist with zero Go/stub jargon; document Linux/macOS/Windows support, `[tool.vacpack]`, `hatch build -t onefile`, and `vacpack.pack(...)`.
- Update `docs/examples/pack_and_verify.py` so it remains runnable end-to-end via `uv run --no-sync python docs/examples/pack_and_verify.py`.
- Keep all OKF bundle files conformant with OKF v0.3 (present tense, `<= 40`-line truth blocks, 1:1 `sources:`/`[^id]:`, zero standalone `---` body rules).

## Test Matrix

- `src/py/tests/unit/test_docs_sync.py`: verify `render_cli_markdown()` matches `docs/reference/cli.md` and `docs/examples/pack_and_verify.py` runs cleanly.
- Run `make docs` and `flow okf validate`.

## Verification

```bash
make docs && uv run --no-sync python docs/examples/pack_and_verify.py && uv run --no-sync pytest src/py/tests/unit/test_docs_sync.py -q --tb=short && flow okf validate
```

## Acceptance Criteria

- All 18 files in root spec `## 3. Documentation & OKF Knowledge Plan` are updated and checked off (`[18/18 files documented]`).
- `make docs` builds cleanly with all public exports documented and zero broken links.
- `flow okf validate` exits `0` with 0 errors and 0 warnings.

[^ch04]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch04-signing-and-ci/spec.md`
[^root_spec]: `.agents/bundles/specs/cross-platform-api-and-signing/spec.md`
