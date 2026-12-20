"""Command-line interface for vacpack."""

import argparse
import json
import os
import re
import shlex
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any, Final, Optional, cast

from vacpack.config import (
    AssetConfig,
    BytecodeMode,
    PackConfig,
    PackResult,
    PythonConfig,
    RuntimeConfig,
    SignConfig,
    SignMode,
    TomlReader,
    parse_glibc_version,
)
from vacpack.exceptions import VacpackError
from vacpack.packer import Packer
from vacpack.runtime_cache import RuntimeCache
from vacpack.signing import ArtifactSigner, SignatureReport
from vacpack.targets import TargetSpec
from vacpack.trailer import TrailerCodec, TrailerInfo

__all__ = ("CliApp", "main")

_ANSI_RESET: Final[str] = "\x1b[0m"
_ANSI_BOLD: Final[str] = "\x1b[1m"
_ANSI_DIM: Final[str] = "\x1b[2m"
_ANSI_INDIGO: Final[str] = "\x1b[38;2;129;140;248m"
_ANSI_EMERALD: Final[str] = "\x1b[38;2;52;211;153m"
_ANSI_AMBER: Final[str] = "\x1b[38;2;251;191;36m"
_BYTES_PER_UNIT: Final[float] = 1024.0
_SHA_PREVIEW_LEN: Final[int] = 16


