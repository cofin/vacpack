"""Drop-in plugin protocol and entry-point discovery for vacpack."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Final, Optional, Protocol, cast, runtime_checkable

from vacpack.config import PackConfig, PackResult
from vacpack.exceptions import VacpackError
from vacpack.targets import TargetSpec
from vacpack.trailer import LaunchConfig

__all__ = (
    "PLUGIN_ENTRYPOINT_GROUP",
    "BaseVacpackPlugin",
    "PackContext",
    "PluginRegistry",
    "VacpackPlugin",
    "discover_plugins",
)

PLUGIN_ENTRYPOINT_GROUP: Final[str] = "vacpack.plugins"


@dataclass
class PackContext:
    """Mutable lifecycle context passed to ``VacpackPlugin`` hooks during packaging."""

    config: PackConfig
    target: TargetSpec
    work_dir: Path
    staging_dir: Path
    site_packages: Optional[Path] = None
    launch_config: Optional[LaunchConfig] = None
    path_prepend: list[str] = field(default_factory=list)
    extra_env: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, object] = field(default_factory=dict)


@runtime_checkable
class VacpackPlugin(Protocol):
    """Structural protocol for drop-in packaging plugins (for example ``litestar-vite`` or a desktop bundler)."""

    name: str

    def configure(self, config: PackConfig) -> PackConfig:
        """Transform or validate ``config`` before staging begins."""
        ...

    def before_stage(self, ctx: PackContext) -> None:
        """Run before base runtime and dependency staging."""
        ...

    def after_stage(self, ctx: PackContext) -> None:
        """Run after staging completes and before archiving or assembly."""
        ...

    def after_pack(self, ctx: PackContext, result: PackResult) -> None:
        """Run after archive and onefile outputs are written."""
        ...


class BaseVacpackPlugin:
    """Convenience no-op base class implementing ``VacpackPlugin`` hooks."""

    __slots__ = ()

    name: str = "unnamed"

    def configure(self, config: PackConfig) -> PackConfig:
        """Return ``config`` unchanged."""
        return config

    def before_stage(self, ctx: PackContext) -> None:
        """No-op pre-stage hook."""

    def after_stage(self, ctx: PackContext) -> None:
        """No-op post-stage hook."""

    def after_pack(self, ctx: PackContext, result: PackResult) -> None:
        """No-op post-pack hook."""


@runtime_checkable
class _SelectableEntryPoints(Protocol):
    def select(self, *, group: str) -> Iterable[metadata.EntryPoint]: ...


class PluginRegistry:
    """Discover, instantiate, and deduplicate ``VacpackPlugin`` instances."""

    __slots__ = ()

    @staticmethod
    def _select_entry_points(group: str) -> list[metadata.EntryPoint]:
        eps: object = metadata.entry_points()
        if isinstance(eps, _SelectableEntryPoints):
            return list(eps.select(group=group))
        if isinstance(eps, Mapping):
            selected = eps.get(group, ())
            return list(cast("Sequence[metadata.EntryPoint]", selected))
        return []

    @staticmethod
    def _instantiate(ep_name: str, loaded: object) -> VacpackPlugin:
        if isinstance(loaded, type):
            candidate: object = loaded()
        elif callable(loaded) and not isinstance(loaded, VacpackPlugin):
            candidate = loaded()
        else:
            candidate = loaded
        if not isinstance(candidate, VacpackPlugin):
            msg = f"Entry point {ep_name!r} in group {PLUGIN_ENTRYPOINT_GROUP!r} does not implement VacpackPlugin"
            raise VacpackError(msg)
        return candidate

    @classmethod
    def discover(cls) -> tuple[VacpackPlugin, ...]:
        """Discover and instantiate registered ``vacpack.plugins`` entry-point plugins."""
        selected = sorted(cls._select_entry_points(PLUGIN_ENTRYPOINT_GROUP), key=lambda ep: ep.name)
        plugins: list[VacpackPlugin] = []
        for ep in selected:
            ep_name = ep.name
            try:
                loaded = ep.load()
                plugins.append(cls._instantiate(ep_name, loaded))
            except VacpackError:
                raise
            except Exception as exc:
                msg = f"Failed to load vacpack plugin entry point {ep_name!r}: {exc}"
                raise VacpackError(msg) from exc
        return tuple(plugins)

    @classmethod
    def resolve(
        cls, *, discover: bool = True, explicit: Optional[Sequence[VacpackPlugin]] = None
    ) -> tuple[VacpackPlugin, ...]:
        """Merge discovered and explicit plugins with explicit plugins taking precedence by name."""
        by_name: dict[str, VacpackPlugin] = {}
        if discover:
            for plugin in cls.discover():
                by_name[plugin.name] = plugin
        if explicit:
            for plugin in explicit:
                by_name[plugin.name] = plugin
        return tuple(by_name.values())


def discover_plugins() -> tuple[VacpackPlugin, ...]:
    """Discover and instantiate registered ``vacpack.plugins`` entry-point plugins."""
    return PluginRegistry.discover()
