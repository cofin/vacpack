"""Declarative packaging configuration dataclasses and ``[tool.vacpack]`` loaders."""

import importlib
import re
import shlex
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, ClassVar, Final, Literal, Optional, Union, cast

from vacpack.exceptions import VacpackError
from vacpack.targets import TargetSpec
from vacpack.trailer import ENTRY_POINT_RE, validate_rel_posix

__all__ = (
    "AssetConfig",
    "BytecodeMode",
    "CompressionMode",
    "PackConfig",
    "PackResult",
    "PruneMode",
    "PythonConfig",
    "RuntimeConfig",
    "SignConfig",
    "SignMode",
    "TargetOverride",
    "TomlReader",
    "format_tauri_sidecar_name",
    "load_pack_config",
    "load_toml_file",
    "parse_glibc_version",
)

SignMode = Literal["auto", "adhoc", "sign", "none"]
BytecodeMode = Literal["none", "checked-hash", "unchecked-hash"]
CompressionMode = Literal["gzip", "zstd"]
PruneMode = Literal["none", "standard", "minimal"]

_VALID_PRUNE_MODES: Final[frozenset[str]] = frozenset({"none", "standard", "minimal"})
_COMPRESSION_BOUNDS: Final[dict[str, tuple[int, int, int]]] = {"gzip": (1, 9, 9), "zstd": (1, 19, 19)}
_GZIP_ARCHIVE_SUFFIXES: Final[tuple[str, ...]] = (".tar.gz", ".tgz")
_ZSTD_ARCHIVE_SUFFIXES: Final[tuple[str, ...]] = (".tar.zst", ".tzst")

_SAFE_BASENAME_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_WINDOWS_RESERVED_NAMES: Final[frozenset[str]] = frozenset({
    "CON",
    "PRN",
    "AUX",
    "NUL",
    "COM1",
    "COM2",
    "COM3",
    "COM4",
    "COM5",
    "COM6",
    "COM7",
    "COM8",
    "COM9",
    "LPT1",
    "LPT2",
    "LPT3",
    "LPT4",
    "LPT5",
    "LPT6",
    "LPT7",
    "LPT8",
    "LPT9",
})


class TomlReader:
    """Load TOML files via stdlib ``tomllib`` (Python 3.11+) or ``tomli`` (Python 3.9-3.10)."""

    __slots__ = ()

    @classmethod
    def load(cls, path: Path) -> dict[str, Any]:
        """Read and parse ``path`` as TOML."""
        if not path.is_file():
            msg = f"TOML configuration file not found: {path}"
            raise VacpackError(msg)
        return cls.loads(path.read_text(encoding="utf-8"), source=str(path))

    @classmethod
    def loads(cls, content: str, *, source: str = "<memory>") -> dict[str, Any]:
        """Parse TOML ``content`` into a dictionary."""
        for mod_name in ("tomllib", "tomli"):
            try:
                mod = importlib.import_module(mod_name)
            except ModuleNotFoundError:
                continue
            try:
                return cast("dict[str, Any]", mod.loads(content))
            except Exception as exc:
                msg = f"Failed to parse TOML source {source}: {exc}"
                raise VacpackError(msg) from exc
        msg = "Loading TOML on Python <3.11 requires 'tomli'. Install with: pip install 'vacpack[toml]'"
        raise VacpackError(msg)


def load_toml_file(path: Path) -> dict[str, Any]:
    """Load a TOML file via ``TomlReader.load``."""
    return TomlReader.load(path)


def _check_keys(table: Mapping[str, Any], valid: frozenset[str], section: str) -> None:
    unknown = sorted(set(table) - valid)
    if unknown:
        msg = f"Unknown key(s) in {section}: {', '.join(unknown)}"
        raise VacpackError(msg)


_VERSION_PAIR_LEN: Final[int] = 2


def _resolve_opt_path(value: object, base_dir: Path) -> Optional[Path]:
    if value is None or value == "":
        return None
    candidate = Path(str(value))
    return candidate if candidate.is_absolute() else (base_dir / candidate)


