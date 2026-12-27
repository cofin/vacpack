"""High-level ``Packer`` orchestrator and ``pack()`` / ``download()`` entrypoints."""

import os
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Optional

from vacpack.__metadata__ import __version__
from vacpack.assets import AssetStager
from vacpack.bundler import OnefileBundler
from vacpack.compat import CompatibilityChecker
from vacpack.config import DownloadResult, PackConfig, PackResult, SignConfig
from vacpack.distro import DistributionStager
from vacpack.exceptions import VacpackError
from vacpack.macho import MachOBinary
from vacpack.plugins import PackContext, PluginRegistry, VacpackPlugin
from vacpack.runtime_cache import RuntimeCache
from vacpack.runtimes import RuntimeStager
from vacpack.signing import ArtifactSigner
from vacpack.targets import UNIVERSAL_DARWIN_SLICES, TargetSpec
from vacpack.trailer import LaunchConfig

__all__ = ("Packer", "download", "pack")

_MACOS_LAUNCHER_FLOOR: Final[tuple[int, int]] = (13, 0)
_JIT_RUNTIME_NAMES: Final[frozenset[str]] = frozenset({"bun", "node"})


@dataclass(frozen=True)
class _SingleRunOptions:
    __slots__ = ("sign_override", "skip_after_pack", "skip_outer_sign", "work_dir")

    work_dir: Optional[Path]
    skip_outer_sign: bool
    skip_after_pack: bool
    sign_override: Optional[SignConfig]


@dataclass(frozen=True)
class _EmitOptions:
    __slots__ = ("effective_sign", "extra_notarize_paths", "extra_warnings", "jit_runtimes", "skip_outer_sign")

    effective_sign: SignConfig
    extra_warnings: tuple[str, ...]
    extra_notarize_paths: tuple[tuple[Path, str], ...]
    jit_runtimes: tuple[str, ...]
    skip_outer_sign: bool


