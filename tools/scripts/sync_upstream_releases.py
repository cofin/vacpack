"""Monitor upstream Python, companion runtime, and Linux LTS releases and sync pinned digests."""

import argparse
import ast
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Optional

from vacpack.distro import PBS_SUPPORTED_VERSIONS
from vacpack.targets import PBS_RELEASE_TAG, PYTHON_MINOR, TARGET_SPECS

__all__ = (
    "ALLOWED_HOSTS",
    "LINUX_DISTROS",
    "SyncResult",
    "check_linux_releases",
    "main",
    "parse_bun_shasums",
    "parse_node_shasums",
    "parse_pbs_sha256sums",
    "render_pr_report",
    "rewrite_distro_file",
    "rewrite_runtimes_file",
    "rewrite_targets_file",
)

ALLOWED_HOSTS: Final[frozenset[str]] = frozenset({
    "api.github.com",
    "endoflife.date",
    "github.com",
    "nodejs.org",
    "objects.githubusercontent.com",
    "quay.io",
    "release-assets.githubusercontent.com",
})
LINUX_DISTROS: Final[tuple[str, ...]] = ("ubuntu", "debian", "rhel", "alpine")
_NODE_LTS_MAJOR: Final[int] = 26
_MANYLINUX_TAGS_URL: Final[str] = (
    "https://quay.io/api/v1/repository/pypa/manylinux_2_28_x86_64/tag/?limit=10&onlyActiveTags=true"
)
_MANYLINUX_TAG_RE: Final[re.Pattern[str]] = re.compile(r"^\d{4}\.\d{2}\.\d{2}-\d+$")
_HTTP_TIMEOUT_SECS: Final[int] = 30
_SHA256_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")
_RELEASE_TAG_RE: Final[re.Pattern[str]] = re.compile(r"^\d{8}$")
_VERSION_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc)\d+)?$")
_FILENAME_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9._-]+$")
_PBS_LINE_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?P<sha>[0-9a-f]{64})\s+\*?cpython-(?P<full>\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?)\+(?P<tag>\d{8})-(?P<triple>[a-z0-9_]+-[a-z0-9_]+-[a-z0-9_]+(?:-[a-z0-9_]+)?)-install_only_stripped\.tar\.gz$"
)
_PBS_ALT_LINE_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?P<sha>[0-9a-f]{64})\s+\*?cpython-(?P<full>\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?)\+(?P<tag>\d{8})-(?P<triple>[a-z0-9_]+-[a-z0-9_]+-[a-z0-9_]+(?:-[a-z0-9_]+)?)-freethreaded-install_only_stripped\.tar\.gz$"
)
_SHASUM_LINE_RE: Final[re.Pattern[str]] = re.compile(r"^(?P<sha>[0-9a-f]{64})\s+\*?(?P<filename>\S+)$")

_BUN_TARGET_FILES: Final[dict[str, str]] = {
    "x86_64-unknown-linux-gnu": "bun-linux-x64.zip",
    "aarch64-unknown-linux-gnu": "bun-linux-aarch64.zip",
    "x86_64-unknown-linux-musl": "bun-linux-x64-musl.zip",
    "aarch64-unknown-linux-musl": "bun-linux-aarch64-musl.zip",
    "x86_64-apple-darwin": "bun-darwin-x64.zip",
    "aarch64-apple-darwin": "bun-darwin-aarch64.zip",
    "x86_64-pc-windows-msvc": "bun-windows-x64.zip",
    "aarch64-pc-windows-msvc": "bun-windows-aarch64.zip",
}

_NODE_TARGET_SUFFIXES: Final[dict[str, str]] = {
    "x86_64-unknown-linux-gnu": "linux-x64.tar.gz",
    "aarch64-unknown-linux-gnu": "linux-arm64.tar.gz",
    "x86_64-unknown-linux-musl": "linux-x64-musl.tar.gz",
    "x86_64-apple-darwin": "darwin-x64.tar.gz",
    "aarch64-apple-darwin": "darwin-arm64.tar.gz",
    "x86_64-pc-windows-msvc": "win-x64.zip",
    "aarch64-pc-windows-msvc": "win-arm64.zip",
}