def parse_glibc_version(value: object) -> tuple[int, int]:
    """Parse a glibc version string (for example ``"2.34"``) or 2-int sequence into ``(major, minor)``."""
    if isinstance(value, str):
        parts = value.strip().split(".")
        if len(parts) == _VERSION_PAIR_LEN and all(part.isdigit() for part in parts):
            return (int(parts[0]), int(parts[1]))
    if (
        isinstance(value, (list, tuple))
        and len(value) == _VERSION_PAIR_LEN
        and all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in value)
    ):
        return (int(value[0]), int(value[1]))
    msg = f"Invalid max_glibc value: {value!r} (expected 'MAJOR.MINOR' such as '2.28')"
    raise VacpackError(msg)


@dataclass(frozen=True)
class TargetOverride:
    """Per-target wheel platform and glibc ceiling overrides."""

    _VALID_KEYS: ClassVar[frozenset[str]] = frozenset({"max_glibc", "wheel_platform"})

    wheel_platform: Optional[str] = None
    max_glibc: Optional[tuple[int, int]] = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], *, section: str = "[tool.vacpack.targets]") -> "TargetOverride":
        """Construct a ``TargetOverride`` from a TOML mapping."""
        _check_keys(data, cls._VALID_KEYS, section)
        max_glibc = parse_glibc_version(data["max_glibc"]) if data.get("max_glibc") is not None else None
        wheel_platform = str(data["wheel_platform"]) if data.get("wheel_platform") else None
        return cls(wheel_platform=wheel_platform, max_glibc=max_glibc)


@dataclass(frozen=True)
class PythonConfig:
    """Base Python distribution selection for staging."""

    _VALID_KEYS: ClassVar[frozenset[str]] = frozenset({
        "cache_dir",
        "path",
        "prune",
        "refresh",
        "sha256",
        "url",
        "version",
    })

    version: str = "3.13"
    path: Optional[Path] = None
    url: Optional[str] = None
    sha256: Optional[str] = None
    cache_dir: Optional[Path] = None
    refresh: bool = False
    prune: PruneMode = "standard"

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], *, base_dir: Path) -> "PythonConfig":
        """Construct a ``PythonConfig`` from ``[tool.vacpack.python]``."""
        _check_keys(data, cls._VALID_KEYS, "[tool.vacpack.python]")
        prune = str(data.get("prune", "standard"))
        if prune not in _VALID_PRUNE_MODES:
            msg = f"Invalid python.prune value: {prune!r} (expected 'none', 'standard', or 'minimal')"
            raise VacpackError(msg)
        return cls(
            version=str(data.get("version", "3.13")),
            path=_resolve_opt_path(data.get("path"), base_dir),
            url=str(data["url"]) if data.get("url") else None,
            sha256=str(data["sha256"]) if data.get("sha256") else None,
            cache_dir=_resolve_opt_path(data.get("cache_dir"), base_dir),
            refresh=bool(data.get("refresh", False)),
            prune=cast("PruneMode", prune),
        )


