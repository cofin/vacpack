"""Pure-Python PEP 440 version, PEP 508/751 marker, requirements, and pip platform tag helpers."""

import itertools
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Optional, Union

from vacpack.exceptions import VacpackError
from vacpack.targets import TargetSpec

__all__ = (
    "MarkerEnv",
    "ParsedRequirement",
    "Pep440Version",
    "RequirementsInfo",
    "canonicalize_name",
    "evaluate_marker",
    "filter_requirements_for_target",
    "inspect_requirements",
    "parse_requirement_spec",
    "pip_platform_tags",
    "target_marker_env",
    "version_matches_specifiers",
)

MarkerValue = Union[str, frozenset[str]]
MarkerEnv = Mapping[str, MarkerValue]
_LocalPart = tuple[int, int, str]
_CmpKey = tuple[
    int, tuple[int, ...], tuple[int, str, int], tuple[int, int], tuple[int, int], tuple[int, tuple[_LocalPart, ...]]
]

_CANON_RE: Final[re.Pattern[str]] = re.compile(r"[-_.]+")
_VERSION_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s*v?"
    r"(?:(?P<epoch>[0-9]+)!)?"
    r"(?P<release>[0-9]+(?:\.[0-9]+)*)"
    r"(?:[-_.]?(?P<pre_l>alpha|a|beta|b|preview|pre|c|rc)[-_.]?(?P<pre_n>[0-9]+)?)?"
    r"(?:-(?P<post_n1>[0-9]+)|[-_.]?(?P<post_l>post|rev|r)[-_.]?(?P<post_n2>[0-9]+)?)?"
    r"(?:[-_.]?(?P<dev_l>dev)[-_.]?(?P<dev_n>[0-9]+)?)?"
    r"(?:\+(?P<local>[a-z0-9]+(?:[-_.][a-z0-9]+)*))?"
    r"\s*$",
    re.IGNORECASE,
)
_SPEC_CLAUSE_RE: Final[re.Pattern[str]] = re.compile(r"^\s*(===|==|!=|<=|>=|~=|<|>)\s*(.+?)\s*$")
_REQ_HEAD_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s*(?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)"
    r"(?:\s*\[\s*(?P<extras>[^\]]*)\s*\])?"
    r"\s*(?P<rest>.*)$"
)
_EXACT_PIN_RE: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?(?:\s*\[[^\]]*\])?\s*==\s*[^=,\s*]+$"
)
_SELF_REQ_RE: Final[re.Pattern[str]] = re.compile(r"^\.(?:[/\\])?(?:\s*\[[^\]]*\])?$")
_TOKEN_RE: Final[re.Pattern[str]] = re.compile(
    r"\s*(?:"
    r"(?P<lparen>\()|"
    r"(?P<rparen>\))|"
    r"(?P<op>===|==|!=|<=|>=|~=|<|>|not\s+in\b|in\b)|"
    r"(?P<bool>and\b|or\b)|"
    r"(?P<squote>'[^']*')|"
    r'(?P<dquote>"[^"]*")|'
    r"(?P<ident>[A-Za-z_][A-Za-z0-9_.]*)"
    r")"
)
_MANYLINUX_RE: Final[re.Pattern[str]] = re.compile(r"manylinux_(\d+)_(\d+)")
_MUSLLINUX_RE: Final[re.Pattern[str]] = re.compile(r"musllinux_(\d+)_(\d+)")
_MACOSX_RE: Final[re.Pattern[str]] = re.compile(r"macosx_(\d+)_(\d+)")
_PREFIX_SPLIT_RE: Final[re.Pattern[str]] = re.compile(r"^([0-9]+)(.*)$")

