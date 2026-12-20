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

__all__ = (
    "AssetConfig",
    "BytecodeMode",
    "PackConfig",
    "PackResult",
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

    _VALID_KEYS: ClassVar[frozenset[str]] = frozenset({"max_glibc", "uv_platform"})

    uv_platform: Optional[str] = None
    max_glibc: Optional[tuple[int, int]] = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], *, section: str = "[tool.vacpack.targets]") -> "TargetOverride":
        """Construct a ``TargetOverride`` from a TOML mapping."""
        _check_keys(data, cls._VALID_KEYS, section)
        max_glibc = parse_glibc_version(data["max_glibc"]) if data.get("max_glibc") is not None else None
        uv_platform = str(data["uv_platform"]) if data.get("uv_platform") else None
        return cls(uv_platform=uv_platform, max_glibc=max_glibc)


@dataclass(frozen=True)
class PythonConfig:
    """Base Python distribution selection for staging."""

    _VALID_KEYS: ClassVar[frozenset[str]] = frozenset({
        "cache_dir",
        "local_path",
        "refresh",
        "sha256",
        "url",
        "version",
    })

    version: str = "3.13"
    local_path: Optional[Path] = None
    url: Optional[str] = None
    sha256: Optional[str] = None
    cache_dir: Optional[Path] = None
    refresh: bool = False

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], *, base_dir: Path) -> "PythonConfig":
        """Construct a ``PythonConfig`` from ``[tool.vacpack.python]``."""
        _check_keys(data, cls._VALID_KEYS, "[tool.vacpack.python]")
        return cls(
            version=str(data.get("version", "3.13")),
            local_path=_resolve_opt_path(data.get("local_path"), base_dir),
            url=str(data["url"]) if data.get("url") else None,
            sha256=str(data["sha256"]) if data.get("sha256") else None,
            cache_dir=_resolve_opt_path(data.get("cache_dir"), base_dir),
            refresh=bool(data.get("refresh", False)),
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
                    src_str, dst_str = item.split(":", 1)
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

    _VALID_KEYS: ClassVar[frozenset[str]] = frozenset({"bin_relpath", "local_path", "name", "sha256", "url", "version"})

    name: str
    version: Optional[str] = None
    local_path: Optional[Path] = None
    url: Optional[str] = None
    sha256: Optional[str] = None
    bin_relpath: Optional[str] = None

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
            local_path=_resolve_opt_path(data.get("local_path"), base_dir),
            url=str(data["url"]) if data.get("url") else None,
            sha256=str(data["sha256"]) if data.get("sha256") else None,
            bin_relpath=str(data["bin_relpath"]) if data.get("bin_relpath") else None,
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
        "app_name",
        "archive_output",
        "assets",
        "compile_bytecode",
        "dir_output",
        "discover_plugins",
        "env_prefix",
        "exec_relpath",
        "extra_env",
        "extra_index_urls",
        "find_links",
        "index_url",
        "launcher_path",
        "max_glibc",
        "module",
        "no_index",
        "offline",
        "onefile_output",
        "packages",
        "path_prepend",
        "project_dir",
        "python",
        "python_path",
        "python_script",
        "require_hashes",
        "requirements",
        "runtimes",
        "sign",
        "staging_dir",
        "target",
        "targets",
        "tauri_sidecar",
        "uv_platform",
        "verify_compat",
        "wheel",
        "working_dir",
    })

    app_name: str
    module: str = ""
    target: Optional[Union[str, TargetSpec]] = None
    staging_dir: Optional[Path] = None
    project_dir: Optional[Path] = None
    wheel: Optional[Path] = None
    requirements: Optional[Path] = None
    packages: tuple[str, ...] = ()
    python: PythonConfig = PythonConfig()
    assets: Optional[AssetConfig] = None
    runtimes: tuple[RuntimeConfig, ...] = ()
    dir_output: Optional[Path] = None
    archive_output: Optional[Path] = None
    onefile_output: Optional[Path] = None
    launcher_path: Optional[Path] = None
    env_prefix: str = ""
    extra_env: tuple[tuple[str, str], ...] = ()
    path_prepend: tuple[str, ...] = ()
    python_script: str = ""
    exec_relpath: str = ""
    working_dir: str = ""
    python_path: tuple[str, ...] = ()
    sign: SignConfig = SignConfig()
    verify_compat: bool = True
    tauri_sidecar: bool = False
    discover_plugins: bool = True
    allow_source: bool = False
    find_links: tuple[Path, ...] = ()
    offline: bool = False
    no_index: bool = False
    require_hashes: bool = False
    compile_bytecode: BytecodeMode = "none"
    index_url: Optional[str] = None
    extra_index_urls: tuple[str, ...] = ()
    uv_platform: Optional[str] = None
    max_glibc: Optional[tuple[int, int]] = None
    target_overrides: tuple[tuple[str, TargetOverride], ...] = ()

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
    def _infer_project_module(project_table: Mapping[str, Any], app_name: str) -> str:
        scripts = project_table.get("scripts")
        if isinstance(scripts, Mapping):
            target_script = scripts.get(app_name)
            if isinstance(target_script, str) and ":" in target_script:
                return target_script.split(":", 1)[0].strip()
            for value in scripts.values():
                if isinstance(value, str) and ":" in value:
                    return value.split(":", 1)[0].strip()
        return ""

    @classmethod
    def from_mapping(
        cls, data: Mapping[str, Any], *, base_dir: Path, project: Optional[Mapping[str, Any]] = None
    ) -> "PackConfig":
        """Build and validate a ``PackConfig`` from a ``[tool.vacpack]`` mapping."""
        _check_keys(data, cls._VALID_KEYS, "[tool.vacpack]")
        project_table = project or {}
        app_name = str(data.get("app_name") or project_table.get("name") or base_dir.name)
        module = str(data.get("module") or cls._infer_project_module(project_table, app_name))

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
        find_links = tuple(
            p if p.is_absolute() else (base_dir / p) for p in (Path(str(x)) for x in data.get("find_links", ()))
        )
        max_glibc = parse_glibc_version(data["max_glibc"]) if data.get("max_glibc") is not None else None

        return cls(
            app_name=app_name,
            module=module,
            target=str(data["target"]) if data.get("target") else None,
            staging_dir=_resolve_opt_path(data.get("staging_dir"), base_dir),
            project_dir=_resolve_opt_path(data.get("project_dir"), base_dir),
            wheel=_resolve_opt_path(data.get("wheel"), base_dir),
            requirements=_resolve_opt_path(data.get("requirements"), base_dir),
            packages=packages,
            python=python_spec,
            assets=asset_spec,
            runtimes=runtimes,
            dir_output=_resolve_opt_path(data.get("dir_output"), base_dir),
            archive_output=_resolve_opt_path(data.get("archive_output"), base_dir),
            onefile_output=_resolve_opt_path(data.get("onefile_output"), base_dir),
            launcher_path=_resolve_opt_path(data.get("launcher_path"), base_dir),
            env_prefix=str(data.get("env_prefix", "")),
            extra_env=extra_env,
            path_prepend=tuple(str(p) for p in data.get("path_prepend", ())),
            python_script=str(data.get("python_script", "")),
            exec_relpath=str(data.get("exec_relpath", "")),
            working_dir=str(data.get("working_dir", "")),
            python_path=tuple(str(p) for p in data.get("python_path", ())),
            sign=sign_cfg,
            verify_compat=bool(data.get("verify_compat", True)),
            tauri_sidecar=bool(data.get("tauri_sidecar", False)),
            discover_plugins=bool(data.get("discover_plugins", True)),
            allow_source=bool(data.get("allow_source", False)),
            find_links=find_links,
            offline=bool(data.get("offline", False)),
            no_index=bool(data.get("no_index", False)),
            require_hashes=bool(data.get("require_hashes", False)),
            compile_bytecode=cast("BytecodeMode", bytecode),
            index_url=str(data["index_url"]) if data.get("index_url") else None,
            extra_index_urls=tuple(str(u) for u in data.get("extra_index_urls", ())),
            uv_platform=str(data["uv_platform"]) if data.get("uv_platform") else None,
            max_glibc=max_glibc,
            target_overrides=tuple(target_overrides),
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
        return cls.from_mapping(merged, base_dir=toml_path.parent, project=project_table)

    def with_overrides(self, **changes: object) -> "PackConfig":
        """Return a validated copy of this spec with field overrides applied."""
        return replace(self, **cast("dict[str, Any]", changes)).validated()

    def validated(self) -> "PackConfig":
        """Validate required fields and mutually exclusive input modes."""
        if not self.app_name or self.app_name in {".", ".."} or any(ch in self.app_name for ch in "/\\ \t\r\n"):
            msg = f"Invalid app_name: {self.app_name!r}"
            raise VacpackError(msg)
        if not self.module and not self.python_script and not self.exec_relpath:
            msg = "PackConfig requires at least one of module, python_script, or exec_relpath"
            raise VacpackError(msg)
        if self.staging_dir is not None and (
            self.python.local_path is not None
            or self.python.url is not None
            or self.requirements is not None
            or self.wheel is not None
        ):
            msg = "staging_dir cannot be combined with python.local_path, python.url, wheel, or requirements"
            raise VacpackError(msg)
        if self.tauri_sidecar:
            _validate_tauri_basename(self.app_name)
        return self

    def effective_target_settings(self, target: TargetSpec) -> tuple[str, Optional[tuple[int, int]]]:
        """Resolve effective ``(uv_platform, max_glibc)`` for ``target``."""
        override_map = dict(self.target_overrides)
        per_target = override_map.get(target.target_triple)
        uv_platform = (
            (per_target.uv_platform if per_target is not None else None) or self.uv_platform or target.uv_platform
        )
        max_glibc = (
            per_target.max_glibc
            if per_target is not None and per_target.max_glibc is not None
            else (self.max_glibc if self.max_glibc is not None else target.max_glibc)
        )
        return uv_platform, max_glibc

    def sidecar_filename(self, target: TargetSpec) -> str:
        """Return the Tauri ``externalBin`` sidecar filename for ``self.app_name`` and ``target``."""
        return format_tauri_sidecar_name(self.app_name, target)


@dataclass(frozen=True)
class PackResult:
    """Outputs and cryptographic digests produced by a ``pack()`` execution."""

    __slots__ = (
        "app_name",
        "archive_path",
        "archive_sha256",
        "dir_path",
        "onefile_path",
        "onefile_sha256",
        "signature_path",
        "signed",
        "target",
    )

    app_name: str
    target: TargetSpec
    dir_path: Optional[Path]
    archive_path: Optional[Path]
    archive_sha256: Optional[str]
    onefile_path: Optional[Path]
    onefile_sha256: Optional[str]
    signature_path: Optional[Path]
    signed: bool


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
