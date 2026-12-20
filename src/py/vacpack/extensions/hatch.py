"""Lazy Hatchling builder extension registering ``vacpack`` and ``onefile`` build targets."""

import importlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final, Protocol, cast

from vacpack.config import PackConfig
from vacpack.exceptions import VacpackError
from vacpack.packer import pack
from vacpack.targets import TargetSpec

__all__ = ("HatchBuildRunner", "hatch_register_builder")

_HATCH_TARGET_KEYS: Final[frozenset[str]] = frozenset({
    "allow-ambiguous-features",
    "allow-direct-references",
    "artifacts",
    "build-targets",
    "bypass-selection",
    "core-metadata-version",
    "dependencies",
    "dev-mode-dirs",
    "dev-mode-exact",
    "directory",
    "editable-root",
    "exclude",
    "extra-metadata",
    "force-include",
    "hooks",
    "ignore-vcs",
    "include",
    "macos-max-compat",
    "only-include",
    "only-packages",
    "packages",
    "reproducible",
    "require-runtime-dependencies",
    "require-runtime-features",
    "shared-data",
    "shared-scripts",
    "skip-excluded-dirs",
    "sources",
    "strict-naming",
    "support-legacy",
    "versions",
})


def _hookimpl(func: Callable[..., Any]) -> Callable[..., Any]:
    try:
        plugin_mod = importlib.import_module("hatchling.plugin")
    except ModuleNotFoundError:
        hatch_impl_opts: dict[str, object] = {
            "wrapper": False,
            "hookwrapper": False,
            "optionalhook": False,
            "tryfirst": False,
            "trylast": False,
            "specname": None,
        }
        cast("Any", func).hatch_impl = hatch_impl_opts
        return func
    decorator = cast("Callable[[Callable[..., Any]], Callable[..., Any]]", plugin_mod.hookimpl)
    return decorator(func)


class _HatchBuilderLike(Protocol):
    root: str
    target_config: Mapping[str, Any]

    def build_onefile(self, directory: str, **build_data: object) -> str: ...
    def build_archive(self, directory: str, **build_data: object) -> str: ...
    def build_standard(self, directory: str, **build_data: object) -> str: ...


class HatchBuildRunner:
    """Bridge Hatchling builder target options onto ``PackConfig`` and ``pack()``."""

    __slots__ = ()

    @staticmethod
    def load_hatchling() -> tuple[Any, Any]:
        """Lazily import Hatchling builder base classes."""
        try:
            config_mod = importlib.import_module("hatchling.builders.config")
            iface_mod = importlib.import_module("hatchling.builders.plugin.interface")
        except ModuleNotFoundError as exc:
            msg = "Hatchling is required for Hatch build targets. Install with: pip install 'vacpack[hatch]'"
            raise VacpackError(msg) from exc
        return config_mod.BuilderConfig, iface_mod.BuilderInterface

    @staticmethod
    def run(root: Path, directory: str, target_config: dict[str, Any], version: str) -> str:
        """Build a vacpack ``onefile`` or ``archive`` artifact into ``directory``."""
        overrides: dict[str, object] = {
            key: value for key, value in target_config.items() if key not in _HATCH_TARGET_KEYS
        }
        spec = PackConfig.from_pyproject(root, overrides=overrides)
        target = spec.target if isinstance(spec.target, TargetSpec) else TargetSpec.resolve(spec.target)
        out_dir = Path(directory)
        out_dir.mkdir(parents=True, exist_ok=True)

        if version == "archive":
            archive_dest = spec.archive_output or (out_dir / f"{spec.app_name}-{target.target_triple}.tar.gz")
            result = pack(spec.with_overrides(archive_output=archive_dest, onefile_output=None))
            return str(result.archive_path or archive_dest)

        filename = (
            spec.sidecar_filename(target)
            if spec.tauri_sidecar
            else f"{spec.app_name}-{target.target_triple}{target.exe_suffix}"
        )
        onefile_dest = spec.onefile_output or (out_dir / filename)
        result = pack(spec.with_overrides(onefile_output=onefile_dest))
        return str(result.onefile_path or onefile_dest)

    @classmethod
    def create_builders(cls) -> list[type[Any]]:
        """Construct ``VacpackBuilder`` and ``OnefileBuilder`` subclasses on demand."""
        builder_config_cls, builder_interface_cls = cls.load_hatchling()
        config_subclass = cast("type[Any]", type("_VacpackBuilderConfig", (builder_config_cls,), {}))

        def _get_config_class(self: object) -> type[Any]:
            _ = self
            return config_subclass

        def _build_onefile(self: _HatchBuilderLike, directory: str, **build_data: object) -> str:
            _ = build_data
            return cls.run(Path(self.root), directory, dict(self.target_config), "onefile")

        def _build_archive(self: _HatchBuilderLike, directory: str, **build_data: object) -> str:
            _ = build_data
            return cls.run(Path(self.root), directory, dict(self.target_config), "archive")

        def _vacpack_version_api(self: _HatchBuilderLike) -> dict[str, Callable[..., str]]:
            return {"onefile": self.build_onefile, "archive": self.build_archive}

        def _onefile_version_api(self: _HatchBuilderLike) -> dict[str, Callable[..., str]]:
            return {"standard": self.build_standard}

        vacpack_builder = cast(
            "type[Any]",
            type(
                "VacpackBuilder",
                (builder_interface_cls,),
                {
                    "__doc__": "Hatch builder target producing vacpack onefile executables and relocatable archives.",
                    "PLUGIN_NAME": "vacpack",
                    "get_config_class": _get_config_class,
                    "get_version_api": _vacpack_version_api,
                    "build_onefile": _build_onefile,
                    "build_archive": _build_archive,
                },
            ),
        )
        onefile_builder = cast(
            "type[Any]",
            type(
                "OnefileBuilder",
                (builder_interface_cls,),
                {
                    "__doc__": "Hatch ``onefile`` builder target shorthand for ``hatch build -t onefile``.",
                    "PLUGIN_NAME": "onefile",
                    "get_config_class": _get_config_class,
                    "get_version_api": _onefile_version_api,
                    "build_standard": _build_onefile,
                },
            ),
        )
        return [vacpack_builder, onefile_builder]


@_hookimpl
def hatch_register_builder() -> list[type[Any]]:
    """Register ``vacpack`` and ``onefile`` builders with Hatchling's plugin hook."""
    return HatchBuildRunner.create_builders()
