# Knowledge

- [Workflow](workflow.md) — Setup, fast chapter checks, full release checks, and Flow chapter loop
- [Launcher & Trailer Architecture](architecture/launcher-and-trailer.md) — Parameterized `VACPCK01` trailer, deep module boundaries, and Go stub execution
- [Packaging & Runtime Domain](domains/packaging-and-runtime.md) — Shared glossary, target pins, runtime CAS layout, and error contracts
- [Python & Go Implementation Conventions](patterns/python-and-go-conventions.md) — Immutable dataclasses, atomic promotion, reproducible archives, and trailer parity
- [Test Suite & Verification](testing/suite.md) — Real-artifact round-trip testing and canonical test map
- [Binary & Runtime Gotchas](gotchas/binary-and-runtime.md) — Strip hazards, macOS target detection, stub lookup, and symlink confinement
- [ADR-001: Parameterized Trailer and Static Stub](decisions/adr-001-parameterized-trailer-and-static-stub.md) — Rationale and rejected alternatives for reusable static Go stubs
- [ADR-002: Zero-Dependency Python 3.9–3.15 Runtime & Split Zuban](decisions/adr-002-python-39-runtime-and-zuban-split.md) — Rationale for Python 3.9 runtime compatibility, dataclass slots split, and marker-gated 3.11+ dev tooling