@dataclass
class SyncResult:
    """Summary of upstream pin and Linux release watch checks."""

    changed_files: list[str] = field(default_factory=list)
    pbs_tag: Optional[str] = None
    pbs_versions: dict[str, str] = field(default_factory=dict)
    bun_version: Optional[str] = None
    node_version: Optional[str] = None
    advisories: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _validate_https_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        msg = f"Refusing unapproved URL: {url!r}"
        raise ValueError(msg)


def _fetch_text(url: str) -> str:
    _validate_https_url(url)
    req_headers = {"User-Agent": "vacpack-upstream-sync/1.0"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token and urllib.parse.urlparse(url).hostname == "api.github.com":
        req_headers["Authorization"] = f"Bearer {token}"
        req_headers["Accept"] = "application/vnd.github+json"
        req_headers["X-GitHub-Api-Version"] = "2022-11-28"
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT_SECS) as resp:
        return str(resp.read().decode("utf-8"))


def _fetch_json(url: str) -> object:
    return json.loads(_fetch_text(url))


def _minor_key(full_version: str, *, freethreaded: bool) -> str:
    major, minor, *_ = full_version.split(".")
    return f"{major}.{minor}t" if freethreaded else f"{major}.{minor}"


def _match_pbs_line(line: str, release_tag: str) -> Optional[tuple[str, str, str, bool]]:
    match = _PBS_ALT_LINE_RE.match(line)
    freethreaded = True
    if match is None:
        match = _PBS_LINE_RE.match(line)
        if match is None:
            return None
        freethreaded = False
    if match.group("tag") != release_tag:
        return None
    return match.group("full"), match.group("triple"), match.group("sha").lower(), freethreaded


def parse_pbs_sha256sums(
    text: str,
    release_tag: str,
    versions: Sequence[str] = PBS_SUPPORTED_VERSIONS,
    triples: Optional[Sequence[str]] = None,
) -> tuple[dict[str, tuple[str, str]], dict[tuple[str, str], str], list[str]]:
    """Parse a ``python-build-standalone`` ``SHA256SUMS`` file and fail closed on missing entries."""
    target_triples = tuple(triples) if triples is not None else tuple(TARGET_SPECS.keys())
    wanted_versions = set(versions)
    wanted_triples = set(target_triples)
    full_versions: dict[str, tuple[str, str]] = {}
    hashes: dict[tuple[str, str], str] = {}
    extra_minors: set[str] = set()
    extra_linux_triples: set[str] = set()

    for raw_line in text.splitlines():
        parsed = _match_pbs_line(raw_line.strip(), release_tag)
        if parsed is None:
            continue
        full, triple, sha, freethreaded = parsed
        minor = _minor_key(full, freethreaded=freethreaded)
        suffix = "-freethreaded" if freethreaded else ""

        if minor not in wanted_versions:
            extra_minors.add(minor)
            continue
        if triple not in wanted_triples:
            if "linux" in triple:
                extra_linux_triples.add(triple)
            continue
        full_versions[minor] = (full, suffix)
        hashes[(minor, triple)] = sha

    missing = [f"{ver}/{triple}" for ver in versions for triple in target_triples if (ver, triple) not in hashes]
    if missing:
        sample = ", ".join(missing[:6])
        msg = f"Missing {len(missing)} python-build-standalone SHA-256 entries for {release_tag}: {sample}"
        raise ValueError(msg)

    ordered_versions = {ver: full_versions[ver] for ver in versions}
    ordered_hashes = {(ver, triple): hashes[(ver, triple)] for ver in versions for triple in target_triples}
    advisories: list[str] = []
    if extra_minors:
        tracks = ", ".join(sorted(extra_minors))
        advisories.append(f"python-build-standalone {release_tag} includes additional Python tracks: {tracks}")
    if extra_linux_triples:
        triples_str = ", ".join(sorted(extra_linux_triples))
        advisories.append(f"python-build-standalone {release_tag} includes additional Linux triples: {triples_str}")
    return ordered_versions, ordered_hashes, advisories


