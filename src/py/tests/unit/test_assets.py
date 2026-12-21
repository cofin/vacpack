"""Unit tests for build-time asset commands and filtered static bundle mounting."""

import subprocess
import sys
from pathlib import Path

import pytest

from vacpack.assets import run_asset_stage
from vacpack.config import AssetConfig
from vacpack.exceptions import VacpackError, VacpackIntegrityError


def test_run_asset_stage_executes_command_and_filters_excluded_files(tmp_path: Path) -> None:
    project_root = tmp_path / "proj"
    project_root.mkdir()
    staging_dir = tmp_path / "staging"

    script = (
        "from pathlib import Path; "
        "d = Path('static/dist'); d.mkdir(parents=True, exist_ok=True); "
        "(d / 'app.js').write_text('console.log(1)', encoding='utf-8'); "
        "(d / 'app.js.map').write_text('{}', encoding='utf-8'); "
        "(d / 'hot').write_text('http://localhost:5173', encoding='utf-8')"
    )
    assets = AssetConfig(
        build_commands=((sys.executable, "-c", script),), mounts=((project_root / "static" / "dist", "app/static"),)
    )

    copied = run_asset_stage(assets, staging_dir, project_root=project_root)
    assert len(copied) == 1
    assert (staging_dir / "app" / "static" / "app.js").is_file()
    assert not (staging_dir / "app" / "static" / "app.js.map").exists()
    assert not (staging_dir / "app" / "static" / "hot").exists()


def test_run_asset_stage_rejects_traversal_and_failing_commands(tmp_path: Path) -> None:
    project_root = tmp_path / "proj"
    (project_root / "dist").mkdir(parents=True)
    (project_root / "dist" / "index.html").write_text("<html/>", encoding="utf-8")
    staging_dir = tmp_path / "staging"

    with pytest.raises(VacpackIntegrityError, match="escapes staging directory"):
        run_asset_stage(
            AssetConfig(mounts=((project_root / "dist", "../escape"),)), staging_dir, project_root=project_root
        )

    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(VacpackIntegrityError, match="escapes project root"):
        run_asset_stage(AssetConfig(mounts=((outside, "static"),)), staging_dir, project_root=project_root)

    with pytest.raises(VacpackError, match="Asset build command failed"):
        run_asset_stage(
            AssetConfig(build_commands=((sys.executable, "-c", "raise SystemExit(2)"),)),
            staging_dir,
            project_root=project_root,
        )


def test_run_asset_stage_timeout_converts_to_vacpack_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []

    def _timeout_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(kwargs.get("timeout"))
        raise subprocess.TimeoutExpired(cmd, timeout=float(kwargs.get("timeout") or 0))

    monkeypatch.setattr("vacpack.assets.subprocess.run", _timeout_run)
    with pytest.raises(VacpackError, match="timed out"):
        run_asset_stage(
            AssetConfig(build_commands=(("npm", "run", "build"),)), tmp_path / "staging", project_root=tmp_path
        )
    assert seen == [600.0]