@dataclass(frozen=True)
class AssetConfig:
    """Build-time frontend asset commands and filtered static bundle mounts."""

    _VALID_KEYS: ClassVar[frozenset[str]] = frozenset({"build_commands", "cwd", "exclude_patterns", "mounts"})

    build_commands: tuple[tuple[str, ...], ...] = ()
    cwd: Optional[Path] = None
    mounts: tuple[tuple[Path, str], ...] = ()
    exclude_patterns: tuple[str, ...] = ("*.map", "hot", ".vite/hot")

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], *, base_dir: Path) -> "AssetConfig":
        """Construct an ``AssetConfig`` from ``[tool.vacpack.assets]``."""
        _check_keys(data, cls._VALID_KEYS, "[tool.vacpack.assets]")
        cmds: list[tuple[str, ...]] = []
        for cmd in data.get("build_commands", ()):
            if isinstance(cmd, str):
                cmds.append(tuple(shlex.split(cmd)))
            elif isinstance(cmd, (list, tuple)):
                cmds.append(tuple(str(part) for part in cmd))
            else:
                msg = f"Invalid build command in [tool.vacpack.assets]: {cmd!r}"
                raise VacpackError(msg)

        raw_mounts = data.get("mounts", {})
        mounts: list[tuple[Path, str]] = []
        if isinstance(raw_mounts, Mapping):
            for src, dst in raw_mounts.items():
                src_path = Path(str(src))
                mounts.append((src_path if src_path.is_absolute() else (base_dir / src_path), str(dst)))
        elif isinstance(raw_mounts, (list, tuple)):
            for item in raw_mounts:
                if isinstance(item, str) and ":" in item:
                    src_str, dst_str = item.rsplit(":", 1)
                    src_path = Path(src_str)
                    mounts.append((src_path if src_path.is_absolute() else (base_dir / src_path), dst_str))
                else:
                    msg = f"Invalid mount entry in [tool.vacpack.assets]: {item!r}"
                    raise VacpackError(msg)
        else:
            msg = f"Invalid mounts value in [tool.vacpack.assets]: {type(raw_mounts).__name__}"
            raise VacpackError(msg)

        excludes = tuple(str(p) for p in data.get("exclude_patterns", ("*.map", "hot", ".vite/hot")))
        return cls(
            build_commands=tuple(cmds),
            cwd=_resolve_opt_path(data.get("cwd"), base_dir),
            mounts=tuple(mounts),
            exclude_patterns=excludes,
        )


@dataclass(frozen=True)
class RuntimeConfig:
    """Optional companion runtime bundled alongside Python (for example ``bun`` or ``node``)."""

    _VALID_KEYS: ClassVar[frozenset[str]] = frozenset({"executable", "name", "path", "sha256", "url", "version"})

    name: str
    version: Optional[str] = None
    path: Optional[Path] = None
    url: Optional[str] = None
    sha256: Optional[str] = None
    executable: Optional[str] = None

    @classmethod
    def from_mapping(cls, data: Union[str, Mapping[str, Any]], *, base_dir: Path) -> "RuntimeConfig":
        """Construct a ``RuntimeConfig`` from a string or ``[[tool.vacpack.runtimes]]`` table."""
        if isinstance(data, str):
            return cls(name=data)
        if "name" not in data:
            msg = f"Runtime entry missing required 'name' key: {data!r}"
            raise VacpackError(msg)
        _check_keys(data, cls._VALID_KEYS, "[[tool.vacpack.runtimes]]")
        return cls(
            name=str(data["name"]),
            version=str(data["version"]) if data.get("version") else None,
            path=_resolve_opt_path(data.get("path"), base_dir),
            url=str(data["url"]) if data.get("url") else None,
            sha256=str(data["sha256"]) if data.get("sha256") else None,
            executable=str(data["executable"]) if data.get("executable") else None,
        )


@dataclass(frozen=True)
class SignConfig:
    """Cross-platform binary and artifact signing configuration."""

    _VALID_KEYS: ClassVar[frozenset[str]] = frozenset({
        "entitlements",
        "identity",
        "mode",
        "notarize",
        "notary_profile",
        "sign_inner_macho",
        "timestamp_url",
        "tool",
    })

    mode: SignMode = "auto"
    identity: Optional[str] = None
    tool: Optional[str] = None
    entitlements: Optional[Path] = None
    notarize: bool = False
    notary_profile: Optional[str] = None
    sign_inner_macho: bool = False
    timestamp_url: Optional[str] = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], *, base_dir: Path) -> "SignConfig":
        """Construct a ``SignConfig`` from ``[tool.vacpack.sign]``."""
        _check_keys(data, cls._VALID_KEYS, "[tool.vacpack.sign]")
        mode = str(data.get("mode", "auto"))
        if mode not in {"auto", "adhoc", "sign", "none"}:
            msg = f"Invalid sign mode: {mode!r}"
            raise VacpackError(msg)
        return cls(
            mode=cast("SignMode", mode),
            identity=str(data["identity"]) if data.get("identity") else None,
            tool=str(data["tool"]) if data.get("tool") else None,
            entitlements=_resolve_opt_path(data.get("entitlements"), base_dir),
            notarize=bool(data.get("notarize", False)),
            notary_profile=str(data["notary_profile"]) if data.get("notary_profile") else None,
            sign_inner_macho=bool(data.get("sign_inner_macho", False)),
            timestamp_url=str(data["timestamp_url"]) if data.get("timestamp_url") else None,
        )