def _require_match(pattern: re.Pattern[str], value: str, label: str) -> None:
    if not pattern.fullmatch(value):
        msg = f"Invalid {label}: {value!r}"
        raise ValueError(msg)


def rewrite_targets_file(
    content: str, *, release_tag: str, default_cpython_version: str, default_minor_hashes: Mapping[str, str]
) -> str:
    """Rewrite ``PBS_CPYTHON_VERSION``, ``PBS_RELEASE_TAG``, and ``_pbs_pin`` digests in ``targets.py``."""
    _require_match(_RELEASE_TAG_RE, release_tag, "release_tag")
    _require_match(_VERSION_RE, default_cpython_version, "default_cpython_version")
    ver_line = f'PBS_CPYTHON_VERSION: Final[str] = "{default_cpython_version}"'
    tag_line = f'PBS_RELEASE_TAG: Final[str] = "{release_tag}"'
    updated, ver_count = re.subn(r'PBS_CPYTHON_VERSION: Final\[str\] = "[^"]+"', lambda _m: ver_line, content, count=1)
    updated, tag_count = re.subn(r'PBS_RELEASE_TAG: Final\[str\] = "[^"]+"', lambda _m: tag_line, updated, count=1)
    if ver_count != 1 or tag_count != 1:
        msg = "Failed to locate PBS_CPYTHON_VERSION or PBS_RELEASE_TAG in targets.py"
        raise ValueError(msg)

    for triple, sha in default_minor_hashes.items():
        if not _SHA256_RE.fullmatch(sha):
            msg = f"Invalid SHA-256 for {triple}: {sha!r}"
            raise ValueError(msg)
        pattern = re.compile(rf'(_pbs_pin\(\s*"{re.escape(triple)}",\s*")[0-9a-f]{{64}}("\s*\))', re.MULTILINE)
        updated, count = pattern.subn(
            lambda match, digest=sha: f"{match.group(1)}{digest}{match.group(2)}", updated, count=1
        )
        if count != 1:
            msg = f"Failed to locate _pbs_pin entry for {triple} in targets.py"
            raise ValueError(msg)
    return updated


def rewrite_distro_file(
    content: str, *, full_versions: Mapping[str, tuple[str, str]], hashes: Mapping[tuple[str, str], str]
) -> str:
    """Rewrite ``_PBS_FULL_VERSIONS`` and ``_PBS_SHA256`` tables in ``distro.py``."""
    ver_lines = ["_PBS_FULL_VERSIONS: Final[dict[str, tuple[str, str]]] = {"]
    for minor, (full, suffix) in full_versions.items():
        _require_match(_VERSION_RE, full, f"CPython version for {minor}")
        if suffix not in {"", "-freethreaded"}:
            msg = f"Invalid CPython flavor suffix for {minor}: {suffix!r}"
            raise ValueError(msg)
        ver_lines.append(f'    "{minor}": ("{full}", "{suffix}"),')
    ver_lines.append("}")
    ver_block = "\n".join(ver_lines)

    sha_lines = ["_PBS_SHA256: Final[dict[tuple[str, str], str]] = {"]
    for (minor, triple), sha in hashes.items():
        if not _SHA256_RE.fullmatch(sha):
            msg = f"Invalid SHA-256 for ({minor}, {triple}): {sha!r}"
            raise ValueError(msg)
        sha_lines.append(f'    ("{minor}", "{triple}"): "{sha}",')
    sha_lines.append("}")
    sha_block = "\n".join(sha_lines)

    updated, ver_count = re.subn(
        r"_PBS_FULL_VERSIONS: Final\[dict\[str, tuple\[str, str\]\]\] = \{.*?\n\}",
        lambda _m: ver_block,
        content,
        count=1,
        flags=re.DOTALL,
    )
    updated, sha_count = re.subn(
        r"_PBS_SHA256: Final\[dict\[tuple\[str, str\], str\]\] = \{.*?\n\}",
        lambda _m: sha_block,
        updated,
        count=1,
        flags=re.DOTALL,
    )
    if ver_count != 1 or sha_count != 1:
        msg = "Failed to locate _PBS_FULL_VERSIONS or _PBS_SHA256 in distro.py"
        raise ValueError(msg)
    return updated


