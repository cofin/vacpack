"""Inspect built vacpack wheel and sdist archives for metadata, integrity, and launcher layout."""

import argparse
import base64
import csv
import hashlib
import io
import re
import sys
import tarfile
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final, Optional

__all__ = ("PLATFORM_WHEEL_TAGS", "main", "verify_distribution_set", "verify_sdist", "verify_wheel")

PLATFORM_WHEEL_TAGS: Final[dict[str, str]] = {
    "vacpack-launcher-linux-amd64": "manylinux2014_x86_64.manylinux_2_17_x86_64.musllinux_1_1_x86_64",
    "vacpack-launcher-linux-arm64": "manylinux2014_aarch64.manylinux_2_17_aarch64.musllinux_1_1_aarch64",
    "vacpack-launcher-darwin-amd64": "macosx_13_0_x86_64",
    "vacpack-launcher-darwin-arm64": "macosx_13_0_arm64",
    "vacpack-launcher-windows-amd64.exe": "win_amd64",
    "vacpack-launcher-windows-arm64.exe": "win_arm64",
}
_TAG_TO_LAUNCHER: Final[dict[str, str]] = {tag: name for name, tag in PLATFORM_WHEEL_TAGS.items()}
_EXPECTED_MANIFEST_NAMES: Final[frozenset[str]] = frozenset(
    item for name in PLATFORM_WHEEL_TAGS for item in (name, f"{name}.gz")
)

_REQUIRED_WHEEL_FILES: Final[tuple[str, ...]] = ("vacpack/py.typed", "vacpack/__metadata__.py")
_REQUIRED_WHEEL_LICENSE_SUFFIXES: Final[tuple[str, ...]] = (
    ".dist-info/licenses/LICENSE",
    ".dist-info/licenses/src/go/launcher/internal/zstd/LICENSE",
)
_REQUIRED_SDIST_FILES: Final[tuple[str, ...]] = (
    "src/py/vacpack/py.typed",
    "src/go/launcher/go.mod",
    "src/go/launcher/main.go",
    "src/go/launcher/internal/zstd/LICENSE",
    "src/go/launcher/internal/zstd/zstd.go",
)
_WHEEL_MANIFEST_ENTRY: Final[str] = "vacpack/_launchers/SHA256SUMS"
_SDIST_MANIFEST_ENTRY: Final[str] = "src/py/vacpack/_launchers/SHA256SUMS"
_WHEEL_LAUNCHER_PREFIX: Final[str] = "vacpack/_launchers/vacpack-launcher-"
_LAUNCHER_PREFIX: Final[str] = "vacpack-launcher-"
_FORBIDDEN_WHEEL_PREFIXES: Final[tuple[str, ...]] = ("tests/", "src/py/tests/", ".agents/")
_FORBIDDEN_SDIST_PREFIXES: Final[tuple[str, ...]] = (".agents/", ".github/")
_EXTRA_MARKER_RE: Final[re.Pattern[str]] = re.compile(r"\bextra\s*==")
_SHA256_HEX_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")
_WHEEL_NAME_PARTS: Final[frozenset[int]] = frozenset({5, 6})
_MANIFEST_PARTS: Final[int] = 2
_RECORD_COLS: Final[int] = 3
_UNIX_SYSTEM: Final[int] = 3
_EXEC_MODE: Final[int] = 0o755