@dataclass(frozen=True)
class PackConfig:
    """Complete declarative packaging specification for ``Packer`` and ``pack()``."""

    _VALID_KEYS: ClassVar[frozenset[str]] = frozenset({
        "allow_source",
        "archive",
        "assets",
        "bundle_dir",
        "command",
        "compile_bytecode",
        "compression",
        "compression_level",
        "custom_launcher",
        "directory",
        "discover_plugins",
        "entry_point",
        "env_prefix",
        "extra_env",
        "extra_index_urls",
        "index_url",
        "max_glibc",
        "module",
        "name",
        "no_pypi",
        "offline",
        "output",
        "packages",
        "path_prepend",
        "project",
        "python",
        "python_path",
        "require_hashes",
        "requirements",
        "runtimes",
        "script",
        "sign",
        "target",
        "targets",
        "tauri_sidecar",
        "verify_compat",
        "wheel",
        "wheel_platform",
        "wheels_dir",
        "working_dir",
    })

    name: str
    entry_point: str = ""
    module: str = ""
    target: Optional[Union[str, TargetSpec]] = None
    bundle_dir: Optional[Path] = None
    project: Optional[Path] = None
    wheel: Optional[Path] = None
    requirements: Optional[Path] = None
    packages: tuple[str, ...] = ()
    python: PythonConfig = PythonConfig()
    assets: Optional[AssetConfig] = None
    runtimes: tuple[RuntimeConfig, ...] = ()
    directory: Optional[Path] = None
    archive: Optional[Path] = None
    output: Optional[Path] = None
    custom_launcher: Optional[Path] = None
    env_prefix: str = ""
    extra_env: tuple[tuple[str, str], ...] = ()
    path_prepend: tuple[str, ...] = ()
    script: str = ""
    command: str = ""
    working_dir: str = ""
    python_path: tuple[str, ...] = ()
    sign: SignConfig = SignConfig()
    verify_compat: bool = True
    tauri_sidecar: bool = False
    discover_plugins: bool = True
    allow_source: bool = False
    wheels_dir: tuple[Path, ...] = ()
    offline: bool = False
    no_pypi: bool = False
    require_hashes: bool = False
    compile_bytecode: BytecodeMode = "none"
    index_url: Optional[str] = None
    extra_index_urls: tuple[str, ...] = ()
    wheel_platform: Optional[str] = None
    max_glibc: Optional[tuple[int, int]] = None
    target_overrides: tuple[tuple[str, TargetOverride], ...] = ()
    compression: CompressionMode = "gzip"
    compression_level: Optional[int] = None

    @property
    def effective_no_pypi(self) -> bool:
        """Return whether PyPI lookups should be disabled for ``uv`` dependency resolution."""
        return self.no_pypi or (
            self.offline and bool(self.wheels_dir) and not self.index_url and not self.extra_index_urls
        )

    @staticmethod
    def _parse_extra_env(raw_env: object) -> tuple[tuple[str, str], ...]:
        if isinstance(raw_env, Mapping):
            return tuple((str(k), str(v)) for k, v in sorted(raw_env.items()))
        if isinstance(raw_env, (list, tuple)):
            pairs: list[tuple[str, str]] = []
            for item in raw_env:
                if not isinstance(item, (list, tuple)) or len(item) != _VERSION_PAIR_LEN:
                    msg = f"Invalid extra_env entry in [tool.vacpack]: {item!r}"
                    raise VacpackError(msg)
                pairs.append((str(item[0]), str(item[1])))
            return tuple(pairs)
        msg = f"Invalid extra_env value in [tool.vacpack]: {type(raw_env).__name__}"
        raise VacpackError(msg)

    @staticmethod
    def _parse_target_overrides(raw_targets: object) -> tuple[tuple[str, TargetOverride], ...]:
        if raw_targets is None:
            return ()
        if not isinstance(raw_targets, Mapping):
            msg = "[tool.vacpack.targets] must be a table mapping target triples to overrides"
            raise VacpackError(msg)
        overrides: list[tuple[str, TargetOverride]] = []
        for triple, cfg in sorted(raw_targets.items()):
            if not isinstance(cfg, Mapping):
                msg = f"[tool.vacpack.targets.{triple}] must be a table"
                raise VacpackError(msg)
            overrides.append((
                str(triple),
                TargetOverride.from_mapping(cfg, section=f"[tool.vacpack.targets.{triple}]"),
            ))
        return tuple(overrides)

    @staticmethod
    def _parse_wheels_dir(raw_value: object, base_dir: Path) -> tuple[Path, ...]:
        if raw_value is None:
            return ()
        if isinstance(raw_value, str):
            entries: tuple[object, ...] = (raw_value,) if raw_value.strip() else ()
        elif isinstance(raw_value, (list, tuple)):
            entries = tuple(raw_value)
        else:
            msg = f"Invalid wheels_dir value in [tool.vacpack]: {type(raw_value).__name__}"
            raise VacpackError(msg)
        return tuple(p if p.is_absolute() else (base_dir / p) for p in (Path(str(x)) for x in entries))

    @staticmethod
    def infer_project_entry_point(project_table: Mapping[str, Any], name: str) -> str:
        """Infer a ``module:callable`` entry point from ``[project.scripts]``."""
        scripts = project_table.get("scripts")
        if isinstance(scripts, Mapping):
            target_script = scripts.get(name)
            if isinstance(target_script, str) and ENTRY_POINT_RE.fullmatch(target_script.strip()):
                return target_script.strip()
            for value in scripts.values():
                if isinstance(value, str) and ENTRY_POINT_RE.fullmatch(value.strip()):
                    return value.strip()
        return ""

    @classmethod
    def from_mapping(
        cls, data: Mapping[str, Any], *, base_dir: Path, project: Optional[Mapping[str, Any]] = None
    ) -> "PackConfig":
        """Build and validate a ``PackConfig`` from a ``[tool.vacpack]`` mapping."""
        _check_keys(data, cls._VALID_KEYS, "[tool.vacpack]")
        project_table = project or {}
        name = str(data.get("name") or project_table.get("name") or base_dir.name)
        module = str(data.get("module") or "")
        script = str(data.get("script") or "")
        command = str(data.get("command") or "")
        entry_point = str(data.get("entry_point") or "")
        if not entry_point and not module and not script and not command:
            entry_point = cls.infer_project_entry_point(project_table, name)

        bytecode = str(data.get("compile_bytecode", "none"))
        if bytecode not in {"none", "checked-hash", "unchecked-hash"}:
            msg = f"Invalid compile_bytecode value: {bytecode!r}"
            raise VacpackError(msg)

        raw_python = data.get("python")
        if raw_python is not None and not isinstance(raw_python, Mapping):
            msg = "[tool.vacpack.python] must be a table"
            raise VacpackError(msg)
        python_spec = PythonConfig.from_mapping(raw_python, base_dir=base_dir) if raw_python else PythonConfig()

        raw_assets = data.get("assets")
        if raw_assets is not None and not isinstance(raw_assets, Mapping):
            msg = "[tool.vacpack.assets] must be a table"
            raise VacpackError(msg)
        asset_spec = AssetConfig.from_mapping(raw_assets, base_dir=base_dir) if raw_assets else None

        raw_runtimes = data.get("runtimes")
        if raw_runtimes is not None and not isinstance(raw_runtimes, (list, tuple)):
            msg = "[[tool.vacpack.runtimes]] must be an array of tables"
            raise VacpackError(msg)
        runtimes = tuple(RuntimeConfig.from_mapping(item, base_dir=base_dir) for item in (raw_runtimes or ()))

        raw_sign = data.get("sign")
        if raw_sign is not None and not isinstance(raw_sign, Mapping):
            msg = "[tool.vacpack.sign] must be a table"
            raise VacpackError(msg)
        sign_cfg = SignConfig.from_mapping(raw_sign, base_dir=base_dir) if raw_sign else SignConfig()

        raw_packages = data.get("packages", ())
        if not isinstance(raw_packages, (list, tuple)):
            msg = "[tool.vacpack].packages must be a list of package specifications"
            raise VacpackError(msg)
        packages = tuple(str(pkg).strip() for pkg in raw_packages if str(pkg).strip())

        target_overrides = cls._parse_target_overrides(data.get("targets"))
        extra_env = cls._parse_extra_env(data.get("extra_env", {}))
        wheels_dir = cls._parse_wheels_dir(data.get("wheels_dir"), base_dir)
        max_glibc = parse_glibc_version(data["max_glibc"]) if data.get("max_glibc") is not None else None
        archive_path = _resolve_opt_path(data.get("archive"), base_dir)
        compression, compression_level = cls._parse_compression(data, archive_path)

        return cls(
            name=name,
            entry_point=entry_point,
            module=module,
            target=str(data["target"]) if data.get("target") else None,
            bundle_dir=_resolve_opt_path(data.get("bundle_dir"), base_dir),
            project=_resolve_opt_path(data.get("project"), base_dir),
            wheel=_resolve_opt_path(data.get("wheel"), base_dir),
            requirements=_resolve_opt_path(data.get("requirements"), base_dir),
            packages=packages,
            python=python_spec,
            assets=asset_spec,
            runtimes=runtimes,
            directory=_resolve_opt_path(data.get("directory"), base_dir),
            archive=archive_path,
            output=_resolve_opt_path(data.get("output"), base_dir),
            custom_launcher=_resolve_opt_path(data.get("custom_launcher"), base_dir),
            env_prefix=str(data.get("env_prefix", "")),
            extra_env=extra_env,
            path_prepend=tuple(str(p) for p in data.get("path_prepend", ())),
            script=script,
            command=command,
            working_dir=str(data.get("working_dir", "")),
            python_path=tuple(str(p) for p in data.get("python_path", ())),
            sign=sign_cfg,
            verify_compat=bool(data.get("verify_compat", True)),
            tauri_sidecar=bool(data.get("tauri_sidecar", False)),
            discover_plugins=bool(data.get("discover_plugins", True)),
            allow_source=bool(data.get("allow_source", False)),
            wheels_dir=wheels_dir,
            offline=bool(data.get("offline", False)),
            no_pypi=bool(data.get("no_pypi", False)),
            require_hashes=bool(data.get("require_hashes", False)),
            compile_bytecode=cast("BytecodeMode", bytecode),
            index_url=str(data["index_url"]) if data.get("index_url") else None,
            extra_index_urls=tuple(str(u) for u in data.get("extra_index_urls", ())),
            wheel_platform=str(data["wheel_platform"]) if data.get("wheel_platform") else None,
            max_glibc=max_glibc,
            target_overrides=target_overrides,
            compression=compression,
            compression_level=compression_level,
        ).validated()

    @classmethod
    def from_pyproject(
        cls, path: Optional[Path] = None, *, overrides: Optional[Mapping[str, object]] = None
    ) -> "PackConfig":
        """Load and validate a ``PackConfig`` from ``pyproject.toml``."""
        resolved = (path or Path.cwd()).resolve()
        toml_path = resolved / "pyproject.toml" if resolved.is_dir() else resolved
        doc = TomlReader.load(toml_path)
        project_table = doc.get("project", {}) if isinstance(doc.get("project"), Mapping) else {}
        tool_table = doc.get("tool", {}) if isinstance(doc.get("tool"), Mapping) else {}
        raw_vacpack = tool_table.get("vacpack", {})
        if not isinstance(raw_vacpack, Mapping):
            msg = "[tool.vacpack] must be a table"
            raise VacpackError(msg)
        merged: dict[str, Any] = dict(raw_vacpack)
        if overrides:
            merged.update({key: value for key, value in overrides.items() if value is not None})
        raw_py = merged.get("python")
        has_custom_py = isinstance(raw_py, Mapping) and bool(raw_py.get("path") or raw_py.get("url"))
        has_source = (
            any(merged.get(key) for key in ("project", "bundle_dir", "wheel", "requirements", "packages"))
            or has_custom_py
        )
        if not has_source and project_table and isinstance(doc.get("build-system"), Mapping):
            merged["project"] = str(toml_path.parent)
        return cls.from_mapping(merged, base_dir=toml_path.parent, project=project_table)

    def with_overrides(self, **changes: object) -> "PackConfig":
        """Return a validated copy of this config with field overrides applied."""
        return replace(self, **cast("dict[str, Any]", changes)).validated()

    def validated(self) -> "PackConfig":
        """Validate required fields and mutually exclusive input modes."""
        if not self.name or self.name in {".", ".."} or any(ch in self.name for ch in "/\\: \t\r\n\x00"):
            msg = f"Invalid name: {self.name!r}"
            raise VacpackError(msg)
        mode_count = sum(bool(val) for val in (self.entry_point, self.module, self.script, self.command))
        if mode_count == 0:
            msg = "PackConfig requires at least one of entry_point, module, script, or command"
            raise VacpackError(msg)
        if mode_count > 1:
            msg = "PackConfig accepts only one of entry_point, module, script, or command"
            raise VacpackError(msg)
        if self.entry_point and not ENTRY_POINT_RE.fullmatch(self.entry_point):
            msg = f"Invalid entry_point: {self.entry_point!r} (expected 'module.path:callable')"
            raise VacpackError(msg)
        if self.bundle_dir is not None and (
            self.project is not None
            or self.python.path is not None
            or self.python.url is not None
            or self.requirements is not None
            or self.wheel is not None
            or bool(self.packages)
        ):
            msg = (
                "bundle_dir cannot be combined with project, python.path, python.url, wheel, requirements, or packages"
            )
            raise VacpackError(msg)
        if self.require_hashes and self.requirements is None:
            msg = "require_hashes requires a hash-pinned requirements file"
            raise VacpackError(msg)
        self._validate_compression_and_prune()
        self._validate_relative_paths()
        if self.tauri_sidecar:
            _validate_tauri_basename(self.name)
        return self

    def effective_target_settings(self, target: TargetSpec) -> tuple[str, Optional[tuple[int, int]]]:
        """Resolve effective ``(wheel_platform, max_glibc)`` for ``target``."""
        override_map = dict(self.target_overrides)
        per_target = override_map.get(target.target_triple)
        wheel_platform = (
            (per_target.wheel_platform if per_target is not None else None) or self.wheel_platform or target.uv_platform
        )
        max_glibc = (
            per_target.max_glibc
            if per_target is not None and per_target.max_glibc is not None
            else (self.max_glibc if self.max_glibc is not None else target.max_glibc)
        )
        return wheel_platform, max_glibc

    def sidecar_filename(self, target: TargetSpec) -> str:
        """Return the Tauri ``externalBin`` sidecar filename for ``self.name`` and ``target``."""
        return format_tauri_sidecar_name(self.name, target)

    @staticmethod
    def resolve_compression(compression: object, compression_level: object = None) -> tuple[CompressionMode, int]:
        """Validate ``compression`` and ``compression_level`` and return ``(mode, effective_level)``."""
        if not isinstance(compression, str) or compression not in _COMPRESSION_BOUNDS:
            msg = f"Invalid compression value: {compression!r} (expected 'gzip' or 'zstd')"
            raise VacpackError(msg)
        min_level, max_level, default_level = _COMPRESSION_BOUNDS[compression]
        if compression_level is None:
            return cast("CompressionMode", compression), default_level
        if isinstance(compression_level, bool) or not isinstance(compression_level, int):
            msg = f"Invalid compression_level value: {compression_level!r} (expected an integer)"
            raise VacpackError(msg)
        if not min_level <= compression_level <= max_level:
            msg = f"Invalid compression_level {compression_level} for {compression} (expected {min_level}..{max_level})"
            raise VacpackError(msg)
        return cast("CompressionMode", compression), compression_level

    @staticmethod
    def _parse_compression(
        data: Mapping[str, Any], archive_path: Optional[Path]
    ) -> tuple[CompressionMode, Optional[int]]:
        raw_compression = data.get("compression")
        if raw_compression is None:
            is_zstd = archive_path is not None and archive_path.name.lower().endswith(_ZSTD_ARCHIVE_SUFFIXES)
            mode_obj: object = "zstd" if is_zstd else "gzip"
        else:
            mode_obj = raw_compression
        raw_level = data.get("compression_level")
        mode, _ = PackConfig.resolve_compression(mode_obj, raw_level)
        return mode, cast("Optional[int]", raw_level)

    def _validate_compression_and_prune(self) -> None:
        prune_obj: object = self.python.prune
        if not isinstance(prune_obj, str) or prune_obj not in _VALID_PRUNE_MODES:
            msg = f"Invalid python.prune value: {prune_obj!r} (expected 'none', 'standard', or 'minimal')"
            raise VacpackError(msg)
        mode, _ = self.resolve_compression(self.compression, self.compression_level)
        if self.archive is None:
            return
        lower_name = self.archive.name.lower()
        if mode == "zstd" and lower_name.endswith(_GZIP_ARCHIVE_SUFFIXES):
            msg = f"Archive path {self.archive.name!r} uses a gzip suffix, which conflicts with compression='zstd'"
            raise VacpackError(msg)
        if mode == "gzip" and lower_name.endswith(_ZSTD_ARCHIVE_SUFFIXES):
            msg = f"Archive path {self.archive.name!r} uses a zstd suffix, which conflicts with compression='gzip'"
            raise VacpackError(msg)

    def _validate_relative_paths(self) -> None:
        validate_rel_posix(self.script, "script")
        validate_rel_posix(self.command, "command")
        validate_rel_posix(self.working_dir, "working_dir")
        for item in self.path_prepend:
            validate_rel_posix(item, "path_prepend", allow_empty=False)
        for item in self.python_path:
            validate_rel_posix(item, "python_path", allow_empty=False)