_PRE_ALIASES: Final[dict[str, str]] = {
    "a": "a",
    "alpha": "a",
    "b": "b",
    "beta": "b",
    "c": "rc",
    "pre": "rc",
    "preview": "rc",
    "rc": "rc",
}
_MARKER_ALIASES: Final[dict[str, str]] = {
    "os.name": "os_name",
    "platform.machine": "platform_machine",
    "platform.python_implementation": "platform_python_implementation",
    "platform.version": "platform_version",
    "python_implementation": "platform_python_implementation",
    "sys.platform": "sys_platform",
}
_KNOWN_MARKER_VARS: Final[frozenset[str]] = frozenset({
    "dependency_groups",
    "extra",
    "extras",
    "implementation_name",
    "implementation_version",
    "os_name",
    "platform_machine",
    "platform_python_implementation",
    "platform_release",
    "platform_system",
    "platform_version",
    "python_full_version",
    "python_version",
    "sys_platform",
})
_SET_MARKER_VARS: Final[frozenset[str]] = frozenset({"dependency_groups", "extras"})
_VERSION_OPS: Final[frozenset[str]] = frozenset({"==", "!=", "<=", ">=", "<", ">", "~="})
_INCLUDE_PREFIXES: Final[tuple[str, ...]] = ("-r ", "-r=", "--requirement ", "--requirement=")
_EDITABLE_PREFIXES: Final[tuple[str, ...]] = ("-e ", "--editable ", "--editable=")
_MIN_COMPAT_PARTS: Final[int] = 2
_MINOR_PARTS: Final[int] = 2
_GLIBC_MAJOR_TWO: Final[int] = 2
_GLIBC_DEFAULT_MINOR: Final[int] = 28
_GLIBC_MIN_MINOR: Final[int] = 5
_GLIBC_2014_MINOR: Final[int] = 17
_GLIBC_2010_MINOR: Final[int] = 12
_GLIBC_1_MINOR: Final[int] = 5
_MUSL_DEFAULT_MINOR: Final[int] = 2
_MACOS_MODERN_MAJOR: Final[int] = 11
_MACOS_TEN_MAJOR: Final[int] = 10
_MACOS_TEN_MAX_MINOR: Final[int] = 16
_MACOS_TEN_MIN_MINOR: Final[int] = 9
_MACOS_DEFAULT: Final[tuple[int, int]] = (13, 0)
_PAIR_LEN: Final[int] = 2


