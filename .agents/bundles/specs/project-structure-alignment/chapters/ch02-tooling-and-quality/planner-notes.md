# Planner Notes: ch02-tooling-and-quality

## Files Written

- `chapters/ch02-tooling-and-quality/spec.md`
- `chapters/ch02-tooling-and-quality/tasks/t01-pyproject-zuban-and-quality-config.md`
- `chapters/ch02-tooling-and-quality/tasks/t02-prek-hooks-and-tools-scripts.md`
- `chapters/ch02-tooling-and-quality/tasks/t03-makefile-rodete-and-targets.md`
- `chapters/ch02-tooling-and-quality/tasks/t04-remediate-ruff-all-and-zuban.md`

## Task Summaries

- `ch02:t01`: Upgrade `pyproject.toml` to composable dependency groups, `zuban`, Ruff `ALL`, `slotscheck`, `codespell`, `prek`, `zizmor`, `bump-my-version`, and sync `uv.lock`.
- `ch02:t02`: Create `.pre-commit-config.yaml` and `tools/{hooks,scripts}/` (`no_future_annotations.py`, `setup-env.sh`, `verify_wheels.py`, `check_release.py`).
- `ch02:t03`: Upgrade root `Makefile` with `##@` sections, Rodete detection, and canonical targets (parallel with `ch02:t02`).
- `ch02:t04`: Remediate any Ruff `ALL` / `zuban` / `slotscheck` / `codespell` findings across `src/py` and `tools`, and add `src/py/tests/unit/test_tools.py`.

## Root Spec Issues

None.

## Open Questions

None.
