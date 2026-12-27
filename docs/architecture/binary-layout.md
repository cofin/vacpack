# Binary Layout (`VACPCK01`)

A `vacpack` single-file executable stores a relocatable `.tar.gz` or `.tar.zst` archive, a compact JSON `LaunchConfig`, a 4-byte little-endian config length, and a 48-byte `VACPCK01` trailer inside each OS executable format.

```mermaid
flowchart LR
    Launcher["Native Launcher (ELF / Mach-O / PE)"] --> Payload["Payload (.tar.gz or .tar.zst)"]
    Payload --> Config["LaunchConfig JSON (<= 64 KiB)"]
    Config --> Len["config_size (uint32 LE, 4 B)"]
    Len --> Trailer["VACPCK01 Trailer (48 B: magic + size + SHA-256)"]
```

## Native Container Placement

- **Linux (ELF)**: Appends `[payload][config][config_size][VACPCK01]` directly at EOF.
- **macOS (Mach-O 64-bit and FAT)**: Places `[payload][config][config_size][VACPCK01]` in `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` before `__LINKEDIT`. It attaches an Apple-format `LC_CODE_SIGNATURE` (ad-hoc by default, or Developer ID with `codesign`). Universal binaries wrap 16 KiB-aligned thin Mach-O slices in a big-endian `FAT_MAGIC` header (switching to `FAT_MAGIC_64` automatically when any slice offset or size exceeds 32 bits).
- **Windows (PE32+)**: Appends `[payload][config][config_size][VACPCK01]` before the Authenticode Certificate Table (`DataDirectory[4]`). Python and Go probe 0 to 7 zero alignment bytes before the table while checking for `VACPCK01`, preserving digests ending in `0x00`.

## Parsing Rules

1. Resolve trailer bounds (EOF for ELF, `__VACPACK/__payload` for thin Mach-O, matching architecture slice then `__VACPACK/__payload` for FAT Mach-O, or `DataDirectory[4]` with 0 to 7 zero-pad probe for PE).
2. Seek to `trailer_end - 48` and check `magic == "VACPCK01"`.
3. Read `config_size` (`uint32 LE`) at `trailer_end - 52`; reject `0`, values above `65536`, or values exceeding available bytes.
4. Decode the UTF-8 `LaunchConfig` JSON (`app_name`, `entry_point`, `python_module`, `python_script`, `exec_relpath`, `python_minor`, `env_prefix`, `python_relpath`, `extension_subdir`, `working_dir`, `python_path`, `path_prepend`, and `env`).
5. Check `payload_size > 0` and `payload_size <= config_start`. Hash `[config_start - payload_size, config_start)` and compare with the 32-byte SHA-256 digest in the trailer.
6. Select the payload decoder from the leading magic bytes (`0x1f 0x8b` for gzip, or `0x28 0xb5 0x2f 0xfd` and skippable frames `0x50..0x5f 0x2a 0x4d 0x18` for zstd). The 48-byte `VACPCK01` trailer and `LaunchConfig` wire format stay identical for both codecs.
