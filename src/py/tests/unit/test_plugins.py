"""Unit tests for VacpackPlugin protocol and entry-point discovery."""

from types import SimpleNamespace

import pytest

from vacpack.exceptions import VacpackError
from vacpack.plugins import PLUGIN_ENTRYPOINT_GROUP, BaseVacpackPlugin, VacpackPlugin, discover_plugins


class _GoodPlugin(BaseVacpackPlugin):
    name = "good"


def test_discover_plugins_selectable_and_dict_entry_points(monkeypatch: pytest.MonkeyPatch) -> None:
    ep = SimpleNamespace(name="good", load=lambda: _GoodPlugin)

    class _Selectable:
        def select(self, *, group: str):
            return [ep] if group == PLUGIN_ENTRYPOINT_GROUP else []

    monkeypatch.setattr("vacpack.plugins.metadata.entry_points", _Selectable)
    plugins = discover_plugins()
    assert len(plugins) == 1
    assert isinstance(plugins[0], VacpackPlugin)
    assert plugins[0].name == "good"

    monkeypatch.setattr("vacpack.plugins.metadata.entry_points", lambda: {PLUGIN_ENTRYPOINT_GROUP: [ep]})
    plugins_py39 = discover_plugins()
    assert len(plugins_py39) == 1
    assert plugins_py39[0].name == "good"


def test_discover_plugins_rejects_invalid_or_broken_entry_points(monkeypatch: pytest.MonkeyPatch) -> None:
    bad_ep = SimpleNamespace(name="bad", load=object)
    monkeypatch.setattr("vacpack.plugins.metadata.entry_points", lambda: {PLUGIN_ENTRYPOINT_GROUP: [bad_ep]})
    with pytest.raises(VacpackError, match="does not implement VacpackPlugin"):
        discover_plugins()

    def _boom():
        msg = "boom"
        raise RuntimeError(msg)

    broken_ep = SimpleNamespace(name="broken", load=_boom)
    monkeypatch.setattr("vacpack.plugins.metadata.entry_points", lambda: {PLUGIN_ENTRYPOINT_GROUP: [broken_ep]})
    with pytest.raises(VacpackError, match="Failed to load vacpack plugin"):
        discover_plugins()

    class _ExplodingInitPlugin(BaseVacpackPlugin):
        name = "exploding"

        def __init__(self) -> None:
            msg = "init failed"
            raise RuntimeError(msg)

    init_ep = SimpleNamespace(name="exploding", load=lambda: _ExplodingInitPlugin)
    monkeypatch.setattr("vacpack.plugins.metadata.entry_points", lambda: {PLUGIN_ENTRYPOINT_GROUP: [init_ep]})
    with pytest.raises(VacpackError, match="exploding"):
        discover_plugins()