def _parse_shasum_table(text: str) -> dict[str, str]:
    table: dict[str, str] = {}
    for raw_line in text.splitlines():
        match = _SHASUM_LINE_RE.match(raw_line.strip())
        if match is not None:
            table[match.group("filename")] = match.group("sha").lower()
    return table


def parse_bun_shasums(text: str) -> dict[str, tuple[str, str]]:
    """Parse ``oven-sh/bun`` ``SHASUMS256.txt`` and fail closed unless all pinned targets exist."""
    table = _parse_shasum_table(text)
    pins: dict[str, tuple[str, str]] = {}
    missing: list[str] = []
    for triple, filename in _BUN_TARGET_FILES.items():
        sha = table.get(filename)
        if sha is None:
            missing.append(filename)
        else:
            pins[triple] = (filename, sha)
    if missing:
        msg = f"Missing bun SHASUMS256 entries: {', '.join(missing)}"
        raise ValueError(msg)
    return pins


def parse_node_shasums(text: str, version: str) -> dict[str, tuple[str, str]]:
    """Parse ``nodejs.org`` ``SHASUMS256.txt`` for ``version`` and fail closed on missing targets."""
    table = _parse_shasum_table(text)
    pins: dict[str, tuple[str, str]] = {}
    missing: list[str] = []
    for triple, suffix in _NODE_TARGET_SUFFIXES.items():
        filename = f"node-v{version}-{suffix}"
        sha = table.get(filename)
        if sha is None:
            missing.append(filename)
        else:
            pins[triple] = (filename, sha)
    if missing:
        msg = f"Missing Node.js v{version} SHASUMS256 entries: {', '.join(missing)}"
        raise ValueError(msg)
    return pins


def _read_runtime_pins(
    content: str, ver_const: str, pins_const: str
) -> tuple[Optional[str], Optional[dict[str, tuple[str, str]]]]:
    ver_match = re.search(rf'{re.escape(ver_const)}: Final\[str\] = "([^"]+)"', content)
    pins_match = re.search(
        rf"{re.escape(pins_const)}: Final\[dict\[str, tuple\[str, str\]\]\] = (\{{.*?\n\}})", content, flags=re.DOTALL
    )
    current_ver = ver_match.group(1) if ver_match is not None else None
    current_pins: Optional[dict[str, tuple[str, str]]] = None
    if pins_match is not None:
        parsed = ast.literal_eval(pins_match.group(1))
        if isinstance(parsed, dict):
            current_pins = {str(k): (str(v[0]), str(v[1])) for k, v in parsed.items()}
    return current_ver, current_pins


def rewrite_runtimes_file(
    content: str,
    *,
    bun_version: Optional[str] = None,
    bun_pins: Optional[Mapping[str, tuple[str, str]]] = None,
    node_version: Optional[str] = None,
    node_pins: Optional[Mapping[str, tuple[str, str]]] = None,
) -> str:
    """Rewrite ``bun`` and/or ``node`` default versions and pin tables in ``runtimes.py``."""
    updated = content
    sections = (
        ("BUN_DEFAULT_VERSION", "_BUN_PINS", bun_version, bun_pins),
        ("NODE_DEFAULT_VERSION", "_NODE_PINS", node_version, node_pins),
    )
    for ver_const, pins_const, version, pins in sections:
        if version is None or pins is None:
            continue
        _require_match(_VERSION_RE, version, ver_const)
        ver_line = f'{ver_const}: Final[str] = "{version}"'
        updated, count = re.subn(
            rf'{re.escape(ver_const)}: Final\[str\] = "[^"]+"', lambda _m, line=ver_line: line, updated, count=1
        )
        if count != 1:
            msg = f"Failed to locate {ver_const} in runtimes.py"
            raise ValueError(msg)
        lines = [f"{pins_const}: Final[dict[str, tuple[str, str]]] = {{"]
        for triple, (filename, sha) in pins.items():
            _require_match(_FILENAME_RE, filename, f"{pins_const} filename for {triple}")
            _require_match(_SHA256_RE, sha, f"{pins_const} SHA-256 for {triple}")
            lines.append(f'    "{triple}": ("{filename}", "{sha}"),')
        lines.append("}")
        pins_block = "\n".join(lines)
        updated, pcount = re.subn(
            rf"{re.escape(pins_const)}: Final\[dict\[str, tuple\[str, str\]\]\] = \{{.*?\n\}}",
            lambda _m, block=pins_block: block,
            updated,
            count=1,
            flags=re.DOTALL,
        )
        if pcount != 1:
            msg = f"Failed to locate {pins_const} in runtimes.py"
            raise ValueError(msg)
    return updated


