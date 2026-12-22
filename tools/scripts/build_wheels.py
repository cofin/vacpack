"""Generate launcher checksum manifests and stamp platform-tagged vacpack wheels."""

import argparse
import base64
import contextlib
import csv
import gzip
import hashlib
import io
import re
import shutil
import sys
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final, Optional

__all__ = ("PLATFORM_WHEEL_TAGS", "main", "parse_manifest", "stamp_platform_wheels", "write_manifest")

PLATFORM_WHEEL_TAGS: Final[dict[str, str]] = {
    "vacpack-launcher-linux-amd64": "manylinux2014_x86_64.manylinux_2_17_x86_64.musllinux_1_1_x86_64",
    "vacpack-launcher-linux-arm64": "manylinux2014_aarch64.manylinux_2_17_aarch64.musllinux_1_1_aarch64",
    "vacpack-launcher-darwin-amd64": "macosx_13_0_x86_64",
    "vacpack-launcher-darwin-arm64": "macosx_13_0_arm64",
    "vacpack-launcher-windows-amd64.exe": "win_amd64",
    "vacpack-launcher-windows-arm64.exe": "win_arm64",
}

_MANIFEST_NAME: Final[str] = "SHA256SUMS"
_WHEEL_MANIFEST_ENTRY: Final[str] = "vacpack/_launchers/SHA256SUMS"
_LAUNCHER_PREFIX: Final[str] = "vacpack-launcher-"
_WHEEL_LAUNCHER_PREFIX: Final[str] = "vacpack/_launchers/vacpack-launcher-"
_BASE_WHEEL_SUFFIX: Final[str] = "-py3-none-any.whl"
_SHA256_HEX_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")
_MANIFEST_PARTS: Final[int] = 2
_CHUNK_SIZE: Final[int] = 1024 * 1024
_FIXED_TIMESTAMP: Final[tuple[int, int, int, int, int, int]] = (1980, 1, 1, 0, 0, 0)
_UNIX_SYSTEM: Final[int] = 3
_EXEC_EXTERNAL_ATTR: Final[int] = 0o100755 << 16


def parse_manifest(content: str) -> dict[str, str]:
    """Parse a ``SHA256SUMS`` manifest into a ``{filename: lowercase_hex_digest}`` mapping."""
    entries: dict[str, str] = {}
    for line_no, raw_line in enumerate(content.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 1)
        if len(parts) != _MANIFEST_PARTS:
            msg = f"Malformed SHA256SUMS line {line_no}: {raw_line!r}"
            raise ValueError(msg)
        digest = parts[0].lower()
        name = parts[1].lstrip("*").strip()
        if not _SHA256_HEX_RE.fullmatch(digest) or not name or "/" in name or "\\" in name:
            msg = f"Malformed SHA256SUMS entry on line {line_no}: {raw_line!r}"
            raise ValueError(msg)
        if name in entries:
            msg = f"Duplicate SHA256SUMS entry {name!r} on line {line_no}"
            raise ValueError(msg)
        entries[name] = digest
    return entries


def write_manifest(launchers_dir: Path) -> Path:
    """Write reproducible ``.gz`` copies and ``SHA256SUMS`` for compiled launchers in ``launchers_dir``."""
    if not launchers_dir.is_dir():
        msg = f"Launchers directory not found: {launchers_dir}"
        raise ValueError(msg)
    raw_files = sorted(
        path
        for path in launchers_dir.iterdir()
        if path.is_file() and path.name.startswith(_LAUNCHER_PREFIX) and not path.name.endswith(".gz")
    )
    if not raw_files:
        msg = f"No compiled launcher binaries found in {launchers_dir}"
        raise ValueError(msg)

    artifacts: list[Path] = []
    for raw_path in raw_files:
        gz_path = raw_path.with_name(f"{raw_path.name}.gz")
        with contextlib.ExitStack() as stack:
            src = stack.enter_context(raw_path.open("rb"))
            raw_out = stack.enter_context(gz_path.open("wb"))
            gz_out = stack.enter_context(
                gzip.GzipFile(filename="", mode="wb", compresslevel=9, fileobj=raw_out, mtime=0)
            )
            shutil.copyfileobj(src, gz_out)
        artifacts.extend((raw_path, gz_path))

    lines = [f"{_sha256_file(path)}  {path.name}\n" for path in sorted(artifacts, key=lambda p: p.name)]
    manifest_path = launchers_dir / _MANIFEST_NAME
    manifest_path.write_bytes("".join(lines).encode("utf-8"))
    return manifest_path