@dataclass(frozen=True)
class Pep440Version:
    """Parsed PEP 440 version supporting canonical formatting and ordering."""

    __slots__ = ("dev", "epoch", "local", "post", "pre", "release")

    epoch: int
    release: tuple[int, ...]
    pre: Optional[tuple[str, int]]
    post: Optional[int]
    dev: Optional[int]
    local: Optional[tuple[Union[int, str], ...]]

    @property
    def is_prerelease(self) -> bool:
        """Return whether this version has a pre-release or dev segment."""
        return self.pre is not None or self.dev is not None

    @property
    def is_postrelease(self) -> bool:
        """Return whether this version has a post-release segment."""
        return self.post is not None

    @property
    def public(self) -> "Pep440Version":
        """Return this version without its local segment."""
        if self.local is None:
            return self
        return Pep440Version(self.epoch, self.release, self.pre, self.post, self.dev, None)

    @property
    def base_version(self) -> "Pep440Version":
        """Return only the epoch and release segments."""
        return Pep440Version(self.epoch, self.release, None, None, None, None)

    @property
    def public_str(self) -> str:
        """Format the public portion of this version in canonical PEP 440 form."""
        parts: list[str] = []
        if self.epoch:
            parts.append(f"{self.epoch}!")
        parts.append(".".join(str(num) for num in self.release))
        if self.pre is not None:
            parts.append(f"{self.pre[0]}{self.pre[1]}")
        if self.post is not None:
            parts.append(f".post{self.post}")
        if self.dev is not None:
            parts.append(f".dev{self.dev}")
        return "".join(parts)

    @classmethod
    def parse(cls, raw: str) -> Optional["Pep440Version"]:
        """Parse ``raw`` as a PEP 440 version, returning ``None`` when invalid."""
        match = _VERSION_RE.fullmatch(raw)
        if match is None:
            return None
        epoch = int(match.group("epoch") or 0)
        release = tuple(int(part) for part in match.group("release").split("."))
        pre_l = match.group("pre_l")
        pre = (_PRE_ALIASES[pre_l.lower()], int(match.group("pre_n") or 0)) if pre_l else None
        post = cls._extract_post(match)
        dev = int(match.group("dev_n") or 0) if match.group("dev_l") is not None else None
        local_raw = match.group("local")
        local: Optional[tuple[Union[int, str], ...]] = None
        if local_raw is not None:
            local = tuple(int(part) if part.isdigit() else part.lower() for part in re.split(r"[-_.]", local_raw))
        return cls(epoch, release, pre, post, dev, local)

    def cmp_key(self) -> _CmpKey:
        """Return a tuple implementing PEP 440 total ordering."""
        trimmed = list(self.release)
        while trimmed and trimmed[-1] == 0:
            trimmed.pop()
        if self.pre is None and self.post is None and self.dev is not None:
            pre_key = (-1, "", 0)
        elif self.pre is None:
            pre_key = (1, "", 0)
        else:
            pre_key = (0, self.pre[0], self.pre[1])
        post_key = (-1, 0) if self.post is None else (0, self.post)
        dev_key = (1, 0) if self.dev is None else (0, self.dev)
        if self.local is None:
            local_key: tuple[int, tuple[_LocalPart, ...]] = (0, ())
        else:
            encoded = tuple((1, item, "") if isinstance(item, int) else (0, 0, item) for item in self.local)
            local_key = (1, encoded)
        return (self.epoch, tuple(trimmed), pre_key, post_key, dev_key, local_key)

    def matches(self, op: str, spec_raw: str) -> Optional[bool]:
        """Evaluate a PEP 440 specifier against this version, or return ``None`` if invalid."""
        spec = spec_raw.strip()
        if op == "===":
            return self.public_str.lower() == spec.lower()
        if op in {"==", "!="}:
            matched = self._compare_equal(spec)
            if matched is None:
                return None
            return matched if op == "==" else not matched
        if spec.endswith(".*"):
            return None
        target = self.parse(spec)
        if target is None or (op in {"<=", ">=", "<", ">", "~="} and target.local is not None):
            return None
        return self._compare_ordered(op, target)

    def _compare_equal(self, spec: str) -> Optional[bool]:
        if spec.endswith(".*"):
            prefix = self.parse(spec[:-2])
            if prefix is None or prefix.local is not None or prefix.dev is not None:
                return None
            if self.epoch != prefix.epoch:
                return False
            left_parts = _version_split(_strip_epoch(self.public_str))
            right_parts = _version_split(_strip_epoch(prefix.public_str))
            return _prefix_matches(left_parts, right_parts)
        target = self.parse(spec)
        if target is None:
            return None
        if target.local is None:
            return self.public.cmp_key() == target.cmp_key()
        return self.cmp_key() == target.cmp_key()

    def _compare_ordered(self, op: str, target: "Pep440Version") -> Optional[bool]:
        if op == "<=":
            return self.public.cmp_key() <= target.cmp_key()
        if op == ">=":
            return self.public.cmp_key() >= target.cmp_key()
        if op == "<":
            return self._compare_less(target)
        if op == ">":
            return self._compare_greater(target)
        if op == "~=":
            return self._compare_compatible(target)
        return None

    def _compare_less(self, target: "Pep440Version") -> bool:
        if self.cmp_key() >= target.cmp_key():
            return False
        if not target.is_prerelease and self.is_prerelease:
            return self.base_version.cmp_key() != target.base_version.cmp_key()
        return True

    def _compare_greater(self, target: "Pep440Version") -> bool:
        if self.cmp_key() <= target.cmp_key():
            return False
        if (
            not target.is_postrelease
            and self.is_postrelease
            and self.base_version.cmp_key() == target.base_version.cmp_key()
        ):
            return False
        return not (self.local is not None and self.public.cmp_key() == target.cmp_key())

    def _compare_compatible(self, target: "Pep440Version") -> Optional[bool]:
        if len(target.release) < _MIN_COMPAT_PARTS:
            return None
        epoch_prefix = f"{target.epoch}!" if target.epoch else ""
        release_prefix = ".".join(str(num) for num in target.release[:-1])
        eq_match = self._compare_equal(f"{epoch_prefix}{release_prefix}.*")
        return bool(eq_match) and self.cmp_key() >= target.cmp_key()

    @staticmethod
    def _extract_post(match: re.Match[str]) -> Optional[int]:
        if match.group("post_n1") is not None:
            return int(match.group("post_n1"))
        if match.group("post_l") is not None:
            return int(match.group("post_n2") or 0)
        return None


@dataclass(frozen=True)
class ParsedRequirement:
    """Parsed PEP 508 requirement string used for metadata walking and extras expansion."""

    __slots__ = ("extras", "marker", "name", "specifier", "url")

    name: str
    extras: tuple[str, ...]
    specifier: str
    url: Optional[str]
    marker: Optional[str]


