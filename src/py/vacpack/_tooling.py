"""Lockfile detection, export, pure-Python readers, and multi-tool wheel build and install flows."""

import fnmatch
import json
import os
import re
import shlex
import shutil
import sys
import sysconfig
import tempfile
import urllib.parse
import zipfile
from collections import deque
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from email.parser import BytesParser
from pathlib import Path
from typing import Any, Final, Literal, Optional

from vacpack._markers import (
    MarkerValue,
    ParsedRequirement,
    RequirementsInfo,
    canonicalize_name,
    evaluate_marker,
    filter_requirements_for_target,
    parse_requirement_spec,
    pip_platform_tags,
    target_marker_env,
    version_matches_specifiers,
)
from vacpack.config import PackConfig, TomlReader
from vacpack.exceptions import VacpackError
from vacpack.targets import TargetSpec

__all__ = (
    "CommandResult",
    "DependencyContext",
    "DependencyRunResult",
    "DependencyRunner",
    "ToolHost",
    "classify_lockfile",
    "detect_lockfile",
    "expand_dependency_groups",
    "is_non_package_project",
    "redact_command",
)

LockfileKind = Literal["uv", "pylock", "pdm", "poetry", "pipenv", "requirements-lock", "requirements"]
InstallerName = Literal["uv", "pip"]
BuilderName = Literal["uv", "pdm", "poetry", "hatch", "pip", "build"]


@dataclass(frozen=True)
class CommandResult:
    """Captured exit status and text output of a subprocess invocation."""

    __slots__ = ("returncode", "stderr", "stdout")

    returncode: int
    stdout: str
    stderr: str


CommandRunner = Callable[[list[str], Optional[Path], Optional[dict[str, str]], str], CommandResult]
WhichFn = Callable[[str], Optional[str]]
HasModuleFn = Callable[[str], bool]
WheelValidator = Callable[[Path, TargetSpec], None]

_LOCKFILE_ORDER: Final[tuple[tuple[str, LockfileKind], ...]] = (
    ("pylock.toml", "pylock"),
    ("pdm.lock", "pdm"),
    ("poetry.lock", "poetry"),
    ("Pipfile.lock", "pipenv"),
    ("requirements.lock", "requirements-lock"),
    ("requirements.txt", "requirements"),
)
_EXACT_LOCKFILES: Final[dict[str, LockfileKind]] = {"uv.lock": "uv", **dict(_LOCKFILE_ORDER)}
_NO_EXTRAS_KINDS: Final[frozenset[str]] = frozenset({"pipenv", "requirements", "requirements-lock"})
_PLAIN_REQ_KINDS: Final[frozenset[str]] = frozenset({"requirements", "requirements-lock"})
_REQ_INCLUDE_FLAGS: Final[frozenset[str]] = frozenset({"-r", "--requirement", "-c", "--constraint"})
_REQ_LINK_FLAGS: Final[frozenset[str]] = frozenset({"-f", "--find-links"})
_REQ_PATH_FLAGS: Final[frozenset[str]] = frozenset({*_REQ_INCLUDE_FLAGS, *_REQ_LINK_FLAGS})
_REQ_INDEX_FLAGS: Final[frozenset[str]] = frozenset({"-i", "--index-url", "--extra-index-url"})
_REQ_SHORT_VALUE_FLAGS: Final[tuple[str, ...]] = ("-r", "-c", "-f", "-i")
_REQ_VALUE_FLAGS: Final[frozenset[str]] = frozenset({
    *_REQ_PATH_FLAGS,
    *_REQ_INDEX_FLAGS,
    "--no-binary",
    "--only-binary",
    "--all-releases",
    "--only-final",
    "--trusted-host",
    "--use-feature",
})
_REQ_BOOL_FLAGS: Final[frozenset[str]] = frozenset({
    "--no-index",
    "--prefer-binary",
    "--require-hashes",
    "--no-require-hashes",
    "--pre",
})
_EDITABLE_LINE_PREFIXES: Final[tuple[str, ...]] = ("--editable=", "--editable ", "-e")
_FREE_THREADED_MIN_PY: Final[tuple[int, int]] = (3, 13)
_URL_IN_ARG_RE: Final[re.Pattern[str]] = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s\"']+")
_METADATA_PARTS: Final[int] = 2
_MINOR_PARTS: Final[int] = 2
_MAX_WALK_STEPS: Final[int] = 500
_UNSUPPORTED_UV_SOURCES: Final[frozenset[str]] = frozenset({"directory", "editable", "git", "virtual"})
_UNSUPPORTED_VCS_KEYS: Final[frozenset[str]] = frozenset({"bzr", "editable", "git", "hg", "revision", "svn"})
_SELF_PATHS: Final[frozenset[str]] = frozenset({".", "./", ".\\"})


@dataclass(frozen=True)
class ToolHost:
    """Execution callbacks supplied by ``DistributionStager`` for subprocess isolation."""

    __slots__ = ("has_module", "python_executable", "run", "validate_wheel", "which")

    which: WhichFn
    run: CommandRunner
    has_module: HasModuleFn
    python_executable: str
    validate_wheel: WheelValidator

    def run_checked(
        self, cmd: list[str], *, cwd: Optional[Path] = None, env: Optional[dict[str, str]] = None, label: str
    ) -> CommandResult:
        """Run ``cmd`` and raise ``VacpackError`` when it exits non-zero."""
        result = self.run(cmd, cwd, env, label)
        if result.returncode != 0:
            snippet = (result.stderr or result.stdout or "").strip()
            formatted, _ = redact_command(cmd)
            msg = f"{label} command failed ({formatted}): {snippet}"
            raise VacpackError(msg)
        return result


@dataclass(frozen=True)
class DetectedLockfile:
    """Discovered or explicitly supplied lockfile and optional workspace root."""

    __slots__ = ("kind", "path", "workspace_root")

    path: Path
    kind: LockfileKind
    workspace_root: Optional[Path]


@dataclass(frozen=True)
class ExportedRequirements:
    """Requirements text exported from a lockfile or read directly from disk."""

    __slots__ = ("extra_find_links", "is_locked", "source", "text")

    text: str
    is_locked: bool
    extra_find_links: tuple[Path, ...]
    source: Path


@dataclass(frozen=True)
class DependencyContext:
    """Resolved target, cache, and tooling settings for one dependency run."""

    __slots__ = (
        "cache_root",
        "explicit_cache",
        "host",
        "is_native",
        "max_glibc",
        "min_macos",
        "python_executable",
        "python_full_version",
        "spec",
        "target",
        "uv_platform",
    )

    spec: PackConfig
    target: TargetSpec
    uv_platform: str
    max_glibc: Optional[tuple[int, int]]
    min_macos: Optional[tuple[int, int]]
    python_full_version: str
    python_executable: Optional[Path]
    is_native: bool
    cache_root: Path
    explicit_cache: bool
    host: ToolHost


@dataclass(frozen=True)
class DependencyRunResult:
    """Outcome of installing or downloading project dependencies."""

    __slots__ = ("installer", "lockfile", "wheels_dir")

    installer: Optional[str]
    lockfile: Optional[Path]
    wheels_dir: Optional[Path]


@dataclass(frozen=True)
class _WheelMeta:
    """Parsed metadata fields read from a wheel archive."""

    __slots__ = ("name", "provides_extras", "requires_dist", "version")

    name: str
    version: str
    provides_extras: tuple[str, ...]
    requires_dist: tuple[str, ...]


@dataclass(frozen=True)
class _ExportRequest:
    """Inputs controlling lockfile export and pure-Python lockfile readers."""

    __slots__ = (
        "all_extras",
        "base_env",
        "extras",
        "groups",
        "has_project_wheel",
        "project_dir",
        "project_name",
        "pyproject_doc",
        "raw_groups",
    )

    project_dir: Optional[Path]
    project_name: str
    pyproject_doc: Mapping[str, Any]
    extras: tuple[str, ...]
    all_extras: bool
    groups: tuple[str, ...]
    base_env: dict[str, MarkerValue]
    has_project_wheel: bool
    raw_groups: tuple[str, ...]