def stamp_platform_wheels(base_wheel: Path, launchers_dir: Path, out_dir: Path) -> list[Path]:
    """Verify all six launchers and stamp six platform-tagged wheels from ``base_wheel``."""
    if not base_wheel.is_file():
        msg = f"Base wheel not found: {base_wheel}"
        raise ValueError(msg)
    if not base_wheel.name.endswith(_BASE_WHEEL_SUFFIX):
        msg = f"Expected a py3-none-any base wheel, got: {base_wheel.name}"
        raise ValueError(msg)

    manifest_bytes = _verify_launcher_dir(launchers_dir)
    prefix = base_wheel.name.removesuffix(_BASE_WHEEL_SUFFIX)
    out_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(base_wheel, "r") as src_zf:
        base_entries, wheel_meta_name, record_name = _read_base_wheel(src_zf, manifest_bytes)

    produced: list[Path] = []
    for launcher_name, platform_tag in PLATFORM_WHEEL_TAGS.items():
        launcher_bytes = (launchers_dir / launcher_name).read_bytes()
        dest = out_dir / f"{prefix}-py3-none-{platform_tag}.whl"
        _write_platform_wheel(
            dest, base_entries, (wheel_meta_name, record_name), (launcher_name, launcher_bytes), platform_tag
        )
        produced.append(dest)
    return produced


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint for generating launcher manifests and stamping platform wheels."""
    parser = argparse.ArgumentParser(description="Build vacpack launcher manifests and platform-tagged wheels.")
    sub = parser.add_subparsers(dest="command", required=True)

    manifest_cmd = sub.add_parser("manifest", help="Write reproducible .gz launchers and SHA256SUMS.")
    manifest_cmd.add_argument("--launchers-dir", type=Path, required=True, help="Directory holding raw launchers.")

    stamp_cmd = sub.add_parser("stamp", help="Stamp six platform-tagged wheels from a py3-none-any base wheel.")
    stamp_cmd.add_argument("--base-wheel", type=Path, required=True, help="Path to the py3-none-any base wheel.")
    stamp_cmd.add_argument(
        "--launchers-dir", type=Path, required=True, help="Directory holding launchers and manifest."
    )
    stamp_cmd.add_argument("--out-dir", type=Path, required=True, help="Output directory for stamped platform wheels.")

    args = parser.parse_args(argv)
    try:
        if args.command == "manifest":
            manifest_path = write_manifest(args.launchers_dir)
            print(f"Wrote {manifest_path}")
            return 0
        for wheel_path in stamp_platform_wheels(args.base_wheel, args.launchers_dir, args.out_dir):
            print(f"Wrote {wheel_path}")
    except ValueError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    return 0


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_SIZE):
            hasher.update(chunk)
    return hasher.hexdigest()


def _record_digest(data: bytes) -> str:
    encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
    return f"sha256={encoded}"


def _verify_launcher_dir(launchers_dir: Path) -> bytes:
    manifest_path = launchers_dir / _MANIFEST_NAME
    if not manifest_path.is_file():
        msg = f"Missing launcher manifest: {manifest_path}"
        raise ValueError(msg)
    manifest_bytes = manifest_path.read_bytes()
    manifest = parse_manifest(manifest_bytes.decode("utf-8"))
    for launcher_name in PLATFORM_WHEEL_TAGS:
        for filename in (launcher_name, f"{launcher_name}.gz"):
            expected = manifest.get(filename)
            if expected is None:
                msg = f"SHA256SUMS is missing entry for {filename}"
                raise ValueError(msg)
            artifact = launchers_dir / filename
            if not artifact.is_file():
                msg = f"Missing launcher artifact: {artifact}"
                raise ValueError(msg)
            actual = _sha256_file(artifact)
            if actual != expected:
                msg = f"SHA-256 mismatch for {artifact}: expected {expected}, got {actual}"
                raise ValueError(msg)
    return manifest_bytes


def _read_base_wheel(
    src_zf: zipfile.ZipFile, expected_manifest: bytes
) -> tuple[list[tuple[zipfile.ZipInfo, bytes]], str, str]:
    entries: list[tuple[zipfile.ZipInfo, bytes]] = []
    wheel_meta_name: Optional[str] = None
    record_name: Optional[str] = None
    embedded_manifest: Optional[bytes] = None
    for info in src_zf.infolist():
        if info.filename.startswith(_WHEEL_LAUNCHER_PREFIX):
            msg = f"Base wheel must not contain compiled launcher: {info.filename}"
            raise ValueError(msg)
        data = b"" if info.is_dir() else src_zf.read(info.filename)
        if info.filename.endswith(".dist-info/WHEEL"):
            wheel_meta_name = info.filename
        elif info.filename.endswith(".dist-info/RECORD"):
            record_name = info.filename
        elif info.filename == _WHEEL_MANIFEST_ENTRY:
            embedded_manifest = data
        entries.append((info, data))
    if wheel_meta_name is None or record_name is None:
        msg = "Base wheel is missing .dist-info/WHEEL or .dist-info/RECORD"
        raise ValueError(msg)
    if embedded_manifest != expected_manifest:
        msg = f"Base wheel {_WHEEL_MANIFEST_ENTRY} is missing or does not match launchers directory SHA256SUMS"
        raise ValueError(msg)
    return entries, wheel_meta_name, record_name


def _rewrite_wheel_metadata(raw_content: bytes, platform_tag: str) -> bytes:
    lines: list[str] = []
    saw_purelib = False
    for line in raw_content.decode("utf-8").splitlines():
        if line.startswith("Tag:"):
            continue
        if line.startswith("Root-Is-Purelib:"):
            lines.append("Root-Is-Purelib: false")
            saw_purelib = True
            continue
        lines.append(line)
    while lines and lines[-1] == "":
        lines.pop()
    if not saw_purelib:
        lines.append("Root-Is-Purelib: false")
    lines.extend(f"Tag: py3-none-{part}" for part in platform_tag.split("."))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _clone_zip_info(source: zipfile.ZipInfo) -> zipfile.ZipInfo:
    cloned = zipfile.ZipInfo(filename=source.filename, date_time=source.date_time)
    cloned.create_system = source.create_system
    cloned.external_attr = source.external_attr
    cloned.compress_type = zipfile.ZIP_DEFLATED
    return cloned


def _write_platform_wheel(
    dest: Path,
    base_entries: Sequence[tuple[zipfile.ZipInfo, bytes]],
    meta_names: tuple[str, str],
    launcher: tuple[str, bytes],
    platform_tag: str,
) -> None:
    wheel_meta_name, record_name = meta_names
    launcher_name, launcher_bytes = launcher
    record_rows: list[tuple[str, str, str]] = []
    record_template: Optional[zipfile.ZipInfo] = None

    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as out_zf:
        for info, data in base_entries:
            if info.filename == record_name:
                record_template = info
                continue
            if info.is_dir():
                out_zf.writestr(_clone_zip_info(info), b"")
                continue
            payload = _rewrite_wheel_metadata(data, platform_tag) if info.filename == wheel_meta_name else data
            out_zf.writestr(_clone_zip_info(info), payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
            record_rows.append((info.filename, _record_digest(payload), str(len(payload))))

        launcher_entry = f"vacpack/_launchers/{launcher_name}"
        launcher_info = zipfile.ZipInfo(filename=launcher_entry, date_time=_FIXED_TIMESTAMP)
        launcher_info.create_system = _UNIX_SYSTEM
        launcher_info.external_attr = _EXEC_EXTERNAL_ATTR
        launcher_info.compress_type = zipfile.ZIP_DEFLATED
        out_zf.writestr(launcher_info, launcher_bytes, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        record_rows.append((launcher_entry, _record_digest(launcher_bytes), str(len(launcher_bytes))))

        record_rows.sort(key=lambda row: row[0])
        record_rows.append((record_name, "", ""))
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerows(record_rows)
        record_info = (
            _clone_zip_info(record_template)
            if record_template is not None
            else zipfile.ZipInfo(filename=record_name, date_time=_FIXED_TIMESTAMP)
        )
        out_zf.writestr(
            record_info, buf.getvalue().encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
        )


if __name__ == "__main__":
    raise SystemExit(main())