@dataclass(frozen=True)
class RequirementsInfo:
    """Summary of parsed and optionally target-filtered requirements lines."""

    __slots__ = ("all_hashed", "all_pinned", "has_requirements", "lines", "option_lines", "requirement_lines")

    has_requirements: bool
    all_pinned: bool
    all_hashed: bool
    lines: tuple[str, ...]
    requirement_lines: tuple[str, ...]
    option_lines: tuple[str, ...]


class _MarkerParser:
    """Recursive-descent parser and evaluator for PEP 508 and PEP 751 markers."""

    __slots__ = ("_env", "_pos", "_source", "_tokens")

    def __init__(self, source: str, env: MarkerEnv) -> None:
        self._source = source
        self._env = env
        self._tokens = self._tokenize(source)
        self._pos = 0

    def evaluate(self) -> bool:
        """Parse and evaluate the full marker expression."""
        if not self._tokens:
            return True
        result = self._parse_or()
        if self._pos != len(self._tokens):
            kind, text = self._tokens[self._pos]
            msg = f"Unexpected {kind} {text!r} in marker {self._source!r}"
            raise VacpackError(msg)
        return result

    @staticmethod
    def _tokenize(source: str) -> list[tuple[str, str]]:
        tokens: list[tuple[str, str]] = []
        pos = 0
        length = len(source)
        while pos < length:
            if source[pos].isspace():
                pos += 1
                continue
            match = _TOKEN_RE.match(source, pos)
            if match is None:
                msg = f"Invalid marker syntax near {source[pos:]!r} in {source!r}"
                raise VacpackError(msg)
            kind = match.lastgroup or ""
            value = match.group(kind)
            if kind in {"squote", "dquote"}:
                tokens.append(("str", value[1:-1]))
            elif kind == "op":
                tokens.append(("op", " ".join(value.split())))
            else:
                tokens.append((kind, value))
            pos = match.end()
        return tokens

    def _parse_or(self) -> bool:
        value = self._parse_and()
        while self._peek() == ("bool", "or"):
            self._pos += 1
            rhs = self._parse_and()
            value = value or rhs
        return value

    def _parse_and(self) -> bool:
        value = self._parse_atom()
        while self._peek() == ("bool", "and"):
            self._pos += 1
            rhs = self._parse_atom()
            value = value and rhs
        return value

    def _parse_atom(self) -> bool:
        if self._peek() == ("lparen", "("):
            self._pos += 1
            inner = self._parse_or()
            if self._peek() != ("rparen", ")"):
                msg = f"Missing closing ')' in marker {self._source!r}"
                raise VacpackError(msg)
            self._pos += 1
            return inner
        left_kind, left_raw = self._read_operand()
        op_tok = self._peek()
        if op_tok is None or op_tok[0] != "op":
            msg = f"Expected comparison operator in marker {self._source!r}"
            raise VacpackError(msg)
        self._pos += 1
        right_kind, right_raw = self._read_operand()
        return self._eval_comparison((left_kind, left_raw), op_tok[1], (right_kind, right_raw))

    def _read_operand(self) -> tuple[str, str]:
        tok = self._peek()
        if tok is None or tok[0] not in {"ident", "str"}:
            msg = f"Expected marker variable or quoted string in {self._source!r}"
            raise VacpackError(msg)
        self._pos += 1
        if tok[0] == "ident":
            name = _MARKER_ALIASES.get(tok[1], tok[1])
            if name not in _KNOWN_MARKER_VARS:
                msg = f"Unknown marker variable {tok[1]!r} in {self._source!r}"
                raise VacpackError(msg)
            return ("var", name)
        return ("str", tok[1])

    def _resolve_operand(self, operand: tuple[str, str]) -> MarkerValue:
        kind, raw = operand
        if kind == "str":
            return raw
        if raw in self._env:
            return self._env[raw]
        return frozenset() if raw in _SET_MARKER_VARS else ""

    def _eval_comparison(self, left: tuple[str, str], op: str, right: tuple[str, str]) -> bool:
        lhs = self._resolve_operand(left)
        rhs = self._resolve_operand(right)
        if isinstance(lhs, frozenset) or isinstance(rhs, frozenset):
            if isinstance(lhs, str) and isinstance(rhs, frozenset) and op in {"in", "not in"}:
                present = canonicalize_name(lhs) in rhs
                return present if op == "in" else not present
            msg = f"Unsupported operator {op!r} for set marker in {self._source!r}"
            raise VacpackError(msg)
        if left == ("var", "extra") or right == ("var", "extra"):
            lhs = canonicalize_name(lhs) if lhs else ""
            rhs = canonicalize_name(rhs) if rhs else ""
        return _eval_string_or_version(lhs, op, rhs, self._source)

    def _peek(self) -> Optional[tuple[str, str]]:
        return self._tokens[self._pos] if self._pos < len(self._tokens) else None


