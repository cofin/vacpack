"""Unit tests for repository developer hooks, wheel stamping, and distribution verification."""

import base64
import csv
import hashlib
import io
import tarfile
import zipfile
from pathlib import Path
from typing import Optional

import pytest

from tools.hooks.no_future_annotations import main as no_future_main
from tools.scripts import build_wheels, verify_wheels
from tools.scripts.build_wheels import stamp_platform_wheels, write_manifest
from tools.scripts.verify_wheels import main as verify_main
from tools.scripts.verify_wheels import verify_distribution_set, verify_sdist, verify_wheel

_DIST_INFO = "vacpack-0.2.0.dist-info"
_BASE_METADATA = b"Metadata-Version: 2.4\nName: vacpack\nVersion: 0.2.0\n"
_BASE_WHEEL_META = b"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"


def _record_bytes(entries: dict[str, bytes], record_name: str) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    for name in sorted(entries):
        data = entries[name]
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
        writer.writerow([name, f"sha256={digest}", str(len(data))])
    writer.writerow([record_name, "", ""])
    return buf.getvalue().encode("utf-8")


def _write_wheel(
    path: Path, entries: dict[str, bytes], *, modes: Optional[dict[str, int]] = None, write_record: bool = True
) -> Path:
    payload = dict(entries)
    if write_record:
        record_name = f"{_DIST_INFO}/RECORD"
        payload[record_name] = _record_bytes(entries, record_name)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in payload.items():
            info = zipfile.ZipInfo(filename=name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            mode = (modes or {}).get(name, 0o644)
            info.external_attr = (0o100000 | mode) << 16
            zf.writestr(info, data)
    return path


def _write_sdist(path: Path, entries: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w:gz") as tar:
        for rel, data in sorted(entries.items()):
            info = tarfile.TarInfo(name=f"vacpack-0.2.0/{rel}")
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    return path


def _base_wheel_entries(manifest: Optional[bytes] = None) -> dict[str, bytes]:
    entries = {
        "vacpack/__init__.py": b"",
        "vacpack/__metadata__.py": b'__version__ = "0.2.0"\n',
        "vacpack/py.typed": b"",
        f"{_DIST_INFO}/METADATA": _BASE_METADATA,
        f"{_DIST_INFO}/WHEEL": _BASE_WHEEL_META,
        f"{_DIST_INFO}/licenses/LICENSE": b"MIT\n",
        f"{_DIST_INFO}/licenses/src/go/launcher/internal/zstd/LICENSE": b"BSD-3-Clause\n",
    }
    if manifest is not None:
        entries["vacpack/_launchers/SHA256SUMS"] = manifest
    return entries


def _populate_launchers(launchers_dir: Path) -> Path:
    launchers_dir.mkdir(parents=True, exist_ok=True)
    for name in build_wheels.PLATFORM_WHEEL_TAGS:
        (launchers_dir / name).write_bytes(f"binary-{name}".encode())
    return write_manifest(launchers_dir)


def _base_sdist_entries(manifest: Optional[bytes] = None) -> dict[str, bytes]:
    entries = {
        "src/py/vacpack/py.typed": b"",
        "src/go/launcher/go.mod": b"module github.com/cofin/vacpack/launcher\n",
        "src/go/launcher/main.go": b"package main\n",
        "src/go/launcher/internal/zstd/LICENSE": b"BSD-3-Clause\n",
        "src/go/launcher/internal/zstd/zstd.go": b"package zstd\n",
    }
    if manifest is not None:
        entries["src/py/vacpack/_launchers/SHA256SUMS"] = manifest
    return entries


def test_platform_wheel_tags_stay_in_sync() -> None:
    assert build_wheels.PLATFORM_WHEEL_TAGS == verify_wheels.PLATFORM_WHEEL_TAGS
    assert len(build_wheels.PLATFORM_WHEEL_TAGS) == 6


def test_no_future_annotations_accepts_clean_and_rejects_future_import(tmp_path: Path) -> None:
    clean_file = tmp_path / "clean.py"
    clean_file.write_text("def greet(name: str) -> str:\n    return name\n", encoding="utf-8")

    bad_file = tmp_path / "bad.py"
    bad_file.write_text("from __future__ import annotations\n\nx: int = 1\n", encoding="utf-8")

    assert no_future_main([str(clean_file)]) == 0
    assert no_future_main([str(bad_file)]) == 1


def test_verify_wheel_accepts_valid_any_wheel_and_rejects_leaks_or_deps(tmp_path: Path) -> None:
    valid_wheel = _write_wheel(tmp_path / "vacpack-0.2.0-py3-none-any.whl", _base_wheel_entries())
    assert verify_wheel(valid_wheel) == []
    missing_manifest = verify_wheel(valid_wheel, require_launchers=True)
    assert any("SHA256SUMS" in issue for issue in missing_manifest)

    extra_entries = _base_wheel_entries()
    extra_entries[f"{_DIST_INFO}/METADATA"] = (
        _BASE_METADATA
        + b'Requires-Dist: hatchling>=1.26.0; extra == "hatch"\n'
        + b"Requires-Dist: tomli>=2.0.1 ; python_full_version < '3.11' and extra == 'toml'\n"
        + b"Requires-Dist: backports-zstd>=1.0.0 ; python_full_version >= '3.10' and extra == 'zstd'\n"
    )
    extra_dir = tmp_path / "extra"
    extra_dir.mkdir()
    assert verify_wheel(_write_wheel(extra_dir / "vacpack-0.2.0-py3-none-any.whl", extra_entries)) == []

    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    bad_wheel = _write_wheel(
        bad_dir / "vacpack-0.2.0-py3-none-any.whl",
        {
            "vacpack/__init__.py": b"",
            "vacpack/__metadata__.py": b"",
            "tests/test_leak.py": b"",
            "src/go/launcher/main.go": b"package main\n",
            "vacpack/_launchers/vacpack-launcher-linux-amd64": b"leak",
            f"{_DIST_INFO}/METADATA": _BASE_METADATA + b"Requires-Dist: requests>=2.0\n",
            f"{_DIST_INFO}/WHEEL": _BASE_WHEEL_META,
        },
    )
    issues = verify_wheel(bad_wheel)
    assert any("py.typed" in issue for issue in issues)
    assert any("tests/test_leak.py" in issue for issue in issues)
    assert any("src/go/launcher/main.go" in issue for issue in issues)
    assert any("Unexpected launcher binary in py3-none-any" in issue for issue in issues)
    assert any("Unexpected runtime dependency" in issue for issue in issues)


def test_manifest_and_stamp_produce_valid_full_distribution_set(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    with pytest.raises(ValueError, match="No compiled launcher binaries"):
        write_manifest(empty_dir)

    launchers_dir = tmp_path / "launchers"
    manifest_path = _populate_launchers(launchers_dir)
    first_manifest = manifest_path.read_bytes()
    assert write_manifest(launchers_dir).read_bytes() == first_manifest
    parsed = build_wheels.parse_manifest(first_manifest.decode("utf-8"))
    assert len(parsed) == 12

    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    base_wheel = _write_wheel(dist_dir / "vacpack-0.2.0-py3-none-any.whl", _base_wheel_entries(first_manifest))
    stamped = stamp_platform_wheels(base_wheel, launchers_dir, dist_dir)
    assert len(stamped) == 6

    linux_wheel = next(p for p in stamped if "manylinux2014_x86_64" in p.name)
    with zipfile.ZipFile(linux_wheel, "r") as zf:
        wheel_lines = zf.read(f"{_DIST_INFO}/WHEEL").decode("utf-8").splitlines()
        assert "Root-Is-Purelib: false" in wheel_lines
        tags = [line for line in wheel_lines if line.startswith("Tag:")]
        assert tags == [
            "Tag: py3-none-manylinux2014_x86_64",
            "Tag: py3-none-manylinux_2_17_x86_64",
            "Tag: py3-none-musllinux_1_1_x86_64",
        ]
        info = zf.getinfo("vacpack/_launchers/vacpack-launcher-linux-amd64")
        assert (info.external_attr >> 16) & 0o777 == 0o755
        assert info.date_time == (1980, 1, 1, 0, 0, 0)

    sdist = _write_sdist(dist_dir / "vacpack-0.2.0.tar.gz", _base_sdist_entries(first_manifest))
    all_artifacts = sorted(dist_dir.iterdir())
    assert len(all_artifacts) == 8
    assert verify_distribution_set(all_artifacts) == []
    assert verify_main(["--require-launchers", "--require-full-set", *(str(p) for p in all_artifacts)]) == 0

    assert any("Missing wheel" in msg for msg in verify_distribution_set([base_wheel, sdist]))
    assert any("Duplicate wheels" in msg for msg in verify_distribution_set([*all_artifacts, base_wheel]))
    assert verify_main(["--require-full-set", str(base_wheel), str(sdist)]) == 1


def test_stamp_rejects_stale_manifest_and_tampered_gz(tmp_path: Path) -> None:
    launchers_dir = tmp_path / "launchers"
    manifest_bytes = _populate_launchers(launchers_dir).read_bytes()
    stale_wheel = _write_wheel(tmp_path / "vacpack-0.2.0-py3-none-any.whl", _base_wheel_entries(b""))
    with pytest.raises(ValueError, match="does not match"):
        stamp_platform_wheels(stale_wheel, launchers_dir, tmp_path / "out")

    good_wheel = _write_wheel(tmp_path / "vacpack-0.2.0-py3-none-any.whl", _base_wheel_entries(manifest_bytes))
    (launchers_dir / "vacpack-launcher-linux-amd64.gz").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        stamp_platform_wheels(good_wheel, launchers_dir, tmp_path / "out")


def test_verify_wheel_rejects_record_tampering_bad_mode_and_bad_wheel_meta(tmp_path: Path) -> None:
    launchers_dir = tmp_path / "launchers"
    manifest_bytes = _populate_launchers(launchers_dir).read_bytes()
    launcher_entry = "vacpack/_launchers/vacpack-launcher-darwin-arm64"
    entries = {
        **_base_wheel_entries(manifest_bytes),
        f"{_DIST_INFO}/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        launcher_entry: b"wrong-bytes",
    }
    bad_plat = _write_wheel(
        tmp_path / "vacpack-0.2.0-py3-none-macosx_13_0_arm64.whl", entries, modes={launcher_entry: 0o644}
    )
    issues = verify_wheel(bad_plat, require_launchers=True)
    assert any("Root-Is-Purelib" in msg for msg in issues)
    assert any("Tag entries" in msg for msg in issues)
    assert any("mode 0o644" in msg for msg in issues)
    assert any("SHA-256 mismatch" in msg for msg in issues)

    tampered_entries = _base_wheel_entries(manifest_bytes)
    tampered_entries[f"{_DIST_INFO}/RECORD"] = _record_bytes(tampered_entries, f"{_DIST_INFO}/RECORD")
    tampered_entries["vacpack/__init__.py"] = b"tampered = True\n"
    tampered = _write_wheel(tmp_path / "vacpack-0.2.0-py3-none-any.whl", tampered_entries, write_record=False)
    assert any("RECORD mismatch for vacpack/__init__.py" in msg for msg in verify_wheel(tampered))


def test_verify_sdist_checks_sources_manifest_and_launcher_leaks(tmp_path: Path) -> None:
    manifest_bytes = _populate_launchers(tmp_path / "launchers").read_bytes()
    clean = _write_sdist(tmp_path / "clean.tar.gz", _base_sdist_entries())
    assert verify_sdist(clean) == []
    assert any("SHA256SUMS" in msg for msg in verify_sdist(clean, require_launchers=True))

    complete = _write_sdist(tmp_path / "complete.tar.gz", _base_sdist_entries(manifest_bytes))
    assert verify_sdist(complete, require_launchers=True) == []

    leaky = _write_sdist(
        tmp_path / "leaky.tar.gz",
        {
            "src/py/vacpack/py.typed": b"",
            "src/py/vacpack/_launchers/vacpack-launcher-linux-amd64": b"bin",
            ".agents/secret.md": b"nope",
            "uv.toml": b"index",
        },
    )
    issues = verify_sdist(leaky, require_launchers=True)
    assert any("Compiled launcher leaked" in msg for msg in issues)
    assert any("internal/zstd/LICENSE" in msg for msg in issues)
    assert any(".agents/secret.md" in msg for msg in issues)
    assert any("uv.toml" in msg for msg in issues)