def verify_wheel(wheel_path: Path, *, require_launchers: bool = False) -> list[str]:
    """Return a list of packaging violations found in ``wheel_path``."""
    if not wheel_path.is_file():
        return [f"Wheel not found: {wheel_path}"]

    violations: list[str] = []
    parsed_tags = _parse_wheel_filename(wheel_path.name)
    if parsed_tags is None:
        violations.append(f"Invalid wheel filename (expected PEP 427 tags): {wheel_path.name}")

    with zipfile.ZipFile(wheel_path, "r") as zf:
        names = set(zf.namelist())
        violations.extend(f"Missing required wheel entry: {req}" for req in _REQUIRED_WHEEL_FILES if req not in names)
        violations.extend(
            f"Missing required wheel license entry ending with {suffix}"
            for suffix in _REQUIRED_WHEEL_LICENSE_SUFFIXES
            if not any(name.endswith(suffix) for name in names)
        )
        violations.extend(
            f"Forbidden path leaked into wheel: {entry}"
            for entry in sorted(names)
            if entry.startswith("src/go/")
            or any(entry.startswith(prefix) or f"/{prefix}" in entry for prefix in _FORBIDDEN_WHEEL_PREFIXES)
        )
        violations.extend(_check_metadata(zf, names))
        if parsed_tags is not None:
            violations.extend(_check_wheel_file(zf, names, parsed_tags))
        violations.extend(_check_record(zf))

        manifest: Optional[dict[str, str]] = None
        if _WHEEL_MANIFEST_ENTRY in names:
            manifest, manifest_issues = _parse_and_check_manifest(
                zf.read(_WHEEL_MANIFEST_ENTRY).decode("utf-8"), require_complete=require_launchers
            )
            violations.extend(manifest_issues)
        elif require_launchers:
            violations.append(f"Missing required launcher manifest: {_WHEEL_MANIFEST_ENTRY}")

        if parsed_tags is not None:
            violations.extend(_check_wheel_launchers(zf, names, parsed_tags[2], manifest))
    return violations


def verify_sdist(sdist_path: Path, *, require_launchers: bool = False) -> list[str]:
    """Return a list of packaging violations found in ``sdist_path``."""
    if not sdist_path.is_file():
        return [f"Source distribution not found: {sdist_path}"]

    violations: list[str] = []
    rel_files: set[str] = set()
    manifest_text: Optional[str] = None
    with tarfile.open(sdist_path, "r:gz") as tar:
        for member in tar.getmembers():
            _, sep, rel = member.name.partition("/")
            if not sep or not rel:
                continue
            rel_files.add(rel)
            basename = rel.rsplit("/", 1)[-1]
            if basename.startswith(_LAUNCHER_PREFIX):
                violations.append(f"Compiled launcher leaked into sdist: {rel}")
            if rel == "uv.toml" or any(rel.startswith(prefix) for prefix in _FORBIDDEN_SDIST_PREFIXES):
                violations.append(f"Forbidden path leaked into sdist: {rel}")
            if rel == _SDIST_MANIFEST_ENTRY and member.isfile():
                extracted = tar.extractfile(member)
                if extracted is not None:
                    manifest_text = extracted.read().decode("utf-8")

    violations.extend(f"Missing required sdist entry: {req}" for req in _REQUIRED_SDIST_FILES if req not in rel_files)
    if manifest_text is not None:
        _, manifest_issues = _parse_and_check_manifest(manifest_text, require_complete=require_launchers)
        violations.extend(manifest_issues)
    elif require_launchers:
        violations.append(f"Missing required sdist launcher manifest: {_SDIST_MANIFEST_ENTRY}")
    return violations