class _LockfileReader:
    """Export lockfiles via their native CLI or read them directly in Python."""

    __slots__ = ("_ctx", "_lock", "_req", "_tmp_dir")

    def __init__(self, ctx: DependencyContext, lock: DetectedLockfile, req: _ExportRequest, tmp_dir: Path) -> None:
        self._ctx = ctx
        self._lock = lock
        self._req = req
        self._tmp_dir = tmp_dir

    def export(self) -> ExportedRequirements:
        """Export or parse the configured lockfile into requirements text."""
        kind = self._lock.kind
        if kind in _NO_EXTRAS_KINDS and (self._req.extras or self._req.all_extras):
            msg = (
                f"--extra and --all-extras are not supported with {self._lock.path.name}. "
                "Export a requirements file with those extras or use a lockfile that records extras."
            )
            raise VacpackError(msg)
        if kind in _PLAIN_REQ_KINDS and self._req.groups:
            msg = (
                f"--group is not supported with {self._lock.path.name}. "
                "Use a lockfile that records dependency groups or pass --no-lock."
            )
            raise VacpackError(msg)
        if kind == "pylock":
            return self._read_pylock()
        if kind == "uv":
            return self._export_uv()
        if kind == "pdm":
            return self._export_pdm()
        if kind == "poetry":
            return self._export_poetry()
        if kind == "pipenv":
            return self._export_pipenv()
        return self._read_plain_requirements()

    def _read_plain_requirements(self) -> ExportedRequirements:
        if not self._lock.path.is_file():
            msg = f"Requirements file not found: {self._lock.path}"
            raise VacpackError(msg)
        text = self._lock.path.read_text(encoding="utf-8")
        return ExportedRequirements(
            text=text, is_locked=(self._lock.kind == "requirements-lock"), extra_find_links=(), source=self._lock.path
        )

    def _validate_pyproject_extras(self) -> tuple[str, ...]:
        doc = self._req.pyproject_doc
        if not doc or not self._req.extras:
            return self._req.extras
        project = doc.get("project")
        if isinstance(project, Mapping):
            dynamic = project.get("dynamic", ())
            if isinstance(dynamic, (list, tuple)) and "optional-dependencies" in dynamic:
                return self._req.extras
        tool = doc.get("tool")
        has_poetry = isinstance(tool, Mapping) and isinstance(tool.get("poetry"), Mapping)
        if not isinstance(project, Mapping) and not has_poetry:
            return self._req.extras
        available = _read_project_extras(doc)
        return _resolve_extras(available, self._req.extras, all_extras=False, source="pyproject.toml")

    def _export_uv(self) -> ExportedRequirements:
        uv_bin = self._ctx.host.which("uv")
        cwd = self._lock.workspace_root or self._lock.path.parent
        if (
            uv_bin is None
            or (self._lock.workspace_root is None and self._is_external_lockfile())
            or not (cwd / "pyproject.toml").is_file()
        ):
            return self._read_uv_lock()
        extras = self._validate_pyproject_extras()
        out_file = self._tmp_dir / "uv-export.txt"
        cmd = [
            uv_bin,
            "export",
            "--frozen",
            "--no-default-groups",
            "--no-editable",
            "--no-annotate",
            "--no-header",
            "--no-emit-project",
            "--no-color",
        ]
        if self._lock.workspace_root is not None and self._req.project_name:
            cmd.extend(["--package", self._req.project_name])
        if self._req.all_extras:
            cmd.append("--all-extras")
        else:
            for extra in extras:
                cmd.extend(["--extra", extra])
        for group in self._req.groups:
            cmd.extend(["--group", group])
        if self._ctx.spec.offline:
            cmd.append("--offline")
        if self._ctx.spec.effective_no_pypi:
            cmd.append("--no-index")
        if self._ctx.explicit_cache:
            cmd.extend(["--cache-dir", str(self._ctx.cache_root / "uv")])
        cmd.extend(["-o", str(out_file)])
        self._ctx.host.run_checked(cmd, cwd=cwd, env=_uv_env(), label="uv")
        return ExportedRequirements(
            text=out_file.read_text(encoding="utf-8"), is_locked=True, extra_find_links=(), source=self._lock.path
        )

    def _export_pdm(self) -> ExportedRequirements:
        pdm_bin = self._ctx.host.which("pdm")
        if pdm_bin is None:
            return self._read_pdm_lock()
        extras = self._validate_pyproject_extras()
        dev_groups = _read_pdm_dev_groups(self._req.pyproject_doc)
        has_dev_group = any(group in dev_groups for group in self._req.groups)
        out_file = self._tmp_dir / "pdm-export.txt"
        cmd = [pdm_bin, "export", "-f", "requirements", "--no-extras", "-L", str(self._lock.path), "-o", str(out_file)]
        if not has_dev_group:
            cmd.append("--prod")
        if self._req.all_extras:
            if has_dev_group:
                for extra in sorted(_read_project_extras(self._req.pyproject_doc)):
                    cmd.extend(["-G", extra])
            else:
                cmd.extend(["-G", ":all"])
        else:
            for extra in extras:
                cmd.extend(["-G", extra])
        for group in self._req.groups:
            cmd.extend(["-G", group])
        cwd = self._req.project_dir or self._lock.path.parent
        self._ctx.host.run_checked(cmd, cwd=cwd, label="pdm")
        return ExportedRequirements(
            text=out_file.read_text(encoding="utf-8"), is_locked=True, extra_find_links=(), source=self._lock.path
        )

    def _export_poetry(self) -> ExportedRequirements:
        poetry_bin = self._ctx.host.which("poetry")
        if poetry_bin is None or self._is_external_lockfile():
            return self._read_poetry_lock()
        extras = self._validate_pyproject_extras()
        out_file = self._tmp_dir / "poetry-export.txt"
        only_groups = ",".join(("main", *self._req.groups))
        cmd = [
            poetry_bin,
            "export",
            "--format",
            "requirements.txt",
            "--without-urls",
            "--only",
            only_groups,
            "--output",
            str(out_file),
        ]
        if self._req.all_extras:
            cmd.append("--all-extras")
        else:
            for extra in extras:
                cmd.extend(["--extras", extra])
        cwd = self._req.project_dir or self._lock.path.parent
        result = self._ctx.host.run(cmd, cwd, None, "poetry")
        if result.returncode == 0:
            return ExportedRequirements(
                text=out_file.read_text(encoding="utf-8"), is_locked=True, extra_find_links=(), source=self._lock.path
            )
        combined = f"{result.stderr}\n{result.stdout}".lower()
        if "export" in combined and ("not defined" in combined or "does not exist" in combined):
            return self._read_poetry_lock()
        snippet = (result.stderr or result.stdout or "").strip()
        formatted, _ = redact_command(cmd)
        msg = f"poetry command failed ({formatted}): {snippet}"
        raise VacpackError(msg)

    def _is_external_lockfile(self) -> bool:
        return self._req.project_dir is not None and self._req.project_dir.resolve() != self._lock.path.parent.resolve()

    def _export_pipenv(self) -> ExportedRequirements:
        pipenv_bin = self._ctx.host.which("pipenv")
        if pipenv_bin is None or self._is_external_lockfile():
            return self._read_pipfile_lock()
        cmd = [pipenv_bin, "requirements", "--hash"]
        if self._req.raw_groups:
            cmd.extend(["--categories", ",".join(("default", *self._req.raw_groups))])
        cwd = self._req.project_dir or self._lock.path.parent
        result = self._ctx.host.run_checked(cmd, cwd=cwd, label="pipenv")
        return ExportedRequirements(text=result.stdout, is_locked=True, extra_find_links=(), source=self._lock.path)

    def _read_pylock(self) -> ExportedRequirements:
        doc = TomlReader.load(self._lock.path)
        raw_extras = doc.get("extras", ())
        avail_extras = [str(item) for item in raw_extras] if isinstance(raw_extras, (list, tuple)) else []
        resolved_extras = _resolve_extras(
            avail_extras, self._req.extras, all_extras=self._req.all_extras, source=self._lock.path.name
        )
        resolved_extras = _expand_self_extras(
            self._req.project_name, _read_project_extras(self._req.pyproject_doc), resolved_extras
        )
        raw_groups = doc.get("dependency-groups", ())
        avail_groups = [str(item) for item in raw_groups] if isinstance(raw_groups, (list, tuple)) else []
        _validate_groups(avail_groups, self._req.groups, source=self._lock.path.name)
        env: dict[str, MarkerValue] = {
            **self._req.base_env,
            "extras": frozenset(resolved_extras),
            "dependency_groups": frozenset(self._req.groups),
        }
        lines: list[str] = []
        find_links: list[Path] = []
        for pkg in _as_mapping_list(doc.get("packages", ())):
            line = self._format_pylock_package(pkg, env, find_links)
            if line is not None:
                lines.append(line)
        return _build_export(sorted(lines), find_links, self._lock.path)

    def _format_pylock_package(
        self, pkg: Mapping[str, Any], env: Mapping[str, MarkerValue], find_links: list[Path]
    ) -> Optional[str]:
        name = str(pkg.get("name", "")).strip()
        if not name:
            return None
        canon = canonicalize_name(name)
        marker = pkg.get("marker")
        if isinstance(marker, str) and not evaluate_marker(marker, env):
            return None
        directory = pkg.get("directory")
        if isinstance(directory, Mapping):
            dir_path = str(directory.get("path", "")).strip()
            if dir_path in _SELF_PATHS or (self._req.project_name and canon == self._req.project_name):
                return None
            msg = f"Unsupported local directory dependency {name!r} in {self._lock.path.name}."
            raise VacpackError(msg)
        if self._req.has_project_wheel and self._req.project_name and canon == self._req.project_name:
            return None
        if "vcs" in pkg:
            msg = f"Unsupported VCS dependency {name!r} in {self._lock.path.name}."
            raise VacpackError(msg)
        hashes, direct_url = self._collect_pylock_artifacts(pkg, name, find_links)
        if direct_url:
            return _format_req_line(f"{name} @ {direct_url}", hashes)
        version = str(pkg.get("version", "")).strip()
        if version:
            return _format_req_line(f"{name}=={version}", hashes)
        msg = f"Package {name!r} in {self._lock.path.name} is missing a pinned version or wheel URL."
        raise VacpackError(msg)

    def _collect_pylock_artifacts(
        self, pkg: Mapping[str, Any], name: str, find_links: list[Path]
    ) -> tuple[list[str], Optional[str]]:
        hashes: list[str] = []
        wheels = _as_mapping_list(pkg.get("wheels", ()))
        for wheel in wheels:
            _append_hash_map(wheel.get("hashes"), hashes)
            wheel_path = wheel.get("path")
            if isinstance(wheel_path, str) and wheel_path.strip():
                find_links.append((self._lock.path.parent / wheel_path).resolve().parent)
        sdist = pkg.get("sdist")
        if isinstance(sdist, Mapping):
            _append_hash_map(sdist.get("hashes"), hashes)
        archive = pkg.get("archive")
        direct_url: Optional[str] = None
        if isinstance(archive, Mapping) and not wheels:
            _append_hash_map(archive.get("hashes"), hashes)
            arch_path = archive.get("path")
            if isinstance(arch_path, str) and arch_path.strip():
                if not arch_path.lower().endswith(".whl"):
                    msg = f"Unsupported local archive dependency {name!r} ({arch_path}) in {self._lock.path.name}."
                    raise VacpackError(msg)
                find_links.append((self._lock.path.parent / arch_path).resolve().parent)
            else:
                arch_url = archive.get("url")
                if isinstance(arch_url, str) and arch_url.strip():
                    direct_url = arch_url.strip()
        return hashes, direct_url

    def _read_uv_lock(self) -> ExportedRequirements:
        doc = TomlReader.load(self._lock.path)
        packages = _as_mapping_list(doc.get("package", ()))
        by_name: dict[str, list[tuple[int, Mapping[str, Any]]]] = {}
        for idx, pkg in enumerate(packages):
            by_name.setdefault(canonicalize_name(str(pkg.get("name", ""))), []).append((idx, pkg))
        root_idx, root_pkg = self._find_uv_root(packages, by_name)
        root_name = canonicalize_name(str(root_pkg.get("name", "")))
        opt_map = _canon_table(root_pkg.get("optional-dependencies"))
        dev_map = {**_canon_table(root_pkg.get("dev-dependencies")), **_canon_table(root_pkg.get("dependency-groups"))}
        avail_extras = set(opt_map) | set(_read_project_extras(self._req.pyproject_doc))
        resolved_extras = _resolve_extras(
            avail_extras, self._req.extras, all_extras=self._req.all_extras, source=self._lock.path.name
        )
        _validate_groups(dev_map, self._req.groups, source=self._lock.path.name)

        selected = self._walk_uv_graph((root_idx, root_pkg, root_name), by_name, resolved_extras, dev_map)
        find_links: list[Path] = []
        lines = [self._format_uv_package(pkg, find_links) for pkg in selected.values()]
        return _build_export(sorted(lines), find_links, self._lock.path)

    def _find_uv_root(
        self, packages: Sequence[Mapping[str, Any]], by_name: Mapping[str, list[tuple[int, Mapping[str, Any]]]]
    ) -> tuple[int, Mapping[str, Any]]:
        if self._req.project_name and self._req.project_name in by_name:
            return by_name[self._req.project_name][0]
        spec_name = canonicalize_name(self._ctx.spec.name) if self._ctx.spec.name else ""
        if spec_name and spec_name in by_name:
            return by_name[spec_name][0]
        rel_target = "."
        if self._req.project_dir is not None:
            try:
                rel = self._req.project_dir.resolve().relative_to(self._lock.path.parent.resolve()).as_posix()
                rel_target = rel or "."
            except ValueError:
                rel_target = "."
        for idx, pkg in enumerate(packages):
            source = pkg.get("source")
            if not isinstance(source, Mapping):
                continue
            for key in ("editable", "virtual", "directory"):
                if str(source.get(key, "")).strip() == rel_target:
                    return idx, pkg
        msg = f"Could not find project package in {self._lock.path.name}. Install 'uv' or pass --name."
        raise VacpackError(msg)

    def _walk_uv_graph(
        self,
        root: tuple[int, Mapping[str, Any], str],
        by_name: Mapping[str, list[tuple[int, Mapping[str, Any]]]],
        resolved_extras: Sequence[str],
        dev_map: Mapping[str, Any],
    ) -> dict[str, Mapping[str, Any]]:
        root_idx, root_pkg, _ = root
        queue: deque[tuple[int, Mapping[str, Any], Optional[str]]] = deque([(root_idx, root_pkg, None)])
        queue.extend((root_idx, root_pkg, extra) for extra in resolved_extras)
        visited: set[tuple[int, Optional[str]]] = set()
        selected: dict[str, Mapping[str, Any]] = {}
        extra_edges: list[Mapping[str, Any]] = []
        for group in self._req.groups:
            extra_edges.extend(_as_mapping_list(dev_map.get(group, ())))

        while queue or extra_edges:
            if extra_edges:
                edges = extra_edges
                extra_edges = []
            else:
                node_idx, node_pkg, node_extra = queue.popleft()
                if (node_idx, node_extra) in visited:
                    continue
                visited.add((node_idx, node_extra))
                if node_extra is None:
                    edges = _as_mapping_list(node_pkg.get("dependencies", ()))
                else:
                    opt = _canon_table(node_pkg.get("optional-dependencies"))
                    edges = _as_mapping_list(opt.get(node_extra, ()))
            for edge in edges:
                self._enqueue_uv_edge(edge, root, by_name, (queue, selected))
        return selected

    def _enqueue_uv_edge(
        self,
        edge: Mapping[str, Any],
        root: tuple[int, Mapping[str, Any], str],
        by_name: Mapping[str, list[tuple[int, Mapping[str, Any]]]],
        state: tuple[deque[tuple[int, Mapping[str, Any], Optional[str]]], dict[str, Mapping[str, Any]]],
    ) -> None:
        marker = edge.get("marker")
        if isinstance(marker, str) and not evaluate_marker(marker, self._req.base_env):
            return
        raw_name = str(edge.get("name", "")).strip()
        if not raw_name:
            return
        canon = canonicalize_name(raw_name)
        edge_extras = [canonicalize_name(str(item)) for item in edge.get("extra", ()) if str(item).strip()]
        root_idx, root_pkg, root_name = root
        queue, selected = state
        if canon == root_name:
            queue.extend((root_idx, root_pkg, ex) for ex in edge_extras)
            return
        pkg_idx, pkg = self._select_uv_candidate(raw_name, edge, by_name.get(canon, ()))
        existing = selected.get(canon)
        if existing is not None and existing.get("version") != pkg.get("version"):
            msg = f"Multiple versions of {raw_name!r} matched in {self._lock.path.name}. Install 'uv' to export it."
            raise VacpackError(msg)
        selected[canon] = pkg
        queue.append((pkg_idx, pkg, None))
        queue.extend((pkg_idx, pkg, ex) for ex in edge_extras)

    def _select_uv_candidate(
        self, raw_name: str, edge: Mapping[str, Any], candidates: Sequence[tuple[int, Mapping[str, Any]]]
    ) -> tuple[int, Mapping[str, Any]]:
        matched = list(candidates)
        if "version" in edge:
            matched = [pair for pair in matched if pair[1].get("version") == edge["version"]]
        if "source" in edge:
            matched = [pair for pair in matched if pair[1].get("source") == edge["source"]]
        if len(matched) > 1:
            filtered = [
                pair
                for pair in matched
                if not pair[1].get("resolution-markers")
                or any(evaluate_marker(str(m), self._req.base_env) for m in pair[1]["resolution-markers"])
            ]
            if filtered:
                matched = filtered
        if len(matched) != 1:
            msg = f"Could not resolve a single entry for {raw_name!r} in {self._lock.path.name}. Install 'uv'."
            raise VacpackError(msg)
        return matched[0]

    def _format_uv_package(self, pkg: Mapping[str, Any], find_links: list[Path]) -> str:
        name = str(pkg["name"])
        source = pkg.get("source")
        direct_url: Optional[str] = None
        if isinstance(source, Mapping):
            if any(key in source for key in _UNSUPPORTED_UV_SOURCES):
                msg = (
                    f"Unsupported local or VCS dependency {name!r} in {self._lock.path.name}. "
                    "Install 'uv' or pass a prebuilt wheel."
                )
                raise VacpackError(msg)
            src_path = source.get("path")
            if isinstance(src_path, str):
                _record_local_wheel(src_path, self._lock.path, name, find_links)
            src_url = source.get("url")
            if isinstance(src_url, str) and src_url.strip():
                direct_url = src_url.strip()
        hashes: list[str] = []
        for wheel in _as_mapping_list(pkg.get("wheels", ())):
            if isinstance(wheel.get("hash"), str):
                hashes.append(str(wheel["hash"]))
            if isinstance(wheel.get("path"), str):
                find_links.append((self._lock.path.parent / str(wheel["path"])).resolve().parent)
        sdist = pkg.get("sdist")
        if isinstance(sdist, Mapping) and isinstance(sdist.get("hash"), str):
            hashes.append(str(sdist["hash"]))
        if direct_url:
            return _format_req_line(f"{name} @ {direct_url}", hashes)
        return _format_req_line(f"{name}=={pkg['version']}", hashes)

    def _read_pdm_lock(self) -> ExportedRequirements:
        doc = TomlReader.load(self._lock.path)
        packages = _as_mapping_list(doc.get("package", ()))
        if any("groups" not in pkg for pkg in packages):
            msg = f"{self._lock.path.name} does not record package groups. Install 'pdm' or re-lock with PDM 2.10+."
            raise VacpackError(msg)
        dev_groups = _read_pdm_dev_groups(self._req.pyproject_doc)
        proj_extras = _read_project_extras(self._req.pyproject_doc)
        lock_groups = {canonicalize_name(str(g)) for pkg in packages for g in pkg.get("groups", ()) if str(g).strip()}
        avail_extras = set(proj_extras) if proj_extras else (lock_groups - {"default"} - dev_groups)
        resolved_extras = _resolve_extras(
            avail_extras, self._req.extras, all_extras=self._req.all_extras, source=self._lock.path.name
        )
        resolved_extras = _expand_self_extras(self._req.project_name, proj_extras, resolved_extras)
        _validate_groups(lock_groups | dev_groups, self._req.groups, source=self._lock.path.name)
        selected_groups = {"default", *resolved_extras, *self._req.groups}

        lines: list[str] = []
        find_links: list[Path] = []
        for pkg in packages:
            pkg_groups = {canonicalize_name(str(g)) for g in pkg.get("groups", ())}
            if not (pkg_groups & selected_groups):
                continue
            name = str(pkg.get("name", "")).strip()
            if self._req.project_name and canonicalize_name(name) == self._req.project_name:
                continue
            marker = pkg.get("marker")
            if isinstance(marker, str) and not evaluate_marker(marker, self._req.base_env):
                continue
            raw_path = pkg.get("path")
            if isinstance(raw_path, str) and raw_path.strip() in _SELF_PATHS:
                continue
            if any(bool(pkg.get(key)) for key in _UNSUPPORTED_VCS_KEYS):
                msg = f"Unsupported local or VCS dependency {name!r} in {self._lock.path.name}."
                raise VacpackError(msg)
            if isinstance(raw_path, str):
                _record_local_wheel(raw_path, self._lock.path, name, find_links)
            hashes = _collect_file_hashes(pkg.get("files", ()))
            lines.append(_format_req_line(f"{name}=={pkg['version']}", hashes))
        return _build_export(sorted(lines), find_links, self._lock.path)

    def _read_poetry_lock(self) -> ExportedRequirements:
        doc = TomlReader.load(self._lock.path)
        packages = _as_mapping_list(doc.get("package", ()))
        if any("groups" not in pkg for pkg in packages):
            msg = (
                f"{self._lock.path.name} is an older Poetry lockfile without package groups. "
                "Run 'poetry self add poetry-plugin-export' or re-lock with Poetry 2."
            )
            raise VacpackError(msg)
        lock_extras = _canon_table(doc.get("extras"))
        proj_extras = _read_project_extras(self._req.pyproject_doc)
        resolved_extras = _resolve_extras(
            set(lock_extras) | set(proj_extras),
            self._req.extras,
            all_extras=self._req.all_extras,
            source=self._lock.path.name,
        )
        resolved_extras = _expand_self_extras(self._req.project_name, proj_extras, resolved_extras)
        lock_groups = {canonicalize_name(str(g)) for pkg in packages for g in pkg.get("groups", ())}
        _validate_groups(lock_groups, self._req.groups, source=self._lock.path.name)
        selected_groups = {"main", *self._req.groups}
        allowed_optional = _poetry_optional_closure(lock_extras, packages, resolved_extras)

        lines: list[str] = []
        find_links: list[Path] = []
        for pkg in packages:
            line = self._format_poetry_package(pkg, selected_groups, resolved_extras, allowed_optional, find_links)
            if line is not None:
                lines.append(line)
        return _build_export(sorted(lines), find_links, self._lock.path)

    def _format_poetry_package(
        self,
        pkg: Mapping[str, Any],
        selected_groups: set[str],
        resolved_extras: Sequence[str],
        allowed_optional: set[str],
        find_links: list[Path],
    ) -> Optional[str]:
        pkg_groups = {canonicalize_name(str(g)) for g in pkg.get("groups", ())}
        active_groups = pkg_groups & selected_groups
        if not active_groups:
            return None
        name = str(pkg.get("name", "")).strip()
        canon = canonicalize_name(name)
        if self._req.project_name and canon == self._req.project_name:
            return None
        markers = pkg.get("markers")
        if not self._poetry_markers_match(markers, active_groups, resolved_extras):
            return None
        has_extra_marker = _poetry_mentions_extra(markers, active_groups)
        if pkg.get("optional") is True and not has_extra_marker and canon not in allowed_optional:
            return None
        source = pkg.get("source")
        direct_url: Optional[str] = None
        if isinstance(source, Mapping):
            src_type = str(source.get("type", ""))
            if src_type in {"git", "directory"}:
                msg = f"Unsupported {src_type} dependency {name!r} in {self._lock.path.name}."
                raise VacpackError(msg)
            if src_type == "file":
                _record_local_wheel(str(source.get("url", "")), self._lock.path, name, find_links)
            elif src_type == "url" and str(source.get("url", "")).strip():
                direct_url = str(source["url"]).strip()
        hashes = _collect_file_hashes(pkg.get("files", ()))
        if direct_url:
            return _format_req_line(f"{name} @ {direct_url}", hashes)
        return _format_req_line(f"{name}=={pkg['version']}", hashes)

    def _poetry_markers_match(self, markers: object, active_groups: set[str], resolved_extras: Sequence[str]) -> bool:
        if markers is None:
            return True
        if isinstance(markers, str):
            return _marker_matches_any_extra(markers, self._req.base_env, resolved_extras)
        if isinstance(markers, Mapping):
            canon_markers = {canonicalize_name(str(k)): str(v) for k, v in markers.items()}
            for group in active_groups:
                expr = canon_markers.get(group, "*")
                if _marker_matches_any_extra(expr, self._req.base_env, resolved_extras):
                    return True
            return False
        return True

    def _read_pipfile_lock(self) -> ExportedRequirements:
        try:
            data = json.loads(self._lock.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            msg = f"Failed to read {self._lock.path}: {exc}"
            raise VacpackError(msg) from exc
        if not isinstance(data, Mapping):
            msg = f"Invalid Pipfile.lock structure in {self._lock.path}"
            raise VacpackError(msg)
        categories = {canonicalize_name(str(k)): str(k) for k in data if str(k) != "_meta"}
        _validate_groups(categories, self._req.groups, source=self._lock.path.name)
        lines: list[str] = []
        find_links: list[Path] = []
        seen: set[str] = set()
        for cat in ("default", *self._req.groups):
            raw_key = categories.get(cat)
            section = data.get(raw_key) if raw_key is not None else None
            if not isinstance(section, Mapping):
                continue
            for name, entry in section.items():
                if not isinstance(entry, Mapping) or canonicalize_name(str(name)) in seen:
                    continue
                line = self._format_pipfile_entry(str(name), entry, find_links)
                if line is not None:
                    seen.add(canonicalize_name(str(name)))
                    lines.append(line)
        return _build_export(sorted(lines), find_links, self._lock.path)

    def _format_pipfile_entry(self, name: str, entry: Mapping[str, Any], find_links: list[Path]) -> Optional[str]:
        if self._req.project_name and canonicalize_name(name) == self._req.project_name:
            return None
        marker = entry.get("markers")
        if isinstance(marker, str) and not evaluate_marker(marker, self._req.base_env):
            return None
        raw_path = entry.get("path")
        if isinstance(raw_path, str) and raw_path.strip() in _SELF_PATHS:
            return None
        if any(bool(entry.get(key)) for key in _UNSUPPORTED_VCS_KEYS):
            msg = f"Unsupported local or VCS dependency {name!r} in {self._lock.path.name}."
            raise VacpackError(msg)
        if isinstance(raw_path, str):
            _record_local_wheel(raw_path, self._lock.path, name, find_links)
        hashes = [str(item) for item in entry.get("hashes", ()) if str(item).strip()]
        version = str(entry.get("version", "")).strip()
        if version.startswith("=="):
            return _format_req_line(f"{name}{version}", hashes)
        file_url = entry.get("file")
        if isinstance(file_url, str) and file_url.strip():
            return _format_req_line(f"{name} @ {file_url.strip()}", hashes)
        msg = f"Package {name!r} in {self._lock.path.name} is missing an exact '==' version."
        raise VacpackError(msg)


class _PipCrossWalker:
    """Resolve and download unlocked cross-target wheels using ``pip --no-deps`` and wheel metadata."""

    __slots__ = (
        "_base_env",
        "_chosen_url",
        "_chosen_version",
        "_chosen_wheel",
        "_constraints",
        "_ctx",
        "_download_fn",
        "_queue",
        "_root_name",
        "_scanned_extras",
        "_step",
        "_tmp_dir",
        "_urls",
        "_wanted_extras",
        "_wheel_cache",
    )

    def __init__(
        self,
        ctx: DependencyContext,
        base_env: Mapping[str, MarkerValue],
        wheel_cache: Path,
        tmp_dir: Path,
        download_fn: Callable[[str, Path], Path],
    ) -> None:
        self._ctx = ctx
        self._base_env = base_env
        self._wheel_cache = wheel_cache
        self._tmp_dir = tmp_dir
        self._download_fn = download_fn
        self._constraints: dict[str, list[str]] = {}
        self._urls: dict[str, str] = {}
        self._wanted_extras: dict[str, set[str]] = {}
        self._scanned_extras: dict[str, set[str]] = {}
        self._chosen_wheel: dict[str, Path] = {}
        self._chosen_version: dict[str, str] = {}
        self._chosen_url: dict[str, Optional[str]] = {}
        self._queue: deque[str] = deque()
        self._root_name = ""
        self._step = 0

    def resolve(self, root_wheel: Optional[Path], root_extras: Sequence[str], top_reqs: Sequence[str]) -> list[Path]:
        """Walk transitive dependencies for ``root_wheel`` and ``top_reqs`` and return wheel paths."""
        if root_wheel is not None:
            meta = _read_wheel_metadata(root_wheel)
            self._root_name = meta.name
            self._seed_from_wheel(meta, set(root_extras), is_root=True)
        for raw in top_reqs:
            parsed = parse_requirement_spec(raw)
            if parsed.marker and not evaluate_marker(parsed.marker, self._base_env):
                continue
            self._record_requirement(parsed)

        while self._queue:
            self._step += 1
            if self._step > _MAX_WALK_STEPS:
                msg = (
                    f"Dependency resolution exceeded {_MAX_WALK_STEPS} steps for {self._ctx.target.target_triple}. "
                    "Add a lockfile or install 'uv'."
                )
                raise VacpackError(msg)
            canon = self._queue.popleft()
            if canon == self._root_name:
                continue
            self._ensure_downloaded(canon)
            meta = _read_wheel_metadata(self._chosen_wheel[canon])
            self._seed_from_wheel(meta, self._wanted_extras.setdefault(canon, set()), is_root=False)
        return [self._chosen_wheel[name] for name in sorted(self._chosen_wheel)]

    def _ensure_downloaded(self, canon: str) -> None:
        spec_str = ",".join(self._constraints.get(canon, ()))
        url = self._urls.get(canon)
        existing = self._chosen_wheel.get(canon)
        if (
            existing is not None
            and (url is None or self._chosen_url.get(canon) == url)
            and version_matches_specifiers(self._chosen_version[canon], spec_str)
        ):
            return
        if url and self._ctx.spec.offline and _is_remote_url(url):
            msg = f"Cannot download direct URL dependency '{canon} @ {url}' with pip in offline mode."
            raise VacpackError(msg)
        req_arg = f"{canon} @ {url}" if url else f"{canon}{spec_str}"
        step_dir = self._tmp_dir / f"walk-{self._step}"
        step_dir.mkdir(parents=True, exist_ok=True)
        try:
            downloaded = self._download_fn(req_arg, step_dir)
        except VacpackError as exc:
            if existing is not None or len(self._constraints.get(canon, ())) > 1:
                msg = (
                    f"Could not resolve {req_arg!r} for {self._ctx.target.target_triple} with pip "
                    f"without full backtracking. Add a lockfile or install 'uv'. ({exc})"
                )
                raise VacpackError(msg) from exc
            raise
        final_path = downloaded
        if not self._ctx.spec.offline:
            self._wheel_cache.mkdir(parents=True, exist_ok=True)
            cached = self._wheel_cache / downloaded.name
            if not cached.is_file():
                _atomic_copy_file(downloaded, cached)
            final_path = cached
        meta = _read_wheel_metadata(final_path)
        if url and spec_str and not version_matches_specifiers(meta.version, spec_str):
            msg = f"Direct URL wheel {final_path.name} (version {meta.version}) does not satisfy '{canon}{spec_str}'."
            raise VacpackError(msg)
        self._chosen_wheel[canon] = final_path
        self._chosen_version[canon] = meta.version
        self._chosen_url[canon] = url
        self._scanned_extras[canon] = set()

    def _seed_from_wheel(self, meta: _WheelMeta, active_extras: set[str], *, is_root: bool) -> None:
        scanned = set() if is_root else self._scanned_extras.setdefault(meta.name, set())
        pending = {"", *active_extras} - scanned
        while pending:
            extra = pending.pop()
            scanned.add(extra)
            env: dict[str, MarkerValue] = {**self._base_env, "extra": extra}
            for raw in meta.requires_dist:
                parsed = parse_requirement_spec(raw)
                if parsed.marker and not evaluate_marker(parsed.marker, env):
                    continue
                if canonicalize_name(parsed.name) == meta.name:
                    new_extras = set(parsed.extras) - scanned
                    active_extras.update(new_extras)
                    pending.update(new_extras)
                    continue
                self._record_requirement(parsed)

    def _record_requirement(self, parsed: ParsedRequirement) -> None:
        canon = canonicalize_name(parsed.name)
        if canon == self._root_name:
            return
        changed = canon not in self._chosen_wheel
        if parsed.url and self._urls.get(canon) != parsed.url:
            if canon in self._urls:
                msg = (
                    f"Conflicting direct URLs for {canon!r} while resolving for {self._ctx.target.target_triple}. "
                    "Add a lockfile or install 'uv'."
                )
                raise VacpackError(msg)
            self._urls[canon] = parsed.url
            changed = True
        if parsed.specifier:
            clauses = self._constraints.setdefault(canon, [])
            for clause in (part.strip() for part in parsed.specifier.split(",") if part.strip()):
                if clause not in clauses:
                    clauses.append(clause)
                    changed = True
        wanted = self._wanted_extras.setdefault(canon, set())
        if not set(parsed.extras).issubset(wanted):
            wanted.update(parsed.extras)
            changed = True
        if changed and canon not in self._queue:
            self._queue.append(canon)


class DependencyRunner:
    """Coordinate lockfile export, wheel building, and ``uv`` or ``pip`` install/download flows."""

    __slots__ = ("_ctx", "_project_dir", "_project_name", "_pyproject_doc")

    def __init__(self, ctx: DependencyContext) -> None:
        self._ctx = ctx
        self._project_dir = ctx.spec.project.resolve() if ctx.spec.project is not None else None
        self._pyproject_doc = _read_pyproject(self._project_dir)
        project_table = PackConfig.extract_project_table(self._pyproject_doc)
        raw_name = project_table.get("name")
        self._project_name = canonicalize_name(str(raw_name)) if isinstance(raw_name, str) and raw_name.strip() else ""

    def execute(self, site_packages: Optional[Path], *, download_only: bool) -> DependencyRunResult:
        """Install into ``site_packages`` or populate the download cache when ``download_only`` is set."""
        spec = self._ctx.spec
        if (
            spec.project is None
            and spec.wheel is None
            and spec.requirements is None
            and spec.lockfile is None
            and not spec.packages
        ):
            return DependencyRunResult(installer=None, lockfile=None, wheels_dir=None)

        installer_name, installer_cmd = self._select_installer()
        lock = self._resolve_lockfile()
        wheel_cache = self._pip_wheel_cache()
        needs_build = (
            self._project_dir is not None and spec.wheel is None and not is_non_package_project(self._pyproject_doc)
        )
        resolved_sp = site_packages.resolve() if site_packages is not None else None
        with tempfile.TemporaryDirectory(prefix="vacpack-deps-") as tmp_str:
            tmp_dir = Path(tmp_str)
            wheel_to_install = spec.wheel.resolve() if spec.wheel is not None else None
            if needs_build and self._project_dir is not None:
                wheel_to_install = self._prepare_project_wheel(
                    self._project_dir, lock, tmp_dir, installer_name, download_only=download_only
                )
            if wheel_to_install is not None:
                self._ctx.host.validate_wheel(wheel_to_install, self._ctx.target)
                if not self._project_name:
                    self._project_name = _read_wheel_metadata(wheel_to_install).name

            has_project_wheel = wheel_to_install is not None or needs_build
            exported = self._export_if_present(lock, tmp_dir, has_project_wheel=has_project_wheel)
            if installer_name == "uv":
                target_sp = resolved_sp if resolved_sp is not None else (tmp_dir / "uv-download-sp")
                target_sp.mkdir(parents=True, exist_ok=True)
                self._run_uv_flow(
                    installer_cmd[0], target_sp, exported, wheel_to_install, (tmp_dir, download_only, has_project_wheel)
                )
                return DependencyRunResult(
                    installer="uv",
                    lockfile=lock.path if lock is not None else None,
                    wheels_dir=(self._ctx.cache_root / "uv") if self._ctx.explicit_cache else None,
                )
            self._run_pip_flow(
                installer_cmd, resolved_sp, exported, wheel_to_install, (tmp_dir, download_only, has_project_wheel)
            )
            return DependencyRunResult(
                installer="pip", lockfile=lock.path if lock is not None else None, wheels_dir=wheel_cache
            )

    def _resolve_lockfile(self) -> Optional[DetectedLockfile]:
        spec = self._ctx.spec
        if spec.requirements is not None:
            req_path = spec.requirements.resolve()
            return DetectedLockfile(path=req_path, kind=classify_lockfile(req_path), workspace_root=None)
        if spec.lockfile is not None:
            lock_path = spec.lockfile.resolve()
            if not lock_path.is_file():
                msg = f"Lockfile not found: {lock_path}"
                raise VacpackError(msg)
            kind = classify_lockfile(lock_path)
            ws_root: Optional[Path] = None
            if (
                kind == "uv"
                and self._project_dir is not None
                and lock_path.parent != self._project_dir
                and _is_uv_workspace(lock_path.parent)
            ):
                ws_root = lock_path.parent
            return DetectedLockfile(path=lock_path, kind=kind, workspace_root=ws_root)
        if spec.no_lock or self._project_dir is None:
            return None
        return detect_lockfile(self._project_dir)

    def _export_if_present(
        self, lock: Optional[DetectedLockfile], tmp_dir: Path, *, has_project_wheel: bool
    ) -> Optional[ExportedRequirements]:
        if lock is None:
            return None
        extras = tuple(canonicalize_name(item) for item in self._ctx.spec.effective_extras(self._ctx.target))
        all_extras = self._ctx.spec.effective_all_extras(self._ctx.target)
        groups = tuple(canonicalize_name(item) for item in self._ctx.spec.groups)
        base_env = target_marker_env(
            self._ctx.target, self._ctx.spec.python.version, full_version=self._ctx.python_full_version
        )
        req = _ExportRequest(
            project_dir=self._project_dir,
            project_name=self._project_name,
            pyproject_doc=self._pyproject_doc,
            extras=extras,
            all_extras=all_extras,
            groups=groups,
            base_env=base_env,
            has_project_wheel=has_project_wheel,
            raw_groups=tuple(item.strip() for item in self._ctx.spec.groups if item.strip()),
        )
        return _LockfileReader(self._ctx, lock, req, tmp_dir).export()

    def _select_installer(self) -> tuple[InstallerName, list[str]]:
        mode = self._ctx.spec.installer
        if mode == "uv":
            uv_bin = self._ctx.host.which("uv")
            if uv_bin is None:
                msg = "The 'uv' executable is required when installer='uv'."
                raise VacpackError(msg)
            return "uv", [uv_bin]
        if mode == "pip":
            pip_cmd = self._find_pip()
            if pip_cmd is None:
                msg = "Could not find 'pip' (checked current Python, PATH, and project .venv)."
                raise VacpackError(msg)
            return "pip", pip_cmd
        uv_bin = self._ctx.host.which("uv")
        if uv_bin is not None:
            return "uv", [uv_bin]
        pip_cmd = self._find_pip()
        if pip_cmd is not None:
            return "pip", pip_cmd
        msg = "Neither 'uv' nor 'pip' was found. Install 'uv' or 'pip' to install dependencies."
        raise VacpackError(msg)

    def _find_pip(self) -> Optional[list[str]]:
        if self._ctx.host.has_module("pip"):
            return [self._ctx.host.python_executable, "-m", "pip"]
        for name in ("pip", "pip3"):
            found = self._ctx.host.which(name)
            if found is not None:
                return [found]
        if self._project_dir is not None:
            for rel in (Path(".venv/bin/pip"), Path(".venv/Scripts/pip.exe")):
                candidate = self._project_dir / rel
                if candidate.is_file():
                    return [str(candidate)]
        return None

    def _resolve_builder(
        self, lock: Optional[DetectedLockfile], *, installer_name: InstallerName, download_only: bool
    ) -> tuple[BuilderName, list[str]]:
        spec = self._ctx.spec
        requested = spec.builder
        if requested != "auto":
            if requested not in {"uv", "pip"} and (spec.offline or spec.effective_no_pypi):
                msg = (
                    f"Builder {requested!r} does not support --offline or --no-pypi builds. "
                    "Use --builder uv, --builder pip, or --builder auto."
                )
                raise VacpackError(msg)
            cmd = self._builder_cmd(requested)
            if cmd is None:
                msg = f"Requested builder {requested!r} is not installed."
                raise VacpackError(msg)
            return requested, cmd
        preferred = self._preferred_builder(lock)
        constrained = (
            download_only
            or spec.offline
            or spec.effective_no_pypi
            or bool(spec.wheels_dir)
            or bool(spec.index_url)
            or bool(spec.extra_index_urls)
        )
        raw_order: list[Optional[BuilderName]] = (
            ["uv", "pip", preferred, "build"] if constrained else [preferred, "uv", "pip", "build"]
        )
        seen: set[str] = set()
        for candidate in raw_order:
            if candidate is None or candidate in seen:
                continue
            if candidate == "uv" and installer_name == "pip":
                continue
            seen.add(candidate)
            cmd = self._builder_cmd(candidate)
            if cmd is not None:
                return candidate, cmd
        msg = "No Python wheel builder found (checked uv, pip, pdm, poetry, hatch, and python -m build)."
        raise VacpackError(msg)

    def _preferred_builder(self, lock: Optional[DetectedLockfile]) -> Optional[BuilderName]:
        lock_builders: dict[str, BuilderName] = {"uv": "uv", "pdm": "pdm", "poetry": "poetry"}
        if lock is not None and lock.kind in lock_builders:
            return lock_builders[lock.kind]
        tool = self._pyproject_doc.get("tool")
        tool_map = tool if isinstance(tool, Mapping) else {}
        build_sys = self._pyproject_doc.get("build-system")
        backend = str(build_sys.get("build-backend", "")) if isinstance(build_sys, Mapping) else ""
        if "pdm" in tool_map or backend.startswith("pdm."):
            return "pdm"
        if "poetry" in tool_map or backend.startswith("poetry."):
            return "poetry"
        if "hatch" in tool_map or backend.startswith("hatchling."):
            return "hatch"
        return None

    def _builder_cmd(self, name: BuilderName) -> Optional[list[str]]:
        if name == "pip":
            return self._find_pip()
        if name == "build":
            return [self._ctx.host.python_executable, "-m", "build"] if self._ctx.host.has_module("build") else None
        found = self._ctx.host.which(name)
        return [found] if found is not None else None

    def _prepare_project_wheel(
        self,
        project_dir: Path,
        lock: Optional[DetectedLockfile],
        tmp_dir: Path,
        installer_name: InstallerName,
        *,
        download_only: bool,
    ) -> Optional[Path]:
        builder_name, builder_cmd = self._resolve_builder(
            lock, installer_name=installer_name, download_only=download_only
        )
        if builder_name == "pip":
            self._cache_pip_build_requires(builder_cmd, project_dir, tmp_dir)
            if download_only and lock is not None and lock.kind != "requirements":
                return None
        out_dir = tmp_dir / "built-wheel"
        out_dir.mkdir(parents=True, exist_ok=True)
        return self._build_wheel(builder_name, builder_cmd, project_dir, out_dir)

    def _cache_pip_build_requires(self, pip_cmd: list[str], project_dir: Path, tmp_dir: Path) -> None:
        build_sys = self._pyproject_doc.get("build-system")
        raw_reqs = build_sys.get("requires") if isinstance(build_sys, Mapping) else None
        requires = (
            tuple(str(item).strip() for item in raw_reqs if str(item).strip())
            if isinstance(raw_reqs, (list, tuple))
            else ()
        )
        if not requires:
            return
        spec = self._ctx.spec
        build_host_dir = self._ctx.cache_root / "wheels" / "build-host"
        links = [build_host_dir] if (spec.offline or spec.no_pypi) and build_host_dir.is_dir() else []
        dest = (tmp_dir / "verify-build-host") if spec.offline else build_host_dir
        dest.mkdir(parents=True, exist_ok=True)
        cmd = [*pip_cmd, "download", "--dest", str(dest), *self._pip_index_args(links, force_local=spec.offline)]
        cmd.extend(requires)
        self._ctx.host.run_checked(cmd, cwd=project_dir, env=_pip_env(), label="pip")

    def _build_wheel(self, builder_name: BuilderName, builder_cmd: list[str], project_dir: Path, out_dir: Path) -> Path:
        spec = self._ctx.spec
        env: Optional[dict[str, str]] = None
        if builder_name == "uv":
            cmd = [*builder_cmd, "build", "--wheel", "--out-dir", str(out_dir), str(project_dir)]
            self._append_uv_index_args(cmd, ())
            env = self._uv_target_env() if self._ctx.is_native else _uv_env()
        elif builder_name == "pdm":
            cmd = [*builder_cmd, "build", "--no-sdist", "--dest", str(out_dir)]
        elif builder_name == "poetry":
            cmd = [*builder_cmd, "build", "--format", "wheel", "--output", str(out_dir)]
        elif builder_name == "hatch":
            cmd = [*builder_cmd, "build", "-t", "wheel", str(out_dir)]
        elif builder_name == "pip":
            build_host_dir = self._ctx.cache_root / "wheels" / "build-host"
            links = [build_host_dir] if build_host_dir.is_dir() else []
            cmd = [
                *builder_cmd,
                "wheel",
                "--no-deps",
                "--wheel-dir",
                str(out_dir),
                *self._pip_index_args(links, force_local=spec.offline),
                str(project_dir),
            ]
            env = _pip_env()
        else:
            cmd = [*builder_cmd, "--wheel", "--outdir", str(out_dir), str(project_dir)]
        self._ctx.host.run_checked(cmd, cwd=project_dir, env=env, label=builder_name)
        built = sorted(out_dir.glob("*.whl"))
        if not built:
            msg = f"{builder_name} build produced no wheel for project {project_dir}"
            raise VacpackError(msg)
        return built[0]

    def _resolve_unlocked_extras_and_groups(
        self, wheel_to_install: Optional[Path]
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        spec = self._ctx.spec
        req_extras = tuple(canonicalize_name(item) for item in spec.effective_extras(self._ctx.target))
        all_extras = spec.effective_all_extras(self._ctx.target)
        resolved_extras: tuple[str, ...] = ()
        if req_extras or all_extras:
            if self._project_dir is None and wheel_to_install is None:
                msg = "--extra and --all-extras require --project or --wheel (for --package, use 'pkg[extra]')."
                raise VacpackError(msg)
            proj_extras = _read_project_extras(self._pyproject_doc)
            if proj_extras:
                available: Collection[str] = proj_extras
                source = "pyproject.toml"
            elif wheel_to_install is not None:
                available = _read_wheel_metadata(wheel_to_install).provides_extras
                source = wheel_to_install.name
            else:
                available = ()
                source = "pyproject.toml" if self._pyproject_doc else ""
            resolved_extras = _resolve_extras(available, req_extras, all_extras=all_extras, source=source)
            if proj_extras and self._project_name:
                resolved_extras = _expand_self_extras(self._project_name, proj_extras, resolved_extras)
        group_reqs: tuple[str, ...] = ()
        if spec.groups:
            if not self._pyproject_doc:
                msg = "--group requires a pyproject.toml with [dependency-groups] or a lockfile."
                raise VacpackError(msg)
            group_reqs = expand_dependency_groups(self._pyproject_doc, spec.groups)
        if wheel_to_install is None and is_non_package_project(self._pyproject_doc):
            extra_reqs = self._non_package_dependencies(resolved_extras)
            group_reqs = (*extra_reqs, *group_reqs)
        return resolved_extras, group_reqs

    def _non_package_dependencies(self, resolved_extras: Sequence[str]) -> tuple[str, ...]:
        reqs: list[str] = []
        project = self._pyproject_doc.get("project")
        if isinstance(project, Mapping) and isinstance(project.get("dependencies"), (list, tuple)):
            reqs.extend(str(item) for item in project["dependencies"] if str(item).strip())
        proj_extras = _read_project_extras(self._pyproject_doc)
        for extra in resolved_extras:
            for item in proj_extras.get(extra, ()):
                try:
                    parsed = parse_requirement_spec(item)
                except VacpackError:
                    reqs.append(item)
                    continue
                if not self._project_name or canonicalize_name(parsed.name) != self._project_name:
                    reqs.append(item)
        return tuple(reqs)

    def _run_uv_flow(
        self,
        uv_bin: str,
        site_packages: Path,
        exported: Optional[ExportedRequirements],
        wheel_to_install: Optional[Path],
        opts: tuple[Path, bool, bool],
    ) -> None:
        tmp_dir, download_only, has_project_wheel = opts
        spec = self._ctx.spec
        uv_env = self._uv_target_env()
        if exported is None:
            if spec.require_hashes:
                msg = "require_hashes requires a lockfile or a hash-pinned requirements file, and none was found."
                raise VacpackError(msg)
            extras, group_reqs = self._resolve_unlocked_extras_and_groups(wheel_to_install)
            args: list[str] = []
            if wheel_to_install is not None:
                args.append(_format_wheel_arg(wheel_to_install, extras))
            args.extend(spec.packages)
            args.extend(group_reqs)
            if not args:
                return
            cmd = self._uv_install_base(uv_bin, site_packages, (), use_hashes=False, no_deps=False)
            cmd.extend(args)
            self._ctx.host.run_checked(cmd, cwd=self._project_dir, env=uv_env, label="uv")
            return

        base_env = target_marker_env(self._ctx.target, spec.python.version, full_version=self._ctx.python_full_version)
        info = filter_requirements_for_target(exported.text, base_env, strip_self=has_project_wheel, strip_markers=True)
        use_hashes = spec.require_hashes or info.all_hashed
        use_no_deps = exported.is_locked or (info.all_pinned and info.all_hashed)
        separate_wheel = use_hashes or use_no_deps or not info.has_requirements
        separate_pkgs = bool(spec.packages) and not spec.require_hashes and (info.all_hashed or use_no_deps)
        pkgs_installed = False

        if info.has_requirements:
            req_file = self._write_uv_req_file(exported, info, tmp_dir)
            cmd = self._uv_install_base(
                uv_bin, site_packages, exported.extra_find_links, use_hashes=use_hashes, no_deps=use_no_deps
            )
            cmd.extend(["-r", str(req_file)])
            if wheel_to_install is not None and not separate_wheel:
                cmd.append(str(wheel_to_install))
            if spec.packages and not separate_pkgs:
                cmd.extend(spec.packages)
                pkgs_installed = True
            self._ctx.host.run_checked(cmd, cwd=self._project_dir, env=uv_env, label="uv")

        if spec.packages and not pkgs_installed:
            pkg_cmd = self._uv_install_base(
                uv_bin, site_packages, exported.extra_find_links, use_hashes=spec.require_hashes, no_deps=False
            )
            pkg_cmd.extend(spec.packages)
            self._ctx.host.run_checked(pkg_cmd, cwd=self._project_dir, env=uv_env, label="uv")

        if wheel_to_install is not None and separate_wheel and not download_only:
            local_cmd = self._uv_local_wheel_cmd(uv_bin, site_packages)
            local_cmd.append(str(wheel_to_install))
            self._ctx.host.run_checked(local_cmd, cwd=self._project_dir, env=uv_env, label="uv")

    def _write_uv_req_file(self, exported: ExportedRequirements, info: RequirementsInfo, tmp_dir: Path) -> Path:
        strip_index = self._ctx.spec.effective_no_pypi
        if (
            self._ctx.spec.requirements is not None
            and classify_lockfile(exported.source) in _PLAIN_REQ_KINDS
            and not (strip_index and info.option_lines)
            and info.lines == filter_requirements_for_target(exported.text).lines
        ):
            return exported.source
        req_file = tmp_dir / "requirements.txt"
        rewritten = self._rewrite_req_lines(
            info, source=exported.source, allow_includes=True, strip_index=strip_index, offline=self._ctx.spec.offline
        )
        req_file.write_text("\n".join(rewritten) + "\n", encoding="utf-8")
        return req_file

    def _uv_target_env(self) -> dict[str, str]:
        return _uv_env(self._ctx.min_macos if self._ctx.target.os_name == "darwin" else None)

    def _uv_install_base(
        self, uv_bin: str, site_packages: Path, extra_links: Sequence[Path], *, use_hashes: bool, no_deps: bool
    ) -> list[str]:
        cmd = [uv_bin, "pip", "install", "--target", str(site_packages), "--no-compile-bytecode"]
        self._append_uv_platform_and_python(cmd)
        if not self._ctx.spec.allow_source:
            cmd.append("--only-binary=:all:")
        if no_deps:
            cmd.append("--no-deps")
        if use_hashes:
            cmd.append("--require-hashes")
        self._append_uv_index_args(cmd, extra_links)
        return cmd

    def _uv_local_wheel_cmd(self, uv_bin: str, site_packages: Path) -> list[str]:
        cmd = [uv_bin, "pip", "install", "--target", str(site_packages), "--no-compile-bytecode"]
        self._append_uv_platform_and_python(cmd)
        cmd.extend(["--no-deps", "--no-index"])
        if self._ctx.spec.offline:
            cmd.append("--offline")
        if self._ctx.explicit_cache:
            cmd.extend(["--cache-dir", str(self._ctx.cache_root / "uv")])
        return cmd

    def _append_uv_platform_and_python(self, cmd: list[str]) -> None:
        cmd.extend(["--python-platform", self._ctx.uv_platform])
        py_ver = self._ctx.spec.python.version.strip()
        py_exe = self._ctx.python_executable
        resolved_py = py_exe.resolve() if py_exe is not None and py_exe.is_file() else None
        if py_ver.endswith("t"):
            cmd.extend(["--python", str(resolved_py) if resolved_py is not None else py_ver])
            return
        cmd.extend(["--python-version", py_ver])
        if resolved_py is not None:
            cmd.extend(["--python", str(resolved_py)])

    def _append_uv_index_args(self, cmd: list[str], extra_links: Sequence[Path]) -> None:
        spec = self._ctx.spec
        if spec.offline:
            cmd.append("--offline")
        if spec.effective_no_pypi:
            cmd.append("--no-index")
        if spec.index_url:
            cmd.extend(["--index-url", spec.index_url])
        for extra_url in spec.extra_index_urls:
            cmd.extend(["--extra-index-url", extra_url])
        for link_dir in (*spec.wheels_dir, *extra_links):
            cmd.extend(["--find-links", str(link_dir.resolve())])
        if self._ctx.explicit_cache:
            cmd.extend(["--cache-dir", str(self._ctx.cache_root / "uv")])

    def _run_pip_flow(
        self,
        pip_cmd: list[str],
        site_packages: Optional[Path],
        exported: Optional[ExportedRequirements],
        wheel_to_install: Optional[Path],
        opts: tuple[Path, bool, bool],
    ) -> None:
        tmp_dir, download_only, has_project_wheel = opts
        spec = self._ctx.spec
        base_env = target_marker_env(self._ctx.target, spec.python.version, full_version=self._ctx.python_full_version)
        if spec.allow_source and not self._pip_matches_target_python(pip_cmd):
            msg = (
                f"allow_source=True with pip requires pip's Python to match target Python {spec.python.version}. "
                "Install 'uv' or run vacpack from a matching Python environment."
            )
            raise VacpackError(msg)
        if exported is None:
            if spec.require_hashes:
                msg = "require_hashes requires a lockfile or a hash-pinned requirements file, and none was found."
                raise VacpackError(msg)
            extras, group_reqs = self._resolve_unlocked_extras_and_groups(wheel_to_install)
            self._run_pip_unlocked(
                pip_cmd,
                site_packages,
                (wheel_to_install, extras, (*spec.packages, *group_reqs), (), ()),
                (base_env, tmp_dir, download_only),
            )
            return

        info = filter_requirements_for_target(exported.text, base_env, strip_self=has_project_wheel, strip_markers=True)
        use_hashes = spec.require_hashes or info.all_hashed
        use_no_deps = exported.is_locked or (info.all_pinned and info.all_hashed)
        allow_includes = self._can_use_native_pip_resolver(pip_cmd)
        if not use_no_deps and not use_hashes:
            extra_opts = self._parse_pip_option_lines(
                info.option_lines, source=exported.source, allow_includes=allow_includes, offline=spec.offline
            )
            self._run_pip_unlocked(
                pip_cmd,
                site_packages,
                (
                    wheel_to_install,
                    (),
                    (*info.requirement_lines, *spec.packages),
                    exported.extra_find_links,
                    extra_opts,
                ),
                (base_env, tmp_dir, download_only),
            )
            return

        if spec.offline:
            _reject_offline_direct_urls(info.requirement_lines)
        locked_lines = self._rewrite_req_lines(
            info,
            source=exported.source,
            allow_includes=allow_includes,
            strip_index=(spec.offline or spec.effective_no_pypi),
            offline=spec.offline,
        )
        local_lines = (
            locked_lines
            if (spec.offline or spec.effective_no_pypi or not info.option_lines)
            else self._rewrite_req_lines(
                info, source=exported.source, allow_includes=allow_includes, strip_index=True, offline=False
            )
        )
        self._run_pip_locked(
            pip_cmd,
            site_packages,
            (info, locked_lines, local_lines, exported.extra_find_links, use_hashes),
            (tmp_dir, download_only),
        )
        if spec.packages and not spec.require_hashes:
            self._run_pip_unlocked(
                pip_cmd,
                site_packages,
                (None, (), spec.packages, exported.extra_find_links, ()),
                (base_env, tmp_dir, download_only),
            )
        if wheel_to_install is not None and not download_only and site_packages is not None:
            self._pip_install_local_wheels(pip_cmd, site_packages, [wheel_to_install])

    def _run_pip_locked(
        self,
        pip_cmd: list[str],
        site_packages: Optional[Path],
        plan: tuple[RequirementsInfo, tuple[str, ...], tuple[str, ...], tuple[Path, ...], bool],
        opts: tuple[Path, bool],
    ) -> None:
        info, locked_lines, local_lines, extra_links, use_hashes = plan
        tmp_dir, download_only = opts
        spec = self._ctx.spec
        extra_pkgs = list(spec.packages) if spec.packages and spec.require_hashes else []
        if not info.has_requirements and not extra_pkgs:
            return
        wheel_cache = self._pip_wheel_cache()
        target_args = self._pip_target_args()
        hash_args = ["--require-hashes"] if use_hashes else []
        req_args: list[str] = []
        if info.has_requirements:
            filtered = tmp_dir / "pip-requirements.txt"
            filtered.write_text("\n".join(locked_lines) + "\n", encoding="utf-8")
            req_args.extend(["-r", str(filtered)])
        req_args.extend(extra_pkgs)
        cache_links = [*extra_links, *([wheel_cache] if wheel_cache.is_dir() else [])]
        if not spec.offline or download_only:
            dest = (tmp_dir / "pip-verify") if spec.offline else wheel_cache
            dest.mkdir(parents=True, exist_ok=True)
            dl_cmd = [
                *pip_cmd,
                "download",
                "--dest",
                str(dest),
                "--no-deps",
                *target_args,
                *self._pip_index_args(cache_links, force_local=spec.offline),
                *hash_args,
                *req_args,
            ]
            self._ctx.host.run_checked(dl_cmd, cwd=self._project_dir, env=_pip_env(), label="pip")
        if not download_only and site_packages is not None:
            inst_req_args = req_args
            if info.has_requirements and local_lines != locked_lines:
                local_file = tmp_dir / "pip-requirements-local.txt"
                local_file.write_text("\n".join(local_lines) + "\n", encoding="utf-8")
                inst_req_args = ["-r", str(local_file), *extra_pkgs]
            local_links = [*extra_links, *([wheel_cache] if wheel_cache.is_dir() else [])]
            inst_cmd = [
                *pip_cmd,
                "install",
                "--target",
                str(site_packages),
                "--no-compile",
                "--no-deps",
                *target_args,
                *self._pip_index_args(local_links, force_local=True),
                *hash_args,
                *inst_req_args,
            ]
            self._ctx.host.run_checked(inst_cmd, cwd=self._project_dir, env=_pip_env(), label="pip")

    def _run_pip_unlocked(
        self,
        pip_cmd: list[str],
        site_packages: Optional[Path],
        inputs: tuple[Optional[Path], tuple[str, ...], tuple[str, ...], tuple[Path, ...], tuple[str, ...]],
        opts: tuple[dict[str, MarkerValue], Path, bool],
    ) -> None:
        wheel_to_install, extras, raw_reqs, extra_links, extra_opts = inputs
        base_env, tmp_dir, download_only = opts
        filtered_reqs = filter_requirements_for_target("\n".join(raw_reqs), base_env, strip_markers=True)
        has_include = any(tok in {"-r", "--requirement"} for tok in extra_opts)
        if wheel_to_install is None and not filtered_reqs.requirement_lines and not has_include:
            return
        if self._can_use_native_pip_resolver(pip_cmd):
            self._run_pip_native_unlocked(
                pip_cmd,
                site_packages,
                (wheel_to_install, extras, filtered_reqs.requirement_lines, extra_links, extra_opts),
                (tmp_dir, download_only),
            )
            return
        spec = self._ctx.spec
        use_local_cache = spec.offline or spec.effective_no_pypi
        wheel_cache = self._pip_wheel_cache()
        target_args = self._pip_target_args()
        opt_args = self._filter_pip_option_args(extra_opts, strip_index=use_local_cache)
        opt_file_args: list[str] = []
        if opt_args:
            opt_file = tmp_dir / "pip-walk-options.txt"
            opt_file.write_text("\n".join(self._render_pip_option_lines(opt_args)) + "\n", encoding="utf-8")
            opt_file_args = ["-r", str(opt_file)]

        def _download_one(req_arg: str, dest: Path) -> Path:
            links = [*extra_links, *([wheel_cache] if use_local_cache and wheel_cache.is_dir() else [])]
            cmd = [
                *pip_cmd,
                "download",
                "--dest",
                str(dest),
                "--no-deps",
                *target_args,
                *self._pip_index_args(links, force_local=spec.offline),
                *opt_file_args,
                req_arg,
            ]
            self._ctx.host.run_checked(cmd, cwd=self._project_dir, env=_pip_env(), label="pip")
            wheels = sorted(dest.glob("*.whl"))
            if not wheels:
                msg = f"pip download produced no wheel for {req_arg!r}"
                raise VacpackError(msg)
            return wheels[0]

        walker = _PipCrossWalker(self._ctx, base_env, wheel_cache, tmp_dir, _download_one)
        dep_wheels = walker.resolve(wheel_to_install, extras, filtered_reqs.requirement_lines)
        if not download_only and site_packages is not None:
            all_wheels = [*dep_wheels, *([wheel_to_install] if wheel_to_install is not None else [])]
            if all_wheels:
                self._pip_install_local_wheels(pip_cmd, site_packages, all_wheels)

    def _run_pip_native_unlocked(
        self,
        pip_cmd: list[str],
        site_packages: Optional[Path],
        inputs: tuple[Optional[Path], tuple[str, ...], tuple[str, ...], tuple[Path, ...], tuple[str, ...]],
        opts: tuple[Path, bool],
    ) -> None:
        wheel_to_install, extras, req_lines, extra_links, extra_opts = inputs
        tmp_dir, download_only = opts
        spec = self._ctx.spec
        if req_lines and spec.offline:
            _reject_offline_direct_urls(req_lines)
        wheel_args: list[str] = [_format_wheel_arg(wheel_to_install, extras)] if wheel_to_install is not None else []
        local_opts = self._filter_pip_option_args(extra_opts, strip_index=True)
        dl_opts = (
            local_opts
            if (spec.offline or spec.effective_no_pypi)
            else self._filter_pip_option_args(extra_opts, strip_index=False)
        )
        dl_args = [*wheel_args, *self._write_pip_req_args(tmp_dir / "pip-native-requirements.txt", dl_opts, req_lines)]
        local_args = (
            dl_args
            if local_opts == dl_opts
            else [
                *wheel_args,
                *self._write_pip_req_args(tmp_dir / "pip-native-requirements-local.txt", local_opts, req_lines),
            ]
        )
        wheel_cache = self._pip_wheel_cache()
        target_args = self._pip_target_args()
        if not spec.offline or download_only:
            dl_links = [
                *extra_links,
                *([wheel_cache] if (spec.offline or spec.effective_no_pypi) and wheel_cache.is_dir() else []),
            ]
            dest = (tmp_dir / "pip-verify-native") if spec.offline else wheel_cache
            dest.mkdir(parents=True, exist_ok=True)
            dl_cmd = [
                *pip_cmd,
                "download",
                "--dest",
                str(dest),
                *target_args,
                *self._pip_index_args(dl_links, force_local=spec.offline),
                *dl_args,
            ]
            self._ctx.host.run_checked(dl_cmd, cwd=self._project_dir, env=_pip_env(), label="pip")
        if not download_only and site_packages is not None:
            links = [*extra_links, *([wheel_cache] if wheel_cache.is_dir() else [])]
            inst_cmd = [
                *pip_cmd,
                "install",
                "--target",
                str(site_packages),
                "--no-compile",
                *target_args,
                *self._pip_index_args(links, force_local=True),
                *local_args,
            ]
            self._ctx.host.run_checked(inst_cmd, cwd=self._project_dir, env=_pip_env(), label="pip")

    @classmethod
    def _write_pip_req_args(cls, path: Path, opt_tokens: Sequence[str], req_lines: Sequence[str]) -> list[str]:
        lines = [*cls._render_pip_option_lines(opt_tokens), *req_lines]
        if not lines:
            return []
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return ["-r", str(path)]

    @staticmethod
    def _render_pip_option_lines(opt_tokens: Sequence[str]) -> list[str]:
        lines: list[str] = []
        idx = 0
        while idx < len(opt_tokens):
            token = opt_tokens[idx]
            if token in _REQ_VALUE_FLAGS and idx + 1 < len(opt_tokens):
                lines.append(shlex.join((token, opt_tokens[idx + 1])))
                idx += 2
            else:
                lines.append(shlex.quote(token))
                idx += 1
        return lines

    @classmethod
    def _rewrite_req_lines(
        cls, info: RequirementsInfo, *, source: Path, allow_includes: bool, strip_index: bool, offline: bool
    ) -> tuple[str, ...]:
        if not info.option_lines:
            return info.lines
        tokens = cls._parse_pip_option_lines(
            info.option_lines, source=source, allow_includes=allow_includes, offline=offline
        )
        kept = cls._filter_pip_option_args(tokens, strip_index=strip_index)
        return (*cls._render_pip_option_lines(kept), *info.requirement_lines)

    @staticmethod
    def _split_req_option_token(token: str) -> tuple[str, Optional[str]]:
        if token.startswith("--"):
            flag, sep, inline_val = token.partition("=")
            return flag, (inline_val if sep else None)
        for short in _REQ_SHORT_VALUE_FLAGS:
            if token.startswith(short) and len(token) > len(short):
                return short, token[len(short) :].removeprefix("=")
        return token, None

    @staticmethod
    def _normalize_req_option_value(
        flag: str, raw_val: str, *, line: str, source: Path, allow_includes: bool, offline: bool
    ) -> str:
        if flag in _REQ_INCLUDE_FLAGS and not allow_includes:
            msg = (
                f"Unsupported option {line!r} in {source.name} for cross-target pip builds. "
                "Flatten the file, add a lockfile, or install 'uv'."
            )
            raise VacpackError(msg)
        if flag in _REQ_INCLUDE_FLAGS and offline and _is_remote_url(raw_val):
            safe_val, _ = redact_command((raw_val,))
            msg = f"Cannot fetch remote {flag} URL {safe_val!r} from {source.name} in offline mode."
            raise VacpackError(msg)
        if flag in _REQ_PATH_FLAGS and raw_val and "://" not in raw_val and not Path(raw_val).is_absolute():
            return str((source.parent / raw_val).resolve())
        return raw_val

    @classmethod
    def _parse_pip_option_lines(
        cls, option_lines: Sequence[str], *, source: Path, allow_includes: bool, offline: bool
    ) -> tuple[str, ...]:
        parsed: list[str] = []
        for line in option_lines:
            try:
                tokens = shlex.split(line, posix=True)
            except ValueError as exc:
                msg = f"Invalid option in {source.name}: {exc}"
                raise VacpackError(msg) from exc
            idx = 0
            while idx < len(tokens):
                flag, inline_val = cls._split_req_option_token(tokens[idx])
                if flag in _REQ_BOOL_FLAGS:
                    if inline_val is not None:
                        msg = f"Option {flag!r} in {source.name} does not accept a value."
                        raise VacpackError(msg)
                    parsed.append(flag)
                    idx += 1
                    continue
                if flag not in _REQ_VALUE_FLAGS:
                    msg = f"Unsupported option {flag!r} in {source.name}."
                    raise VacpackError(msg)
                if inline_val is not None:
                    raw_val, idx = inline_val, idx + 1
                elif idx + 1 < len(tokens):
                    raw_val, idx = tokens[idx + 1], idx + 2
                else:
                    msg = f"Missing value for option {flag!r} in {source.name}."
                    raise VacpackError(msg)
                norm_val = cls._normalize_req_option_value(
                    flag, raw_val, line=line, source=source, allow_includes=allow_includes, offline=offline
                )
                parsed.extend((flag, norm_val))
        return tuple(parsed)

    @staticmethod
    def _filter_pip_option_args(extra_opts: Sequence[str], *, strip_index: bool) -> list[str]:
        if not strip_index:
            return list(extra_opts)
        kept: list[str] = []
        idx = 0
        while idx < len(extra_opts):
            token = extra_opts[idx]
            if token in _REQ_INDEX_FLAGS:
                idx += 2
                continue
            if token in _REQ_LINK_FLAGS and idx + 1 < len(extra_opts) and _is_remote_url(extra_opts[idx + 1]):
                idx += 2
                continue
            kept.append(token)
            idx += 1
        return kept

    def _pip_install_local_wheels(self, pip_cmd: list[str], site_packages: Path, wheels: Sequence[Path]) -> None:
        cmd = [
            *pip_cmd,
            "install",
            "--target",
            str(site_packages),
            "--no-compile",
            "--no-deps",
            "--no-index",
            *self._pip_target_args(),
            *(str(path) for path in wheels),
        ]
        self._ctx.host.run_checked(cmd, cwd=self._project_dir, env=_pip_env(), label="pip")

    def _pip_matches_target_python(self, pip_cmd: Sequence[str]) -> bool:
        py_ver = self._ctx.spec.python.version.strip()
        want_ft = py_ver.endswith("t")
        base = py_ver[:-1] if want_ft else py_ver
        want_minor = ".".join(base.split(".")[:_MINOR_PARTS])
        if list(pip_cmd[:3]) == [self._ctx.host.python_executable, "-m", "pip"]:
            host_minor = f"{sys.version_info.major}.{sys.version_info.minor}"
            host_ft = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
            return host_minor == want_minor and host_ft == want_ft
        result = self._ctx.host.run([*pip_cmd, "--version"], self._project_dir, _pip_env(), "pip")
        if result.returncode != 0:
            return False
        match = re.search(r"\(python\s+(\d+)\.(\d+)\)", result.stdout)
        if match is None or f"{match.group(1)}.{match.group(2)}" != want_minor:
            return False
        if (int(match.group(1)), int(match.group(2))) < _FREE_THREADED_MIN_PY:
            return not want_ft
        dbg = self._ctx.host.run([*pip_cmd, "debug"], self._project_dir, _pip_env(), "pip")
        if dbg.returncode != 0:
            return False
        nodot = want_minor.replace(".", "")
        tag_match = re.search(rf"^\s*cp{nodot}-cp{nodot}(t?)d?-", dbg.stdout, re.MULTILINE)
        return tag_match is not None and bool(tag_match.group(1)) == want_ft

    def _can_use_native_pip_resolver(self, pip_cmd: Sequence[str]) -> bool:
        if not self._ctx.is_native:
            return False
        if self._ctx.spec.allow_source:
            return True
        if self._ctx.spec.python.version.strip().endswith("t"):
            return False
        return self._pip_matches_target_python(pip_cmd)

    def _pip_target_args(self) -> list[str]:
        if self._ctx.is_native and self._ctx.spec.allow_source:
            return []
        tags = pip_platform_tags(
            self._ctx.target,
            max_glibc=self._ctx.max_glibc,
            min_macos_version=self._ctx.min_macos,
            wheel_platform=self._ctx.uv_platform,
        )
        args: list[str] = []
        for tag in tags:
            args.extend(["--platform", tag])
        py_ver = self._ctx.spec.python.version.strip()
        freethreaded = py_ver.endswith("t")
        base = py_ver[:-1] if freethreaded else py_ver
        minor = ".".join(base.split(".")[:_MINOR_PARTS])
        args.extend(["--python-version", minor, "--implementation", "cp"])
        nodot = minor.replace(".", "")
        if freethreaded:
            args.extend(["--abi", f"cp{nodot}t", "--abi", "none"])
        else:
            args.extend(["--abi", f"cp{nodot}"])
        args.append("--only-binary=:all:")
        return args

    def _pip_index_args(self, extra_links: Sequence[Path], *, force_local: bool) -> list[str]:
        spec = self._ctx.spec
        args: list[str] = []
        if force_local or spec.offline or spec.effective_no_pypi:
            args.append("--no-index")
        else:
            if spec.index_url:
                args.extend(["--index-url", spec.index_url])
            for extra_url in spec.extra_index_urls:
                args.extend(["--extra-index-url", extra_url])
        seen: set[Path] = set()
        for link_dir in (*spec.wheels_dir, *extra_links):
            resolved = link_dir.resolve()
            if resolved not in seen:
                seen.add(resolved)
                args.extend(["--find-links", str(resolved)])
        return args

    def _pip_wheel_cache(self) -> Path:
        return (
            self._ctx.cache_root
            / "wheels"
            / f"{self._ctx.target.target_triple}-py{self._ctx.spec.python.version.strip()}"
        )


def redact_command(cmd: Sequence[str]) -> tuple[str, bool]:
    """Format ``cmd`` with URL userinfo credentials masked, returning ``(text, was_redacted)``."""
    redacted = False

    def _mask(match: re.Match[str]) -> str:
        nonlocal redacted
        raw = match.group(0)
        parts = urllib.parse.urlsplit(raw)
        if "@" not in parts.netloc:
            return raw
        _, _, hostport = parts.netloc.rpartition("@")
        redacted = True
        return urllib.parse.urlunsplit(parts._replace(netloc=f"***@{hostport}"))

    rendered = [_URL_IN_ARG_RE.sub(_mask, part) if "://" in part and "@" in part else part for part in cmd]
    return " ".join(rendered), redacted


def classify_lockfile(path: Path) -> LockfileKind:
    """Classify a lockfile or requirements path by its filename."""
    name = path.name
    matched = _EXACT_LOCKFILES.get(name)
    if matched is not None:
        return matched
    if name.startswith("pylock.") and name.endswith(".toml"):
        return "pylock"
    return "requirements-lock" if name.endswith(".lock") else "requirements"


def detect_lockfile(project_dir: Path) -> Optional[DetectedLockfile]:
    """Detect the highest-priority lockfile in ``project_dir`` or a parent ``uv`` workspace."""
    root = project_dir.resolve()
    local_uv = root / "uv.lock"
    if local_uv.is_file():
        return DetectedLockfile(path=local_uv, kind="uv", workspace_root=None)
    if not (root / ".git").exists():
        for parent in root.parents:
            candidate = parent / "uv.lock"
            if candidate.is_file() and _is_uv_workspace(parent, member=root):
                return DetectedLockfile(path=candidate, kind="uv", workspace_root=parent)
            if (parent / ".git").exists():
                break
    for filename, kind in _LOCKFILE_ORDER:
        candidate = root / filename
        if candidate.is_file():
            return DetectedLockfile(path=candidate, kind=kind, workspace_root=None)
    return None


def is_non_package_project(doc: Mapping[str, Any]) -> bool:
    """Return whether ``pyproject.toml`` explicitly disables building a project wheel."""
    tool = doc.get("tool")
    if not isinstance(tool, Mapping):
        return False
    uv_tbl = tool.get("uv")
    if isinstance(uv_tbl, Mapping) and uv_tbl.get("package") is False:
        return True
    poetry_tbl = tool.get("poetry")
    if isinstance(poetry_tbl, Mapping) and poetry_tbl.get("package-mode") is False:
        return True
    pdm_tbl = tool.get("pdm")
    return isinstance(pdm_tbl, Mapping) and pdm_tbl.get("distribution") is False


def expand_dependency_groups(doc: Mapping[str, Any], requested: Sequence[str]) -> tuple[str, ...]:
    """Expand PEP 735 ``[dependency-groups]`` entries, resolving ``include-group`` with cycle checks."""
    raw_groups = doc.get("dependency-groups")
    groups_map = _canon_table(raw_groups)
    canon_requested = [canonicalize_name(name) for name in requested]
    _validate_groups(groups_map, canon_requested, source="pyproject.toml")
    result: list[str] = []
    seen_reqs: set[str] = set()

    def _visit(group: str, stack: tuple[str, ...]) -> None:
        if group in stack:
            cycle = " -> ".join((*stack, group))
            msg = f"Cyclic dependency group include in pyproject.toml: {cycle}"
            raise VacpackError(msg)
        entries = groups_map.get(group)
        if not isinstance(entries, (list, tuple)):
            msg = f"Dependency group {group!r} in pyproject.toml must be a list."
            raise VacpackError(msg)
        for item in entries:
            if isinstance(item, str):
                cleaned = item.strip()
                if cleaned and cleaned not in seen_reqs:
                    seen_reqs.add(cleaned)
                    result.append(cleaned)
            elif isinstance(item, Mapping) and "include-group" in item and len(item) == 1:
                target = canonicalize_name(str(item["include-group"]))
                _validate_groups(groups_map, (target,), source="pyproject.toml")
                _visit(target, (*stack, group))
            else:
                msg = f"Invalid entry {item!r} in [dependency-groups].{group}"
                raise VacpackError(msg)

    for group in canon_requested:
        _visit(group, ())
    return tuple(result)


def _read_pyproject(project_dir: Optional[Path]) -> dict[str, Any]:
    if project_dir is None:
        return {}
    pyproject = project_dir / "pyproject.toml"
    return TomlReader.load(pyproject) if pyproject.is_file() else {}


def _is_uv_workspace(directory: Path, *, member: Optional[Path] = None) -> bool:
    pyproject = directory / "pyproject.toml"
    if not pyproject.is_file():
        return False
    doc = TomlReader.load(pyproject)
    tool = doc.get("tool")
    uv_tbl = tool.get("uv") if isinstance(tool, Mapping) else None
    ws = uv_tbl.get("workspace") if isinstance(uv_tbl, Mapping) else None
    if not isinstance(ws, Mapping) or member is None:
        return isinstance(ws, Mapping)
    try:
        rel = member.resolve().relative_to(directory.resolve()).as_posix()
    except ValueError:
        return False
    rel_parts = _split_glob_parts(rel)
    excludes = ws.get("exclude", ())
    if isinstance(excludes, (list, tuple)) and any(
        _match_glob_parts(rel_parts[:end], _split_glob_parts(str(pat)))
        for pat in excludes
        for end in range(1, len(rel_parts) + 1)
    ):
        return False
    members = ws.get("members")
    if isinstance(members, (list, tuple)):
        return any(_match_glob_parts(rel_parts, _split_glob_parts(str(pat))) for pat in members)
    return True


def _split_glob_parts(pattern: str) -> tuple[str, ...]:
    return tuple(part for part in pattern.replace("\\", "/").strip("/").split("/") if part and part != ".")


def _match_glob_parts(path_parts: Sequence[str], pat_parts: Sequence[str]) -> bool:
    if not pat_parts:
        return not path_parts
    head = pat_parts[0]
    if head == "**":
        return _match_glob_parts(path_parts, pat_parts[1:]) or (
            bool(path_parts) and _match_glob_parts(path_parts[1:], pat_parts)
        )
    return (
        bool(path_parts)
        and fnmatch.fnmatchcase(path_parts[0], head)
        and _match_glob_parts(path_parts[1:], pat_parts[1:])
    )


def _read_project_extras(doc: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    extras: dict[str, tuple[str, ...]] = {}
    project = doc.get("project")
    if isinstance(project, Mapping) and isinstance(project.get("optional-dependencies"), Mapping):
        for key, val in project["optional-dependencies"].items():
            if isinstance(val, (list, tuple)):
                extras[canonicalize_name(str(key))] = tuple(str(item) for item in val)
    tool = doc.get("tool")
    poetry = tool.get("poetry") if isinstance(tool, Mapping) else None
    if not extras and isinstance(poetry, Mapping) and isinstance(poetry.get("extras"), Mapping):
        for key, val in poetry["extras"].items():
            if isinstance(val, (list, tuple)):
                extras[canonicalize_name(str(key))] = tuple(str(item) for item in val)
    return extras


def _read_pdm_dev_groups(doc: Mapping[str, Any]) -> frozenset[str]:
    names: set[str] = set()
    dep_groups = doc.get("dependency-groups")
    if isinstance(dep_groups, Mapping):
        names.update(canonicalize_name(str(k)) for k in dep_groups)
    tool = doc.get("tool")
    pdm_tbl = tool.get("pdm") if isinstance(tool, Mapping) else None
    if isinstance(pdm_tbl, Mapping) and isinstance(pdm_tbl.get("dev-dependencies"), Mapping):
        names.update(canonicalize_name(str(k)) for k in pdm_tbl["dev-dependencies"])
    return frozenset(names)


def _resolve_extras(
    available: Collection[str], requested: Sequence[str], *, all_extras: bool, source: str
) -> tuple[str, ...]:
    avail = {canonicalize_name(item) for item in available if item.strip()}
    if all_extras:
        return tuple(sorted(avail))
    resolved: list[str] = []
    for item in requested:
        canon = canonicalize_name(item)
        if canon not in avail:
            listed = ", ".join(sorted(avail)) if avail else "none"
            msg = f"Unknown extra {item!r} in {source}. Available extras: {listed}."
            raise VacpackError(msg)
        if canon not in resolved:
            resolved.append(canon)
    return tuple(resolved)


def _expand_self_extras(
    project_name: str, extras_map: Mapping[str, Sequence[str]], initial: Sequence[str]
) -> tuple[str, ...]:
    if not project_name or not extras_map or not initial:
        return tuple(initial)
    ordered: list[str] = []
    seen: set[str] = set()
    queue: deque[str] = deque(initial)
    while queue:
        extra = queue.popleft()
        if extra in seen:
            continue
        seen.add(extra)
        ordered.append(extra)
        for raw_dep in extras_map.get(extra, ()):
            try:
                parsed = parse_requirement_spec(raw_dep)
            except VacpackError:
                continue
            if canonicalize_name(parsed.name) == project_name:
                queue.extend(ex for ex in parsed.extras if ex not in seen)
    return tuple(ordered)


def _validate_groups(available: Collection[str], requested: Sequence[str], *, source: str) -> None:
    if not requested:
        return
    avail = {canonicalize_name(item) for item in available if item.strip()}
    for group in requested:
        if canonicalize_name(group) not in avail:
            listed = ", ".join(sorted(avail)) if avail else "none"
            msg = f"Unknown dependency group {group!r} in {source}. Available groups: {listed}."
            raise VacpackError(msg)


def _read_wheel_metadata(wheel_path: Path) -> _WheelMeta:
    try:
        with zipfile.ZipFile(wheel_path, "r") as zf:
            meta_names = [
                name
                for name in zf.namelist()
                if len(name.split("/")) == _METADATA_PARTS
                and name.split("/")[0].endswith(".dist-info")
                and name.endswith("/METADATA")
            ]
            if not meta_names:
                msg = f"Wheel {wheel_path.name} is missing .dist-info/METADATA."
                raise VacpackError(msg)
            raw = zf.read(min(meta_names))
    except (OSError, zipfile.BadZipFile) as exc:
        msg = f"Failed to read metadata from wheel {wheel_path}: {exc}"
        raise VacpackError(msg) from exc
    parsed = BytesParser().parsebytes(raw)
    name = canonicalize_name(str(parsed.get("Name") or wheel_path.name.split("-", 1)[0]))
    version = str(parsed.get("Version") or "").strip()
    provides = tuple(canonicalize_name(str(item)) for item in (parsed.get_all("Provides-Extra") or ()))
    requires = tuple(str(item).strip() for item in (parsed.get_all("Requires-Dist") or ()) if str(item).strip())
    return _WheelMeta(name=name, version=version, provides_extras=provides, requires_dist=requires)


def _format_wheel_arg(wheel_path: Path, extras: Sequence[str]) -> str:
    if not extras:
        return str(wheel_path)
    return f"{wheel_path}[{','.join(extras)}]"


def _format_req_line(head: str, hashes: Sequence[str]) -> str:
    unique = sorted({item.strip() for item in hashes if item.strip()})
    if not unique:
        return head
    suffix = " ".join(f"--hash={item}" for item in unique)
    return f"{head} {suffix}"


def _append_hash_map(raw: object, target: list[str]) -> None:
    if isinstance(raw, Mapping):
        for alg, digest in raw.items():
            if str(alg).strip() and str(digest).strip():
                target.append(f"{str(alg).strip()}:{str(digest).strip()}")


def _collect_file_hashes(raw: object) -> list[str]:
    hashes: list[str] = []
    for item in _as_mapping_list(raw):
        digest = item.get("hash")
        if isinstance(digest, str) and digest.strip():
            hashes.append(digest.strip())
    return hashes


def _record_local_wheel(raw_path: str, lock_path: Path, name: str, find_links: list[Path]) -> None:
    cleaned = raw_path.strip()
    if not cleaned.lower().endswith(".whl"):
        msg = f"Unsupported local path dependency {name!r} ({cleaned}) in {lock_path.name}."
        raise VacpackError(msg)
    find_links.append((lock_path.parent / cleaned).resolve().parent)


def _build_export(lines: Sequence[str], find_links: Sequence[Path], source: Path) -> ExportedRequirements:
    unique_links = tuple(dict.fromkeys(find_links))
    text = ("\n".join(lines) + "\n") if lines else ""
    return ExportedRequirements(text=text, is_locked=True, extra_find_links=unique_links, source=source)


def _as_mapping_list(raw: object) -> list[Mapping[str, Any]]:
    if not isinstance(raw, (list, tuple)):
        return []
    return [item for item in raw if isinstance(item, Mapping)]


def _canon_table(raw: object) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        return {}
    return {canonicalize_name(str(k)): v for k, v in raw.items()}


def _marker_matches_any_extra(marker: str, base_env: Mapping[str, MarkerValue], extras: Sequence[str]) -> bool:
    return any(evaluate_marker(marker, {**base_env, "extra": extra}) for extra in ("", *extras))


def _poetry_mentions_extra(markers: object, active_groups: Collection[str]) -> bool:
    if isinstance(markers, str):
        return "extra" in markers
    if isinstance(markers, Mapping):
        return any("extra" in str(val) for key, val in markers.items() if canonicalize_name(str(key)) in active_groups)
    return False


def _is_poetry_dep_optional(spec: object) -> bool:
    if isinstance(spec, Mapping):
        return spec.get("optional") is True
    if isinstance(spec, (list, tuple)) and spec:
        return all(isinstance(item, Mapping) and item.get("optional") is True for item in spec)
    return False


def _poetry_optional_closure(
    lock_extras: Mapping[str, Any], packages: Sequence[Mapping[str, Any]], resolved_extras: Sequence[str]
) -> set[str]:
    if not resolved_extras:
        return set()
    deps_by_name: dict[str, list[str]] = {}
    for pkg in packages:
        canon = canonicalize_name(str(pkg.get("name", "")))
        deps = pkg.get("dependencies")
        if isinstance(deps, Mapping):
            deps_by_name.setdefault(canon, []).extend(
                canonicalize_name(str(k)) for k, val in deps.items() if not _is_poetry_dep_optional(val)
            )
    allowed: set[str] = set()
    queue: deque[str] = deque()
    for extra in resolved_extras:
        items = lock_extras.get(extra, ())
        if isinstance(items, (list, tuple)):
            for item in items:
                head = str(item).split("(", 1)[0].split("[", 1)[0].strip()
                if head:
                    queue.append(canonicalize_name(head))
    while queue:
        cur = queue.popleft()
        if cur in allowed:
            continue
        allowed.add(cur)
        queue.extend(dep for dep in deps_by_name.get(cur, ()) if dep not in allowed)
    return allowed


def _is_remote_url(value: str) -> bool:
    lowered = value.strip().lower()
    return "://" in lowered and not lowered.startswith("file://")


def _atomic_copy_file(source: Path, dest: Path) -> None:
    with tempfile.NamedTemporaryFile(
        dir=str(dest.parent), prefix=f".{dest.name}.", suffix=".tmp", delete=False
    ) as sink:
        tmp_path = Path(sink.name)
        try:
            with source.open("rb") as src:
                shutil.copyfileobj(src, sink)
        except BaseException:
            sink.close()
            tmp_path.unlink(missing_ok=True)
            raise
    try:
        tmp_path.replace(dest)
    except PermissionError:
        tmp_path.unlink(missing_ok=True)
        if not dest.is_file():
            raise
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _reject_offline_direct_urls(req_lines: Sequence[str]) -> None:
    for line in req_lines:
        body = line.strip()
        for prefix in _EDITABLE_LINE_PREFIXES:
            if body.startswith(prefix):
                body = body[len(prefix) :].strip()
                break
        body = body.split(" --", 1)[0].strip()
        if not body:
            continue
        head = body.split()[0]
        if "://" in head and ("@" not in head or head.index("://") < head.index("@")):
            candidate = head
        elif "@" in body:
            rhs = body.split("@", 1)[1].strip()
            candidate = rhs.split()[0] if rhs else ""
        else:
            candidate = ""
        if candidate and _is_remote_url(candidate):
            safe_line, _ = redact_command((line,))
            msg = f"Cannot download direct URL dependency {safe_line!r} with pip in offline mode."
            raise VacpackError(msg)


def _uv_env(min_macos: Optional[tuple[int, int]] = None) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("UV_COMPILE_BYTECODE", None)
    if min_macos is not None:
        env["MACOSX_DEPLOYMENT_TARGET"] = f"{min_macos[0]}.{min_macos[1]}"
    return env


def _pip_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PIP_COMPILE", None)
    env.pop("PIP_REQUIRE_VIRTUALENV", None)
    return env
