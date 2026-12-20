# Planner Notes: ch01-package-and-tests

## Files Written

- `chapters/ch01-package-and-tests/spec.md`
- `chapters/ch01-package-and-tests/tasks/t01-exceptions-rename-and-imports.md`
- `chapters/ch01-package-and-tests/tasks/t02-package-markers-and-main.md`
- `chapters/ch01-package-and-tests/tasks/t03-unit-test-layout-and-coverage.md`
- `chapters/ch01-package-and-tests/tasks/t04-integration-roundtrip-suite.md`

## Task Summaries

- `ch01:t01`: Rename `src/py/vacpack/errors.py` to `exceptions.py`, update imports, and add `check_staged_glibc` to `bundler.__all__`.
- `ch01:t02`: Add `py.typed`, `__metadata__.py`, and `__main__.py`, exporting `__project__` and `__version__`.
- `ch01:t03`: Migrate flat tests into `src/py/tests/unit/` with `conftest.py` and add real-file unit tests for `bundler`, `elf`, and `cli`.
- `ch01:t04`: Add `src/py/tests/integration/test_onefile_roundtrip.py` (parallel with `ch01:t03`).

## Root Spec Issues

None.

## Open Questions

None.
