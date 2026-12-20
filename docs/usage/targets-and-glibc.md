# Targets & GLIBC Verification

`vacpack.targets` defines pinned `TargetSpec` entries for:

- `x86_64-unknown-linux-gnu` (`linux/amd64`, `manylinux_2_28`, `max_glibc = (2, 28)`)
- `aarch64-unknown-linux-gnu` (`linux/arm64`, `manylinux_2_28`, `max_glibc = (2, 28)`)

Before archiving, `check_staged_glibc(staging_dir, target)` walks every regular file in the staging tree using pure-Python ELF64 `SHT_GNU_VERNEED` parsing (`vacpack.elf.verify_elf_glibc_ceiling`) and raises `VacpackError` if any binary references a `GLIBC` symbol newer than the target ceiling.
