"""High-level ``Packer`` orchestrator and ``pack()`` entrypoint."""

import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Optional

from vacpack.assets import AssetStager
from vacpack.bundler import OnefileBundler
from vacpack.compat import CompatibilityChecker
from vacpack.config import PackConfig, PackResult
from vacpack.distro import DistributionStager
from vacpack.exceptions import VacpackError
from vacpack.plugins import PackContext, PluginRegistry, VacpackPlugin
from vacpack.runtimes import RuntimeStager
from vacpack.signing import ArtifactSigner
from vacpack.targets import TargetSpec
from vacpack.trailer import LaunchConfig

__all__ = ("Packer", "pack")


class Packer:
    """Orchestrate plugin hooks, staging, archiving, and onefile assembly for a ``PackConfig``."""

    __slots__ = ("_config", "_plugins")

    def __init__(self, config: PackConfig, *, plugins: Optional[Sequence[VacpackPlugin]] = None) -> None:
        self._config = config.validated()
        self._plugins = PluginRegistry.resolve(discover=self._config.discover_plugins, explicit=plugins)

    @staticmethod
    def _default_onefile_path(spec: PackConfig, target: TargetSpec) -> Path:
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

    def _configure_spec(self) -> PackConfig:
        spec = self._config
        for plugin in self._plugins:
            updated = plugin.configure(spec)
            if not isinstance(updated, PackConfig):
                msg = f"Plugin {plugin.name!r} configure() must return PackConfig, got {type(updated).__name__}"
                raise VacpackError(msg)
            spec = updated.validated()
        return spec

    def _emit_outputs(self, ctx: PackContext, bundler: OnefileBundler) -> PackResult:
        spec = ctx.config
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
            built_archive, built_sha = bundler.archive(
                ctx.staging_dir, archive_dest, root_name=spec.app_name, target=target
            )
            if spec.archive_output is not None:
                archive_path = built_archive
                archive_sha256 = built_sha

        onefile_path: Optional[Path] = None
        onefile_sha256: Optional[str] = None
        signed = False
        signature_path: Optional[Path] = None
        if onefile_target is not None:
            launch = ctx.launch_config or LaunchConfig(
                app_name=spec.app_name,
                python_module=spec.module,
                python_minor=spec.python.version,
                env_prefix=spec.env_prefix,
                python_relpath=target.python_relpath,
                path_prepend=tuple(ctx.path_prepend),
                extra_env=tuple(sorted(ctx.extra_env.items())),
                python_script=spec.python_script,
                exec_relpath=spec.exec_relpath,
                working_dir=spec.working_dir,
                python_path=spec.python_path,
            )
            ctx.launch_config = launch
            onefile_path, _ = bundler.assemble(built_archive, onefile_target, launch, write_sha256_sidecar=False)
            sig_report = ArtifactSigner.sign(onefile_path, target, spec.sign)
            signed = sig_report.signed
            signature_path = sig_report.signature_path
            onefile_sha256 = OnefileBundler.sha256_bytes(onefile_path).hex()
            onefile_path.with_name(f"{onefile_path.name}.sha256").write_text(
                f"{onefile_sha256}  {onefile_path.name}\n", encoding="utf-8"
            )

        return PackResult(
            app_name=spec.app_name,
            target=target,
            dir_path=dir_path,
            archive_path=archive_path,
            archive_sha256=archive_sha256,
            onefile_path=onefile_path,
            onefile_sha256=onefile_sha256,
            signature_path=signature_path,
            signed=signed,
        )

    @staticmethod
    def _should_stage_python(spec: PackConfig) -> bool:
        return spec.staging_dir is None and (
            spec.python.local_path is not None
            or spec.python.url is not None
            or spec.project_dir is not None
            or spec.wheel is not None
            or spec.requirements is not None
            or bool(spec.packages)
        )

    def _stage_bundle(self, ctx: PackContext, effective_uv_platform: str) -> None:
        spec = ctx.config
        target = ctx.target
        if spec.assets is not None:
            project_root = (spec.project_dir or Path.cwd()).resolve()
            AssetStager.run(spec.assets, ctx.staging_dir, project_root=project_root)

        if self._should_stage_python(spec):
            python_root, site_packages = DistributionStager.stage_python(spec.python, target, ctx.staging_dir)
            ctx.site_packages = site_packages
            python_exe = ctx.staging_dir / target.python_relpath
            DistributionStager.install_dependencies(
                site_packages, target, spec, uv_platform=effective_uv_platform, python_executable=python_exe
            )
            if spec.compile_bytecode != "none":
                try:
                    host_triple = TargetSpec.detect_host()
                except VacpackError:
                    host_triple = None
                if host_triple != target.target_triple:
                    msg = (
                        f"compile_bytecode={spec.compile_bytecode!r} is only supported on native host builds "
                        f"(host {host_triple or 'unknown'}, target {target.target_triple})."
                    )
                    raise VacpackError(msg)
                DistributionStager.compile_bytecode(python_exe, python_root, mode=spec.compile_bytecode)

        if spec.runtimes:
            runtime_paths = RuntimeStager.stage_all(spec.runtimes, target, ctx.staging_dir)
            for rel_dir in runtime_paths:
                if rel_dir not in ctx.path_prepend:
                    ctx.path_prepend.append(rel_dir)

    def run(self) -> PackResult:
        """Execute the configured packaging pipeline and return a ``PackResult``."""
        spec = self._configure_spec()
        target = spec.target if isinstance(spec.target, TargetSpec) else TargetSpec.resolve(spec.target)
        effective_uv_platform, effective_max_glibc = spec.effective_target_settings(target)
        bundler = OnefileBundler(target, launcher_path=spec.launcher_path)
        work_dir = Path(tempfile.mkdtemp(prefix=f"vacpack-{spec.app_name}-"))
        try:
            staging_dir = spec.staging_dir.resolve() if spec.staging_dir is not None else (work_dir / "staging")
            if spec.staging_dir is None:
                staging_dir.mkdir(parents=True, exist_ok=True)

            ctx = PackContext(
                config=spec,
                target=target,
                work_dir=work_dir,
                staging_dir=staging_dir,
                path_prepend=list(spec.path_prepend),
                extra_env=dict(spec.extra_env),
            )
            for plugin in self._plugins:
                plugin.before_stage(ctx)

            self._stage_bundle(ctx, effective_uv_platform)

            if spec.staging_dir is None and not any(ctx.staging_dir.iterdir()):
                msg = (
                    "No staged runtime directory found. Provide staging_dir, a base Python distribution, "
                    "or a plugin that populates ctx.staging_dir."
                )
                raise VacpackError(msg)

            for plugin in self._plugins:
                plugin.after_stage(ctx)

            if spec.verify_compat:
                CompatibilityChecker.verify_staged(ctx.staging_dir, target, max_glibc=effective_max_glibc)

            if target.os_name == "darwin" and spec.sign.sign_inner_macho:
                ArtifactSigner.sign_staged_macho(ctx.staging_dir, spec.sign)

            result = self._emit_outputs(ctx, bundler)
            for plugin in self._plugins:
                plugin.after_pack(ctx, result)
            return result
        finally:
            if work_dir.exists():
                shutil.rmtree(work_dir)


def pack(config: PackConfig, *, plugins: Optional[Sequence[VacpackPlugin]] = None) -> PackResult:
    """Run ``Packer(config, plugins=plugins).run()`` and return the resulting ``PackResult``."""
    return Packer(config, plugins=plugins).run()
