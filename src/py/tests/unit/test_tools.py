"""Unit tests for repository developer hooks and wheel verification scripts."""

import zipfile
from pathlib import Path

from tools.hooks.no_future_annotations import main as no_future_main
from tools.scripts.verify_wheels import verify_wheel


def _write_wheel(path: Path, entries: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path


def test_no_future_annotations_accepts_clean_and_rejects_future_import(tmp_path: Path) -> None:
    clean_file = tmp_path / "clean.py"
    clean_file.write_text("def greet(name: str) -> str:\n    return name\n", encoding="utf-8")

    bad_file = tmp_path / "bad.py"
    bad_file.write_text("from __future__ import annotations\n\nx: int = 1\n", encoding="utf-8")

    assert no_future_main([str(clean_file)]) == 0
    assert no_future_main([str(bad_file)]) == 1


def test_verify_wheel_accepts_valid_wheel_and_rejects_leaks_or_deps(tmp_path: Path) -> None:
    base_metadata = b"Metadata-Version: 2.3\nName: vacpack\nVersion: 0.1.0\n"
    valid_entries = {
        "vacpack/__init__.py": b"",
        "vacpack/__metadata__.py": b'__version__ = "0.1.0"\n',
        "vacpack/py.typed": b"",
        "vacpack-0.1.0.dist-info/METADATA": base_metadata,
    }
    valid_wheel = _write_wheel(tmp_path / "vacpack-0.1.0-py3-none-any.whl", valid_entries)
    assert verify_wheel(valid_wheel) == []
    assert len(verify_wheel(valid_wheel, require_launchers=True)) == 6

    with_launchers = {
        **valid_entries,
        "vacpack/_launchers/vacpack-launcher-linux-amd64": b"launcher-linux-amd64",
        "vacpack/_launchers/vacpack-launcher-linux-arm64": b"launcher-linux-arm64",
        "vacpack/_launchers/vacpack-launcher-darwin-amd64": b"launcher-darwin-amd64",
        "vacpack/_launchers/vacpack-launcher-darwin-arm64": b"launcher-darwin-arm64",
        "vacpack/_launchers/vacpack-launcher-windows-amd64.exe": b"launcher-win-amd64",
        "vacpack/_launchers/vacpack-launcher-windows-arm64.exe": b"launcher-win-arm64",
    }
    launcher_wheel = _write_wheel(tmp_path / "vacpack-launchers.whl", with_launchers)
    assert verify_wheel(launcher_wheel, require_launchers=True) == []

    extra_only_wheel = _write_wheel(
        tmp_path / "vacpack-extra.whl",
        {
            **valid_entries,
            "vacpack-0.1.0.dist-info/METADATA": (
                base_metadata
                + b'Requires-Dist: hatchling>=1.26.0; extra == "hatch"\n'
                + b"Requires-Dist: tomli>=2.0.1 ; python_full_version < '3.11' and extra == 'toml'\n"
            ),
        },
    )
    assert verify_wheel(extra_only_wheel) == []

    bad_wheel = _write_wheel(
        tmp_path / "vacpack-bad.whl",
        {
            "vacpack/__init__.py": b"",
            "vacpack/__metadata__.py": b"",
            "tests/test_leak.py": b"",
            "vacpack-0.1.0.dist-info/METADATA": base_metadata + b"Requires-Dist: requests>=2.0\n",
        },
    )
    issues = verify_wheel(bad_wheel)
    assert any("py.typed" in issue for issue in issues)
    assert any("Forbidden path leaked" in issue for issue in issues)
    assert any("Unexpected runtime dependency" in issue for issue in issues)
