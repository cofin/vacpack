"""Offline unit tests for upstream runtime and Linux release monitoring."""

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from tools.scripts.sync_upstream_releases import (
    SyncResult,
    _sync_js_runtimes,
    check_linux_releases,
    parse_bun_shasums,
    parse_node_shasums,
    parse_pbs_sha256sums,
    render_pr_report,
    rewrite_distro_file,
    rewrite_runtimes_file,
    rewrite_targets_file,
)
from vacpack.distro import PBS_SUPPORTED_VERSIONS
from vacpack.runtimes import _BUN_PINS, _NODE_PINS, BUN_DEFAULT_VERSION, NODE_DEFAULT_VERSION
from vacpack.targets import TARGET_SPECS

_REPO_ROOT = Path(__file__).resolve().parents[4]


def _make_fake_pbs_sums(release_tag: str) -> str:
    full_map = {
        "3.11": ("3.11.16", False),
        "3.12": ("3.12.14", False),
        "3.13": ("3.13.16", False),
        "3.14": ("3.14.8", False),
        "3.14t": ("3.14.8", True),
        "3.15": ("3.15.0", False),
        "3.15t": ("3.15.0", True),
    }
    lines: list[str] = []
    counter = 0
    for minor in PBS_SUPPORTED_VERSIONS:
        full, freethreaded = full_map[minor]
        for triple in TARGET_SPECS:
            counter += 1
            sha = f"{counter:064x}"
            if freethreaded:
                lines.append(f"{sha}  cpython-{full}+{release_tag}-{triple}-freethreaded-install_only_stripped.tar.gz")
            else:
                lines.append(f"{sha}  cpython-{full}+{release_tag}-{triple}-install_only_stripped.tar.gz")
    lines.append(f"{'a' * 64}  cpython-3.16.0a1+{release_tag}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz")
    lines.append(f"{'b' * 64}  cpython-3.13.16+{release_tag}-riscv64-unknown-linux-gnu-install_only_stripped.tar.gz")
    return "\n".join(lines)


def test_parse_pbs_sha256sums_and_rewrite_targets_and_distro() -> None:
    sums = _make_fake_pbs_sums("20261201")
    full_versions, hashes, advisories = parse_pbs_sha256sums(sums, "20261201")

    assert full_versions["3.13"] == ("3.13.16", "")
    assert full_versions["3.14t"] == ("3.14.8", "-freethreaded")
    assert len(hashes) == len(PBS_SUPPORTED_VERSIONS) * len(TARGET_SPECS)
    assert any("3.16" in note for note in advisories)
    assert any("riscv64-unknown-linux-gnu" in note for note in advisories)

    targets_src = (_REPO_ROOT / "src" / "py" / "vacpack" / "targets.py").read_text(encoding="utf-8")
    default_hashes = {triple: hashes[("3.13", triple)] for triple in TARGET_SPECS}
    updated_targets = rewrite_targets_file(
        targets_src, release_tag="20261201", default_cpython_version="3.13.16", default_minor_hashes=default_hashes
    )
    assert 'PBS_RELEASE_TAG: Final[str] = "20261201"' in updated_targets
    assert 'PBS_CPYTHON_VERSION: Final[str] = "3.13.16"' in updated_targets
    ast.parse(updated_targets)

    distro_src = (_REPO_ROOT / "src" / "py" / "vacpack" / "distro.py").read_text(encoding="utf-8")
    updated_distro = rewrite_distro_file(distro_src, full_versions=full_versions, hashes=hashes)
    assert '"3.13": ("3.13.16", ""),' in updated_distro
    assert f'("3.13", "x86_64-unknown-linux-gnu"): "{default_hashes["x86_64-unknown-linux-gnu"]}"' in updated_distro
    ast.parse(updated_distro)


def test_parse_pbs_sha256sums_fails_closed_when_entry_missing() -> None:
    lines = _make_fake_pbs_sums("20261201").splitlines()
    incomplete = "\n".join(line for line in lines if "aarch64-unknown-linux-musl" not in line)
    with pytest.raises(ValueError, match="Missing"):
        parse_pbs_sha256sums(incomplete, "20261201")


def test_parse_and_rewrite_bun_and_node_pins() -> None:
    bun_text = "\n".join([
        f"{'1' * 64}  bun-linux-x64.zip",
        f"{'2' * 64}  bun-linux-aarch64.zip",
        f"{'3' * 64}  bun-linux-x64-musl.zip",
        f"{'4' * 64}  bun-linux-aarch64-musl.zip",
        f"{'5' * 64}  bun-darwin-x64.zip",
        f"{'6' * 64}  bun-darwin-aarch64.zip",
        f"{'7' * 64}  bun-windows-x64.zip",
        f"{'8' * 64}  bun-windows-aarch64.zip",
    ])
    bun_pins = parse_bun_shasums(bun_text)
    assert len(bun_pins) == 8

    node_text = "\n".join([
        f"{'a' * 64}  node-v26.15.2-linux-x64.tar.gz",
        f"{'b' * 64}  node-v26.15.2-linux-arm64.tar.gz",
        f"{'0' * 64}  node-v26.15.2-linux-x64-musl.tar.gz",
        f"{'c' * 64}  node-v26.15.2-darwin-x64.tar.gz",
        f"{'d' * 64}  node-v26.15.2-darwin-arm64.tar.gz",
        f"{'e' * 64}  node-v26.15.2-win-x64.zip",
        f"{'f' * 64}  node-v26.15.2-win-arm64.zip",
    ])
    node_pins = parse_node_shasums(node_text, "26.15.2")
    assert len(node_pins) == 7

    runtimes_src = (_REPO_ROOT / "src" / "py" / "vacpack" / "runtimes.py").read_text(encoding="utf-8")
    updated = rewrite_runtimes_file(
        runtimes_src, bun_version="1.6.0", bun_pins=bun_pins, node_version="26.15.2", node_pins=node_pins
    )
    assert 'BUN_DEFAULT_VERSION: Final[str] = "1.6.0"' in updated
    assert 'NODE_DEFAULT_VERSION: Final[str] = "26.15.2"' in updated
    ast.parse(updated)