@dataclass(frozen=True)
class PackResult:
    """Outputs, cryptographic digests, and build warnings produced by a ``pack()`` execution."""

    __slots__ = (
        "archive_path",
        "archive_sha256",
        "directory_path",
        "name",
        "output_path",
        "output_sha256",
        "signature_path",
        "signed",
        "target",
        "warnings",
    )

    name: str
    target: TargetSpec
    directory_path: Optional[Path]
    archive_path: Optional[Path]
    archive_sha256: Optional[str]
    output_path: Optional[Path]
    output_sha256: Optional[str]
    signature_path: Optional[Path]
    signed: bool
    warnings: tuple[str, ...]


def _validate_tauri_basename(app_name: str) -> None:
    if not _SAFE_BASENAME_RE.fullmatch(app_name) or app_name.endswith("."):
        msg = f"Invalid Tauri sidecar basename: {app_name!r}"
        raise VacpackError(msg)
    stem = app_name.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        msg = f"Tauri sidecar basename {app_name!r} conflicts with a reserved Windows device name"
        raise VacpackError(msg)


def format_tauri_sidecar_name(app_name: str, target: TargetSpec) -> str:
    """Format a Tauri ``externalBin`` sidecar filename for ``app_name`` and ``target``."""
    _validate_tauri_basename(app_name)
    return f"{app_name}-{target.target_triple}{target.exe_suffix}"


def load_pack_config(path: Optional[Path] = None, *, overrides: Optional[Mapping[str, object]] = None) -> PackConfig:
    """Load a validated ``PackConfig`` from ``pyproject.toml``."""
    return PackConfig.from_pyproject(path, overrides=overrides)