def _latest_distro_cycle(distro: str, entries: Sequence[Mapping[str, Any]]) -> Optional[str]:
    for entry in entries:
        cycle = str(entry.get("cycle", "")).strip()
        if not cycle:
            continue
        if distro == "ubuntu" and not bool(entry.get("lts")):
            continue
        return cycle
    return None


def check_linux_releases(
    watch_state: Mapping[str, Any], *, fetch_json: Callable[[str], object] = _fetch_json
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Check ``pypa/manylinux`` and enterprise Linux LTS releases against ``watch_state``."""
    updated_state: dict[str, Any] = {
        "glibc_baseline": str(watch_state.get("glibc_baseline", "2.28")),
        "manylinux_tag": str(watch_state.get("manylinux_tag", "")),
        "linux_lts": dict(watch_state.get("linux_lts", {})),
    }
    advisories: list[str] = []
    warnings: list[str] = []

    try:
        manylinux_rel = fetch_json(_MANYLINUX_TAGS_URL)
        tags = manylinux_rel.get("tags", []) if isinstance(manylinux_rel, Mapping) else []
        latest_tag = next(
            (
                str(item.get("name", "")).strip()
                for item in tags
                if isinstance(item, Mapping) and _MANYLINUX_TAG_RE.fullmatch(str(item.get("name", "")).strip())
            ),
            "",
        )
        if latest_tag and latest_tag != updated_state["manylinux_tag"]:
            advisories.append(
                f"New pypa/manylinux release detected: `{updated_state['manylinux_tag'] or 'unset'}` -> `{latest_tag}` "
                f"(current glibc ceiling: `{updated_state['glibc_baseline']}`)"
            )
            updated_state["manylinux_tag"] = latest_tag
    except (OSError, ValueError, urllib.error.URLError) as exc:
        warnings.append(f"Could not check pypa/manylinux latest release: {exc}")

    for distro in LINUX_DISTROS:
        try:
            payload = fetch_json(f"https://endoflife.date/api/{distro}.json")
            if not isinstance(payload, list):
                continue
            latest_cycle = _latest_distro_cycle(distro, payload)
            prev_cycle = str(updated_state["linux_lts"].get(distro, ""))
            if latest_cycle and latest_cycle != prev_cycle:
                advisories.append(
                    f"New Linux LTS/stable release for `{distro}`: `{prev_cycle or 'unset'}` -> `{latest_cycle}` "
                    f"(review `max_glibc` and `uv_platform` defaults if needed)"
                )
                updated_state["linux_lts"][distro] = latest_cycle
        except (OSError, ValueError, urllib.error.URLError) as exc:
            warnings.append(f"Could not check Linux release feed for {distro}: {exc}")

    return updated_state, advisories, warnings


def _sync_pbs(repo_root: Path, result: SyncResult, *, apply: bool) -> None:
    rel = _fetch_json("https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest")
    if not isinstance(rel, Mapping) or "tag_name" not in rel:
        msg = "Unexpected GitHub release payload for python-build-standalone"
        raise ValueError(msg)
    tag = str(rel["tag_name"]).strip()
    _require_match(_RELEASE_TAG_RE, tag, "python-build-standalone release tag")
    if tag == PBS_RELEASE_TAG:
        return
    sums_url = f"https://github.com/astral-sh/python-build-standalone/releases/download/{tag}/SHA256SUMS"
    full_versions, hashes, advisories = parse_pbs_sha256sums(_fetch_text(sums_url), tag)
    result.pbs_tag = tag
    result.pbs_versions = {minor: full for minor, (full, _suffix) in full_versions.items()}
    result.advisories.extend(advisories)

    targets_path = repo_root / "src" / "py" / "vacpack" / "targets.py"
    distro_path = repo_root / "src" / "py" / "vacpack" / "distro.py"
    default_full, _ = full_versions[PYTHON_MINOR]
    default_hashes = {triple: hashes[(PYTHON_MINOR, triple)] for triple in TARGET_SPECS}
    new_targets = rewrite_targets_file(
        targets_path.read_text(encoding="utf-8"),
        release_tag=tag,
        default_cpython_version=default_full,
        default_minor_hashes=default_hashes,
    )
    new_distro = rewrite_distro_file(
        distro_path.read_text(encoding="utf-8"), full_versions=full_versions, hashes=hashes
    )
    if new_targets != targets_path.read_text(encoding="utf-8"):
        result.changed_files.append("src/py/vacpack/targets.py")
        if apply:
            targets_path.write_text(new_targets, encoding="utf-8")
    if new_distro != distro_path.read_text(encoding="utf-8"):
        result.changed_files.append("src/py/vacpack/distro.py")
        if apply:
            distro_path.write_text(new_distro, encoding="utf-8")


def _sync_js_runtimes(repo_root: Path, result: SyncResult, *, apply: bool) -> None:
    runtimes_path = repo_root / "src" / "py" / "vacpack" / "runtimes.py"
    original = runtimes_path.read_text(encoding="utf-8")
    current_bun_ver, current_bun_pins = _read_runtime_pins(original, "BUN_DEFAULT_VERSION", "_BUN_PINS")
    current_node_ver, current_node_pins = _read_runtime_pins(original, "NODE_DEFAULT_VERSION", "_NODE_PINS")
    bun_version: Optional[str] = None
    bun_pins: Optional[dict[str, tuple[str, str]]] = None
    node_version: Optional[str] = None
    node_pins: Optional[dict[str, tuple[str, str]]] = None

    try:
        bun_rel = _fetch_json("https://api.github.com/repos/oven-sh/bun/releases/latest")
        if isinstance(bun_rel, Mapping) and "tag_name" in bun_rel:
            raw_tag = str(bun_rel["tag_name"]).strip()
            candidate_bun = raw_tag.removeprefix("bun-v").removeprefix("v")
            _require_match(_VERSION_RE, candidate_bun, "bun version")
            bun_url = f"https://github.com/oven-sh/bun/releases/download/{raw_tag}/SHASUMS256.txt"
            fetched_bun_pins = parse_bun_shasums(_fetch_text(bun_url))
            if candidate_bun != current_bun_ver or fetched_bun_pins != current_bun_pins:
                bun_version = candidate_bun
                bun_pins = fetched_bun_pins
                result.bun_version = candidate_bun
        else:
            result.warnings.append("Skipped bun pin check: unexpected GitHub release payload")
    except (OSError, KeyError, ValueError, urllib.error.URLError) as exc:
        result.warnings.append(f"Skipped bun pin check: {exc}")

    try:
        node_index = _fetch_json("https://nodejs.org/dist/index.json")
        prefix = f"v{_NODE_LTS_MAJOR}."
        candidate_node = (
            next(
                (
                    str(item["version"]).lstrip("v")
                    for item in node_index
                    if isinstance(item, Mapping) and str(item.get("version", "")).startswith(prefix)
                ),
                None,
            )
            if isinstance(node_index, list)
            else None
        )
        if candidate_node:
            _require_match(_VERSION_RE, candidate_node, "Node.js version")
            node_url = f"https://nodejs.org/dist/v{candidate_node}/SHASUMS256.txt"
            fetched_node_pins = parse_node_shasums(_fetch_text(node_url), candidate_node)
            if candidate_node != current_node_ver or fetched_node_pins != current_node_pins:
                node_version = candidate_node
                node_pins = fetched_node_pins
                result.node_version = candidate_node
    except (OSError, KeyError, ValueError, urllib.error.URLError) as exc:
        result.warnings.append(f"Skipped Node.js pin check: {exc}")

    if bun_version is None and node_version is None:
        return
    updated = rewrite_runtimes_file(
        original, bun_version=bun_version, bun_pins=bun_pins, node_version=node_version, node_pins=node_pins
    )
    if updated != original:
        result.changed_files.append("src/py/vacpack/runtimes.py")
        if apply:
            runtimes_path.write_text(updated, encoding="utf-8")


def render_pr_report(result: SyncResult) -> str:
    """Render a concise Markdown pull request body summarizing upstream updates and advisories."""
    lines = ["## Upstream Runtime & Linux Release Sync", ""]
    if result.pbs_tag:
        lines.append(f"- **python-build-standalone**: `{PBS_RELEASE_TAG}` -> `{result.pbs_tag}`")
        for minor, full in sorted(result.pbs_versions.items()):
            lines.append(f"  - Python `{minor}`: `{full}`")
    if result.bun_version:
        lines.append(f"- **Bun companion runtime**: `{result.bun_version}`")
    if result.node_version:
        lines.append(f"- **Node.js LTS companion runtime**: `{result.node_version}`")
    if not (result.pbs_tag or result.bun_version or result.node_version):
        lines.append("- No runtime archive pin bumps in this run.")

    if result.advisories:
        lines.extend(["", "### Linux & Compatibility Advisories", ""])
        lines.extend(f"- {note}" for note in result.advisories)

    if result.warnings:
        lines.extend(["", "### Non-Fatal Check Warnings", ""])
        lines.extend(f"- {warn}" for warn in result.warnings)

    lines.extend([
        "",
        "### Reviewer Checklist",
        "",
        "- [ ] Verify updated SHA-256 digests against upstream `SHA256SUMS` / `SHASUMS256.txt`",
        "- [ ] Review Linux LTS / `pypa/manylinux` advisories against `max_glibc` (`2.28`) and `uv_platform` defaults",
        "- [ ] Confirm `make check` and cross-platform CI pass before merging",
        "",
    ])
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run upstream runtime and Linux release synchronization."""
    parser = argparse.ArgumentParser(description="Sync pinned upstream runtimes and monitor Linux LTS releases.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Check for updates without modifying repository files.")
    mode.add_argument("--apply", action="store_true", help="Apply verified pin and watch updates in place.")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd(), help="Repository root directory.")
    parser.add_argument("--report-out", type=Path, default=None, help="Optional path to write Markdown PR summary.")
    parser.add_argument("--skip-js-runtimes", action="store_true", help="Skip bun and Node.js pin checks.")
    parser.add_argument("--skip-linux-watch", action="store_true", help="Skip pypa/manylinux and Linux LTS checks.")
    args = parser.parse_args(argv)

    result = SyncResult()
    repo_root = args.repo_root.resolve()
    _sync_pbs(repo_root, result, apply=args.apply)
    if not args.skip_js_runtimes:
        _sync_js_runtimes(repo_root, result, apply=args.apply)

    if not args.skip_linux_watch:
        watch_path = repo_root / ".github" / "upstream-watch.json"
        current_state = json.loads(watch_path.read_text(encoding="utf-8")) if watch_path.is_file() else {}
        new_state, advisories, warnings = check_linux_releases(current_state)
        result.advisories.extend(advisories)
        result.warnings.extend(warnings)
        if new_state != current_state:
            result.changed_files.append(".github/upstream-watch.json")
            if args.apply:
                watch_path.write_text(f"{json.dumps(new_state, indent=2)}\n", encoding="utf-8")

    report = render_pr_report(result)
    if args.report_out is not None:
        args.report_out.write_text(report, encoding="utf-8")
    print(report)

    if args.check and result.changed_files:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