def canonicalize_name(name: str) -> str:
    """Normalize a Python distribution, extra, or dependency group name per PEP 503."""
    return _CANON_RE.sub("-", name.strip()).lower()


def evaluate_marker(marker: str, env: MarkerEnv) -> bool:
    """Evaluate a PEP 508 or PEP 751 marker string against ``env``."""
    cleaned = marker.strip()
    if not cleaned or cleaned == "*":
        return True
    return _MarkerParser(cleaned, env).evaluate()


def _clause_matches(version_str: str, version: Optional[Pep440Version], part: str, specifier_set: str) -> bool:
    match = _SPEC_CLAUSE_RE.fullmatch(part)
    if match is None:
        msg = f"Invalid version specifier {part!r} in {specifier_set!r}"
        raise VacpackError(msg)
    op, rhs = match.group(1), match.group(2)
    if op == "===":
        return version_str.strip().lower() == rhs.lower()
    if version is None:
        return False
    matched = version.matches(op, rhs)
    if matched is None:
        msg = f"Invalid PEP 440 specifier {part!r} in {specifier_set!r}"
        raise VacpackError(msg)
    return matched


def version_matches_specifiers(version_str: str, specifier_set: str) -> bool:
    """Return whether ``version_str`` satisfies every comma-separated PEP 440 specifier."""
    cleaned = specifier_set.strip()
    if not cleaned:
        return True
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = cleaned[1:-1].strip()
    version = Pep440Version.parse(version_str)
    clauses = (part.strip() for part in cleaned.split(",") if part.strip())
    return all(_clause_matches(version_str, version, part, specifier_set) for part in clauses)


def target_marker_env(
    target: TargetSpec,
    python_version: str,
    *,
    full_version: Optional[str] = None,
    extra: str = "",
    extras: frozenset[str] = frozenset(),
    dependency_groups: frozenset[str] = frozenset(),
) -> dict[str, MarkerValue]:
    """Build a PEP 508 and PEP 751 marker environment dictionary for ``target``."""
    cleaned = python_version.strip()
    base = cleaned.removesuffix("t")
    parts = base.split(".")
    minor = ".".join(parts[:_MINOR_PARTS]) if len(parts) >= _MINOR_PARTS else base
    if full_version:
        resolved_full = full_version.strip()
    elif len(parts) > _MINOR_PARTS:
        resolved_full = base
    else:
        resolved_full = f"{minor}.0"

    if target.os_name == "linux":
        os_name, sys_plat, plat_sys, plat_rel = "posix", "linux", "Linux", ""
        machine = "x86_64" if target.arch == "x86_64" else "aarch64"
    elif target.os_name == "darwin":
        os_name, sys_plat, plat_sys, plat_rel = "posix", "darwin", "Darwin", ""
        machine = "x86_64" if target.arch == "x86_64" else "arm64"
    else:
        os_name, sys_plat, plat_sys, plat_rel = "nt", "win32", "Windows", "10"
        machine = "AMD64" if target.arch == "x86_64" else "ARM64"

    return {
        "dependency_groups": frozenset(canonicalize_name(item) for item in dependency_groups if item.strip()),
        "extra": canonicalize_name(extra) if extra.strip() else "",
        "extras": frozenset(canonicalize_name(item) for item in extras if item.strip()),
        "implementation_name": "cpython",
        "implementation_version": resolved_full,
        "os_name": os_name,
        "platform_machine": machine,
        "platform_python_implementation": "CPython",
        "platform_release": plat_rel,
        "platform_system": plat_sys,
        "platform_version": "",
        "python_full_version": resolved_full,
        "python_version": minor,
        "sys_platform": sys_plat,
    }