class CliApp:
    """Argument parser and command dispatcher for the ``vacpack`` CLI."""

    __slots__ = ()

    @staticmethod
    def _configure_pack_parser(pack_cmd: argparse.ArgumentParser) -> None:
        inputs = pack_cmd.add_argument_group("Project & Inputs")
        inputs.add_argument("--config", type=Path, default=None, help="Path to pyproject.toml or project directory.")
        inputs.add_argument(
            "--project", type=Path, default=None, help="Local Python project directory to build and bundle."
        )
        inputs.add_argument(
            "--package", action="append", default=[], help="PyPI package specification to install via uv (repeatable)."
        )
        inputs.add_argument("--wheel", type=Path, default=None, help="Prebuilt .whl file to install into the bundle.")
        inputs.add_argument("--requirements", type=Path, default=None, help="Requirements file to install via uv.")
        inputs.add_argument("--name", default=None, help="Application name (defaults to project or package name).")
        inputs.add_argument(
            "--entry-point",
            default=None,
            help="Callable entry point in module:func form (auto-inferred from [project.scripts]).",
        )
        inputs.add_argument("--module", default=None, help="Python module executed via python -m at startup.")
        inputs.add_argument("--script", default=None, help="Relative Python script inside the bundle to run.")
        inputs.add_argument(
            "--command",
            dest="exec_command",
            metavar="COMMAND",
            default=None,
            help="Relative executable inside the bundle to run directly.",
        )

        outputs = pack_cmd.add_argument_group("Target & Outputs")
        outputs.add_argument("--target", default=None, help="Target OS/arch alias or triple (defaults to active host).")
        outputs.add_argument(
            "--python", dest="python_version", default=None, help="Bundled CPython version (for example 3.13 or 3.14t)."
        )
        outputs.add_argument("--output", type=Path, default=None, help="Output standalone executable path.")
        outputs.add_argument("--archive", type=Path, default=None, help="Output relocatable .tar.gz archive path.")
        outputs.add_argument("--directory", type=Path, default=None, help="Output unpacked runtime directory path.")
        outputs.add_argument(
            "--tauri-sidecar", action="store_true", help="Format default output filename as a Tauri externalBin."
        )

        offline = pack_cmd.add_argument_group("Offline & Verification")
        offline.add_argument(
            "--offline", action="store_true", help="Disable network downloads and pass --offline to uv."
        )
        offline.add_argument(
            "--wheels-dir",
            dest="wheels_dir",
            metavar="DIR",
            action="append",
            type=Path,
            default=[],
            help="Local directory of .whl files (repeatable; auto-disables PyPI when paired with --offline).",
        )
        offline.add_argument(
            "--no-pypi", action="store_true", help="Ignore PyPI and resolve wheels only from --wheels-dir."
        )
        offline.add_argument(
            "--require-hashes", action="store_true", help="Require SHA-256 hashes for --requirements installs."
        )

        extras = pack_cmd.add_argument_group("Assets & Companion Runtimes")
        extras.add_argument(
            "--assets-cmd", action="append", default=[], help="Frontend asset build command (repeatable)."
        )
        extras.add_argument(
            "--assets-mount", action="append", default=[], help="Static asset mount in SRC:DEST form (repeatable)."
        )
        extras.add_argument(
            "--runtime", action="append", default=[], help="Companion runtime to bundle (for example bun or node)."
        )
        extras.add_argument(
            "--runtime-path",
            action="append",
            default=[],
            help="Local companion runtime in NAME=PATH form (repeatable).",
        )

        advanced = pack_cmd.add_argument_group("Advanced / Custom Provenance")
        advanced.add_argument(
            "--python-build", type=Path, default=None, help="Local custom Python build directory or archive."
        )
        advanced.add_argument("--python-url", default=None, help="Custom HTTPS URL for a Python build archive.")
        advanced.add_argument(
            "--python-sha256", default=None, help="Expected SHA-256 for --python-build or --python-url."
        )
        advanced.add_argument(
            "--custom-launcher",
            type=Path,
            default=None,
            help="Advanced: override vacpack's built-in executable wrapper (only for source-verified builds).",
        )
        advanced.add_argument("--bundle-dir", type=Path, default=None, help="Pre-assembled runtime directory to seal.")
        advanced.add_argument("--wheel-platform", default=None, help="Override uv wheel platform tag.")
        advanced.add_argument("--max-glibc", default=None, help="Override Linux glibc ceiling (for example 2.34).")
        advanced.add_argument(
            "--compile-bytecode",
            choices=("none", "checked-hash", "unchecked-hash"),
            default=None,
            help="Optional .pyc precompilation mode.",
        )
        advanced.add_argument("--env-prefix", default=None, help="Prefix for runtime env vars like MYAPP_RUNTIME_HOME.")
        advanced.add_argument(
            "--skip-compat-check",
            action="store_true",
            help="Skip binary architecture and ABI compatibility checks (emits a warning).",
        )

    @staticmethod
    def _configure_sign_parser(sign_cmd: argparse.ArgumentParser) -> None:
        sign_cmd.add_argument("artifact", type=Path, help="Path to the executable or archive to sign.")
        sign_cmd.add_argument("--target", default=None, help="Target triple or alias (defaults to active host).")
        sign_cmd.add_argument("--mode", choices=("auto", "adhoc", "sign", "none"), default="sign", help="Signing mode.")
        sign_cmd.add_argument("--identity", default=None, help="Signing identity, certificate name, or key path.")
        sign_cmd.add_argument(
            "--tool", default=None, help="Explicit signing tool (codesign, signtool, osslsigncode, cosign, gpg)."
        )
        sign_cmd.add_argument("--entitlements", type=Path, default=None, help="macOS entitlements plist path.")
        sign_cmd.add_argument("--notarize", action="store_true", help="Submit macOS binary to xcrun notarytool.")
        sign_cmd.add_argument("--notary-profile", default=None, help="Keychain profile name for notarytool.")
        sign_cmd.add_argument("--timestamp-url", default=None, help="RFC 3161 timestamp server URL.")

    @staticmethod
    def _configure_runtime_parser(runtime_cmd: argparse.ArgumentParser) -> None:
        runtime_cmd.add_argument("action", choices=("status", "prune"))
        runtime_cmd.add_argument("--name", required=True, help="Application name owning the runtime cache.")
        runtime_cmd.add_argument("--env-prefix", default=None, help="Override the environment variable prefix.")
        runtime_cmd.add_argument(
            "--dry-run", action="store_true", help="Preview cache deletions without removing files."
        )

    @classmethod
    def build_parser(cls) -> argparse.ArgumentParser:
        """Construct the top-level ``vacpack`` argument parser."""
        parser = argparse.ArgumentParser(
            prog="vacpack", description="Build standalone Python executables and relocatable archives."
        )
        sub = parser.add_subparsers(dest="command", required=True)

        pack_cmd = sub.add_parser(
            "pack",
            help="Build a standalone executable, relocatable archive, or unpacked directory from a project or package.",
        )
        cls._configure_pack_parser(pack_cmd)

        verify_cmd = sub.add_parser(
            "verify", help="Verify a standalone executable's integrity and metadata, or extract its archive."
        )
        verify_cmd.add_argument("binary", type=Path, help="Path to the standalone executable.")
        verify_cmd.add_argument(
            "--extract-archive", type=Path, default=None, help="Write the embedded .tar.gz archive to this path."
        )
        verify_cmd.add_argument(
            "--check-signature", action="store_true", help="Also verify the native or detached signature."
        )
        verify_cmd.add_argument(
            "--json", dest="as_json", action="store_true", help="Emit machine-readable JSON output."
        )

        cls._configure_sign_parser(sub.add_parser("sign", help="Sign a standalone executable or release artifact."))
        cls._configure_runtime_parser(sub.add_parser("runtime", help="Inspect or prune extracted runtime caches."))
        return parser

    @staticmethod
    def _parse_runtimes(names: list[str], paths: list[str]) -> tuple[RuntimeConfig, ...]:
        specs: dict[str, RuntimeConfig] = {}
        for name in names:
            specs[name] = RuntimeConfig(name=name)
        for item in paths:
            if "=" not in item:
                msg = f"Invalid --runtime-path value {item!r} (expected NAME=PATH)"
                raise VacpackError(msg)
            rt_name, rt_path = item.split("=", 1)
            specs[rt_name.strip()] = RuntimeConfig(name=rt_name.strip(), path=Path(rt_path.strip()))
        return tuple(specs.values())

    @staticmethod
    def _parse_assets(cmds: list[str], mounts: list[str], base: Optional[AssetConfig]) -> Optional[AssetConfig]:
        if not cmds and not mounts:
            return base
        parsed_cmds = tuple(tuple(shlex.split(cmd)) for cmd in cmds)
        parsed_mounts: list[tuple[Path, str]] = []
        for entry in mounts:
            if ":" not in entry:
                msg = f"Invalid --assets-mount value {entry!r} (expected SRC:DEST)"
                raise VacpackError(msg)
            src_str, dst_str = entry.rsplit(":", 1)
            parsed_mounts.append((Path(src_str), dst_str))
        return AssetConfig(
            build_commands=(base.build_commands if base else ()) + parsed_cmds,
            cwd=base.cwd if base else None,
            mounts=(base.mounts if base else ()) + tuple(parsed_mounts),
            exclude_patterns=base.exclude_patterns if base else ("*.map", "hot", ".vite/hot"),
        )

    @staticmethod
    def _read_project_toml(project_dir: Optional[Path]) -> tuple[Mapping[str, Any], bool]:
        if project_dir is None:
            return {}, False
        pyproject = project_dir / "pyproject.toml"
        if not pyproject.is_file():
            return {}, False
        try:
            raw = TomlReader.load(pyproject)
        except VacpackError:
            return {}, False
        project_table = raw.get("project")
        tool_table = raw.get("tool")
        has_vacpack = isinstance(tool_table, Mapping) and isinstance(tool_table.get("vacpack"), Mapping)
        return (project_table if isinstance(project_table, Mapping) else {}), has_vacpack

    @staticmethod
    def _infer_name(packages: Sequence[str], project_table: Mapping[str, Any]) -> str:
        if packages:
            head = packages[0].strip()
            inferred = re.split(r"[<>=!~;@\[\s]", head, maxsplit=1)[0].strip()
            if inferred:
                return inferred
        if isinstance(project_table.get("name"), str):
            return str(project_table["name"]).strip()
        return ""

    @classmethod
    def _resolve_base_and_project(cls, args: argparse.Namespace) -> tuple[Optional[PackConfig], Optional[Path]]:
        if args.config is not None:
            return PackConfig.from_pyproject(args.config), args.project
        if args.project is not None:
            _proj_table, has_vacpack = cls._read_project_toml(args.project)
            if has_vacpack:
                return PackConfig.from_pyproject(args.project), args.project
            return None, args.project
        has_any_input = bool(
            args.package or args.wheel or args.requirements or args.bundle_dir or args.python_build or args.python_url
        )
        if not has_any_input and (Path.cwd() / "pyproject.toml").is_file():
            _proj_table, has_vacpack = cls._read_project_toml(Path.cwd())
            if has_vacpack:
                return PackConfig.from_pyproject(Path.cwd()), None
            return None, Path.cwd()
        return None, None

    @classmethod
    def _spec_from_pack_args(cls, args: argparse.Namespace) -> PackConfig:
        base_spec, auto_project = cls._resolve_base_and_project(args)
        packages = tuple(args.package) if args.package else (base_spec.packages if base_spec else ())
        project_dir = auto_project if auto_project is not None else (base_spec.project if base_spec else None)
        project_table, _ = cls._read_project_toml(project_dir)

        name = args.name or (base_spec.name if base_spec else "") or cls._infer_name(packages, project_table)
        entry_point = args.entry_point if args.entry_point is not None else (base_spec.entry_point if base_spec else "")
        module = args.module if args.module is not None else (base_spec.module if base_spec else "")
        script = args.script if args.script is not None else (base_spec.script if base_spec else "")
        command = args.exec_command if args.exec_command is not None else (base_spec.command if base_spec else "")

        if not entry_point and not module and not script and not command:
            if project_table and name:
                entry_point = PackConfig._infer_project_entry_point(project_table, name)  # noqa: SLF001
            if not entry_point and packages and name:
                module = name.replace("-", "_")

        base_py = base_spec.python if base_spec else PythonConfig()
        py_spec = PythonConfig(
            version=args.python_version or base_py.version,
            path=args.python_build if args.python_build is not None else base_py.path,
            url=args.python_url if args.python_url is not None else base_py.url,
            sha256=args.python_sha256 if args.python_sha256 is not None else base_py.sha256,
            cache_dir=base_py.cache_dir,
            refresh=base_py.refresh,
        )
        cli_runtimes = cls._parse_runtimes(args.runtime, args.runtime_path)
        merged_runtimes = cli_runtimes or (base_spec.runtimes if base_spec else ())
        merged_assets = cls._parse_assets(args.assets_cmd, args.assets_mount, base_spec.assets if base_spec else None)
        max_glibc = (
            parse_glibc_version(args.max_glibc) if args.max_glibc else (base_spec.max_glibc if base_spec else None)
        )
        bytecode = cast(
            "BytecodeMode",
            args.compile_bytecode
            if args.compile_bytecode is not None
            else (base_spec.compile_bytecode if base_spec else "none"),
        )
        if base_spec is not None:
            return base_spec.with_overrides(
                name=name,
                entry_point=entry_point,
                module=module,
                script=script,
                command=command,
                target=args.target if args.target is not None else base_spec.target,
                bundle_dir=args.bundle_dir if args.bundle_dir is not None else base_spec.bundle_dir,
                project=project_dir,
                wheel=args.wheel if args.wheel is not None else base_spec.wheel,
                requirements=args.requirements if args.requirements is not None else base_spec.requirements,
                packages=packages,
                python=py_spec,
                assets=merged_assets,
                runtimes=merged_runtimes,
                directory=args.directory if args.directory is not None else base_spec.directory,
                archive=args.archive if args.archive is not None else base_spec.archive,
                output=args.output if args.output is not None else base_spec.output,
                custom_launcher=args.custom_launcher if args.custom_launcher is not None else base_spec.custom_launcher,
                env_prefix=args.env_prefix if args.env_prefix is not None else base_spec.env_prefix,
                verify_compat=not args.skip_compat_check if args.skip_compat_check else base_spec.verify_compat,
                tauri_sidecar=args.tauri_sidecar or base_spec.tauri_sidecar,
                wheels_dir=tuple(args.wheels_dir) if args.wheels_dir else base_spec.wheels_dir,
                offline=args.offline or base_spec.offline,
                no_pypi=args.no_pypi or base_spec.no_pypi,
                require_hashes=args.require_hashes or base_spec.require_hashes,
                compile_bytecode=bytecode,
                wheel_platform=args.wheel_platform if args.wheel_platform is not None else base_spec.wheel_platform,
                max_glibc=max_glibc,
            )

        if not name:
            msg = "Missing --name (or provide --project / --package / --config pyproject.toml)"
            raise VacpackError(msg)
        return PackConfig(
            name=name,
            entry_point=entry_point,
            module=module,
            script=script,
            command=command,
            target=args.target,
            bundle_dir=args.bundle_dir,
            project=project_dir,
            wheel=args.wheel,
            requirements=args.requirements,
            packages=packages,
            python=py_spec,
            assets=merged_assets,
            runtimes=merged_runtimes,
            directory=args.directory,
            archive=args.archive,
            output=args.output,
            custom_launcher=args.custom_launcher,
            env_prefix=args.env_prefix or "",
            verify_compat=not args.skip_compat_check,
            tauri_sidecar=args.tauri_sidecar,
            wheels_dir=tuple(args.wheels_dir),
            offline=args.offline,
            no_pypi=args.no_pypi,
            require_hashes=args.require_hashes,
            compile_bytecode=bytecode,
            wheel_platform=args.wheel_platform,
            max_glibc=max_glibc,
        ).validated()

    @staticmethod
    def _use_color() -> bool:
        return bool(sys.stdout.isatty()) and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"

    @staticmethod
    def _display_path(path: Optional[Path]) -> str:
        if path is None:
            return ""
        try:
            rel = path.resolve().relative_to(Path.cwd().resolve())
        except ValueError:
            return str(path)
        return "." if not rel.parts else f"./{rel.as_posix()}"

    @staticmethod
    def _format_size(num_bytes: int) -> str:
        value = float(num_bytes)
        for unit in ("B", "KB", "MB"):
            if value < _BYTES_PER_UNIT:
                return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
            value /= _BYTES_PER_UNIT
        return f"{value:.1f} GB"

    @staticmethod
    def _file_size(path: Optional[Path]) -> Optional[int]:
        if path is None or not path.is_file():
            return None
        return path.stat().st_size

    @classmethod
    def _emit_warnings(cls, warnings: Sequence[str]) -> None:
        if not warnings:
            return
        use_color = cls._use_color()
        for msg in warnings:
            if use_color:
                print(f"  {_ANSI_AMBER}{_ANSI_BOLD}⚠{_ANSI_RESET} {_ANSI_AMBER}{msg}{_ANSI_RESET}", file=sys.stderr)
            else:
                print(f"vacpack warning: {msg}", file=sys.stderr)

    @classmethod
    def _emit_pack_result(cls, result: PackResult) -> None:
        out_target = result.output_path or result.archive_path or result.directory_path
        out_display = cls._display_path(out_target)
        size_bytes = cls._file_size(out_target)
        sig_label = "signed" if result.signed else "unsigned"
        if not cls._use_color():
            print(f"Packed {result.name} -> {out_display} ({result.target.target_triple}, {sig_label})")
            cls._emit_warnings(result.warnings)
            return

        print(
            f"  {_ANSI_EMERALD}{_ANSI_BOLD}✓{_ANSI_RESET} "
            f"{_ANSI_BOLD}Sealed {result.name}{_ANSI_RESET} "
            f"{_ANSI_INDIGO}→{_ANSI_RESET} "
            f"{_ANSI_BOLD}{out_display}{_ANSI_RESET}"
        )
        print(f"    {_ANSI_DIM}target  {_ANSI_RESET} {result.target.target_triple}")
        if size_bytes is not None:
            print(f"    {_ANSI_DIM}size    {_ANSI_RESET} {cls._format_size(size_bytes)}")
        digest = result.output_sha256 or result.archive_sha256
        if digest:
            print(f"    {_ANSI_DIM}sha256  {_ANSI_RESET} {digest[:_SHA_PREVIEW_LEN]}…")
        status_color = _ANSI_EMERALD if result.signed else _ANSI_AMBER
        print(f"    {_ANSI_DIM}status  {_ANSI_RESET} {status_color}{sig_label}{_ANSI_RESET}")
        cls._emit_warnings(result.warnings)

    @classmethod
    def _emit_verify_result(
        cls, binary: Path, info: TrailerInfo, sig_report: Optional[SignatureReport], *, as_json: bool
    ) -> None:
        if as_json or not cls._use_color():
            payload = asdict(info)
            if sig_report is not None:
                payload["signature"] = asdict(sig_report)
            print(json.dumps(payload, indent=2, default=str))
            return

        cfg = info.config
        if cfg.entry_point:
            entry_desc = cfg.entry_point
        elif cfg.python_module:
            entry_desc = f"-m {cfg.python_module}"
        elif cfg.python_script:
            entry_desc = cfg.python_script
        else:
            entry_desc = cfg.exec_relpath
        print(
            f"  {_ANSI_EMERALD}{_ANSI_BOLD}✓{_ANSI_RESET} {_ANSI_BOLD}Verified {cls._display_path(binary)}{_ANSI_RESET}"
        )
        print(
            f"    {_ANSI_DIM}app     {_ANSI_RESET} "
            f"{cfg.app_name} {_ANSI_DIM}({entry_desc} · Python {cfg.python_minor}){_ANSI_RESET}"
        )
        print(
            f"    {_ANSI_DIM}payload {_ANSI_RESET} "
            f"{cls._format_size(info.payload_size)} {_ANSI_DIM}· sha256 {info.sha256[:_SHA_PREVIEW_LEN]}…{_ANSI_RESET}"
        )
        if sig_report is not None:
            sig_color = _ANSI_EMERALD if sig_report.signed else _ANSI_AMBER
            sig_mark = "✓" if sig_report.signed else "✗"
            print(
                f"    {_ANSI_DIM}signed  {_ANSI_RESET} "
                f"{sig_color}{sig_mark} {sig_report.tool}{_ANSI_RESET} "
                f"{_ANSI_DIM}({sig_report.details}){_ANSI_RESET}"
            )

    @classmethod
    def run(cls, argv: Optional[Sequence[str]] = None) -> int:
        """Parse CLI arguments, dispatch the subcommand, and return an exit status code."""
        args = cls.build_parser().parse_args(argv)
        try:
            if args.command == "pack":
                result = Packer(cls._spec_from_pack_args(args)).run()
                cls._emit_pack_result(result)
                return 0
            if args.command == "verify":
                info = (
                    TrailerCodec.extract_archive(args.binary, args.extract_archive)
                    if args.extract_archive is not None
                    else TrailerCodec.verify(args.binary)
                )
                sig_report = ArtifactSigner.verify(args.binary) if args.check_signature else None
                cls._emit_verify_result(args.binary, info, sig_report, as_json=args.as_json)
                return 0
            if args.command == "sign":
                target = TargetSpec.resolve(args.target)
                sign_cfg = SignConfig(
                    mode=cast("SignMode", args.mode),
                    identity=args.identity,
                    tool=args.tool,
                    entitlements=args.entitlements,
                    notarize=args.notarize,
                    notary_profile=args.notary_profile,
                    timestamp_url=args.timestamp_url,
                )
                sig_report = ArtifactSigner.sign(args.artifact, target, sign_cfg)
                print(json.dumps(asdict(sig_report), indent=2, default=str))
                return 0
            if args.command == "runtime":
                cache = RuntimeCache(args.name, env_prefix=args.env_prefix)
                report = cache.inspect() if args.action == "status" else cache.prune(dry_run=args.dry_run)
                print(json.dumps(asdict(report), indent=2))
                return 0
        except VacpackError as exc:
            print(f"vacpack error: {exc}", file=sys.stderr)
            return 1
        return 0


def _build_parser() -> argparse.ArgumentParser:
    return CliApp.build_parser()


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the vacpack CLI and return an exit status code."""
    return CliApp.run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
