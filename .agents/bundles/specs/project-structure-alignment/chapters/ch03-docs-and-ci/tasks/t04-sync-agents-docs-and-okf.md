---
type: Task
id: "project-structure-alignment:ch03:t04"
chapter_id: ch03-docs-and-ci
title: "Sync AGENTS.md, .agents/ knowledge/skills/subagents, and Codex pointers"
description: "Update AGENTS.md and all .agents/ chapters, skills, and subagents to reflect exceptions.py, zuban, unit/integration tests, Zensical docs, and new Makefile targets."
status: stable
state: completed
priority: P1
verification_strategy: documentation_validation
worksheet_format: compact
depends_on:
  - "project-structure-alignment:ch03:t01"
  - "project-structure-alignment:ch03:t02"
  - "project-structure-alignment:ch03:t03"
read_set:
  - AGENTS.md
  - .agents/bundles/product/product-guidelines.md
  - .agents/bundles/product/tech-stack.md
  - .agents/bundles/knowledge/workflow.md
  - .agents/bundles/knowledge/architecture/launcher-and-trailer.md
  - .agents/bundles/knowledge/domains/packaging-and-runtime.md
  - .agents/bundles/knowledge/patterns/python-and-go-conventions.md
  - .agents/bundles/knowledge/testing/suite.md
  - .agents/skills/python-packager/SKILL.md
  - .agents/skills/python-packager/references/modules-and-contracts.md
  - .agents/skills/review-python-packager/SKILL.md
  - .agents/skills/review-python-packager/references/checklist.md
  - .agents/agents/python-packager-reviewer.md
  - .agents/agents/python-packager-specialist.md
  - .agents/bundles/specs/project-structure-alignment/spec.md
  - .agents/bundles/specs/project-structure-alignment/research/project-structure-and-naming_20261220.md
  - .agents/bundles/specs/project-structure-alignment/chapters/ch01-package-and-tests/spec.md
  - .agents/bundles/specs/project-structure-alignment/chapters/ch01-package-and-tests/tasks/t01-exceptions-rename-and-imports.md
  - .agents/bundles/specs/project-structure-alignment/chapters/ch01-package-and-tests/tasks/t03-unit-test-layout-and-coverage.md
files:
  - AGENTS.md
  - .agents/bundles/product/product-guidelines.md
  - .agents/bundles/product/tech-stack.md
  - .agents/bundles/knowledge/workflow.md
  - .agents/bundles/knowledge/architecture/launcher-and-trailer.md
  - .agents/bundles/knowledge/domains/packaging-and-runtime.md
  - .agents/bundles/knowledge/patterns/python-and-go-conventions.md
  - .agents/bundles/knowledge/testing/suite.md
  - .agents/skills/python-packager/SKILL.md
  - .agents/skills/python-packager/references/modules-and-contracts.md
  - .agents/skills/review-python-packager/SKILL.md
  - .agents/skills/review-python-packager/references/checklist.md
  - .agents/agents/python-packager-reviewer.md
  - .agents/agents/python-packager-specialist.md
  - .agents/bundles/specs/project-structure-alignment/spec.md
  - .agents/bundles/specs/project-structure-alignment/research/project-structure-and-naming_20261220.md
  - .agents/bundles/specs/project-structure-alignment/chapters/ch01-package-and-tests/spec.md
  - .agents/bundles/specs/project-structure-alignment/chapters/ch01-package-and-tests/tasks/t01-exceptions-rename-and-imports.md
  - .agents/bundles/specs/project-structure-alignment/chapters/ch01-package-and-tests/tasks/t03-unit-test-layout-and-coverage.md
tests: []
estimated_loc: 160
plan_revision: 2
plan_commit: "9305321"
claimed_by: null
claimed_at: null
commit: de5e833
sources:
  - id: agents_md
    resource: "repo:AGENTS.md"
    title: "Root agent instructions"
  - id: workflow_md
    resource: "repo:.agents/bundles/knowledge/workflow.md"
    title: "Workflow knowledge chapter"
tags: [okf, agents, skills, docs-sync]
last_verified_at: "2026-12-20T19:35:11.146Z"
last_verified_commit: de5e833
---

# Task: Sync `AGENTS.md`, `.agents/` Knowledge/Skills/Subagents, and Codex Pointers

## Objective & Scope Boundary

Update `AGENTS.md`[^agents_md] (preserving `<!-- project-customization: start -->` verbatim and `<= 100` lines), `.agents/bundles/{product,knowledge}/**`[^workflow_md] (including `knowledge/architecture/launcher-and-trailer.md`), `.agents/skills/{python-packager,review-python-packager}/**`, and `.agents/agents/python-packager-{reviewer,specialist}.md` so every reference to `errors.py`, `mypy`, flat tests, or old `Makefile` targets reflects `exceptions.py`, `zuban`, `src/py/tests/{unit,integration}/`, `zensical`, and the new `Makefile` targets. Also update the 5 `sources:` entries in `.agents/bundles/specs/project-structure-alignment/` that pointed at pre-rename `repo:src/py/vacpack/errors.py` or `repo:src/py/tests/test_trailer.py` to `repo:src/py/vacpack/exceptions.py` and `repo:src/py/tests/unit/test_trailer.py` so `flow catalog lint --json` passes with `missing_sources: []`. Re-run `flow agents sync --harness codex --json`.

## Bounded Read Manifest

- `AGENTS.md`, the 13 `.agents/` knowledge/product/skill/agent files, and the 5 spec/research files with pre-rename `sources:` entries listed in `read_set`

## Contracts & Edge Cases

- Zero stale `repo:src/py/vacpack/errors.py` or `repo:src/py/tests/test_trailer.py` citations remain in any `.agents/bundles/` `sources:` frontmatter.
- Zero stale `errors.py` or `mypy` references remain in `AGENTS.md`, `.agents/bundles/product/`, `.agents/bundles/knowledge/`, `.agents/skills/`, or `.agents/agents/` (historical spec/research prose under `.agents/bundles/specs/project-structure-alignment/` is excluded from prose grep).
- `knowledge/workflow.md` `# fast chapter check` uses `make lint-py && make test-unit` (no `slow_check_targets` match).
- All `SKILL.md` files remain `<= 200` lines and `< 24,000` bytes; all subagents preserve H1 headings and `skills:` lists.

## Test Matrix

- `flow okf validate --json` reports `errors: 0`, `warnings: 0`.
- `flow catalog lint --json` reports `missing_sources: []`.
- `flow setup audit --json` reports `issues: []`, `broken_links: []`, `fast_check.slow: []`, `fast_check.make.unresolved: []`.

## Verification

```bash
flow agents sync --harness codex --json && flow okf validate --json && flow catalog lint --json && flow setup audit --json
```

## Acceptance Criteria

- Zero stale `errors.py` or `mypy` references remain across `AGENTS.md`, `.agents/bundles/{product,knowledge}/`, `.agents/skills/`, and `.agents/agents/`.
- `flow okf validate`, `flow catalog lint`, and `flow setup audit` all pass cleanly with `missing_sources: []`.

[^agents_md]: `AGENTS.md`
[^workflow_md]: `.agents/bundles/knowledge/workflow.md`
