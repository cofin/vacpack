"""vacpack: Hermetic standalone Python executables and relocatable archives."""

from vacpack.__metadata__ import __project__, __version__
from vacpack.bundler import (
    PackConfig,
    archive_distribution,
    assemble_onefile,
    check_staged_glibc,
    compile_go_launcher,
    resolve_stub_binary,
    verify_file_sha256,
)
from vacpack.elf import extract_elf_glibc_versions, verify_elf_glibc_ceiling
from vacpack.exceptions import VacpackError, VacpackIntegrityError
from vacpack.runtime_cache import (
    RuntimeCacheEntry,
    RuntimeEnvironmentReport,
    RuntimePruneReport,
    inspect_runtime_environment,
    prune_runtime_cache,
)
from vacpack.targets import (
    PBS_CPYTHON_VERSION,
    PBS_RELEASE_TAG,
    PYTHON_MINOR,
    TARGET_SPECS,
    ArtifactPin,
    TargetSpec,
    guess_target,
    resolve_target,
)
from vacpack.trailer import (
    CONFIG_LEN_STRUCT,
    DEFAULT_PYTHON_RELPATH,
    MAX_CONFIG_SIZE,
    TRAILER_MAGIC,
    TRAILER_SIZE,
    TRAILER_STRUCT,
    LaunchConfig,
    TrailerInfo,
    encode_trailer,
    extract_payload_archive,
    verify_onefile_trailer,
)

__all__ = (
    "CONFIG_LEN_STRUCT",
    "DEFAULT_PYTHON_RELPATH",
    "MAX_CONFIG_SIZE",
    "PBS_CPYTHON_VERSION",
    "PBS_RELEASE_TAG",
    "PYTHON_MINOR",
    "TARGET_SPECS",
    "TRAILER_MAGIC",
    "TRAILER_SIZE",
    "TRAILER_STRUCT",
    "ArtifactPin",
    "LaunchConfig",
    "PackConfig",
    "RuntimeCacheEntry",
    "RuntimeEnvironmentReport",
    "RuntimePruneReport",
    "TargetSpec",
    "TrailerInfo",
    "VacpackError",
    "VacpackIntegrityError",
    "__project__",
    "__version__",
    "archive_distribution",
    "assemble_onefile",
    "check_staged_glibc",
    "compile_go_launcher",
    "encode_trailer",
    "extract_elf_glibc_versions",
    "extract_payload_archive",
    "guess_target",
    "inspect_runtime_environment",
    "prune_runtime_cache",
    "resolve_stub_binary",
    "resolve_target",
    "verify_elf_glibc_ceiling",
    "verify_file_sha256",
    "verify_onefile_trailer",
)