def test_check_linux_releases_and_render_report() -> None:
    fixtures: dict[str, Any] = {
        "https://quay.io/api/v1/repository/pypa/manylinux_2_28_x86_64/tag/?limit=10&onlyActiveTags=true": {
            "tags": [{"name": "latest"}, {"name": "2026.12.01-1"}, {"name": "2026.08.01-1"}]
        },
        "https://endoflife.date/api/ubuntu.json": [
            {"cycle": "26.10", "lts": False},
            {"cycle": "26.04", "lts": True},
            {"cycle": "24.04", "lts": True},
        ],
        "https://endoflife.date/api/debian.json": [{"cycle": "13"}],
        "https://endoflife.date/api/rhel.json": [{"cycle": "10"}],
        "https://endoflife.date/api/alpine.json": [{"cycle": "3.22"}],
    }
    live_state = json.loads((_REPO_ROOT / ".github" / "upstream-watch.json").read_text(encoding="utf-8"))
    assert {"glibc_baseline", "manylinux_tag", "linux_lts"} <= set(live_state)
    initial = {
        "glibc_baseline": "2.28",
        "manylinux_tag": "2026.08.01-1",
        "linux_lts": {"ubuntu": "24.04", "debian": "13", "rhel": "10", "alpine": "3.21"},
    }
    new_state, advisories, warnings = check_linux_releases(initial, fetch_json=fixtures.__getitem__)

    assert not warnings
    assert new_state["manylinux_tag"] == "2026.12.01-1"
    assert new_state["linux_lts"]["ubuntu"] == "26.04"
    assert new_state["linux_lts"]["alpine"] == "3.22"
    assert any("pypa/manylinux" in note for note in advisories)
    assert any("ubuntu" in note for note in advisories)

    report = render_pr_report(SyncResult(pbs_tag="20261201", pbs_versions={"3.13": "3.13.16"}, advisories=advisories))
    assert "python-build-standalone" in report
    assert "Linux & Compatibility Advisories" in report


def test_sync_js_runtimes_noop_when_unchanged_and_rejects_bad_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src_runtimes = _REPO_ROOT / "src" / "py" / "vacpack" / "runtimes.py"
    dst_runtimes = tmp_path / "src" / "py" / "vacpack" / "runtimes.py"
    dst_runtimes.parent.mkdir(parents=True)
    original = src_runtimes.read_text(encoding="utf-8")
    dst_runtimes.write_text(original, encoding="utf-8")

    bun_sums = "\n".join(f"{sha}  {fname}" for fname, sha in _BUN_PINS.values())
    node_sums = "\n".join(f"{sha}  {fname}" for fname, sha in _NODE_PINS.values())
    json_map: dict[str, object] = {
        "https://api.github.com/repos/oven-sh/bun/releases/latest": {"tag_name": f"bun-v{BUN_DEFAULT_VERSION}"},
        "https://nodejs.org/dist/index.json": [{"version": f"v{NODE_DEFAULT_VERSION}"}],
    }
    text_map = {
        f"https://github.com/oven-sh/bun/releases/download/bun-v{BUN_DEFAULT_VERSION}/SHASUMS256.txt": bun_sums,
        f"https://nodejs.org/dist/v{NODE_DEFAULT_VERSION}/SHASUMS256.txt": node_sums,
    }
    monkeypatch.setattr("tools.scripts.sync_upstream_releases._fetch_json", json_map.__getitem__)
    monkeypatch.setattr("tools.scripts.sync_upstream_releases._fetch_text", text_map.__getitem__)

    result = SyncResult()
    _sync_js_runtimes(tmp_path, result, apply=True)
    assert result.changed_files == []
    assert result.bun_version is None
    assert result.node_version is None
    assert result.warnings == []
    assert dst_runtimes.read_text(encoding="utf-8") == original

    targets_src = (_REPO_ROOT / "src" / "py" / "vacpack" / "targets.py").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid release_tag"):
        rewrite_targets_file(
            targets_src, release_tag="20261201;x", default_cpython_version="3.13.16", default_minor_hashes={}
        )
    with pytest.raises(ValueError, match="Invalid default_cpython_version"):
        rewrite_targets_file(
            targets_src, release_tag="20261201", default_cpython_version='3.13"', default_minor_hashes={}
        )
    with pytest.raises(ValueError, match="Invalid BUN_DEFAULT_VERSION"):
        rewrite_runtimes_file(original, bun_version="1.0.0\\n", bun_pins=_BUN_PINS)
