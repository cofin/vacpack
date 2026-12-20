# Binary Layout (`VACPCK01`)

A `vacpack` onefile executable appends the relocatable `.tar.gz`, a compact JSON launch configuration, a 4-byte little-endian config length, and a 48-byte `VACPCK01` trailer directly after the static Go ELF stub.

```mermaid
flowchart LR
    Stub["Static Go Stub (CGO_ENABLED=0)"] --> Payload["Payload (.tar.gz)"]
    Payload --> Config["LaunchConfig JSON (<= 64 KiB)"]
    Config --> Len["config_size (uint32 LE, 4 B)"]
    Len --> Trailer["VACPCK01 Trailer (48 B: magic + size + SHA-256)"]
```

## Parsing Rules

1. Seek to `EOF - 48` and validate `magic == "VACPCK01"`.
2. Read `config_size` (`uint32 LE`) at `EOF - 52`; reject `0`, `> 65536`, or `> config_len_start`.
3. Decode the UTF-8 `LaunchConfig` JSON immediately before `config_size`.
4. Validate `payload_size > 0` and `payload_size <= config_start`, then hash `[config_start - payload_size, config_start)` and compare with the 32-byte SHA-256 digest in the trailer.
