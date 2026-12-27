"""Command-line interface for vacpack."""

import argparse
import json
import os
import re
import shlex
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Final, Optional, TextIO, cast

from vacpack.__metadata__ import __version__
from vacpack.bundler import OnefileBundler
from vacpack.config import (
    AssetConfig,
    BuilderMode,
    BytecodeMode,
    CompressionMode,
    DownloadResult,
    InstallerMode,
    PackConfig,
    PackResult,
    PythonConfig,
    PythonSize,
    RuntimeConfig,
    SignConfig,
    SignMode,
    TargetOverride,
    TomlReader,
    _split_command_args,
    parse_glibc_version,
    parse_macos_version,
)
from vacpack.exceptions import VacpackError
from vacpack.macho import MachOBinary
from vacpack.packer import Packer
from vacpack.runtime_cache import RuntimeCache
from vacpack.signing import ArtifactSigner, SignatureReport
from vacpack.targets import TARGET_SPECS, UNIVERSAL_DARWIN_SLICES, TargetSpec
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
    def _add_input_args(cmd: argparse.ArgumentParser, *, include_entrypoints: bool) -> None:
        inputs = cmd.add_argument_group("Project & Inputs")
        inputs.add_argument("--config", type=Path, default=None, help="Path to pyproject.toml or project folder.")
        inputs.add_argument(
            "--project", type=Path, default=None, help="Local Python project folder to build and bundle."
        )
        inputs.add_argument(
            "--package",
            action="append",
            default=[],
            help="Package to install, like 'myapp' or 'myapp[extra]' (repeatable).",
        )
        inputs.add_argument("--wheel", type=Path, default=None, help="Prebuilt .whl file to install into the bundle.")
        inputs.add_argument("--requirements", type=Path, default=None, help="Requirements file to install.")
        inputs.add_argument(
            "--lockfile", type=Path, metavar="PATH", default=None, help="Use this lockfile instead of auto-detecting."
        )
        inputs.add_argument("--no-lock", action="store_true", help="Ignore lockfiles and resolve from pyproject.toml.")
        inputs.add_argument(
            "--extra", action="append", metavar="NAME", default=[], help="Include an optional extra (repeatable)."
        )
        inputs.add_argument("--all-extras", action="store_true", help="Include all optional extras.")
        inputs.add_argument(
            "--group", action="append", metavar="NAME", default=[], help="Include a dependency group (repeatable)."
        )
        inputs.add_argument("--name", default=None, help="Application name (defaults to project or package name).")
        if not include_entrypoints:
            cmd.set_defaults(entry_point=None, module=None, script=None, exec_command=None)
            return
        inputs.add_argument(
            "--entry-point",
            default=None,
            help="Callable entry point in module:func form (read from project scripts when omitted).",
        )
        inputs.add_argument("--module", default=None, help="Python module run with python -m at startup.")
        inputs.add_argument("--script", default=None, help="Relative Python script inside the bundle to run.")
        inputs.add_argument(
            "--command",
            dest="exec_command",
            metavar="COMMAND",
            default=None,
            help="Relative executable inside the bundle to run directly.",
        )

    @staticmethod
    def _add_offline_args(cmd: argparse.ArgumentParser, *, include_verify_only: bool = False) -> None:
        offline = cmd.add_argument_group("Offline & Verification")
        offline.add_argument(
            "--offline", action="store_true", help="Use only cached or local files without network access."
        )
        offline.add_argument(
            "--cache-dir",
            type=Path,
            metavar="DIR",
            default=None,
            help="Folder for all downloaded files (or set VACPACK_CACHE_DIR).",
        )
        offline.add_argument(
            "--wheels-dir",
            dest="wheels_dir",
            metavar="DIR",
            action="append",
            type=Path,
            default=[],
            help="Local folder of .whl files (repeatable; skips PyPI when paired with --offline).",
        )
        offline.add_argument(
            "--no-pypi", action="store_true", help="Skip PyPI and use --wheels-dir (plus the pip wheel cache for pip)."
        )
        offline.add_argument("--index-url", metavar="URL", default=None, help="Custom package index URL.")
        offline.add_argument(
            "--extra-index-url",
            action="append",
            metavar="URL",
            default=[],
            help="Extra package index URL (repeatable).",
        )
        offline.add_argument(
            "--require-hashes", action="store_true", help="Require SHA-256 hashes for installed dependencies."
        )
        if include_verify_only:
            offline.add_argument(
                "--verify-only",
                action="store_true",
                help="Stage, validate, and check compatibility without writing output files.",
            )

    @staticmethod
    def _add_advanced_args(cmd: argparse.ArgumentParser, *, include_pack_only: bool) -> None:
        advanced = cmd.add_argument_group("Advanced")
        advanced.add_argument(
            "--python-build", type=Path, default=None, help="Local custom Python build folder or archive."
        )
        advanced.add_argument("--python-url", default=None, help="Custom URL for a Python build archive.")
        advanced.add_argument(
            "--python-sha256", default=None, help="Expected SHA-256 for --python-build or --python-url."
        )
        advanced.add_argument(
            "--custom-launcher",
            type=Path,
            default=None,
            help="Use your own launcher binary instead of the built-in one.",
        )
        advanced.add_argument("--wheel-platform", default=None, help="Override the target wheel platform tag.")
        advanced.add_argument("--max-glibc", default=None, help="Maximum Linux glibc version, like 2.34.")
        advanced.add_argument(
            "--min-macos", metavar="VERSION", default=None, help="Minimum macOS version to target, like 15.0."
        )
        advanced.add_argument(
            "--installer",
            choices=("auto", "uv", "pip"),
            default=None,
            help="Choose which tool installs wheels (default: auto).",
        )
        advanced.add_argument(
            "--builder",
            choices=("auto", "uv", "pip", "pdm", "poetry", "hatch", "build"),
            default=None,
            help="Choose which tool builds your wheel (default: auto).",
        )
        if not include_pack_only:
            cmd.set_defaults(
                bundle_dir=None,
                compile_bytecode=None,
                env_prefix=None,
                sign_mode=None,
                skip_compat_check=False,
                verify_only=False,
            )
            return
        advanced.add_argument("--bundle-dir", type=Path, default=None, help="Pre-assembled runtime folder to pack.")
        advanced.add_argument(
            "--compile-bytecode",
            choices=("none", "checked-hash", "unchecked-hash"),
            default=None,
            help="Optional .pyc precompilation mode.",
        )
        advanced.add_argument("--env-prefix", default=None, help="Prefix for runtime env vars like MYAPP_RUNTIME_HOME.")
        advanced.add_argument(
            "--sign-mode",
            choices=("auto", "adhoc", "sign", "none"),
            default=None,
            help="Override the signing mode from pyproject.toml for this run.",
        )
        advanced.add_argument(
            "--skip-compat-check",
            action="store_true",
            help="Skip binary architecture and OS compatibility checks (prints a warning).",
        )

    @classmethod
    def _configure_pack_parser(cls, pack_cmd: argparse.ArgumentParser) -> None:
        cls._add_input_args(pack_cmd, include_entrypoints=True)

        outputs = pack_cmd.add_argument_group("Target & Outputs")
        outputs.add_argument(
            "--target",
            default=None,
            help="Target platform like linux-x64, macos-universal, or windows-x64 (defaults to this machine).",
        )
        outputs.add_argument(
            "--python", dest="python_version", default=None, help="Bundled Python version, like 3.13 or 3.14t."
        )
        outputs.add_argument("--output", type=Path, default=None, help="Output standalone executable path.")
        outputs.add_argument(
            "--archive", type=Path, default=None, help="Output relocatable .tar.gz or .tar.zst archive path."
        )
        outputs.add_argument("--directory", type=Path, default=None, help="Output unpacked runtime folder path.")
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
            "--python-size",
            choices=("full", "standard", "minimal"),
            default=None,
            help="How much of Python to keep (default: standard).",
        )
        outputs.add_argument(
            "--tauri-sidecar", action="store_true", help="Format default output filename as a Tauri externalBin."
        )

        cls._add_offline_args(pack_cmd, include_verify_only=True)

        extras = pack_cmd.add_argument_group("Assets & Companion Runtimes")
        extras.add_argument(
            "--assets-cmd", action="append", default=[], help="Frontend asset build command (repeatable)."
        )
        extras.add_argument(
            "--assets-mount", action="append", default=[], help="Static asset mount in SRC:DEST form (repeatable)."
        )
        extras.add_argument(
            "--runtime", action="append", default=[], help="Companion runtime to bundle, like bun or node."
        )
        extras.add_argument(
            "--runtime-path",
            action="append",
            default=[],
            help="Local companion runtime in NAME=PATH form (repeatable).",
        )

        cls._add_advanced_args(pack_cmd, include_pack_only=True)

    @classmethod
    def _configure_download_parser(cls, dl_cmd: argparse.ArgumentParser) -> None:
        targets = dl_cmd.add_argument_group("Target & Mode")
        targets.add_argument(
            "--target",
            action="append",
            default=[],
            help="Target platform like windows-x64 or macos-universal (repeatable; defaults to this machine).",
        )
        targets.add_argument(
            "--python", dest="python_version", default=None, help="Python version to download, like 3.13 or 3.14t."
        )
        targets.add_argument(
            "--launchers", action="store_true", help="Download only launchers without needing a project."
        )
        targets.add_argument(
            "--all", dest="fetch_all", action="store_true", help="Download all 6 launchers (use with --launchers)."
        )
        targets.add_argument(
            "--status", action="store_true", help="Print JSON showing bundled, cached, or missing launchers."
        )

        cls._add_input_args(dl_cmd, include_entrypoints=False)
        cls._add_offline_args(dl_cmd)

        runtimes = dl_cmd.add_argument_group("Companion Runtimes")
        runtimes.add_argument(
            "--runtime", action="append", default=[], help="Companion runtime to download, like bun or node."
        )
        runtimes.add_argument(
            "--runtime-path",
            action="append",
            default=[],
            help="Local companion runtime in NAME=PATH form (repeatable).",
        )

        cls._add_advanced_args(dl_cmd, include_pack_only=False)
        dl_cmd.set_defaults(
            output=None,
            archive=None,
            directory=None,
            compression=None,
            compression_level=None,
            python_size=None,
            tauri_sidecar=False,
            assets_cmd=(),
            assets_mount=(),
        )

    @staticmethod
    def _configure_sign_parser(sign_cmd: argparse.ArgumentParser) -> None:
        sign_cmd.add_argument("artifact", type=Path, help="Path to the executable or archive to sign.")
        sign_cmd.add_argument(
            "--target", default=None, help="Target platform (auto-detected from the file when omitted)."
        )
        sign_cmd.add_argument("--mode", choices=("auto", "adhoc", "sign", "none"), default="sign", help="Signing mode.")
        sign_cmd.add_argument(
            "--identity", default=None, help="Signing identity, certificate thumbprint, .pfx path, or key path."
        )
        sign_cmd.add_argument(
            "--tool", default=None, help="Explicit signing tool (codesign, signtool, osslsigncode, cosign, gpg)."
        )
        sign_cmd.add_argument(
            "--sign-command",
            dest="sign_command",
            metavar="CMD",
            default=None,
            help="Custom signing command containing {file}.",
        )
        sign_cmd.add_argument("--entitlements", type=Path, default=None, help="macOS entitlements plist path.")
        sign_cmd.add_argument("--notarize", action="store_true", help="Submit macOS binary to xcrun notarytool.")
        sign_cmd.add_argument("--notary-profile", default=None, help="Keychain profile name for notarytool.")
        sign_cmd.add_argument(
            "--notary-keychain",
            type=Path,
            metavar="PATH",
            default=None,
            help="Optional macOS keychain path holding the notary profile.",
        )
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
            help="Build a standalone executable, relocatable archive, or unpacked folder from a project or package.",
        )
        cls._configure_pack_parser(pack_cmd)

        dl_cmd = sub.add_parser("download", help="Download launchers, Python, runtimes, and wheels for offline builds.")
        cls._configure_download_parser(dl_cmd)

        verify_cmd = sub.add_parser(
            "verify", help="Verify a standalone executable's integrity and metadata, or extract its archive."
        )
        verify_cmd.add_argument("binary", type=Path, help="Path to the standalone executable.")
        verify_cmd.add_argument(
            "--arch",
            default=None,
            help="Architecture to inspect or extract from a universal macOS executable (arm64 or x86_64).",
        )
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

        combine_cmd = sub.add_parser(
            "combine", help="Combine prebuilt thin macOS executables into one universal executable."
        )
        combine_cmd.add_argument("inputs", nargs="+", type=Path, help="Thin macOS executables to combine.")
        combine_cmd.add_argument("-o", "--output", type=Path, required=True, help="Output universal executable path.")
        combine_cmd.add_argument(
            "--no-verify", action="store_true", help="Skip verifying each input trailer before combining."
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
    def _parse_assets(cmds: Sequence[str], mounts: Sequence[str], base: Optional[AssetConfig]) -> Optional[AssetConfig]:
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
        tool_table = raw.get("tool")
        has_vacpack = isinstance(tool_table, Mapping) and isinstance(tool_table.get("vacpack"), Mapping)
        return PackConfig.extract_project_table(raw), has_vacpack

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
    def _load_pyproject(config_path: Path, *, for_download: bool) -> tuple[PackConfig, bool]:
        resolved = config_path.resolve()
        toml_path = resolved / "pyproject.toml" if resolved.is_dir() else resolved
        if not toml_path.is_file():
            return PackConfig.from_pyproject(config_path), False
        raw = TomlReader.load(toml_path)
        tool_table = raw.get("tool")
        vacpack_table = tool_table.get("vacpack") if isinstance(tool_table, Mapping) else None
        explicit_compression = isinstance(vacpack_table, Mapping) and vacpack_table.get("compression") is not None
        if not for_download or (vacpack_table is not None and not isinstance(vacpack_table, Mapping)):
            return PackConfig.from_pyproject(config_path), explicit_compression
        table: Mapping[str, Any] = vacpack_table if isinstance(vacpack_table, Mapping) else {}
        project_table = PackConfig.extract_project_table(raw)
        overrides: dict[str, object] = {}
        name = str(table.get("name") or project_table.get("name") or "").strip()
        if not name:
            name = "download"
            overrides["name"] = name
        has_ep = any(table.get(key) for key in ("entry_point", "module", "script", "command"))
        if not has_ep and not PackConfig.infer_project_entry_point(project_table, name):
            overrides["module"] = "download"
        return PackConfig.from_pyproject(config_path, overrides=overrides or None), explicit_compression

    @classmethod
    def _resolve_base_and_project(
        cls, args: argparse.Namespace, *, for_download: bool = False
    ) -> tuple[Optional[PackConfig], Optional[Path], bool]:
        if args.config is not None:
            cfg, explicit = cls._load_pyproject(args.config, for_download=for_download)
            return cfg, args.project, explicit
        if args.project is not None:
            _proj_table, has_vacpack = cls._read_project_toml(args.project)
            if has_vacpack:
                cfg, explicit = cls._load_pyproject(args.project, for_download=for_download)
                return cfg, args.project, explicit
            return None, args.project, False
        has_cli_entrypoint = any(
            val is not None for val in (args.entry_point, args.module, args.script, args.exec_command)
        )
        has_cli_identity = bool(args.name and (has_cli_entrypoint or for_download))
        has_any_input = bool(
            args.package
            or args.wheel
            or args.requirements
            or args.bundle_dir
            or ((args.lockfile or args.python_build or args.python_url) and has_cli_identity)
        )
        if not has_any_input and (Path.cwd() / "pyproject.toml").is_file():
            _proj_table, has_vacpack = cls._read_project_toml(Path.cwd())
            if has_vacpack:
                cfg, explicit = cls._load_pyproject(Path.cwd(), for_download=for_download)
                return cfg, None, explicit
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

    @staticmethod
    def _resolve_extras_and_overrides(
        args: argparse.Namespace, base: PackConfig, *, clear_for_bundle: bool
    ) -> tuple[tuple[str, ...], bool, tuple[str, ...], tuple[tuple[str, TargetOverride], ...]]:
        overrides = base.target_overrides
        if args.extra and args.all_extras:
            msg = "extras cannot be combined with all_extras"
            raise VacpackError(msg)
        if args.extra or args.all_extras:
            extras: tuple[str, ...] = tuple(args.extra)
            all_extras = bool(args.all_extras)
            overrides = tuple((k, replace(ov, extras=None)) for k, ov in overrides)
        elif clear_for_bundle:
            extras = ()
            all_extras = False
        else:
            extras = base.extras
            all_extras = base.all_extras
        groups = tuple(args.group) if args.group else (() if clear_for_bundle else base.groups)
        return extras, all_extras, groups, overrides

    @staticmethod
    def _apply_sign_mode(
        sign_mode: Optional[str], base_sign: SignConfig, overrides: tuple[tuple[str, TargetOverride], ...]
    ) -> tuple[SignConfig, tuple[tuple[str, TargetOverride], ...]]:
        if sign_mode is None:
            return base_sign, overrides
        mode = cast("SignMode", sign_mode)
        drop_notarize = mode in {"adhoc", "none"}
        updated_sign = replace(base_sign, mode=mode, notarize=(False if drop_notarize else base_sign.notarize))
        updated_overrides = tuple(
            (
                key,
                replace(ov, sign=replace(ov.sign, mode=mode, notarize=(False if drop_notarize else ov.sign.notarize)))
                if ov.sign is not None
                else ov,
            )
            for key, ov in overrides
        )
        return updated_sign, updated_overrides

    @classmethod
    def _spec_from_pack_args(cls, args: argparse.Namespace, *, for_download: bool = False) -> PackConfig:
        base_spec, auto_project, explicit_compression = cls._resolve_base_and_project(args, for_download=for_download)
        bundle_arg: Optional[Path] = args.bundle_dir
        clear_for_bundle = bundle_arg is not None and args.project is None
        base_packages = () if clear_for_bundle or base_spec is None else base_spec.packages
        packages = tuple(args.package) if args.package else base_packages
        project_dir = auto_project if auto_project is not None else (base_spec.project if base_spec else None)
        if clear_for_bundle:
            project_dir = None
        project_table, _ = cls._read_project_toml(project_dir)

        name = args.name or (base_spec.name if base_spec else "") or cls._infer_name(packages, project_table)
        if base_spec is None and not name:
            if for_download:
                name = "download"
            else:
                msg = "Missing --name (or provide --project / --package / --config pyproject.toml)"
                raise VacpackError(msg)
        base = base_spec if base_spec is not None else PackConfig(name=name)
        entry_point, module, script, command = cls._resolve_entrypoints(args, base_spec, project_table, packages, name)
        if for_download and not (entry_point or module or script or command):
            module = "download"

        default_py = (
            (PythonConfig.read_version_file(project_dir) or base.python.version)
            if base_spec is None
            else base.python.version
        )
        py_size = cast("PythonSize", args.python_size if args.python_size is not None else base.python.size)
        py_spec = PythonConfig(
            version=args.python_version or default_py,
            path=args.python_build
            if args.python_build is not None
            else (None if clear_for_bundle else base.python.path),
            url=args.python_url if args.python_url is not None else (None if clear_for_bundle else base.python.url),
            sha256=args.python_sha256 if args.python_sha256 is not None else base.python.sha256,
            cache_dir=None if args.cache_dir is not None else base.python.cache_dir,
            refresh=base.python.refresh,
            size=py_size,
        )
        extras, all_extras, groups, overrides = cls._resolve_extras_and_overrides(
            args, base, clear_for_bundle=clear_for_bundle
        )
        if args.min_macos:
            overrides = tuple((k, replace(ov, min_macos_version=None)) for k, ov in overrides)
        sign_cfg, overrides = cls._apply_sign_mode(args.sign_mode, base.sign, overrides)
        if args.lockfile is not None:
            lockfile: Optional[Path] = args.lockfile
        elif args.no_lock or clear_for_bundle:
            lockfile = None
        else:
            lockfile = base.lockfile
        no_lock = args.no_lock or (base.no_lock and args.lockfile is None)
        merged_runtimes = cls._parse_runtimes(args.runtime, args.runtime_path) or base.runtimes
        merged_assets = cls._parse_assets(args.assets_cmd, args.assets_mount, base.assets)
        raw_target = None if for_download else args.target
        return base.with_overrides(
            name=name,
            entry_point=entry_point,
            module=module,
            script=script,
            command=command,
            target=raw_target if raw_target is not None else base.target,
            bundle_dir=bundle_arg if bundle_arg is not None else base.bundle_dir,
            project=project_dir,
            wheel=args.wheel if args.wheel is not None else (None if clear_for_bundle else base.wheel),
            requirements=(
                args.requirements
                if args.requirements is not None
                else (None if clear_for_bundle else base.requirements)
            ),
            lockfile=lockfile,
            no_lock=no_lock,
            extras=extras,
            all_extras=all_extras,
            groups=groups,
            packages=packages,
            python=py_spec,
            assets=merged_assets,
            runtimes=merged_runtimes,
            directory=args.directory if args.directory is not None else base.directory,
            archive=args.archive if args.archive is not None else base.archive,
            output=args.output if args.output is not None else base.output,
            custom_launcher=args.custom_launcher if args.custom_launcher is not None else base.custom_launcher,
            env_prefix=args.env_prefix if args.env_prefix is not None else base.env_prefix,
            sign=sign_cfg,
            verify_compat=False if args.skip_compat_check else base.verify_compat,
            verify_only=bool(args.verify_only) or (False if for_download else base.verify_only),
            tauri_sidecar=bool(args.tauri_sidecar) or base.tauri_sidecar,
            cache_dir=args.cache_dir if args.cache_dir is not None else base.cache_dir,
            wheels_dir=tuple(args.wheels_dir) if args.wheels_dir else base.wheels_dir,
            offline=args.offline or base.offline,
            no_pypi=args.no_pypi or base.no_pypi,
            index_url=args.index_url if args.index_url is not None else base.index_url,
            extra_index_urls=tuple(args.extra_index_url) if args.extra_index_url else base.extra_index_urls,
            require_hashes=args.require_hashes or (base.require_hashes and not clear_for_bundle),
            compile_bytecode=cast(
                "BytecodeMode", args.compile_bytecode if args.compile_bytecode is not None else base.compile_bytecode
            ),
            compression=cls._resolve_compression_arg(args, base, explicit_compression=explicit_compression),
            compression_level=args.compression_level if args.compression_level is not None else base.compression_level,
            wheel_platform=args.wheel_platform if args.wheel_platform is not None else base.wheel_platform,
            max_glibc=parse_glibc_version(args.max_glibc) if args.max_glibc else base.max_glibc,
            min_macos_version=parse_macos_version(args.min_macos) if args.min_macos else base.min_macos_version,
            installer=cast("InstallerMode", args.installer if args.installer is not None else base.installer),
            builder=cast("BuilderMode", args.builder if args.builder is not None else base.builder),
            target_overrides=overrides,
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
        if out_target is None:
            if not cls._use_color():
                print(f"Verified {result.name} ({result.target.target_triple})")
            else:
                print(
                    f"  {_ANSI_EMERALD}{_ANSI_BOLD}✓{_ANSI_RESET} "
                    f"{_ANSI_BOLD}Verified {result.name}{_ANSI_RESET} "
                    f"{_ANSI_DIM}({result.target.target_triple}){_ANSI_RESET}"
                )
            cls._emit_warnings(result.warnings)
            return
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

    @staticmethod
    def _format_entry_desc(info: TrailerInfo) -> str:
        cfg = info.config
        if cfg.entry_point:
            return cfg.entry_point
        if cfg.python_module:
            return f"-m {cfg.python_module}"
        if cfg.python_script:
            return cfg.python_script
        return cfg.exec_relpath

    @staticmethod
    def _emit_verify_signature(sig_report: SignatureReport) -> None:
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

    @classmethod
    def _emit_verify_result(
        cls,
        binary: Path,
        info: TrailerInfo,
        sig_report: Optional[SignatureReport],
        *,
        as_json: bool,
        slices: Optional[Mapping[str, TrailerInfo]] = None,
    ) -> None:
        if as_json or not cls._use_color():
            payload = asdict(info)
            if slices:
                payload["slices"] = {arch: asdict(slice_info) for arch, slice_info in sorted(slices.items())}
            if sig_report is not None:
                payload["signature"] = asdict(sig_report)
            cls._emit_json(payload)
            return

        cfg = info.config
        entry_desc = cls._format_entry_desc(info)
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
        if slices:
            for arch, slice_info in sorted(slices.items()):
                print(
                    f"    {_ANSI_DIM}{arch:<8}{_ANSI_RESET} "
                    f"{cls._format_size(slice_info.payload_size)} "
                    f"{_ANSI_DIM}· sha256 {slice_info.sha256[:_SHA_PREVIEW_LEN]}…{_ANSI_RESET}"
                )
        if sig_report is not None:
            cls._emit_verify_signature(sig_report)

    @staticmethod
    def _resolve_compression_arg(
        args: argparse.Namespace, base: PackConfig, *, explicit_compression: bool
    ) -> CompressionMode:
        if args.compression is not None:
            return cast("CompressionMode", args.compression)
        raw_archive: Optional[Path] = args.archive
        if not explicit_compression and raw_archive is not None:
            return "zstd" if raw_archive.name.lower().endswith((".tar.zst", ".tzst")) else "gzip"
        return base.compression

    @classmethod
    def _emit_download_result(cls, result: DownloadResult) -> None:
        cache_display = cls._display_path(result.cache_dir)
        print(f"Downloaded {result.name} ({result.target.target_triple}) -> {cache_display}")
        cls._emit_warnings(result.warnings)

    @staticmethod
    def _expand_target_arg(raw_target: object) -> list[object]:
        if isinstance(raw_target, (str, TargetSpec)) and TargetSpec.is_universal_darwin(raw_target):
            return list(UNIVERSAL_DARWIN_SLICES)
        return [raw_target]

    @classmethod
    def _download_launchers(
        cls, args: argparse.Namespace, launcher_cache: Optional[Path], resolved_cache: Path, *, copy_bundled: bool
    ) -> int:
        if args.fetch_all and args.target:
            msg = "Pass either --all or --target, not both."
            raise VacpackError(msg)
        if args.fetch_all:
            raw_targets = list(TARGET_SPECS.values())
        elif args.target:
            expanded = [entry for item in args.target for entry in cls._expand_target_arg(item)]
            raw_targets = [
                entry if isinstance(entry, TargetSpec) else TargetSpec.resolve(str(entry)) for entry in expanded
            ]
        else:
            raw_targets = [TargetSpec.resolve()]
        by_filename: dict[str, TargetSpec] = {}
        for spec in raw_targets:
            by_filename.setdefault(spec.launcher_filename, spec)
        for filename in sorted(by_filename):
            OnefileBundler(
                by_filename[filename], offline=args.offline, launcher_cache_dir=launcher_cache
            ).resolve_launcher(copy_bundled=copy_bundled)
        selected = set(by_filename)
        statuses = [
            item for item in OnefileBundler.launcher_status(cache_dir=launcher_cache) if item.filename in selected
        ]
        cls._emit_json({"cache_dir": str(resolved_cache), "launchers": [asdict(item) for item in statuses]})
        return 0

    @classmethod
    def _expand_download_targets(cls, raw_targets: Sequence[object]) -> list[object]:
        targets: list[object] = []
        seen_keys: set[object] = set()
        for item in raw_targets:
            for expanded in cls._expand_target_arg(item):
                if expanded is None:
                    key: object = None
                elif isinstance(expanded, TargetSpec):
                    key = expanded.target_triple
                else:
                    key = TargetSpec.resolve(str(expanded)).target_triple
                if key not in seen_keys:
                    seen_keys.add(key)
                    targets.append(expanded)
        return targets

    @classmethod
    def _run_download(cls, args: argparse.Namespace) -> int:
        cache_root: Optional[Path] = args.cache_dir
        launcher_cache = (cache_root.resolve() / "launchers" / __version__) if cache_root is not None else None
        resolved_cache = (
            launcher_cache if launcher_cache is not None else OnefileBundler.default_launcher_cache_dir()
        ).resolve()
        if args.status:
            if args.target or args.fetch_all or args.offline:
                msg = "--status cannot be combined with --target, --all, or --offline."
                raise VacpackError(msg)
            statuses = OnefileBundler.launcher_status(cache_dir=launcher_cache)
            cls._emit_json({"cache_dir": str(resolved_cache), "launchers": [asdict(item) for item in statuses]})
            return 0
        if args.fetch_all and not args.launchers:
            msg = "--all is only valid with --launchers."
            raise VacpackError(msg)
        if args.launchers:
            explicit_cache = cache_root is not None or bool(os.environ.get("VACPACK_CACHE_DIR", "").strip())
            return cls._download_launchers(
                args, launcher_cache, resolved_cache, copy_bundled=(explicit_cache and not args.offline)
            )

        base_cfg = cls._spec_from_pack_args(args, for_download=True)
        raw_targets: list[object] = list(args.target) if args.target else [base_cfg.target]
        include_python = args.python_version is not None
        for target_item in cls._expand_download_targets(raw_targets):
            cfg = base_cfg.with_overrides(target=target_item) if target_item is not None else base_cfg
            cls._emit_download_result(Packer(cfg).download(include_python=include_python))
        return 0

    @classmethod
    def _run_combine(cls, args: argparse.Namespace) -> int:
        out, digest = OnefileBundler.combine_universal(args.inputs, args.output, verify=not args.no_verify)
        out_display = cls._display_path(out)
        if not cls._use_color():
            print(f"Combined {len(args.inputs)} inputs -> {out_display} (sha256 {digest[:_SHA_PREVIEW_LEN]})")
            return 0
        print(
            f"  {_ANSI_EMERALD}{_ANSI_BOLD}✓{_ANSI_RESET} "
            f"{_ANSI_BOLD}Combined {len(args.inputs)} inputs{_ANSI_RESET} "
            f"{_ANSI_INDIGO}→{_ANSI_RESET} "
            f"{_ANSI_BOLD}{out_display}{_ANSI_RESET}"
        )
        print(f"    {_ANSI_DIM}size    {_ANSI_RESET} {cls._format_size(out.stat().st_size)}")
        print(f"    {_ANSI_DIM}sha256  {_ANSI_RESET} {digest[:_SHA_PREVIEW_LEN]}…")
        return 0

    @classmethod
    def _run_sign(cls, args: argparse.Namespace) -> int:
        artifact: Path = args.artifact
        if args.target is None:
            target = ArtifactSigner.detect_target(artifact)
        elif TargetSpec.is_universal_darwin(args.target):
            target = TargetSpec.universal_darwin()
        else:
            target = TargetSpec.resolve(args.target)
        command: tuple[str, ...] = ()
        if args.sign_command is not None:
            command = _split_command_args(args.sign_command, field_name="--sign-command")
            if not command:
                msg = "--sign-command must not be empty."
                raise VacpackError(msg)
        sign_cfg = SignConfig(
            mode=cast("SignMode", args.mode),
            identity=args.identity,
            tool=args.tool,
            entitlements=args.entitlements,
            notarize=args.notarize,
            notary_profile=args.notary_profile,
            timestamp_url=args.timestamp_url,
            command=command,
            notary_keychain=args.notary_keychain,
        ).validated()
        sig_report = ArtifactSigner.sign(artifact, target, sign_cfg)
        if sig_report.signed and sig_report.signature_path is None and sig_report.tool != "vacpack-adhoc":
            sidecar = artifact.with_name(f"{artifact.name}.sha256")
            if sidecar.is_file():
                digest = OnefileBundler.sha256_bytes(artifact).hex()
                sidecar.write_text(f"{digest}  {artifact.name}\n", encoding="utf-8")
        cls._emit_json(asdict(sig_report))
        return 0

    @classmethod
    def _run_verify(cls, args: argparse.Namespace) -> int:
        if not args.check_signature and (args.key or args.certificate_identity or args.certificate_oidc_issuer):
            msg = "--key, --certificate-identity, and --certificate-oidc-issuer require --check-signature."
            raise VacpackError(msg)
        all_slices: Optional[dict[str, TrailerInfo]] = None
        if args.extract_archive is not None:
            info = TrailerCodec.extract_archive(args.binary, args.extract_archive, arch=args.arch)
        elif args.arch is None and MachOBinary.is_fat_macho(args.binary):
            all_slices = TrailerCodec.verify_all(args.binary)
            info = all_slices[TrailerCodec.select_default_arch(all_slices)]
        else:
            info = TrailerCodec.verify(args.binary, arch=args.arch)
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
        cls._emit_verify_result(args.binary, info, sig_report, as_json=args.as_json, slices=all_slices)
        return 1 if sig_report is not None and (not sig_report.signed or not sig_report.verified) else 0

    @classmethod
    def run(cls, argv: Optional[Sequence[str]] = None) -> int:
        """Parse CLI arguments, dispatch the subcommand, and return an exit status code."""
        args = cls.build_parser().parse_args(argv)
        try:
            if args.command == "pack":
                result = Packer(cls._spec_from_pack_args(args)).run()
                cls._emit_pack_result(result)
            elif args.command == "download":
                return cls._run_download(args)
            elif args.command == "verify":
                return cls._run_verify(args)
            elif args.command == "combine":
                return cls._run_combine(args)
            elif args.command == "sign":
                return cls._run_sign(args)
            elif args.command == "runtime":
                cache = RuntimeCache(args.name, env_prefix=args.env_prefix)
                report = cache.inspect() if args.action == "status" else cache.prune(dry_run=args.dry_run)
                cls._emit_json(asdict(report))
        except VacpackError as exc:
            print(f"vacpack error: {exc}", file=sys.stderr)
            return 1
        return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the vacpack CLI and return an exit status code."""
    return CliApp.run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
