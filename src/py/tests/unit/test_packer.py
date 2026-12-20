"""Unit tests for Packer orchestration, plugin lifecycle order, and outputs."""

from pathlib import Path

from vacpack.config import PackResult, PackSpec
from vacpack.packer import pack
from vacpack.plugins import BaseVacpackPlugin, PackContext
from vacpack.trailer import verify_onefile_trailer


class _RecordingPlugin(BaseVacpackPlugin):
    name = "recorder"

    def __init__(self, events: list[str]) -> None:
        self.events = events

    def configure(self, spec: PackSpec) -> PackSpec:
        self.events.append("configure")
        return spec

    def before_stage(self, ctx: PackContext) -> None:
        self.events.append("before_stage")
        (ctx.staging_dir / "marker.txt").write_text("before", encoding="utf-8")

    def after_stage(self, ctx: PackContext) -> None:
        self.events.append("after_stage")
        (ctx.staging_dir / "extra.txt").write_text("after", encoding="utf-8")

    def after_pack(self, ctx: PackContext, result: PackResult) -> None:
        _ = ctx
        self.events.append(f"after_pack:{result.app_name}")


def test_packer_runs_plugin_lifecycle_and_emits_dir_archive_onefile(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")

    launcher = tmp_path / "fake-launcher"
    launcher.write_bytes(b"\x7fELF" + b"\x00" * 64)

    events: list[str] = []
    plugin = _RecordingPlugin(events)
    spec = PackSpec(
        app_name="demo",
        module="demo.cli",
        target="linux-x64",
        staging_dir=staging,
        launcher_path=launcher,
        dir_output=tmp_path / "out" / "standalone",
        archive_output=tmp_path / "out" / "demo.tar.gz",
        onefile_output=tmp_path / "out" / "demo",
        discover_plugins=False,
    )

    result = pack(spec, plugins=[plugin])
    assert events == ["configure", "before_stage", "after_stage", "after_pack:demo"]
    assert result.dir_path is not None
    assert (result.dir_path / "extra.txt").is_file()
    assert result.archive_path is not None
    assert result.archive_path.is_file()
    assert result.onefile_path is not None
    assert result.onefile_path.is_file()
    info = verify_onefile_trailer(result.onefile_path)
    assert info.config.app_name == "demo"
    assert info.sha256 == result.archive_sha256
