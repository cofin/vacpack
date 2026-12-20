---
type: Task
id: "ch03:t03"
chapter_id: ch03-cross-platform-launcher
title: "Add Mach-O and PE Authenticode-aware trailer reader"
description: "Use Go stdlib debug/macho and debug/pe to locate VACPCK01 trailers inside Mach-O __VACPACK/__payload segments and Authenticode-signed PE overlays."
status: stable
state: completed
priority: high
verification_strategy: unit
worksheet_format: full
depends_on:
  - "ch03:t02"
read_set:
  - src/go/launcher/main.go
  - src/go/launcher/main_test.go
files:
  - src/go/launcher/main.go
  - src/go/launcher/trailer_format.go
  - src/go/launcher/main_test.go
tests:
  - src/go/launcher/trailer_format_test.go
estimated_loc: 220
plan_revision: 3
plan_commit: "8ff40a26383a48901c634cecb77cdf97bdcb9040"
commit: "125c52a215703a91e44769c65146bf0c65f4c85b"
sources:
  - id: ch03
    resource: "repo:.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch03-cross-platform-launcher/spec.md"
    title: "Chapter 3 specification"
  - id: launcher_main
    resource: "repo:src/go/launcher/main.go::readTrailer"
    title: "Existing overflow-safe trailer reader"
tags:
  - trailer
  - macho
  - pe
  - authenticode
---

# Task t03: Add Mach-O and PE Authenticode-aware trailer reader

## Objective & Scope Boundary

Create `src/go/launcher/trailer_format.go` using Go stdlib `debug/macho` and `debug/pe` so `readTrailer` locates `[archive][config][VACPCK01 trailer]` inside Mach-O `__VACPACK`/`__payload` sections, before Windows PE Authenticode Certificate Tables (`DataDirectory[4]`), and at EOF for ELF binaries.[^ch03][^launcher_main]

## Bounded Read Manifest

- `src/go/launcher/main.go`
- `src/go/launcher/main_test.go`

## Symbol & Signature Contracts

- `locateTrailerBounds(r io.ReaderAt, fileSize int64) (regionStart int64, regionEnd int64, err error)`:
  - Mach-O 64-bit (`0xFEEDFACF` / `0xCFFAEDFE`): opens via `debug/macho.NewFile(r)`, finds `Section("__payload")` in segment `"__VACPACK"`, validates `uint64(sec.Offset) + uint64(sec.Size) <= uint64(fileSize)`, and returns `(int64(sec.Offset), int64(sec.Offset+sec.Size), nil)`.
  - PE (`MZ` header): opens via `debug/pe.NewFile(r)`, checks `OptionalHeader.(*pe.OptionalHeader64).DataDirectory[pe.IMAGE_DIRECTORY_ENTRY_SECURITY]`; when `VirtualAddress > 0 && Size > 0`, validates `uint64(VirtualAddress)+uint64(Size) <= uint64(fileSize)` and probes `pad` in `0..7` requiring both that all `pad` bytes in `[VirtualAddress - pad, VirtualAddress)` are `0x00` and that bytes `[VirtualAddress - pad - 48, VirtualAddress - pad - 40)` equal `VACPCK01` (preserving payloads whose SHA-256 digest naturally ends in `0x00`), returning `(0, int64(VirtualAddress) - pad, nil)`.
  - ELF / fallback: returns `(0, fileSize, nil)`.
- `readTrailer(r io.ReaderAt, fileSize int64) (trailer, error)`: calls `locateTrailerBounds` and parses `VACPCK01` strictly within `[regionStart, regionEnd)` using overflow-safe `uint64` arithmetic so `PayloadOffset` is always an absolute file offset inside `[regionStart, regionEnd)`.

## Edge Cases & Error Semantics

- Signed PE files with 0, 1, 3, or 7 zero padding bytes between the `VACPCK01` trailer and `certOffset` parse identically; non-zero garbage bytes between trailer and `certOffset` fail magic validation.
- Crafted PE `DataDirectory[4]` with `VirtualAddress + Size > fileSize` or Mach-O section exceeding `fileSize` returns a clean error without panicking or integer overflow.
- Existing `readTrailer` unit tests in `main_test.go` (EOF ELF/raw layout and crafted uint64 overflow payloads) remain green.

## Public-Seam Test Blueprint

- `src/go/launcher/trailer_format_test.go`: synthesize minimal valid Mach-O 64-bit binary containing `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` + `__LINKEDIT`, minimal PE64 binary both unsigned and with simulated `DataDirectory[4]` Authenticode blob + `0..7` alignment padding bytes (including a payload SHA-256 digest whose final byte is `0x00`), and malformed/overflowing section bounds; verify `readTrailer` extracts exact `PayloadOffset`, `PayloadSize`, `SHA256`, and `Config`.

## Verification

```bash
cd src/go/launcher && go vet ./... && go test -race -v ./...
```

## Acceptance Criteria

- `readTrailer` passes for ELF EOF, Mach-O `__VACPACK`/`__payload`, unsigned PE, and Authenticode-signed PE (all 0–7 padding alignments).
- Zero external Go dependencies.

## Notes & Discoveries

Preserve `PayloadOffset` as an absolute file offset so `ensureExtracted`'s `io.NewSectionReader(exeFile, t.PayloadOffset, int64(t.PayloadSize))` needs zero changes.

[^ch03]: `.agents/bundles/specs/cross-platform-api-and-signing/chapters/ch03-cross-platform-launcher/spec.md`
[^launcher_main]: `src/go/launcher/main.go::readTrailer`