def verify_distribution_set(paths: Sequence[Path]) -> list[str]:
    """Verify ``paths`` contains all 6 platform wheels, 1 ``py3-none-any`` wheel, and 1 sdist."""
    violations: list[str] = []
    seen_tags: list[str] = []
    sdists: list[Path] = []
    for path in paths:
        if path.name.endswith(".whl"):
            parsed = _parse_wheel_filename(path.name)
            if parsed is None:
                violations.append(f"Invalid wheel filename in distribution set: {path.name}")
            else:
                seen_tags.append(parsed[2])
        elif path.name.endswith(".tar.gz"):
            sdists.append(path)
        else:
            violations.append(f"Unexpected artifact in distribution set: {path.name}")

    expected_tags = {"any", *PLATFORM_WHEEL_TAGS.values()}
    for tag in sorted(expected_tags):
        count = seen_tags.count(tag)
        if count == 0:
            violations.append(f"Missing wheel for platform tag: {tag}")
        elif count > 1:
            violations.append(f"Duplicate wheels ({count}) for platform tag: {tag}")
    violations.extend(f"Unexpected wheel platform tag: {tag}" for tag in sorted(set(seen_tags) - expected_tags))
    if len(sdists) != 1:
        violations.append(f"Expected 1 sdist (.tar.gz), found {len(sdists)}")
    return violations


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint for validating one or more wheel or sdist archives."""
    parser = argparse.ArgumentParser(description="Verify vacpack wheel and sdist contents and metadata.")
    parser.add_argument("artifacts", nargs="+", type=Path, help="Wheel (.whl) or sdist (.tar.gz) path(s) to inspect.")
    parser.add_argument(
        "--require-launchers",
        action="store_true",
        help="Require a complete SHA256SUMS manifest (6 raw and 6 .gz entries) in each archive.",
    )
    parser.add_argument(
        "--require-full-set",
        action="store_true",
        help="Require all 6 platform wheels, 1 py3-none-any wheel, and 1 sdist.",
    )
    args = parser.parse_args(argv)

    failed = False
    for artifact in args.artifacts:
        if artifact.name.endswith(".whl"):
            issues = verify_wheel(artifact, require_launchers=args.require_launchers)
        elif artifact.name.endswith(".tar.gz"):
            issues = verify_sdist(artifact, require_launchers=args.require_launchers)
        else:
            issues = [f"Unsupported distribution artifact: {artifact.name}"]
        if issues:
            failed = True
            sys.stderr.write(f"Verification failed for {artifact}:\n")
            for issue in issues:
                sys.stderr.write(f"  - {issue}\n")
        else:
            print(f"OK: {artifact}")

    if args.require_full_set:
        set_issues = verify_distribution_set(args.artifacts)
        if set_issues:
            failed = True
            sys.stderr.write("Distribution set verification failed:\n")
            for issue in set_issues:
                sys.stderr.write(f"  - {issue}\n")
    return 1 if failed else 0


def _parse_wheel_filename(filename: str) -> Optional[tuple[str, str, str]]:
    if not filename.endswith(".whl"):
        return None
    parts = filename.removesuffix(".whl").split("-")
    if len(parts) not in _WHEEL_NAME_PARTS:
        return None
    return parts[-3], parts[-2], parts[-1]


def _is_optional_extra_dep(requires_dist_line: str) -> bool:
    _, sep, marker = requires_dist_line.partition(";")
    return bool(sep and _EXTRA_MARKER_RE.search(marker))


def _record_digest(data: bytes) -> str:
    encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
    return f"sha256={encoded}"


def _check_metadata(zf: zipfile.ZipFile, names: set[str]) -> list[str]:
    metadata_files = [name for name in names if name.endswith(".dist-info/METADATA")]
    if not metadata_files:
        return ["Missing .dist-info/METADATA"]

    violations: list[str] = []
    content = zf.read(metadata_files[0]).decode("utf-8")
    name_ok = False
    for line in content.splitlines():
        if line == "":
            break
        if line == "Name: vacpack":
            name_ok = True
        elif line.startswith("Requires-Dist:") and not _is_optional_extra_dep(line):
            violations.append(f"Unexpected runtime dependency in METADATA: {line}")
    if not name_ok:
        violations.append("METADATA missing 'Name: vacpack'")
    return violations


def _check_wheel_file(zf: zipfile.ZipFile, names: set[str], parsed_tags: tuple[str, str, str]) -> list[str]:
    wheel_files = [name for name in names if name.endswith(".dist-info/WHEEL")]
    if not wheel_files:
        return ["Missing .dist-info/WHEEL"]

    py_tag, abi_tag, plat_tag = parsed_tags
    expected_purelib = "true" if plat_tag == "any" else "false"
    expected_tags = {f"{p}-{a}-{t}" for p in py_tag.split(".") for a in abi_tag.split(".") for t in plat_tag.split(".")}

    purelib: Optional[str] = None
    actual_tags: list[str] = []
    for line in zf.read(wheel_files[0]).decode("utf-8").splitlines():
        if line == "":
            break
        if line.startswith("Root-Is-Purelib:"):
            purelib = line.partition(":")[2].strip().lower()
        elif line.startswith("Tag:"):
            actual_tags.append(line.partition(":")[2].strip())

    violations: list[str] = []
    if purelib != expected_purelib:
        violations.append(f"WHEEL Root-Is-Purelib is {purelib!r}, expected {expected_purelib!r}")
    if len(actual_tags) != len(set(actual_tags)):
        violations.append(f"WHEEL contains duplicate Tag entries: {actual_tags}")
    if set(actual_tags) != expected_tags:
        violations.append(f"WHEEL Tag entries {sorted(set(actual_tags))} do not match {sorted(expected_tags)}")
    return violations


def _check_record(zf: zipfile.ZipFile) -> list[str]:
    file_names = {info.filename for info in zf.infolist() if not info.is_dir()}
    record_files = sorted(name for name in file_names if name.endswith(".dist-info/RECORD"))
    if len(record_files) != 1:
        return ["Missing .dist-info/RECORD"]
    record_name = record_files[0]

    violations: list[str] = []
    rows: dict[str, tuple[str, str]] = {}
    reader = csv.reader(io.StringIO(zf.read(record_name).decode("utf-8")))
    for row in reader:
        if not row:
            continue
        if len(row) != _RECORD_COLS:
            violations.append(f"Malformed RECORD row: {row!r}")
            continue
        entry_name, digest, size = row
        if entry_name in rows:
            violations.append(f"Duplicate RECORD entry: {entry_name}")
        rows[entry_name] = (digest, size)

    violations.extend(f"Missing RECORD entry: {name}" for name in sorted(file_names - set(rows)))
    violations.extend(f"Extra RECORD entry not in wheel: {name}" for name in sorted(set(rows) - file_names))

    for name in sorted(file_names & set(rows)):
        digest, size = rows[name]
        if name == record_name:
            if digest or size:
                violations.append(f"RECORD self-entry must have empty digest and size: {rows[name]!r}")
            continue
        data = zf.read(name)
        expected_digest = _record_digest(data)
        if digest != expected_digest or size != str(len(data)):
            violations.append(f"RECORD mismatch for {name}: got ({digest!r}, {size!r})")
    return violations


def _parse_and_check_manifest(content: str, *, require_complete: bool) -> tuple[dict[str, str], list[str]]:
    entries: dict[str, str] = {}
    violations: list[str] = []
    for line_no, raw_line in enumerate(content.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 1)
        if len(parts) != _MANIFEST_PARTS:
            violations.append(f"Malformed SHA256SUMS line {line_no}")
            continue
        digest = parts[0].lower()
        name = parts[1].lstrip("*").strip()
        if not _SHA256_HEX_RE.fullmatch(digest) or not name or "/" in name or "\\" in name:
            violations.append(f"Malformed SHA256SUMS entry on line {line_no}")
            continue
        if name in entries:
            violations.append(f"Duplicate SHA256SUMS entry {name!r} on line {line_no}")
            continue
        entries[name] = digest
    if require_complete:
        missing = sorted(_EXPECTED_MANIFEST_NAMES - set(entries))
        violations.extend(f"SHA256SUMS missing entry: {name}" for name in missing)
    return entries, violations


def _check_wheel_launchers(
    zf: zipfile.ZipFile, names: set[str], plat_tag: str, manifest: Optional[dict[str, str]]
) -> list[str]:
    present = sorted(name for name in names if name.startswith(_WHEEL_LAUNCHER_PREFIX))
    if plat_tag == "any":
        return [f"Unexpected launcher binary in py3-none-any wheel: {name}" for name in present]

    expected_name = _TAG_TO_LAUNCHER.get(plat_tag)
    if expected_name is None:
        return [f"Unexpected wheel platform tag: {plat_tag}"]

    expected_entry = f"vacpack/_launchers/{expected_name}"
    violations: list[str] = [
        f"Unexpected launcher binary in {plat_tag} wheel: {name}" for name in present if name != expected_entry
    ]
    if expected_entry not in names:
        violations.append(f"Missing required launcher binary: {expected_entry}")
        return violations

    launcher_info = zf.getinfo(expected_entry)
    if launcher_info.create_system != _UNIX_SYSTEM:
        violations.append(
            f"Launcher {expected_entry} has create_system {launcher_info.create_system}, expected {_UNIX_SYSTEM}"
        )
    mode = (launcher_info.external_attr >> 16) & 0o777
    if mode != _EXEC_MODE:
        violations.append(f"Launcher {expected_entry} has mode {oct(mode)}, expected {oct(_EXEC_MODE)}")
    if manifest is not None:
        expected_sha = manifest.get(expected_name)
        actual_sha = hashlib.sha256(zf.read(expected_entry)).hexdigest()
        if expected_sha is None:
            violations.append(f"SHA256SUMS missing digest for bundled launcher {expected_name}")
        elif actual_sha != expected_sha:
            violations.append(
                f"Bundled launcher {expected_name} SHA-256 mismatch: expected {expected_sha}, got {actual_sha}"
            )
    return violations


if __name__ == "__main__":
    raise SystemExit(main())
