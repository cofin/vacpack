## Files Written

- `chapters/ch01-api-config-and-targets/spec.md`
- `chapters/ch01-api-config-and-targets/tasks/t01-targets-and-cache-paths.md`
- `chapters/ch01-api-config-and-targets/tasks/t02-toml-and-pack-spec.md`
- `chapters/ch01-api-config-and-targets/tasks/t03-plugin-protocol-and-packer.md`
- `chapters/ch01-api-config-and-targets/tasks/t04-hatch-builder-integration.md`

## Task Summaries

- `t01`: Expand `TARGET_SPECS` to 8 targets with aliases and OS-standard `default_runtime_base()`.
- `t02`: Define `PackSpec` value objects and zero-dependency `[tool.vacpack]` TOML loader.
- `t03`: Implement `VacpackPlugin` protocol, `vacpack.plugins` entry-point discovery, and `Packer`/`pack()`.
- `t04`: Register lazy Hatchling `vacpack` and `onefile` build targets with zero runtime dependency overhead.

## Root Spec Issues

None

## Open Questions

None