def parse_requirement_spec(raw: str) -> ParsedRequirement:
    """Parse a PEP 508 requirement string into name, extras, specifier, URL, and marker."""
    body, marker = _split_marker(raw.strip())
    match = _REQ_HEAD_RE.fullmatch(body)
    if match is None:
        msg = f"Unsupported requirement specification: {raw!r}"
        raise VacpackError(msg)
    name = match.group("name")
    raw_extras = match.group("extras") or ""
    extras = tuple(canonicalize_name(item) for item in raw_extras.split(",") if item.strip())
    rest = match.group("rest").strip()
    url: Optional[str] = None
    specifier = ""
    if rest.startswith("@"):
        url = rest[1:].strip()
    else:
        specifier = rest[1:-1].strip() if rest.startswith("(") and rest.endswith(")") else rest
    return ParsedRequirement(name=name, extras=extras, specifier=specifier, url=url, marker=marker or None)


def inspect_requirements(text: str, *, strip_self: bool = False) -> RequirementsInfo:
    """Inspect requirements text without filtering environment markers."""
    return _process_requirements(text, None, strip_self=strip_self, strip_markers=False)


def filter_requirements_for_target(
    text: str, env: MarkerEnv, *, strip_self: bool = False, strip_markers: bool = False
) -> RequirementsInfo:
    """Filter requirements text against ``env`` and report pinning and hash coverage."""
    return _process_requirements(text, env, strip_self=strip_self, strip_markers=strip_markers)


def pip_platform_tags(
    target: TargetSpec,
    *,
    max_glibc: Optional[tuple[int, int]] = None,
    min_macos_version: Optional[tuple[int, int]] = None,
    wheel_platform: Optional[str] = None,
) -> tuple[str, ...]:
    """Return the full ordered list of compatible ``pip --platform`` tags for ``target``."""
    custom = wheel_platform.strip() if wheel_platform and wheel_platform.strip() != target.uv_platform else ""
    if target.os_name == "windows":
        if custom in {"win_amd64", "win_arm64"}:
            return (custom,)
        return ("win_amd64",) if target.arch == "x86_64" else ("win_arm64",)
    if target.os_name == "darwin":
        return _macos_platform_tags(target, min_macos_version, custom)
    if target.abi == "musl":
        return _musl_platform_tags(target.arch, custom)
    return _glibc_platform_tags(target.arch, max_glibc or target.max_glibc, custom)


def _parse_custom_glibc(custom: str) -> Optional[tuple[int, int]]:
    match = _MANYLINUX_RE.search(custom)
    if match is not None:
        return int(match.group(1)), int(match.group(2))
    legacy = {"manylinux2014": _GLIBC_2014_MINOR, "manylinux2010": _GLIBC_2010_MINOR, "manylinux1": _GLIBC_1_MINOR}
    for token, minor in legacy.items():
        if token in custom:
            return _GLIBC_MAJOR_TWO, minor
    return None


def _glibc_platform_tags(arch: str, glibc: Optional[tuple[int, int]], custom: str) -> tuple[str, ...]:
    major, minor = glibc or (_GLIBC_MAJOR_TWO, _GLIBC_DEFAULT_MINOR)
    if custom:
        parsed = _parse_custom_glibc(custom)
        if parsed is not None:
            major, minor = parsed
        elif "-" not in custom:
            return (custom,)
    if major != _GLIBC_MAJOR_TWO:
        return (f"manylinux_{major}_{minor}_{arch}",)
    tags: list[str] = []
    for cur in range(minor, _GLIBC_MIN_MINOR - 1, -1):
        tags.append(f"manylinux_2_{cur}_{arch}")
        if cur == _GLIBC_2014_MINOR:
            tags.append(f"manylinux2014_{arch}")
        elif cur == _GLIBC_2010_MINOR and arch == "x86_64":
            tags.append("manylinux2010_x86_64")
        elif cur == _GLIBC_1_MINOR and arch == "x86_64":
            tags.append("manylinux1_x86_64")
    tags.append(f"linux_{arch}")
    return tuple(tags)


