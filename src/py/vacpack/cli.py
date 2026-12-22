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
from typing import Any, Final, Optional, TextIO, cast

from vacpack.bundler import OnefileBundler
from vacpack.config import (
    AssetConfig,
    BytecodeMode,
    CompressionMode,
    PackConfig,
    PackResult,
    PruneMode,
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
from vacpack.targets import TARGET_SPECS, TargetSpec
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
        outputs.add_argument(
            "--archive", type=Path, default=None, help="Output relocatable .tar.gz or .tar.zst archive path."
        )
        outputs.add_argument("--directory", type=Path, default=None, help="Output unpacked runtime directory path.")
        outputs.add_argument(
            "--compression",
            choices=("gzip", "zstd"),
            default=None,
            help="Archive compression format (default: gzip, or zstd for .tar.zst and .tzst archives).",
        )
        outputs.add_argument(
            "--compression-level",
            type=int,
            metavar="LEVEL",
            default=None,
            help="Archive compression level (1-9 for gzip, 1-19 for zstd).",
        )
        outputs.add_argument(
            "--prune-python",
            choices=("none", "standard", "minimal"),
            default=None,
            help="Trim unused files from staged CPython builds (default: standard).",
        )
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

    @staticmethod
    def _configure_launcher_parser(launcher_cmd: argparse.ArgumentParser) -> None:
        launcher_cmd.add_argument("action", choices=("status", "fetch"))
        launcher_cmd.add_argument(
            "--target",
            action="append",
            default=[],
            help="Target OS/arch alias or triple to fetch (repeatable; defaults to active host).",
        )
        launcher_cmd.add_argument(
            "--all", dest="fetch_all", action="store_true", help="Fetch all 6 supported native launchers."
        )
        launcher_cmd.add_argument(
            "--cache-dir", type=Path, default=None, help="Override the launcher download cache directory."
        )
        launcher_cmd.add_argument(
            "--offline", action="store_true", help="Verify bundled or cached launchers without downloading."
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
            "--extract-archive",
            type=Path,
            default=None,
            help="Write the embedded .tar.gz or .tar.zst archive to this path.",
        )
        verify_cmd.add_argument(
            "--check-signature", action="store_true", help="Also verify the native or detached signature."
        )
        verify_cmd.add_argument(
            "--key",
            default=None,
            help="Public key path or URI for detached cosign .sig verification (requires --check-signature).",
        )
        verify_cmd.add_argument(
            "--certificate-identity",
            default=None,
            help="Expected certificate identity for keyless cosign checks (requires --check-signature).",
        )
        verify_cmd.add_argument(
            "--certificate-oidc-issuer",
            default=None,
            help="Expected OIDC issuer for keyless cosign verification (requires --check-signature).",
        )
        verify_cmd.add_argument(
            "--json", dest="as_json", action="store_true", help="Emit machine-readable JSON output."
        )

        cls._configure_sign_parser(sub.add_parser("sign", help="Sign a standalone executable or release artifact."))
        cls._configure_runtime_parser(sub.add_parser("runtime", help="Inspect or prune extracted runtime caches."))
        cls._configure_launcher_parser(
            sub.add_parser("launcher", help="Inspect or pre-fetch pinned native launcher binaries.")
        )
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
        raw = TomlReader.load(pyproject)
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

    @staticmethod
    def _has_explicit_compression(config_path: Path) -> bool:
        resolved = config_path.resolve()
        toml_path = resolved / "pyproject.toml" if resolved.is_dir() else resolved
        if not toml_path.is_file():
            return False
        raw = TomlReader.load(toml_path)
        tool_table = raw.get("tool")
        vacpack_table = tool_table.get("vacpack") if isinstance(tool_table, Mapping) else None
        return isinstance(vacpack_table, Mapping) and vacpack_table.get("compression") is not None

    @classmethod
    def _resolve_base_and_project(cls, args: argparse.Namespace) -> tuple[Optional[PackConfig], Optional[Path], bool]:
        if args.config is not None:
            return PackConfig.from_pyproject(args.config), args.project, cls._has_explicit_compression(args.config)
        if args.project is not None:
            _proj_table, has_vacpack = cls._read_project_toml(args.project)
            if has_vacpack:
                return (
                    PackConfig.from_pyproject(args.project),
                    args.project,
                    cls._has_explicit_compression(args.project),
                )
            return None, args.project, False
        has_any_input = bool(
            args.package or args.wheel or args.requirements or args.bundle_dir or args.python_build or args.python_url
        )
        if not has_any_input and (Path.cwd() / "pyproject.toml").is_file():
            _proj_table, has_vacpack = cls._read_project_toml(Path.cwd())
            if has_vacpack:
                return PackConfig.from_pyproject(Path.cwd()), None, cls._has_explicit_compression(Path.cwd())
            return None, Path.cwd(), False
        return None, None, False

    @staticmethod
    def _resolve_entrypoints(
        args: argparse.Namespace,
        base_spec: Optional[PackConfig],
        project_table: Mapping[str, Any],
        packages: Sequence[str],
        name: str,
    ) -> tuple[str, str, str, str]:
        if any(val is not None for val in (args.entry_point, args.module, args.script, args.exec_command)):
            entry_point = args.entry_point or ""
            module = args.module or ""
            script = args.script or ""
            command = args.exec_command or ""
        else:
            entry_point = base_spec.entry_point if base_spec else ""
            module = base_spec.module if base_spec else ""
            script = base_spec.script if base_spec else ""
            command = base_spec.command if base_spec else ""

        if not entry_point and not module and not script and not command:
            if project_table and name:
                entry_point = PackConfig.infer_project_entry_point(project_table, name)
            if not entry_point and packages and name:
                module = name.replace("-", "_")
        return entry_point, module, script, command

    @classmethod
    def _spec_from_pack_args(cls, args: argparse.Namespace) -> PackConfig:
        base_spec, auto_project, explicit_compression = cls._resolve_base_and_project(args)
        packages = tuple(args.package) if args.package else (base_spec.packages if base_spec else ())
        project_dir = auto_project if auto_project is not None else (base_spec.project if base_spec else None)
        if args.bundle_dir is not None and args.project is None:
            project_dir = None
        project_table, _ = cls._read_project_toml(project_dir)

        name = args.name or (base_spec.name if base_spec else "") or cls._infer_name(packages, project_table)
        if base_spec is None and not name:
            msg = "Missing --name (or provide --project / --package / --config pyproject.toml)"
            raise VacpackError(msg)
        base = base_spec if base_spec is not None else PackConfig(name=name)
        entry_point, module, script, command = cls._resolve_entrypoints(args, base_spec, project_table, packages, name)

        prune = cast("PruneMode", args.prune_python if args.prune_python is not None else base.python.prune)
        py_spec = PythonConfig(
            version=args.python_version or base.python.version,
            path=args.python_build if args.python_build is not None else base.python.path,
            url=args.python_url if args.python_url is not None else base.python.url,
            sha256=args.python_sha256 if args.python_sha256 is not None else base.python.sha256,
            cache_dir=base.python.cache_dir,
            refresh=base.python.refresh,
            prune=prune,
        )
        merged_runtimes = cls._parse_runtimes(args.runtime, args.runtime_path) or base.runtimes
        merged_assets = cls._parse_assets(args.assets_cmd, args.assets_mount, base.assets)
        max_glibc = parse_glibc_version(args.max_glibc) if args.max_glibc else base.max_glibc
        bytecode = cast(
            "BytecodeMode", args.compile_bytecode if args.compile_bytecode is not None else base.compile_bytecode
        )
        compression = cls._resolve_compression_arg(args, base, explicit_compression=explicit_compression)
        compression_level = args.compression_level if args.compression_level is not None else base.compression_level
        return base.with_overrides(
            name=name,
            entry_point=entry_point,
            module=module,
            script=script,
            command=command,
            target=args.target if args.target is not None else base.target,
            bundle_dir=args.bundle_dir if args.bundle_dir is not None else base.bundle_dir,
            project=project_dir,
            wheel=args.wheel if args.wheel is not None else base.wheel,
            requirements=args.requirements if args.requirements is not None else base.requirements,
            packages=packages,
            python=py_spec,
            assets=merged_assets,
            runtimes=merged_runtimes,
            directory=args.directory if args.directory is not None else base.directory,
            archive=args.archive if args.archive is not None else base.archive,
            output=args.output if args.output is not None else base.output,
            custom_launcher=args.custom_launcher if args.custom_launcher is not None else base.custom_launcher,
            env_prefix=args.env_prefix if args.env_prefix is not None else base.env_prefix,
            verify_compat=not args.skip_compat_check if args.skip_compat_check else base.verify_compat,
            tauri_sidecar=args.tauri_sidecar or base.tauri_sidecar,
            wheels_dir=tuple(args.wheels_dir) if args.wheels_dir else base.wheels_dir,
            offline=args.offline or base.offline,
            no_pypi=args.no_pypi or base.no_pypi,
            require_hashes=args.require_hashes or base.require_hashes,
            compile_bytecode=bytecode,
            compression=compression,
            compression_level=compression_level,
            wheel_platform=args.wheel_platform if args.wheel_platform is not None else base.wheel_platform,
            max_glibc=max_glibc,
        )

    @staticmethod
    def _use_color(stream: Optional[TextIO] = None) -> bool:
        target = sys.stdout if stream is None else stream
        return bool(target.isatty()) and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"

    @staticmethod
    def _emit_json(payload: object) -> None:
        print(json.dumps(payload, indent=2, default=str))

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

    @classmethod
    def _emit_warnings(cls, warnings: Sequence[str]) -> None:
        if not warnings:
            return
        use_color = cls._use_color(sys.stderr)
        for msg in warnings:
            if use_color:
                print(f"  {_ANSI_AMBER}{_ANSI_BOLD}⚠{_ANSI_RESET} {_ANSI_AMBER}{msg}{_ANSI_RESET}", file=sys.stderr)
            else:
                print(f"vacpack warning: {msg}", file=sys.stderr)

    @classmethod
    def _emit_pack_result(cls, result: PackResult) -> None:
        out_target = result.output_path or result.archive_path or result.directory_path
        out_display = cls._display_path(out_target)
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
        if out_target is not None and out_target.is_file():
            print(f"    {_ANSI_DIM}size    {_ANSI_RESET} {cls._format_size(out_target.stat().st_size)}")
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
            cls._emit_json(payload)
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
            if sig_report.verified:
                sig_color, sig_mark = _ANSI_EMERALD, "✓"
            elif sig_report.signed:
                sig_color, sig_mark = _ANSI_AMBER, "⚠"
            else:
                sig_color, sig_mark = _ANSI_AMBER, "✗"
            print(
                f"    {_ANSI_DIM}signed  {_ANSI_RESET} "
                f"{sig_color}{sig_mark} {sig_report.tool}{_ANSI_RESET} "
                f"{_ANSI_DIM}({sig_report.details}){_ANSI_RESET}"
            )

    @staticmethod
    def _resolve_compression_arg(
        args: argparse.Namespace, base: PackConfig, *, explicit_compression: bool
    ) -> CompressionMode:
        if args.compression is not None:
            return cast("CompressionMode", args.compression)
        if not explicit_compression and args.archive is not None:
            return "zstd" if args.archive.name.lower().endswith((".tar.zst", ".tzst")) else "gzip"
        return base.compression

    @classmethod
    def _run_launcher(cls, args: argparse.Namespace) -> int:
        cache_dir: Optional[Path] = args.cache_dir
        resolved_cache = (cache_dir if cache_dir is not None else OnefileBundler.default_launcher_cache_dir()).resolve()
        if args.action == "status":
            if args.target or args.fetch_all or args.offline:
                msg = "--target, --all, and --offline are only valid with 'vacpack launcher fetch'."
                raise VacpackError(msg)
            statuses = OnefileBundler.launcher_status(cache_dir=cache_dir)
            cls._emit_json({"cache_dir": str(resolved_cache), "launchers": [asdict(item) for item in statuses]})
            return 0

        if args.fetch_all and args.target:
            msg = "Pass either --all or --target, not both."
            raise VacpackError(msg)
        if args.fetch_all:
            raw_targets = list(TARGET_SPECS.values())
        elif args.target:
            raw_targets = [TargetSpec.resolve(item) for item in args.target]
        else:
            raw_targets = [TargetSpec.resolve()]
        by_filename: dict[str, TargetSpec] = {}
        for spec in raw_targets:
            by_filename.setdefault(spec.launcher_filename, spec)
        for filename in sorted(by_filename):
            OnefileBundler(by_filename[filename], offline=args.offline, launcher_cache_dir=cache_dir).resolve_launcher()
        selected = set(by_filename)
        statuses = [item for item in OnefileBundler.launcher_status(cache_dir=cache_dir) if item.filename in selected]
        cls._emit_json({"cache_dir": str(resolved_cache), "launchers": [asdict(item) for item in statuses]})
        return 0

    @classmethod
    def _run_verify(cls, args: argparse.Namespace) -> int:
        if not args.check_signature and (args.key or args.certificate_identity or args.certificate_oidc_issuer):
            msg = "--key, --certificate-identity, and --certificate-oidc-issuer require --check-signature."
            raise VacpackError(msg)
        info = (
            TrailerCodec.extract_archive(args.binary, args.extract_archive)
            if args.extract_archive is not None
            else TrailerCodec.verify(args.binary)
        )
        sig_report = (
            ArtifactSigner.verify(
                args.binary,
                key=args.key,
                certificate_identity=args.certificate_identity,
                certificate_oidc_issuer=args.certificate_oidc_issuer,
            )
            if args.check_signature
            else None
        )
        cls._emit_verify_result(args.binary, info, sig_report, as_json=args.as_json)
        return 1 if sig_report is not None and (not sig_report.signed or not sig_report.verified) else 0

    @classmethod
    def run(cls, argv: Optional[Sequence[str]] = None) -> int:
        """Parse CLI arguments, dispatch the subcommand, and return an exit status code."""
        args = cls.build_parser().parse_args(argv)
        try:
            if args.command == "pack":
                result = Packer(cls._spec_from_pack_args(args)).run()
                cls._emit_pack_result(result)
            elif args.command == "verify":
                return cls._run_verify(args)
            elif args.command == "sign":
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
                cls._emit_json(asdict(sig_report))
            elif args.command == "runtime":
                cache = RuntimeCache(args.name, env_prefix=args.env_prefix)
                report = cache.inspect() if args.action == "status" else cache.prune(dry_run=args.dry_run)
                cls._emit_json(asdict(report))
            elif args.command == "launcher":
                return cls._run_launcher(args)
        except VacpackError as exc:
            print(f"vacpack error: {exc}", file=sys.stderr)
            return 1
        return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the vacpack CLI and return an exit status code."""
    return CliApp.run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
