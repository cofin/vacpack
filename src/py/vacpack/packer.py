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
    def _default_output_path(spec: PackConfig, target: TargetSpec) -> Path:
        base_dir = (spec.project or Path.cwd()) / "dist"
        return base_dir / f"{spec.name}-{target.target_triple}{target.exe_suffix}"

    @classmethod
    def _resolve_output_target(cls, spec: PackConfig, target: TargetSpec) -> Optional[Path]:
        if spec.output is not None:
            return spec.output
        if spec.archive is None and spec.directory is None:
            return cls._default_output_path(spec, target)
        return None

    @staticmethod
    def _publish_dir_atomically(staging_dir: Path, destination: Path) -> Path:
        parent = destination.parent.resolve()
        parent.mkdir(parents=True, exist_ok=True)
        target_dir = parent / destination.name
        if target_dir.is_symlink():
            msg = f"Refusing to overwrite symlink directory: {target_dir}"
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

    @staticmethod
    def _find_module_in_roots(module_name: str, roots: Sequence[Path]) -> Optional[Path]:
        parts = module_name.split(".")
        rel_dir = Path(*parts)
        rel_py = Path(*parts[:-1], f"{parts[-1]}.py")
        ext_prefix = f"{parts[-1]}."
        for root in roots:
            if not root.is_dir():
                continue
            pkg_dir = root / rel_dir
            if (pkg_dir / "__init__.py").is_file() or (pkg_dir / "__main__.py").is_file():
                return pkg_dir
            py_file = root / rel_py
            if py_file.is_file():
                return py_file
            parent = root / Path(*parts[:-1]) if len(parts) > 1 else root
            if parent.is_dir():
                for child in parent.iterdir():
                    if child.name.startswith(ext_prefix) and child.suffix in {".so", ".pyd"}:
                        return child
        return None

    @classmethod
    def _validate_staged_entrypoint(cls, ctx: PackContext) -> list[str]:
        spec = ctx.config
        warnings: list[str] = []
        if spec.script:
            script_path = ctx.staging_dir / spec.script
            if not script_path.is_file():
                msg = f"Configured script '{spec.script}' was not found in staged bundle: {script_path}"
                raise VacpackError(msg)
        if spec.command:
            cmd_path = ctx.staging_dir / spec.command
            if not cmd_path.is_file():
                msg = f"Configured command '{spec.command}' was not found in staged bundle: {cmd_path}"
                raise VacpackError(msg)

        has_installed_deps = bool(spec.project or spec.wheel or spec.requirements or spec.packages)
        target_mod = spec.entry_point.split(":", 1)[0] if spec.entry_point else spec.module
        if not target_mod or ctx.site_packages is None or not has_installed_deps:
            return warnings

        search_roots: list[Path] = [ctx.site_packages]
        search_roots.extend(ctx.staging_dir / rel for rel in spec.python_path)
        stdlib_parent = ctx.site_packages.parent
        if stdlib_parent.is_dir():
            search_roots.append(stdlib_parent)
        found = cls._find_module_in_roots(target_mod, search_roots)
        if found is None:
            msg = (
                f"Entrypoint module '{target_mod}' was not found in the staged bundle — "
                "the executable would fail with ModuleNotFoundError."
            )
            raise VacpackError(msg)

        if not spec.entry_point and found.is_file() and found.suffix == ".py":
            source = found.read_text(encoding="utf-8", errors="ignore")
            if "__main__" not in source and "runpy" not in source:
                warnings.append(
                    f"Module '{target_mod}' has no '__main__' block; running 'python -m {target_mod}' may exit "
                    f"without running your app. Consider using --entry-point '{target_mod}:<func>'."
                )
        return warnings

    @staticmethod
    def _collect_warnings(
        spec: PackConfig, target: TargetSpec, output_target: Optional[Path], extra_warnings: Sequence[str]
    ) -> tuple[str, ...]:
        warnings = list(extra_warnings)
        if not spec.verify_compat:
            warnings.append("Compatibility checks were skipped; the output may fail to run on target hosts.")
        if target.target_triple == "aarch64-apple-darwin" and spec.sign.mode == "none" and output_target is not None:
            warnings.append(
                "Signing is disabled for Apple Silicon (aarch64-apple-darwin); "
                "macOS will kill unsigned binaries (SIGKILL)."
            )
        if (
            target.os_name == "windows"
            and output_target is not None
            and not output_target.name.lower().endswith(".exe")
        ):
            warnings.append(
                f"Windows executable output '{output_target.name}' does not end with '.exe'; "
                "Windows requires a '.exe' suffix to run directly."
            )
        if spec.offline and not spec.wheels_dir and (spec.project or spec.requirements or spec.packages):
            warnings.append("Offline mode is enabled without --wheels-dir; uv will rely on its ambient local cache.")
        return tuple(warnings)

    def _emit_outputs(
        self, ctx: PackContext, bundler: OnefileBundler, extra_warnings: Sequence[str] = ()
    ) -> PackResult:
        spec = ctx.config
        target = ctx.target
        directory_path = (
            self._publish_dir_atomically(ctx.staging_dir, spec.directory) if spec.directory is not None else None
        )
        output_target = self._resolve_output_target(spec, target)

        archive_path: Optional[Path] = None
        archive_sha256: Optional[str] = None
        archive_suffix = ".tar.zst" if spec.compression == "zstd" else ".tar.gz"
        built_archive = ctx.work_dir / f"{spec.name}-{target.target_triple}{archive_suffix}"
        if spec.archive is not None or output_target is not None:
            archive_dest = spec.archive or built_archive
            built_archive, built_sha = bundler.archive(
                ctx.staging_dir,
                archive_dest,
                root_name=spec.name,
                target=target,
                compression=spec.compression,
                compression_level=spec.compression_level,
            )
            if spec.archive is not None:
                archive_path = built_archive
                archive_sha256 = built_sha

        output_path: Optional[Path] = None
        output_sha256: Optional[str] = None
        signed = False
        signature_path: Optional[Path] = None
        if output_target is not None:
            launch = ctx.launch_config or LaunchConfig(
                app_name=spec.name,
                python_module=spec.module,
                entry_point=spec.entry_point,
                python_minor=spec.python.version,
                env_prefix=spec.env_prefix,
                python_relpath=target.python_relpath,
                path_prepend=tuple(ctx.path_prepend),
                extra_env=tuple(sorted(ctx.extra_env.items())),
                python_script=spec.script,
                exec_relpath=spec.command,
                working_dir=spec.working_dir,
                python_path=spec.python_path,
            )
            ctx.launch_config = launch
            output_path, assembled_sha = bundler.assemble(
                built_archive, output_target, launch, write_sha256_sidecar=False, adhoc_sign=(spec.sign.mode != "none")
            )
            pre_stat = output_path.stat()
            sig_report = ArtifactSigner.sign(output_path, target, spec.sign)
            signed = sig_report.signed
            signature_path = sig_report.signature_path
            post_stat = output_path.stat()
            modified_in_place = sig_report.tool in {"codesign", "signtool", "osslsigncode"} or (
                post_stat.st_size,
                post_stat.st_mtime_ns,
            ) != (pre_stat.st_size, pre_stat.st_mtime_ns)
            output_sha256 = OnefileBundler.sha256_bytes(output_path).hex() if modified_in_place else assembled_sha
            output_path.with_name(f"{output_path.name}.sha256").write_text(
                f"{output_sha256}  {output_path.name}\n", encoding="utf-8"
            )

        warnings = self._collect_warnings(spec, target, output_target, extra_warnings)
        return PackResult(
            name=spec.name,
            target=target,
            directory_path=directory_path,
            archive_path=archive_path,
            archive_sha256=archive_sha256,
            output_path=output_path,
            output_sha256=output_sha256,
            signature_path=signature_path,
            signed=signed,
            warnings=warnings,
        )

    @staticmethod
    def _should_stage_python(spec: PackConfig) -> bool:
        return spec.bundle_dir is None and (
            spec.python.path is not None
            or spec.python.url is not None
            or spec.project is not None
            or spec.wheel is not None
            or spec.requirements is not None
            or bool(spec.packages)
        )

    def _stage_bundle(self, ctx: PackContext, effective_wheel_platform: str) -> Optional[Path]:
        spec = ctx.config
        target = ctx.target
        staged_python_root: Optional[Path] = None
        if spec.assets is not None:
            project_root = (spec.project or Path.cwd()).resolve()
            AssetStager.run(spec.assets, ctx.staging_dir, project_root=project_root)

        if self._should_stage_python(spec):
            python_root, site_packages = DistributionStager.stage_python(
                spec.python, target, ctx.staging_dir, offline=spec.offline
            )
            staged_python_root = python_root
            ctx.site_packages = site_packages
            if spec.python.prune != "none":
                DistributionStager.prune_preinstalled_pip(python_root, site_packages, target)
            python_exe = ctx.staging_dir / target.python_relpath
            DistributionStager.install_dependencies(
                site_packages, target, spec, uv_platform=effective_wheel_platform, python_executable=python_exe
            )
            if spec.python.prune != "none":
                DistributionStager.prune_python(
                    python_root,
                    site_packages,
                    target,
                    mode=spec.python.prune,
                    keep_vacpack_launchers=(spec.name == "vacpack"),
                )

        if spec.runtimes:
            runtime_paths = RuntimeStager.stage_all(spec.runtimes, target, ctx.staging_dir, offline=spec.offline)
            for rel_dir in runtime_paths:
                if rel_dir not in ctx.path_prepend:
                    ctx.path_prepend.append(rel_dir)
        return staged_python_root

    def _prepare_staging_dir(self, spec: PackConfig, target: TargetSpec, work_dir: Path) -> Path:
        if spec.bundle_dir is None:
            staging_dir = work_dir / "staging"
            staging_dir.mkdir(parents=True, exist_ok=True)
            return staging_dir
        resolved = spec.bundle_dir.resolve()
        if not resolved.is_dir():
            msg = f"Staging directory not found: {resolved}"
            raise VacpackError(msg)
        needs_copy = (
            spec.assets is not None
            or bool(spec.runtimes)
            or bool(self._plugins)
            or spec.compile_bytecode != "none"
            or (target.os_name == "darwin" and spec.sign.sign_inner_macho)
        )
        if needs_copy:
            staging_dir = work_dir / "staging"
            shutil.copytree(resolved, staging_dir, symlinks=True)
            return staging_dir
        return resolved

    @staticmethod
    def _compile_staged_bytecode(ctx: PackContext) -> None:
        spec = ctx.config
        if spec.compile_bytecode == "none":
            return
        target = ctx.target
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
        python_exe = ctx.staging_dir / target.python_relpath
        DistributionStager.compile_bytecode(python_exe, ctx.staging_dir, mode=spec.compile_bytecode)

    def run(self) -> PackResult:
        """Execute the configured packaging pipeline and return a ``PackResult``."""
        spec = self._configure_spec()
        target = spec.target if isinstance(spec.target, TargetSpec) else TargetSpec.resolve(spec.target)
        effective_wheel_platform, effective_max_glibc = spec.effective_target_settings(target)
        bundler = OnefileBundler(target, launcher_path=spec.custom_launcher, offline=spec.offline)
        work_dir = Path(tempfile.mkdtemp(prefix=f"vacpack-{spec.name}-"))
        try:
            staging_dir = self._prepare_staging_dir(spec, target, work_dir)
            if self._resolve_output_target(spec, target) is not None:
                resolved_launcher = bundler.resolve_launcher()
                bundler = OnefileBundler(target, launcher_path=resolved_launcher, offline=spec.offline)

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

            staged_python_root = self._stage_bundle(ctx, effective_wheel_platform)

            if spec.bundle_dir is None and not any(ctx.staging_dir.iterdir()):
                msg = (
                    "No staged runtime directory found. Provide bundle_dir, a base Python distribution, "
                    "or a plugin that populates ctx.staging_dir."
                )
                raise VacpackError(msg)

            for plugin in self._plugins:
                plugin.after_stage(ctx)

            if staged_python_root is not None and spec.python.prune == "minimal":
                DistributionStager.prune_unused_libpython(ctx.staging_dir, staged_python_root, target)

            self._compile_staged_bytecode(ctx)

            entry_warnings = self._validate_staged_entrypoint(ctx)

            if spec.verify_compat:
                CompatibilityChecker.verify_staged(ctx.staging_dir, target, max_glibc=effective_max_glibc)

            if target.os_name == "darwin" and spec.sign.sign_inner_macho:
                ArtifactSigner.sign_staged_macho(ctx.staging_dir, spec.sign)

            result = self._emit_outputs(ctx, bundler, extra_warnings=entry_warnings)
            for plugin in self._plugins:
                plugin.after_pack(ctx, result)
            return result
        finally:
            if work_dir.exists():
                shutil.rmtree(work_dir)


def pack(config: PackConfig, *, plugins: Optional[Sequence[VacpackPlugin]] = None) -> PackResult:
    """Run ``Packer(config, plugins=plugins).run()`` and return the resulting ``PackResult``."""
    return Packer(config, plugins=plugins).run()
