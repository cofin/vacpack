# Knowledge

- [Workflow](workflow.md) — Setup, fast chapter checks, full release checks, cost-gated CI, and Flow chapter loop
- [Branding & Minimal README Conventions](branding-and-readme-conventions.md) — Public ecosystem mark conventions, standalone developer-tool pattern, Vacuum Pouch SVG identity, and minimal README layout
- [Launcher & Trailer Architecture](architecture/launcher-and-trailer.md) — Cross-platform ELF/Mach-O/PE framing, `VACPCK01` trailer, deep module boundaries, and native launcher execution
- [Packaging & Runtime Domain](domains/packaging-and-runtime.md) — Shared glossary, 8-target pins, OS-standard runtime CAS layout, and error contracts
- [Python & Go Implementation Conventions](patterns/python-and-go-conventions.md) — Class-first `*Config` dataclasses, atomic promotion, reproducible archives, lazy extensions, and trailer parity
- [Test Suite & Verification](testing/suite.md) — Real-artifact round-trip testing and canonical test map
- [Binary & Runtime Gotchas](gotchas/binary-and-runtime.md) — Strip hazards, Mach-O `__LINKEDIT`/ad-hoc signing, PE `0x00` pad probe, symlink confinement, and CI traps
- [ADR-001: Parameterized Trailer and Static Stub](decisions/adr-001-parameterized-trailer-and-static-stub.md) — Rationale and rejected alternatives for reusable static Go launchers
- [ADR-002: Zero-Dependency Python 3.9–3.15 Runtime & Split Zuban](decisions/adr-002-python-39-runtime-and-zuban-split.md) — Rationale for Python 3.9 runtime compatibility, slotted dataclass split, and marker-gated 3.11+ dev tooling
- [ADR-003: Native Binary Container Framing, Signing & Lazy Build Extensions](decisions/adr-003-native-containers-and-signing.md) — Rationale for pure-Python Mach-O `__VACPACK` injection, PE Authenticode 0–7 zero-pad magic probing, and lazy `vacpack.extensions.hatch`
