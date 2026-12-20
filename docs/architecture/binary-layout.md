# Binary Layout (`VACPCK01`)

A `vacpack` single-file executable packages the relocatable `.tar.gz` archive, a compact JSON `LaunchConfig`, a 4-byte little-endian config length, and a 48-byte `VACPCK01` trailer inside the native executable container for each OS.

```mermaid
flowchart LR
    Launcher["Native Launcher (ELF / Mach-O / PE)"] --> Payload["Payload (.tar.gz)"]
    Payload --> Config["LaunchConfig JSON (<= 64 KiB)"]
    Config --> Len["config_size (uint32 LE, 4 B)"]
    Len --> Trailer["VACPCK01 Trailer (48 B: magic + size + SHA-256)"]
```

## Native Container Placement

- **Linux (ELF)**: Appends `[payload][config][config_size][VACPCK01]` directly at EOF.
- **macOS (Mach-O 64-bit)**: Injects `[payload][config][config_size][VACPCK01]` into `LC_SEGMENT_64(__VACPACK)` / `section_64(__payload)` immediately before `__LINKEDIT` and attaches an Apple-format `LC_CODE_SIGNATURE` (ad-hoc by default or Developer ID via `codesign`).
- **Windows (PE32+)**: Appends `[payload][config][config_size][VACPCK01]` before the Authenticode Certificate Table (`DataDirectory[4]`). Both Python and Go probe `0..7` zero alignment padding bytes before the certificate table while checking for the `VACPCK01` magic so payload SHA-256 digests ending in `0x00` are preserved.

## Parsing Rules

1. Resolve container trailer bounds (`EOF` for ELF, `__VACPACK/__payload` for Mach-O, or `DataDirectory[4]` with 0–7 zero-pad probe for PE).
2. Seek to `trailer_end - 48` and validate `magic == "VACPCK01"`.
3. Read `config_size` (`uint32 LE`) at `trailer_end - 52`; reject `0`, `> 65536`, or values exceeding available bytes.
4. Decode the UTF-8 `LaunchConfig` JSON (supporting `app_name`, `entry_point`, `python_module`, `python_script`, `exec_relpath`, `python_minor`, `env_prefix`, `python_relpath`, `extension_subdir`, `working_dir`, `python_path`, `path_prepend`, and `env`).
5. Validate `payload_size > 0` and `payload_size <= config_start`, then hash `[config_start - payload_size, config_start)` and compare with the 32-byte SHA-256 digest in the trailer.