def _musl_platform_tags(arch: str, custom: str) -> tuple[str, ...]:
    minor = _MUSL_DEFAULT_MINOR
    if custom:
        match = _MUSLLINUX_RE.search(custom)
        if match is not None:
            minor = int(match.group(2))
        elif "-" not in custom:
            return (custom,)
    return tuple(f"musllinux_1_{cur}_{arch}" for cur in range(minor, -1, -1))


def _macos_platform_tags(target: TargetSpec, min_macos: Optional[tuple[int, int]], custom: str) -> tuple[str, ...]:
    major, minor = min_macos or target.min_macos_version or _MACOS_DEFAULT
    if custom:
        match = _MACOSX_RE.search(custom)
        if match is not None:
            major, minor = int(match.group(1)), int(match.group(2))
        elif "-" not in custom:
            return (custom,)
    mac_arch = "arm64" if target.arch == "aarch64" else "x86_64"
    tags: list[str] = []
    if major >= _MACOS_MODERN_MAJOR:
        for cur in range(major, _MACOS_MODERN_MAJOR - 1, -1):
            tags.append(f"macosx_{cur}_0_{mac_arch}")
            tags.append(f"macosx_{cur}_0_universal2")
        ten_start = _MACOS_TEN_MAX_MINOR
    elif major == _MACOS_TEN_MAJOR:
        ten_start = min(minor, _MACOS_TEN_MAX_MINOR)
    else:
        return (f"macosx_{major}_{minor}_{mac_arch}",)
    for cur in range(ten_start, _MACOS_TEN_MIN_MINOR - 1, -1):
        if mac_arch == "x86_64":
            tags.append(f"macosx_10_{cur}_x86_64")
        tags.append(f"macosx_10_{cur}_universal2")
    return tuple(tags)


def _version_split(version: str) -> list[str]:
    result: list[str] = []
    for item in version.split("."):
        match = _PREFIX_SPLIT_RE.match(item)
        if match is not None and match.group(2):
            result.extend([match.group(1), match.group(2)])
        else:
            result.append(item)
    return result


def _strip_epoch(version: str) -> str:
    return version.split("!", 1)[1] if "!" in version else version


def _prefix_matches(left: list[str], right: list[str]) -> bool:
    left_rel = list(itertools.takewhile(str.isdigit, left))
    right_rel = list(itertools.takewhile(str.isdigit, right))
    left_tail = left[len(left_rel) :]
    right_tail = right[len(right_rel) :]
    if not right_tail:
        pad = max(0, len(right_rel) - len(left_rel))
        padded_left = [*left_rel, *(["0"] * pad), *left_tail]
        return padded_left[: len(right_rel)] == right_rel
    width = max(len(left_rel), len(right_rel))
    padded_left = [*left_rel, *(["0"] * (width - len(left_rel))), *left_tail]
    padded_right = [*right_rel, *(["0"] * (width - len(right_rel))), *right_tail]
    return padded_left[: len(padded_right)] == padded_right


def _eval_string_or_version(lhs: str, op: str, rhs: str, source: str) -> bool:
    if op == "in":
        return lhs in rhs
    if op == "not in":
        return lhs not in rhs
    if op == "===":
        return lhs.strip().lower() == rhs.strip().lower()
    if op in _VERSION_OPS:
        left_val, right_val = (rhs, lhs) if op in {"==", "!="} and lhs.strip().endswith(".*") else (lhs, rhs)
        parsed = Pep440Version.parse(left_val)
        if parsed is not None:
            matched = parsed.matches(op, right_val)
            if matched is not None:
                return matched
    return _eval_string_op(lhs, op, rhs, source)


def _eval_string_op(lhs: str, op: str, rhs: str, source: str) -> bool:
    if op == "==":
        return lhs == rhs
    if op == "!=":
        return lhs != rhs
    if op == "<":
        return lhs < rhs
    if op == "<=":
        return lhs <= rhs
    if op == ">":
        return lhs > rhs
    if op == ">=":
        return lhs >= rhs
    msg = f"Invalid compatible release comparison {lhs!r} {op} {rhs!r} in marker {source!r}"
    raise VacpackError(msg)


def _join_continuations(text: str) -> list[str]:
    joined: list[str] = []
    buf: list[str] = []
    for raw_line in text.splitlines():
        if raw_line.endswith("\\"):
            buf.append(raw_line[:-1])
        else:
            buf.append(raw_line)
            joined.append(" ".join(part.strip() for part in buf if part.strip()))
            buf.clear()
    if buf:
        joined.append(" ".join(part.strip() for part in buf if part.strip()))
    return joined


