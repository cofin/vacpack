"""Inspect built vacpack wheel archives for metadata, typing markers, and optional stubs."""

import argparse
import sys
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Optional

__all__ = ("main", "verify_wheel")

_REQUIRED_FILES = ("vacpack/py.typed", "vacpack/__metadata__.py")
_REQUIRED_STUBS = ("vacpack/_stubs/vacpack-stub-linux-amd64", "vacpack/_stubs/vacpack-stub-linux-arm64")
_FORBIDDEN_PREFIXES = ("tests/", "src/py/tests/", ".agents/")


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
        elif line.startswith("Requires-Dist:"):
            violations.append(f"Unexpected runtime dependency in METADATA: {line}")
    if not name_ok:
        violations.append("METADATA missing 'Name: vacpack'")
    return violations


def verify_wheel(wheel_path: Path, *, require_stubs: bool = False) -> list[str]:
    """Return a list of packaging violations found in ``wheel_path``."""
    if not wheel_path.is_file():
        return [f"Wheel not found: {wheel_path}"]

    violations: list[str] = []
    with zipfile.ZipFile(wheel_path, "r") as zf:
        names = set(zf.namelist())
        violations.extend(f"Missing required wheel entry: {req}" for req in _REQUIRED_FILES if req not in names)
        if require_stubs:
            violations.extend(f"Missing required stub binary: {stub}" for stub in _REQUIRED_STUBS if stub not in names)
        violations.extend(
            f"Forbidden path leaked into wheel: {entry}"
            for entry in sorted(names)
            if any(entry.startswith(prefix) or f"/{prefix}" in entry for prefix in _FORBIDDEN_PREFIXES)
        )
        violations.extend(_check_metadata(zf, names))
    return violations


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint for validating one or more wheel archives."""
    parser = argparse.ArgumentParser(description="Verify vacpack wheel contents and zero runtime dependencies.")
    parser.add_argument("wheels", nargs="+", type=Path, help="Wheel archive path(s) to inspect.")
    parser.add_argument("--require-stubs", action="store_true", help="Require prebuilt Linux amd64/arm64 Go stubs.")
    args = parser.parse_args(argv)

    failed = False
    for wheel in args.wheels:
        issues = verify_wheel(wheel, require_stubs=args.require_stubs)
        if issues:
            failed = True
            sys.stderr.write(f"Wheel verification failed for {wheel}:\n")
            for issue in issues:
                sys.stderr.write(f"  - {issue}\n")
        else:
            print(f"OK: {wheel}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
