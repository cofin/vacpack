"""High-level ``Packer`` orchestrator and ``pack()`` entrypoint."""

import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Optional

from vacpack.bundler import OnefileBundler
from vacpack.config import PackResult, PackSpec
from vacpack.exceptions import VacpackError
from vacpack.plugins import PackContext, PluginRegistry, VacpackPlugin
from vacpack.targets import TargetSpec
from vacpack.trailer import LaunchConfig

__all__ = ("Packer", "pack")


class Packer:
    """Orchestrate plugin hooks, staging, archiving, and onefile assembly for a ``PackSpec``."""

    __slots__ = ("_plugins", "_spec")

    def __init__(self, spec: PackSpec, *, plugins: Optional[Sequence[VacpackPlugin]] = None) -> None:
        self._spec = spec.validated()
        self._plugins = PluginRegistry.resolve(discover=self._spec.discover_plugins, explicit=plugins)

    @staticmethod
    def _default_onefile_path(spec: PackSpec, target: TargetSpec) -> Path:
        base_dir = (spec.project_dir or Path.cwd()) / "dist"
        filename = (
            spec.sidecar_filename(target)
            if spec.tauri_sidecar
            else f"{spec.app_name}-{target.target_triple}{target.exe_suffix}"
        )
        return base_dir / filename

    @staticmethod
    def _publish_dir_atomically(staging_dir: Path, destination: Path) -> Path:
        parent = destination.parent.resolve()
        parent.mkdir(parents=True, exist_ok=True)
        target_dir = parent / destination.name
        if target_dir.is_symlink():
            msg = f"Refusing to overwrite symlink dir_output: {target_dir}"
            raise VacpackError(msg)
        tmp_dir = Path(tempfile.mkdtemp(prefix=f".{target_dir.name}.tmp-", dir=str(parent)))
        backup_dir: Optional[Path] = None
        try:
            shutil.copytree(staging_dir, tmp_dir, dirs_exist_ok=True, symlinks=True)
            if target_dir.exists():
                backup_dir = Path(tempfile.mkdtemp(prefix=f".{target_dir.name}.old-", dir=str(parent)))
                backup_dir.rmdir()
                target_dir.replace(backup_dir)
            try:
                tmp_dir.replace(target_dir)
            except Exception:
                if backup_dir is not None and backup_dir.exists() and not target_dir.exists():
                    backup_dir.replace(target_dir)
                raise
            if backup_dir is not None and backup_dir.exists():
                shutil.rmtree(backup_dir)
        finally:
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir)
        return target_dir

    def _configure_spec(self) -> PackSpec:
        spec = self._spec
        for plugin in self._plugins:
            updated = plugin.configure(spec)
            if not isinstance(updated, PackSpec):
                msg = f"Plugin {plugin.name!r} configure() must return PackSpec, got {type(updated).__name__}"
                raise VacpackError(msg)
            spec = updated.validated()
        return spec

    def _emit_outputs(self, ctx: PackContext, bundler: OnefileBundler) -> PackResult:
        spec = ctx.spec
        target = ctx.target
        dir_path = (
            self._publish_dir_atomically(ctx.staging_dir, spec.dir_output) if spec.dir_output is not None else None
        )
        onefile_target = spec.onefile_output
        if onefile_target is None and spec.archive_output is None and spec.dir_output is None:
            onefile_target = self._default_onefile_path(spec, target)

        archive_path: Optional[Path] = None
        archive_sha256: Optional[str] = None
        built_archive = ctx.work_dir / f"{spec.app_name}-{target.target_triple}.tar.gz"
        if spec.archive_output is not None or onefile_target is not None:
            archive_dest = spec.archive_output or built_archive
            built_archive, built_sha = bundler.archive(ctx.staging_dir, archive_dest, root_name=spec.app_name)
            if spec.archive_output is not None:
                archive_path = built_archive
                archive_sha256 = built_sha

        onefile_path: Optional[Path] = None
        onefile_sha256: Optional[str] = None
        if onefile_target is not None:
            launch = ctx.launch_config or LaunchConfig(
                app_name=spec.app_name,
                python_module=spec.module or "__main__",
                python_minor=spec.python.version,
                env_prefix=spec.env_prefix,
                python_relpath=target.python_relpath,
            )
            ctx.launch_config = launch
            onefile_path, onefile_sha256 = bundler.assemble(built_archive, onefile_target, launch)

        return PackResult(
            app_name=spec.app_name,
            target=target,
            dir_path=dir_path,
            archive_path=archive_path,
            archive_sha256=archive_sha256,
            onefile_path=onefile_path,
            onefile_sha256=onefile_sha256,
            signature_path=None,
            signed=False,
        )

    def run(self) -> PackResult:
        """Execute the configured packaging pipeline and return a ``PackResult``."""
        spec = self._configure_spec()
        target = spec.target if isinstance(spec.target, TargetSpec) else TargetSpec.resolve(spec.target)
        bundler = OnefileBundler(target, launcher_path=spec.launcher_path)
        work_dir = Path(tempfile.mkdtemp(prefix=f"vacpack-{spec.app_name}-"))
        try:
            staging_dir = spec.staging_dir.resolve() if spec.staging_dir is not None else (work_dir / "staging")
            if spec.staging_dir is None:
                staging_dir.mkdir(parents=True, exist_ok=True)

            ctx = PackContext(
                spec=spec,
                target=target,
                work_dir=work_dir,
                staging_dir=staging_dir,
                path_prepend=list(spec.path_prepend),
                extra_env=dict(spec.extra_env),
            )
            for plugin in self._plugins:
                plugin.before_stage(ctx)

            if spec.staging_dir is None and not any(ctx.staging_dir.iterdir()):
                msg = (
                    "No staged runtime directory found. Provide staging_dir, a base Python distribution, "
                    "or a plugin that populates ctx.staging_dir."
                )
                raise VacpackError(msg)

            for plugin in self._plugins:
                plugin.after_stage(ctx)

            if spec.verify_compat:
                _, effective_max_glibc = spec.effective_target_settings(target)
                bundler.check_glibc(ctx.staging_dir, max_glibc=effective_max_glibc)

            result = self._emit_outputs(ctx, bundler)
            for plugin in self._plugins:
                plugin.after_pack(ctx, result)
            return result
        finally:
            if work_dir.exists():
                shutil.rmtree(work_dir)


def pack(spec: PackSpec, *, plugins: Optional[Sequence[VacpackPlugin]] = None) -> PackResult:
    """Run ``Packer(spec, plugins=plugins).run()`` and return the resulting ``PackResult``."""
    return Packer(spec, plugins=plugins).run()