def _strip_comment(line: str) -> str:
    quote: Optional[str] = None
    for idx, ch in enumerate(line):
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in {"'", '"'}:
            quote = ch
        elif ch == "#" and (idx == 0 or line[idx - 1].isspace()):
            return line[:idx].strip()
    return line.strip()


def _split_trailing_options(line: str) -> tuple[str, str]:
    quote: Optional[str] = None
    for idx, ch in enumerate(line):
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in {"'", '"'}:
            quote = ch
        elif ch == "-" and idx > 0 and line[idx - 1].isspace() and line.startswith("--", idx):
            return line[:idx].strip(), line[idx:].strip()
    return line.strip(), ""


def _split_marker(body: str) -> tuple[str, str]:
    quote: Optional[str] = None
    for idx, ch in enumerate(body):
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in {"'", '"'}:
            quote = ch
        elif ch == ";":
            return body[:idx].strip(), body[idx + 1 :].strip()
    return body.strip(), ""


def _is_editable_self(line: str) -> bool:
    for prefix in _EDITABLE_PREFIXES:
        if line.startswith(prefix):
            target = line[len(prefix) :].strip()
            body, _ = _split_trailing_options(target)
            return bool(_SELF_REQ_RE.fullmatch(body))
    return False


def _has_hash_option(opts: str) -> bool:
    return any(tok == "--hash" or tok.startswith("--hash=") for tok in opts.split())


def _is_pinned_requirement(req_part: str, *, has_hash: bool) -> bool:
    if _EXACT_PIN_RE.fullmatch(req_part):
        return True
    if " @ " in req_part and has_hash:
        parts = req_part.split(" @ ", 1)
        return len(parts) == _PAIR_LEN and bool(parts[0].strip() and parts[1].strip())
    return False


def _render_requirement_line(
    cleaned: str, env: Optional[MarkerEnv], *, strip_self: bool, strip_markers: bool
) -> Optional[tuple[str, bool, bool]]:
    body, opts = _split_trailing_options(cleaned)
    req_part, marker = _split_marker(body)
    if strip_self and _SELF_REQ_RE.fullmatch(req_part):
        return None
    if env is not None and marker and not evaluate_marker(marker, env):
        return None
    rendered = req_part
    if marker and not strip_markers:
        rendered = f"{rendered} ; {marker}"
    if opts:
        rendered = f"{rendered} {opts}"
    has_hash = _has_hash_option(opts)
    return rendered, _is_pinned_requirement(req_part, has_hash=has_hash), has_hash


def _process_requirements(
    text: str, env: Optional[MarkerEnv], *, strip_self: bool, strip_markers: bool
) -> RequirementsInfo:
    lines: list[str] = []
    req_lines: list[str] = []
    opt_lines: list[str] = []
    pinned_flags: list[bool] = []
    hashed_flags: list[bool] = []
    has_include = False

    for raw in _join_continuations(text):
        cleaned = _strip_comment(raw)
        if not cleaned:
            continue
        if cleaned.startswith(_EDITABLE_PREFIXES):
            if strip_self and _is_editable_self(cleaned):
                continue
            lines.append(cleaned)
            req_lines.append(cleaned)
            pinned_flags.append(False)
            hashed_flags.append(False)
            continue
        if cleaned.startswith("-"):
            has_include = has_include or cleaned.startswith(_INCLUDE_PREFIXES)
            lines.append(cleaned)
            opt_lines.append(cleaned)
            continue
        entry = _render_requirement_line(cleaned, env, strip_self=strip_self, strip_markers=strip_markers)
        if entry is None:
            continue
        rendered, is_pinned, has_hash = entry
        lines.append(rendered)
        req_lines.append(rendered)
        pinned_flags.append(is_pinned)
        hashed_flags.append(has_hash)

    has_reqs = bool(req_lines) or has_include
    return RequirementsInfo(
        has_requirements=has_reqs,
        all_pinned=has_reqs and not has_include and all(pinned_flags),
        all_hashed=has_reqs and not has_include and all(hashed_flags),
        lines=tuple(lines),
        requirement_lines=tuple(req_lines),
        option_lines=tuple(opt_lines),
    )