@dataclass(frozen=True)
class _SingleRunOutcome:
    __slots__ = ("extra_notarize_paths", "result")

    result: PackResult
    extra_notarize_paths: tuple[tuple[Path, str], ...]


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
        if spec.verify_only:
            return None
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

        has_installed_deps = bool(spec.project or spec.wheel or spec.requirements or spec.lockfile or spec.packages)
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
    def _resolve_cache_dirs(spec: PackConfig) -> tuple[Path, Optional[Path], Optional[Path], Optional[Path]]:
        if spec.cache_dir is None:
            return RuntimeCache.default_download_root(), None, None, None
        root = spec.cache_dir.resolve()
        return root, root / "launchers" / __version__, root / "python", root / "runtimes"

    @staticmethod
    def _detect_jit_runtimes(spec: PackConfig, staging_dir: Path, site_packages: Optional[Path]) -> tuple[str, ...]:
        found: set[str] = set()
        for rt in spec.runtimes:
            lower = rt.name.strip().lower()
            if lower in _JIT_RUNTIME_NAMES:
                found.add(lower)
        runtimes_dir = staging_dir / "runtimes"
        for name in _JIT_RUNTIME_NAMES:
            if (
                (runtimes_dir / name).exists()
                or (staging_dir / "bin" / name).is_file()
                or (runtimes_dir.is_dir() and any(runtimes_dir.glob(f"*/bin/{name}")))
            ):
                found.add(name)
        if (
            site_packages is not None
            and site_packages.is_dir()
            and ((site_packages / "wasmtime").exists() or any(site_packages.glob("wasmtime-*.dist-info")))
        ):
            found.add("wasmtime")
        if "wasmtime" not in found and staging_dir.is_dir():
            for candidate in staging_dir.rglob("*"):
                cname = candidate.name
                if (
                    cname == "wasmtime"
                    or (cname.startswith("wasmtime-") and cname.endswith(".dist-info"))
                    or (cname.startswith("libwasmtime") and cname.endswith(".dylib"))
                    or (cname.startswith("wasmtime") and cname.endswith(".so"))
                ):
                    found.add("wasmtime")
                    break
        return tuple(sorted(found))

    @staticmethod
    def _collect_warnings(
        spec: PackConfig,
        target: TargetSpec,
        output_target: Optional[Path],
        extra_warnings: Sequence[str],
        *,
        jit_runtimes: Sequence[str] = (),
        sign_override: Optional[SignConfig] = None,
    ) -> tuple[str, ...]:
        warnings = list(extra_warnings)
        effective_sign = sign_override if sign_override is not None else spec.effective_sign(target)
        if not spec.verify_compat:
            warnings.append("Compatibility checks were skipped; the output may fail to run on target hosts.")
        if target.os_name == "darwin":
            if (
                target.target_triple == "aarch64-apple-darwin"
                and effective_sign.mode == "none"
                and output_target is not None
            ):
                warnings.append(
                    "Signing is disabled for Apple Silicon (aarch64-apple-darwin); "
                    "macOS will kill unsigned binaries (SIGKILL)."
                )
            min_mac = spec.effective_min_macos(target)
            if output_target is not None and min_mac is not None and min_mac < _MACOS_LAUNCHER_FLOOR:
                warnings.append(
                    f"min_macos_version {min_mac[0]}.{min_mac[1]} is below 13.0; "
                    "the built-in macOS launcher requires macOS 13.0 or newer."
                )
            if (
                output_target is not None
                and effective_sign.mode != "none"
                and effective_sign.notarize
                and not effective_sign.sign_inner_macho
            ):
                warnings.append(
                    "Notarization is enabled without sign_inner_macho; "
                    "inner Mach-O binaries inside the payload are not signed with your Developer ID."
                )
            has_hardened_runtime = (
                effective_sign.mode in {"auto", "sign"}
                and not effective_sign.command
                and effective_sign.identity not in {None, "", "-"}
            )
            will_sign_darwin = output_target is not None or effective_sign.sign_inner_macho or spec.verify_only
            if has_hardened_runtime and effective_sign.entitlements is None and will_sign_darwin and jit_runtimes:
                names = ", ".join(sorted(set(jit_runtimes)))
                ent_hint = (
                    "com.apple.security.cs.allow-jit"
                    if effective_sign.sign_inner_macho
                    else "com.apple.security.cs.allow-jit and com.apple.security.cs.disable-library-validation"
                )
                warnings.append(
                    f"Detected JIT runtime(s) ({names}) under macOS Hardened Runtime without entitlements; "
                    f"add an entitlements.plist with {ent_hint} and set [tool.vacpack.sign].entitlements "
                    "(or [tool.vacpack.targets.<name>.sign].entitlements)."
                )
            elif has_hardened_runtime and effective_sign.sign_inner_macho and effective_sign.entitlements is None:
                warnings.append(
                    "sign_inner_macho is enabled without entitlements; "
                    "Python ctypes or JIT runtimes may need an entitlements.plist under Hardened Runtime."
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
        if (
            spec.offline
            and not spec.wheels_dir
            and spec.cache_dir is None
            and (spec.project or spec.requirements or spec.lockfile or spec.packages)
        ):
            warnings.append("Building offline from your local cache.")
        return tuple(warnings)

    @staticmethod
    def _build_launch_config(ctx: PackContext) -> LaunchConfig:
        if ctx.launch_config is not None:
            return ctx.launch_config
        spec = ctx.config
        launch = LaunchConfig(
            app_name=spec.name,
            python_module=spec.module,
            entry_point=spec.entry_point,
            python_minor=spec.python.version,
            env_prefix=spec.env_prefix,
            python_relpath=ctx.target.python_relpath,
            path_prepend=tuple(ctx.path_prepend),
            extra_env=tuple(sorted(ctx.extra_env.items())),
            python_script=spec.script,
            exec_relpath=spec.command,
            working_dir=spec.working_dir,
            python_path=spec.python_path,
        )
        ctx.launch_config = launch
        return launch

    @classmethod
    def _write_relocatable_shim(cls, ctx: PackContext) -> None:
        spec = ctx.config
        target = ctx.target
        bin_dir = ctx.staging_dir / "bin"
        if bin_dir.is_symlink():
            msg = f"Refusing to write wrapper script into symlink directory: {bin_dir}"
            raise VacpackError(msg)
        shim_name = f"{spec.name}.cmd" if target.os_name == "windows" else spec.name
        shim_path = bin_dir / shim_name
        if shim_path.exists() or shim_path.is_symlink():
            return
        content = OnefileBundler.render_relocatable_shim(cls._build_launch_config(ctx), target)
        bin_dir.mkdir(parents=True, exist_ok=True)
        newline = "\r\n" if target.os_name == "windows" else "\n"
        with shim_path.open("w", encoding="utf-8", newline=newline) as handle:
            handle.write(content)
        if target.os_name != "windows" and os.name != "nt":
            shim_path.chmod(0o755)

    def _emit_outputs(self, ctx: PackContext, bundler: OnefileBundler, opts: _EmitOptions) -> PackResult:
        spec = ctx.config
        target = ctx.target
        effective_sign = opts.effective_sign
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
                archive_path.with_name(f"{archive_path.name}.sha256").write_text(
                    f"{archive_sha256}  {archive_path.name}\n", encoding="utf-8"
                )

        output_path: Optional[Path] = None
        output_sha256: Optional[str] = None
        signed = False
        signature_path: Optional[Path] = None
        if output_target is not None:
            launch = self._build_launch_config(ctx)
            output_path, assembled_sha = bundler.assemble(
                built_archive,
                output_target,
                launch,
                write_sha256_sidecar=False,
                adhoc_sign=(effective_sign.mode != "none"),
            )
            if opts.skip_outer_sign:
                output_sha256 = assembled_sha
                signed = effective_sign.mode != "none" and target.os_name == "darwin"
            else:
                pre_stat = output_path.stat()
                sig_report = ArtifactSigner.sign(
                    output_path, target, effective_sign, extra_notarize_paths=opts.extra_notarize_paths
                )
                signed = sig_report.signed
                signature_path = sig_report.signature_path
                post_stat = output_path.stat()
                modified_in_place = (
                    sig_report.signed and sig_report.signature_path is None and sig_report.tool != "vacpack-adhoc"
                ) or (post_stat.st_size, post_stat.st_mtime_ns) != (pre_stat.st_size, pre_stat.st_mtime_ns)
                output_sha256 = OnefileBundler.sha256_bytes(output_path).hex() if modified_in_place else assembled_sha
                output_path.with_name(f"{output_path.name}.sha256").write_text(
                    f"{output_sha256}  {output_path.name}\n", encoding="utf-8"
                )

        warnings = self._collect_warnings(
            spec,
            target,
            output_target,
            opts.extra_warnings,
            jit_runtimes=opts.jit_runtimes,
            sign_override=effective_sign,
        )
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
            or spec.lockfile is not None
            or bool(spec.packages)
        )

    def _stage_bundle(
        self,
        ctx: PackContext,
        effective_wheel_platform: str,
        python_cache: Optional[Path],
        runtime_cache: Optional[Path],
    ) -> Optional[Path]:
        spec = ctx.config
        target = ctx.target
        staged_python_root: Optional[Path] = None
        if spec.assets is not None:
            project_root = (spec.project or Path.cwd()).resolve()
            AssetStager.run(spec.assets, ctx.staging_dir, project_root=project_root)

        if self._should_stage_python(spec):
            python_root, site_packages = DistributionStager.stage_python(
                spec.python, target, ctx.staging_dir, offline=spec.offline, cache_dir=python_cache
            )
            staged_python_root = python_root
            ctx.site_packages = site_packages
            if spec.python.size != "full":
                DistributionStager.prune_preinstalled_pip(python_root, site_packages, target)
            python_exe = ctx.staging_dir / target.python_relpath
            DistributionStager.install_dependencies(
                site_packages, target, spec, uv_platform=effective_wheel_platform, python_executable=python_exe
            )
            if spec.python.size != "full":
                DistributionStager.prune_python(
                    python_root,
                    site_packages,
                    target,
                    mode=spec.python.size,
                    keep_vacpack_launchers=(spec.name == "vacpack"),
                )

        if spec.runtimes:
            runtime_paths = RuntimeStager.stage_all(
                spec.runtimes, target, ctx.staging_dir, cache_dir=runtime_cache, offline=spec.offline
            )
            for rel_dir in runtime_paths:
                if rel_dir not in ctx.path_prepend:
                    ctx.path_prepend.append(rel_dir)
        return staged_python_root

    def _prepare_staging_dir(
        self, spec: PackConfig, target: TargetSpec, work_dir: Path, effective_sign: SignConfig
    ) -> Path:
        if spec.bundle_dir is None:
            staging_dir = work_dir / "staging"
            staging_dir.mkdir(parents=True, exist_ok=True)
            return staging_dir
        resolved = spec.bundle_dir.resolve()
        if not resolved.is_dir():
            msg = f"Staging directory not found: {resolved}"
            raise VacpackError(msg)
        will_sign_inner = not spec.verify_only and (
            (target.os_name == "darwin" and effective_sign.sign_inner_macho and effective_sign.mode != "none")
            or (
                target.os_name == "windows"
                and effective_sign.sign_inner_pe
                and effective_sign.mode not in {"none", "adhoc"}
            )
        )
        needs_copy = (
            spec.assets is not None
            or bool(spec.runtimes)
            or bool(self._plugins)
            or spec.compile_bytecode != "none"
            or will_sign_inner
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

    def download(self, *, include_python: bool = False) -> DownloadResult:
        """Download or verify the launcher, Python build, runtimes, and wheels for offline builds."""
        spec = self._configure_spec()
        if TargetSpec.is_universal_darwin(spec.target):
            slices = ", ".join(UNIVERSAL_DARWIN_SLICES)
            msg = (
                f"Packer.download() handles one architecture at a time; {spec.target!r} spans {slices}. "
                "Call download() for each entry in UNIVERSAL_DARWIN_SLICES, or run "
                "'vacpack download --target macos-universal'."
            )
            raise VacpackError(msg)
        target = spec.target if isinstance(spec.target, TargetSpec) else TargetSpec.resolve(spec.target)
        effective_wheel_platform, _ = spec.effective_target_settings(target)
        cache_root, launcher_cache, python_cache, runtime_cache = self._resolve_cache_dirs(spec)
        explicit_cache = spec.cache_dir is not None or bool(os.environ.get("VACPACK_CACHE_DIR", "").strip())

        launcher_path: Optional[Path] = None
        if self._resolve_output_target(spec, target) is not None:
            bundler = OnefileBundler(
                target, launcher_path=spec.custom_launcher, offline=spec.offline, launcher_cache_dir=launcher_cache
            )
            launcher_path = bundler.resolve_launcher(copy_bundled=(explicit_cache and not spec.offline))

        python_path: Optional[Path] = None
        installer: Optional[str] = None
        lockfile: Optional[Path] = None
        wheels_dir: Optional[Path] = None
        if (include_python and spec.bundle_dir is None) or self._should_stage_python(spec):
            python_path = DistributionStager.download_python(
                spec.python, target, offline=spec.offline, cache_dir=python_cache
            )
            dep_result = DistributionStager.download_dependencies(target, spec, uv_platform=effective_wheel_platform)
            installer = dep_result.installer
            lockfile = dep_result.lockfile
            wheels_dir = dep_result.wheels_dir

        runtimes = (
            tuple(RuntimeStager.download_all(spec.runtimes, target, cache_dir=runtime_cache, offline=spec.offline))
            if spec.runtimes
            else ()
        )
        return DownloadResult(
            name=spec.name,
            target=target,
            cache_dir=cache_root,
            launcher=launcher_path,
            python=python_path,
            runtimes=runtimes,
            lockfile=lockfile,
            installer=installer,
            wheels_dir=wheels_dir,
            warnings=(),
        )

    @staticmethod
    def _sign_inner_binaries(
        staging_dir: Path, target: TargetSpec, effective_sign: SignConfig
    ) -> list[tuple[Path, str]]:
        if target.os_name == "darwin" and effective_sign.sign_inner_macho:
            ArtifactSigner.sign_staged_macho(staging_dir, effective_sign)
            if effective_sign.notarize and effective_sign.mode != "none":
                return [
                    (path, path.relative_to(staging_dir).as_posix())
                    for path in ArtifactSigner.collect_staged_macho(staging_dir)
                ]
        elif target.os_name == "windows" and effective_sign.sign_inner_pe:
            ArtifactSigner.sign_staged_pe(staging_dir, effective_sign)
        return []

    @staticmethod
    def _resolve_universal_sign(spec: PackConfig) -> SignConfig:
        if spec.sign != SignConfig():
            return spec.sign
        slice_signs = [spec.effective_sign(TargetSpec.resolve(triple)) for triple in UNIVERSAL_DARWIN_SLICES]
        if all(item == slice_signs[0] for item in slice_signs):
            return slice_signs[0]
        msg = (
            "Conflicting per-target [tool.vacpack.targets.<name>.sign] settings for a macOS universal build. "
            "Set a shared [tool.vacpack.sign] table, or build and sign each architecture separately and run "
            "'vacpack combine'."
        )
        raise VacpackError(msg)

    @staticmethod
    def _verify_only_result(spec: PackConfig, target: TargetSpec, warnings: tuple[str, ...]) -> PackResult:
        return PackResult(
            name=spec.name,
            target=target,
            directory_path=None,
            archive_path=None,
            archive_sha256=None,
            output_path=None,
            output_sha256=None,
            signature_path=None,
            signed=False,
            warnings=warnings,
        )

    def _run_plugins_stage(self, ctx: PackContext, method_name: str) -> None:
        for plugin in self._plugins:
            if method_name == "before_stage":
                plugin.before_stage(ctx)
            else:
                plugin.after_stage(ctx)

    def _run_single(self, spec: PackConfig, target: TargetSpec, opts: _SingleRunOptions) -> _SingleRunOutcome:
        effective_wheel_platform, effective_max_glibc = spec.effective_target_settings(target)
        effective_min_macos = spec.effective_min_macos(target)
        effective_sign = opts.sign_override if opts.sign_override is not None else spec.effective_sign(target)
        _, launcher_cache, python_cache, runtime_cache = self._resolve_cache_dirs(spec)
        bundler = OnefileBundler(
            target, launcher_path=spec.custom_launcher, offline=spec.offline, launcher_cache_dir=launcher_cache
        )
        owns_work_dir = opts.work_dir is None
        work_dir = (
            opts.work_dir if opts.work_dir is not None else Path(tempfile.mkdtemp(prefix=f"vacpack-{spec.name}-"))
        )
        try:
            staging_dir = self._prepare_staging_dir(spec, target, work_dir, effective_sign)
            if self._resolve_output_target(spec, target) is not None:
                resolved_launcher = bundler.resolve_launcher()
                bundler = OnefileBundler(
                    target, launcher_path=resolved_launcher, offline=spec.offline, launcher_cache_dir=launcher_cache
                )

            ctx = PackContext(
                config=spec,
                target=target,
                work_dir=work_dir,
                staging_dir=staging_dir,
                path_prepend=list(spec.path_prepend),
                extra_env=dict(spec.extra_env),
            )
            self._run_plugins_stage(ctx, "before_stage")
            staged_python_root = self._stage_bundle(ctx, effective_wheel_platform, python_cache, runtime_cache)
            if spec.bundle_dir is None and not any(ctx.staging_dir.iterdir()):
                msg = (
                    "No staged runtime directory found. Provide bundle_dir, a base Python distribution, "
                    "or a plugin that populates ctx.staging_dir."
                )
                raise VacpackError(msg)

            self._run_plugins_stage(ctx, "after_stage")
            if staged_python_root is not None and spec.python.size == "minimal":
                DistributionStager.prune_unused_libpython(ctx.staging_dir, staged_python_root, target)
            self._compile_staged_bytecode(ctx)
            entry_warnings = self._validate_staged_entrypoint(ctx)
            jit_runtimes = (
                self._detect_jit_runtimes(spec, ctx.staging_dir, ctx.site_packages)
                if target.os_name == "darwin"
                else ()
            )
            if spec.verify_compat:
                CompatibilityChecker.verify_staged(
                    ctx.staging_dir, target, max_glibc=effective_max_glibc, min_macos_version=effective_min_macos
                )
            if spec.verify_only:
                warnings = self._collect_warnings(
                    spec, target, None, entry_warnings, jit_runtimes=jit_runtimes, sign_override=effective_sign
                )
                return _SingleRunOutcome(
                    result=self._verify_only_result(spec, target, warnings), extra_notarize_paths=()
                )

            extra_notarize = tuple(self._sign_inner_binaries(ctx.staging_dir, target, effective_sign))
            if staged_python_root is not None and (spec.archive is not None or spec.directory is not None):
                self._write_relocatable_shim(ctx)
            emit_opts = _EmitOptions(
                effective_sign=effective_sign,
                extra_warnings=tuple(entry_warnings),
                extra_notarize_paths=extra_notarize,
                jit_runtimes=jit_runtimes,
                skip_outer_sign=opts.skip_outer_sign,
            )
            result = self._emit_outputs(ctx, bundler, emit_opts)
            if not opts.skip_after_pack:
                for plugin in self._plugins:
                    plugin.after_pack(ctx, result)
            return _SingleRunOutcome(result=result, extra_notarize_paths=extra_notarize)
        finally:
            if owns_work_dir and work_dir.exists():
                shutil.rmtree(work_dir)

    def _run_universal_darwin(self, spec: PackConfig) -> PackResult:
        if spec.archive is not None:
            msg = (
                "macOS universal target does not support --archive; "
                "build macos-arm64 and macos-x64 archives separately."
            )
            raise VacpackError(msg)
        if spec.directory is not None:
            msg = (
                "macOS universal target does not support --directory; "
                "build macos-arm64 and macos-x64 directories separately."
            )
            raise VacpackError(msg)
        if spec.custom_launcher is not None:
            msg = (
                "macOS universal target does not support --custom-launcher; "
                "build each architecture separately and combine them with 'vacpack combine'."
            )
            raise VacpackError(msg)

        outer_sign = self._resolve_universal_sign(spec)
        universal_target = TargetSpec.universal_darwin()
        output_target = self._resolve_output_target(spec, universal_target)
        work_dir = Path(tempfile.mkdtemp(prefix=f"vacpack-{spec.name}-universal-"))
        try:
            slice_outputs: list[Path] = []
            all_warnings: list[str] = []
            combined_notarize: list[tuple[Path, str]] = []
            for triple in UNIVERSAL_DARWIN_SLICES:
                slice_target = TargetSpec.resolve(triple)
                slice_work = work_dir / slice_target.arch
                slice_work.mkdir(parents=True, exist_ok=True)
                slice_output = (work_dir / "slices" / f"{spec.name}-{triple}") if output_target is not None else None
                slice_spec = spec.with_overrides(target=slice_target, output=slice_output)
                opts = _SingleRunOptions(
                    work_dir=slice_work, skip_outer_sign=True, skip_after_pack=True, sign_override=outer_sign
                )
                outcome = self._run_single(slice_spec, slice_target, opts)
                all_warnings.extend(outcome.result.warnings)
                combined_notarize.extend(
                    (src, f"{slice_target.arch}/{rel}") for src, rel in outcome.extra_notarize_paths
                )
                if outcome.result.output_path is not None:
                    slice_outputs.append(outcome.result.output_path)

            dedup_warnings = tuple(dict.fromkeys(all_warnings))
            if output_target is None:
                return PackResult(
                    name=spec.name,
                    target=universal_target,
                    directory_path=None,
                    archive_path=None,
                    archive_sha256=None,
                    output_path=None,
                    output_sha256=None,
                    signature_path=None,
                    signed=False,
                    warnings=dedup_warnings,
                )

            combined_path = MachOBinary.create_fat_binary(slice_outputs, output_target)
            sig_report = ArtifactSigner.sign(
                combined_path, universal_target, outer_sign, extra_notarize_paths=combined_notarize
            )
            output_sha256 = OnefileBundler.sha256_bytes(combined_path).hex()
            combined_path.with_name(f"{combined_path.name}.sha256").write_text(
                f"{output_sha256}  {combined_path.name}\n", encoding="utf-8"
            )
            result = PackResult(
                name=spec.name,
                target=universal_target,
                directory_path=None,
                archive_path=None,
                archive_sha256=None,
                output_path=combined_path,
                output_sha256=output_sha256,
                signature_path=sig_report.signature_path,
                signed=sig_report.signed,
                warnings=dedup_warnings,
            )
            universal_ctx = PackContext(
                config=spec,
                target=universal_target,
                work_dir=work_dir,
                staging_dir=work_dir,
                path_prepend=list(spec.path_prepend),
                extra_env=dict(spec.extra_env),
            )
            for plugin in self._plugins:
                plugin.after_pack(universal_ctx, result)
            return result
        finally:
            if work_dir.exists():
                shutil.rmtree(work_dir)

    def run(self) -> PackResult:
        """Execute the configured packaging pipeline and return a ``PackResult``."""
        spec = self._configure_spec()
        if TargetSpec.is_universal_darwin(spec.target):
            return self._run_universal_darwin(spec)
        target = spec.target if isinstance(spec.target, TargetSpec) else TargetSpec.resolve(spec.target)
        return self._run_single(
            spec,
            target,
            _SingleRunOptions(work_dir=None, skip_outer_sign=False, skip_after_pack=False, sign_override=None),
        ).result


def pack(config: PackConfig, *, plugins: Optional[Sequence[VacpackPlugin]] = None) -> PackResult:
    """Run ``Packer(config, plugins=plugins).run()`` and return the resulting ``PackResult``."""
    return Packer(config, plugins=plugins).run()


def download(config: PackConfig, *, plugins: Optional[Sequence[VacpackPlugin]] = None) -> DownloadResult:
    """Run ``Packer(config, plugins=plugins).download()`` and return the resulting ``DownloadResult``."""
    return Packer(config, plugins=plugins).download()
