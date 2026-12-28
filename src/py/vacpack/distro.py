"""Base Python distribution staging, confined archive extraction, and dependency installation."""

import contextlib
import importlib
import importlib.util
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import zipfile
from pathlib import Path
from types import ModuleType
from typing import Final, Optional

from vacpack._download import download_verified as _download_verified
from vacpack._markers import Pep440Version
from vacpack._tooling import (
    CommandResult,
    DependencyContext,
    DependencyRunner,
    DependencyRunResult,
    ToolHost,
    redact_command,
)
from vacpack._tooling import detect_lockfile as _detect_lockfile
from vacpack.bundler import OnefileBundler
from vacpack.config import BytecodeMode, PackConfig, PythonConfig, PythonSize
from vacpack.elf import ElfInspector
from vacpack.exceptions import VacpackError, VacpackIntegrityError
from vacpack.runtime_cache import RuntimeCache
from vacpack.targets import PBS_RELEASE_TAG, ArtifactPin, TargetSpec

__all__ = (
    "PBS_SUPPORTED_VERSIONS",
    "ArchiveExtractor",
    "DependencyRunResult",
    "DistributionStager",
    "compile_staged_bytecode",
    "find_site_packages",
    "install_dependencies",
    "resolve_pbs_pin",
    "safe_extract_archive",
    "stage_python_distribution",
)

PBS_SUPPORTED_VERSIONS: Final[tuple[str, ...]] = ("3.11", "3.12", "3.13", "3.14", "3.14t", "3.15", "3.15t")
_PBS_BASE_URL: Final[str] = f"https://github.com/astral-sh/python-build-standalone/releases/download/{PBS_RELEASE_TAG}"
_MAX_SYMLINK_HOPS: Final[int] = 40
_DEFAULT_TOOL_TIMEOUT_SECS: Final[float] = 600.0
_ZSTD_MAGIC: Final[bytes] = b"\x28\xb5\x2f\xfd"
_ZSTD_SKIPPABLE_MIN: Final[int] = 0x50
_ZSTD_SKIPPABLE_MAX: Final[int] = 0x5F
_ZSTD_SKIPPABLE_TAIL: Final[bytes] = b"\x2a\x4d\x18"
_ZSTD_MAGIC_LEN: Final[int] = 4
_MINIMAL_POSIX_LIB_GLOBS: Final[tuple[str, ...]] = ("tcl*", "tk*", "Tix*", "itcl*", "thread*", "libtcl*", "libtk*")
_MINIMAL_WINDOWS_DLL_GLOBS: Final[tuple[str, ...]] = ("tcl*.dll", "tk*.dll", "tix*.dll")
_POSIX_PIP_SCRIPT_GLOBS: Final[tuple[str, ...]] = ("pip", "pip3", "pip3.*")
_WINDOWS_PIP_SCRIPT_GLOBS: Final[tuple[str, ...]] = (
    "pip.exe",
    "pip3.exe",
    "pip3.*.exe",
    "pip-script.py",
    "pip3-script.py",
    "pip3.*-script.py",
)

_PBS_FULL_VERSIONS: Final[dict[str, tuple[str, str]]] = {
    "3.11": ("3.11.18", ""),
    "3.12": ("3.12.16", ""),
    "3.13": ("3.13.18", ""),
    "3.14": ("3.14.11", ""),
    "3.14t": ("3.14.11", "-freethreaded"),
    "3.15": ("3.15.3", ""),
    "3.15t": ("3.15.3", "-freethreaded"),
}

_PBS_SHA256: Final[dict[tuple[str, str], str]] = {
    ("3.11", "x86_64-unknown-linux-gnu"): "5f30d27b1b62ad31d6a229d8da25a8d331fecde5ee64f8aef0ed53be0dadd0a3",
    ("3.11", "aarch64-unknown-linux-gnu"): "d7724ebe89a9e37ebd1e973f618c691dc434dd588994b41847215689a2e3bba0",
    ("3.11", "x86_64-unknown-linux-musl"): "59a866657867b5462e795ba68554db17ee972d1c5ed38efb2ac3df9a38fe4420",
    ("3.11", "aarch64-unknown-linux-musl"): "d939eb62f1ef33f9e86cc7c63303a0544c04f6aa185a1d38e27c8e255cb09ad4",
    ("3.11", "x86_64-apple-darwin"): "56b1ed9e7e9a6b70e827026058a0fdba5bbaab843df22d0da376a05a99feea15",
    ("3.11", "aarch64-apple-darwin"): "4532afc17efb9c01267f8ff8e691b5cbd7479e5dfa77c8987043c8d6124af2c8",
    ("3.11", "x86_64-pc-windows-msvc"): "6d08094757f2f7a0dc7bd6f64bdbd4cab2210c4ba203344cd496b1d506c0379e",
    ("3.11", "aarch64-pc-windows-msvc"): "f4ae5677af32e6f636cfd6d28ec94a1a813c31b2d0761c0c717547a5efd7ad0e",
    ("3.12", "x86_64-unknown-linux-gnu"): "482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad",
    ("3.12", "aarch64-unknown-linux-gnu"): "377068f63325422b75679c9c1b3f9a73d5630ea545b289cfe4bc6b969dfd1c20",
    ("3.12", "x86_64-unknown-linux-musl"): "0bc65be3823c51ce2d078b2c78dde841df212459401ce25a693ae7a61e1256ce",
    ("3.12", "aarch64-unknown-linux-musl"): "0525034afb43d2d55d1b56c6b8067c3d9a56f66998d16112f9063ca44e220a4c",
    ("3.12", "x86_64-apple-darwin"): "c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995",
    ("3.12", "aarch64-apple-darwin"): "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255",
    ("3.12", "x86_64-pc-windows-msvc"): "51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da",
    ("3.12", "aarch64-pc-windows-msvc"): "64477f2573a4acc1c61310ea50e5d02320da04c0529a61e1f93bc52325b53fcc",
    ("3.13", "x86_64-unknown-linux-gnu"): "ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7",
    ("3.13", "aarch64-unknown-linux-gnu"): "6ba18019c976442543df14609e3c8d32943a85dff417900cea3fc9290a61748d",
    ("3.13", "x86_64-unknown-linux-musl"): "f093e613b828749f8c2bfc7eee4196a0bb1f45604f505d98a48ebe1d4d536f1d",
    ("3.13", "aarch64-unknown-linux-musl"): "4e693dc43ad086c61369faea8cb04d71fd146bf0b1b886a65f74ad26910046a8",
    ("3.13", "x86_64-apple-darwin"): "f42a1c210e73a27dcbecb5bafc0ef6733b5d9f2606c73fc714ecef3e3428cfc0",
    ("3.13", "aarch64-apple-darwin"): "d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8",
    ("3.13", "x86_64-pc-windows-msvc"): "8eeb270d51cc9cd544cb6c314719f170b251859b61016ec7915494d016ef5932",
    ("3.13", "aarch64-pc-windows-msvc"): "5c4f730b340221d5513ca9f6490d85e987b7ea295287534bd03a5b4712e0b6db",
    ("3.14", "x86_64-unknown-linux-gnu"): "af8720bd1e0d71d84f3da6cbf0d8ac93fc1bc381e868f173c880a3f134bd0b19",
    ("3.14", "aarch64-unknown-linux-gnu"): "0d5e1d3b73331d78d11d2d8653f20fb6efb1ac2fac62845cd7fdd87dc2da2758",
    ("3.14", "x86_64-unknown-linux-musl"): "9e78ba6b59e5d13fc9055d96908a6c15611e414d89ef9513debc6e5e7159f8f4",
    ("3.14", "aarch64-unknown-linux-musl"): "a9c3edce9dbf8ebebabec2f3c4cae02953f2f4d85bb6d9ae1962bf614720a56e",
    ("3.14", "x86_64-apple-darwin"): "9e108fdb39f20ebcd1e618c3ece8d34e9b98731429e5f81729c867e94604b191",
    ("3.14", "aarch64-apple-darwin"): "31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c",
    ("3.14", "x86_64-pc-windows-msvc"): "2f672c11688b2da2978d8cdad544ae6b8260e015a913f0890b57855da0d7a69d",
    ("3.14", "aarch64-pc-windows-msvc"): "4293429d2be4d04c44dfa43310d4e58a96a4c15e57209285837b92fdf5bc04a6",
    ("3.14t", "x86_64-unknown-linux-gnu"): "dc6ce5ec25e8932ed1949394e0267bf3803a2b8def373bfe35fc1cba3de16df3",
    ("3.14t", "aarch64-unknown-linux-gnu"): "16eeb61597574b361ca91dd05e2bf0efe1253d569fa5485682430f893638e7b4",
    ("3.14t", "x86_64-unknown-linux-musl"): "d860f486718c4730d9d4a379ff37a5a34e8a2f5e6bbeaf932bd77b43b666feff",
    ("3.14t", "aarch64-unknown-linux-musl"): "d88336f3fc4ca33c2923563f5936d89858512624d1bd6dcdeb94d1da58108401",
    ("3.14t", "x86_64-apple-darwin"): "9d120d13e12d283110206c37f7b7618d852a5595a59adf5019dc9c5bf9c1e72b",
    ("3.14t", "aarch64-apple-darwin"): "d9b1d404c79a82520ae12be768a3d47814730f00b19e70cb7d2641f5656a7af0",
    ("3.14t", "x86_64-pc-windows-msvc"): "af23aad0a885ed8ac4dfef7b13d221c4535c1229d07409466318bb10d71fee01",
    ("3.14t", "aarch64-pc-windows-msvc"): "3f333a4aa26ebce7fc097c6a2a6a7d07b1a7418b8aa800c05a5aed5ceec24773",
    ("3.15", "x86_64-unknown-linux-gnu"): "8b24d2ebd7326059c68fabc9101526523421fc54b3a56e89e77b113111677da5",
    ("3.15", "aarch64-unknown-linux-gnu"): "f3cc37a6c2bc9e6e7b1dbae6c4b831a9c40721e06030b8421d0dc1669057e46d",
    ("3.15", "x86_64-unknown-linux-musl"): "f0b0ada5cc7612acc12affb55c4d184cc9b412de15b9abb6945259015f281662",
    ("3.15", "aarch64-unknown-linux-musl"): "2ca6e2a02ce0f06589fc91051ab65773478adbb2c56965a56bf0c497cdf1fb86",
    ("3.15", "x86_64-apple-darwin"): "db6b7cd50c3ef04829f2d188d1ca78c4c3a5779f3dc9818229d83d08686ad198",
    ("3.15", "aarch64-apple-darwin"): "84b278fa787bc1df60ca98b94e717170ac663718e63e0babaa5777d152578646",
    ("3.15", "x86_64-pc-windows-msvc"): "54093039080d089b12c3f769ce81cbe7f5b1508de1b228acd9f336d5d41d01ae",
    ("3.15", "aarch64-pc-windows-msvc"): "a42d463c7183f29fcdcacae8ffec343afd54d2479e0e756e60dae9b54e223254",
    ("3.15t", "x86_64-unknown-linux-gnu"): "37d40bf70e7834aa3fa3478b0d803b527f3aa976744e37d6147efcfdd824ce30",
    ("3.15t", "aarch64-unknown-linux-gnu"): "4814e2b71d4fa179030e8281fa4b2e403531af628b4c73f5a80e4a40c5c11fec",
    ("3.15t", "x86_64-unknown-linux-musl"): "a2e06ddcb041722c813047766962ab5edf29c74bbdbd0b6565e2b2b5add099f0",
    ("3.15t", "aarch64-unknown-linux-musl"): "62ef5018a044d997f18ebc1fbb6ccf5eb0ecce2cf9084206f4f8e8aab87508b8",
    ("3.15t", "x86_64-apple-darwin"): "d3881fec36e33c1e2b5656f9e42d3d489cfc46f4ceefcb916c02d33abb611b67",
    ("3.15t", "aarch64-apple-darwin"): "02cdd2e307294d0bb09274a40824c4ab6d1f826c5ea4af4cebab0f42dc98b8d1",
    ("3.15t", "x86_64-pc-windows-msvc"): "e178a60a03842ecd935acdf4cb1852acb2f2fa9a3ec680f76be52779fc03c66e",
    ("3.15t", "aarch64-pc-windows-msvc"): "42e5081e104ef047151fefb074114004231b06c5f88626bc8d6df3a68126d64a",
}

_WHEEL_MIN_TAG_PARTS: Final[int] = 5
_FULL_VERSION_DOTS: Final[int] = 2
_STDLIB_TEST_EXCLUDE_RE: Final[str] = r"(?:^|[\\/])python[\\/](?:lib[\\/]python[^\\/]+|Lib)[\\/]test(?:[\\/]|$)"


class ArchiveExtractor:
    """Confined archive extraction supporting ``.tar.gz``, ``.tgz``, ``.zip``, and ``.tar.zst`` on Python 3.9+."""

    __slots__ = ()

    @staticmethod
    def _validate_member_path(dest_root: Path, member_name: str) -> Path:
        normalized = member_name.replace("\\", "/")
        if not normalized or normalized.startswith("/") or "\x00" in normalized:
            msg = f"Unsafe archive member path: {member_name!r}"
            raise VacpackIntegrityError(msg)
        parts = [part for part in normalized.split("/") if part not in {"", "."}]
        if any(part == ".." or ":" in part for part in parts):
            msg = f"Archive member escapes extraction root: {member_name!r}"
            raise VacpackIntegrityError(msg)
        candidate = (dest_root / Path(*parts)).resolve() if parts else dest_root
        try:
            candidate.relative_to(dest_root)
        except ValueError as exc:
            msg = f"Archive member escapes extraction root: {member_name!r}"
            raise VacpackIntegrityError(msg) from exc
        return candidate

    @staticmethod
    def _validate_link_target(dest_root: Path, member_path: Path, linkname: str, *, is_symlink: bool) -> None:
        if not linkname or linkname.startswith("/") or "\\" in linkname or ":" in linkname or "\x00" in linkname:
            msg = f"Unsafe archive link target: {linkname!r}"
            raise VacpackIntegrityError(msg)
        base = member_path.parent if is_symlink else dest_root
        resolved = (base / linkname).resolve()
        try:
            resolved.relative_to(dest_root)
        except ValueError as exc:
            msg = f"Archive link escapes extraction root: {linkname!r}"
            raise VacpackIntegrityError(msg) from exc

    @staticmethod
    def _record_missing_parents(dest_root: Path, directory: Path, created_entries: list[Path]) -> None:
        missing: list[Path] = []
        cursor = directory
        while cursor != dest_root and not cursor.exists():
            missing.append(cursor)
            cursor = cursor.parent
        for item in reversed(missing):
            item.mkdir(exist_ok=True)
            created_entries.append(item)

    @staticmethod
    def _cleanup_created_entries(created_entries: list[Path]) -> None:
        for entry in reversed(created_entries):
            with contextlib.suppress(OSError):
                if entry.is_dir() and not entry.is_symlink():
                    entry.rmdir()
                else:
                    entry.unlink()

    @staticmethod
    def _read_safe_symlink(path: Path) -> list[str]:
        link_target = path.readlink().as_posix()
        if (
            not link_target
            or link_target.startswith("/")
            or "\\" in link_target
            or ":" in link_target
            or "\x00" in link_target
        ):
            msg = f"Unsafe archive link target: {link_target!r}"
            raise VacpackIntegrityError(msg)
        return link_target.split("/")

    @classmethod
    def _verify_symlink_within(cls, dest_root: Path, symlink_path: Path) -> None:
        cursor = dest_root
        pending = list(symlink_path.relative_to(dest_root).parts)
        hops = 0
        while pending:
            part = pending.pop(0)
            if part in {"", "."}:
                continue
            if part == "..":
                if cursor == dest_root:
                    msg = f"Archive symlink escapes extraction root: {symlink_path}"
                    raise VacpackIntegrityError(msg)
                cursor = cursor.parent
                continue
            nxt = cursor / part
            try:
                entry_stat = os.lstat(nxt)
            except FileNotFoundError:
                cursor = nxt
                continue
            if stat.S_ISLNK(entry_stat.st_mode):
                hops += 1
                if hops > _MAX_SYMLINK_HOPS:
                    msg = f"Archive symlink exceeds {_MAX_SYMLINK_HOPS} hops: {symlink_path}"
                    raise VacpackIntegrityError(msg)
                pending = cls._read_safe_symlink(nxt) + pending
                continue
            cursor = nxt

    @classmethod
    def _write_tar_link(
        cls, member: tarfile.TarInfo, target_path: Path, dest_root: Path, created_entries: list[Path]
    ) -> Optional[Path]:
        is_symlink = member.issym()
        cls._validate_link_target(dest_root, target_path, member.linkname, is_symlink=is_symlink)
        link_src = None if is_symlink else cls._validate_member_path(dest_root, member.linkname)
        cls._record_missing_parents(dest_root, target_path.parent, created_entries)
        existed = target_path.exists() or target_path.is_symlink()
        if existed:
            target_path.unlink()
        if is_symlink:
            target_path.symlink_to(member.linkname)
        elif link_src is not None:
            os.link(link_src, target_path)
        if not existed:
            created_entries.append(target_path)
        return target_path if is_symlink else None

    @classmethod
    def _write_tar_member(
        cls, tar: tarfile.TarFile, member: tarfile.TarInfo, dest_root: Path, created_entries: list[Path]
    ) -> Optional[Path]:
        target_path = cls._validate_member_path(dest_root, member.name)
        if member.isdir():
            cls._record_missing_parents(dest_root, target_path, created_entries)
            return None
        if target_path == dest_root:
            msg = f"Refusing non-directory archive member at extraction root: {member.name!r}"
            raise VacpackIntegrityError(msg)
        if member.isfile():
            cls._record_missing_parents(dest_root, target_path.parent, created_entries)
            extracted = tar.extractfile(member)
            if extracted is not None:
                existed = target_path.exists() or target_path.is_symlink()
                with extracted, target_path.open("wb") as sink:
                    shutil.copyfileobj(extracted, sink)
                if not existed:
                    created_entries.append(target_path)
                if member.mode:
                    target_path.chmod(member.mode & 0o777)
            return None
        if member.issym() or member.islnk():
            return cls._write_tar_link(member, target_path, dest_root, created_entries)
        msg = f"Unsupported special tar member: {member.name!r}"
        raise VacpackIntegrityError(msg)

    @classmethod
    def _extract_tar(cls, tar: tarfile.TarFile, dest_root: Path) -> None:
        members = tar.getmembers()
        for member in members:
            target_path = cls._validate_member_path(dest_root, member.name)
            if member.issym():
                cls._validate_link_target(dest_root, target_path, member.linkname, is_symlink=True)
            elif member.islnk():
                cls._validate_link_target(dest_root, target_path, member.linkname, is_symlink=False)
            elif not (member.isdir() or member.isfile()):
                msg = f"Unsupported special tar member: {member.name!r}"
                raise VacpackIntegrityError(msg)
        created_entries: list[Path] = []
        created_symlinks: list[Path] = []
        try:
            for member in members:
                sym = cls._write_tar_member(tar, member, dest_root, created_entries)
                if sym is not None:
                    created_symlinks.append(sym)
            for sym in created_symlinks:
                cls._verify_symlink_within(dest_root, sym)
        except Exception:
            cls._cleanup_created_entries(created_entries)
            raise

    @staticmethod
    def _is_zstd_magic(header: bytes) -> bool:
        if len(header) < _ZSTD_MAGIC_LEN:
            return False
        if header[:_ZSTD_MAGIC_LEN] == _ZSTD_MAGIC:
            return True
        return _ZSTD_SKIPPABLE_MIN <= header[0] <= _ZSTD_SKIPPABLE_MAX and header[1:4] == _ZSTD_SKIPPABLE_TAIL

    @classmethod
    def _extract_tar_zst_via_cli(cls, archive_path: Path, dest_root: Path) -> None:
        zstd_bin = shutil.which("zstd")
        if zstd_bin is None:
            msg = (
                "Extracting .tar.zst on Python <3.14 requires the optional 'vacpack[zstd]' extra "
                "(Python 3.10-3.13) or the 'zstd' CLI on PATH."
            )
            raise VacpackError(msg)
        with tempfile.TemporaryDirectory(prefix="vacpack-zst-") as tmp:
            raw_tar = Path(tmp) / "archive.tar"
            try:
                proc = subprocess.run(
                    [zstd_bin, "-d", "-f", "-o", str(raw_tar), str(archive_path)],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=_DEFAULT_TOOL_TIMEOUT_SECS,
                )
            except subprocess.TimeoutExpired as exc:
                msg = f"zstd decompression timed out after {_DEFAULT_TOOL_TIMEOUT_SECS:.0f}s for {archive_path}"
                raise VacpackError(msg) from exc
            if proc.returncode != 0:
                msg = f"zstd decompression failed for {archive_path}: {proc.stderr.strip()}"
                raise VacpackError(msg)
            with tarfile.open(raw_tar, "r:") as tar:
                cls._extract_tar(tar, dest_root)

    @staticmethod
    def _load_zstd_module() -> Optional[ModuleType]:
        with contextlib.suppress(ModuleNotFoundError):
            return importlib.import_module("compression.zstd")
        with contextlib.suppress(ModuleNotFoundError):
            return importlib.import_module("backports.zstd")
        return None

    @classmethod
    def _extract_tar_zst(cls, archive_path: Path, dest_root: Path) -> None:
        zstd_mod = cls._load_zstd_module()
        if zstd_mod is None:
            cls._extract_tar_zst_via_cli(archive_path, dest_root)
            return
        created_entries: list[Path] = []
        created_symlinks: list[Path] = []
        try:
            with zstd_mod.open(archive_path, "rb") as stream, tarfile.open(fileobj=stream, mode="r|") as tar:
                for member in tar:
                    sym = cls._write_tar_member(tar, member, dest_root, created_entries)
                    if sym is not None:
                        created_symlinks.append(sym)
            for sym in created_symlinks:
                cls._verify_symlink_within(dest_root, sym)
        except Exception:
            cls._cleanup_created_entries(created_entries)
            raise

    @classmethod
    def _extract_zip(cls, archive_path: Path, dest_root: Path) -> None:
        with zipfile.ZipFile(archive_path, "r") as zf:
            infos = zf.infolist()
            for info in infos:
                cls._validate_member_path(dest_root, info.filename)
            for info in infos:
                target_path = cls._validate_member_path(dest_root, info.filename)
                if info.is_dir():
                    target_path.mkdir(parents=True, exist_ok=True)
                    continue
                target_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target_path.open("wb") as sink:
                    shutil.copyfileobj(src, sink)
                unix_mode = (info.external_attr >> 16) & 0o777
                if unix_mode:
                    target_path.chmod(unix_mode)

    @classmethod
    def extract(cls, archive_path: Path, dest_dir: Path) -> None:
        """Extract ``archive_path`` into ``dest_dir`` with strict confinement checks."""
        if not archive_path.is_file():
            msg = f"Archive not found: {archive_path}"
            raise VacpackError(msg)
        dest_root = dest_dir.resolve()
        dest_root.mkdir(parents=True, exist_ok=True)
        lower_name = archive_path.name.lower()
        if lower_name.endswith(".zip"):
            cls._extract_zip(archive_path, dest_root)
        elif lower_name.endswith((".tar.zst", ".tzst")):
            cls._extract_tar_zst(archive_path, dest_root)
        elif lower_name.endswith((".tar.gz", ".tgz", ".tar")):
            with archive_path.open("rb") as stream:
                magic = stream.read(_ZSTD_MAGIC_LEN)
            if cls._is_zstd_magic(magic):
                cls._extract_tar_zst(archive_path, dest_root)
            else:
                with tarfile.open(archive_path, "r:*") as tar:
                    cls._extract_tar(tar, dest_root)
        else:
            msg = f"Unsupported archive format: {archive_path.name}"
            raise VacpackError(msg)

    @staticmethod
    def download_verified(
        url: str,
        destination: Path,
        expected_sha256: str,
        *,
        refresh: bool = False,
        offline: bool = False,
        offline_hint: str = "Pre-populate the download cache or pass --python-build / python.path.",
    ) -> Path:
        """Download ``url`` into ``destination`` atomically and verify its SHA-256 digest."""
        return _download_verified(
            url, destination, expected_sha256, refresh=refresh, offline=offline, offline_hint=offline_hint
        )


class DistributionStager:
    """Resolve and stage base Python distributions, install dependencies, and compile bytecode."""

    __slots__ = ()

    @staticmethod
    def resolve_pbs_pin(target: TargetSpec, python_version: str) -> ArtifactPin:
        """Return the curated ``python-build-standalone`` pin for ``target`` and ``python_version``."""
        version_key = python_version.strip()
        meta = _PBS_FULL_VERSIONS.get(version_key)
        digest = _PBS_SHA256.get((version_key, target.target_triple))
        if meta is None or digest is None:
            supported = ", ".join(PBS_SUPPORTED_VERSIONS)
            msg = (
                f"No pinned python-build-standalone release for Python {python_version!r} on {target.target_triple}. "
                f"Supported pinned versions: {supported}. Pass --python-build or --python-url with --python-sha256."
            )
            raise VacpackError(msg)
        full_ver, ft_suffix = meta
        filename = (
            f"cpython-{full_ver}+{PBS_RELEASE_TAG}-{target.target_triple}{ft_suffix}-install_only_stripped.tar.gz"
        )
        url = (
            f"{_PBS_BASE_URL}/"
            f"cpython-{full_ver}%2B{PBS_RELEASE_TAG}-{target.target_triple}{ft_suffix}-install_only_stripped.tar.gz"
        )
        return ArtifactPin(url=url, sha256=digest, filename=filename)

    @staticmethod
    def _default_download_cache(explicit_cache: Optional[Path], fallback_cache: Optional[Path] = None) -> Path:
        if explicit_cache is not None:
            return explicit_cache.resolve()
        if fallback_cache is not None:
            return fallback_cache.resolve()
        return RuntimeCache.default_download_root() / "python"

    @staticmethod
    def find_site_packages(python_root: Path, target: TargetSpec, python_version: str) -> Path:
        """Locate or create the staged ``site-packages`` directory under ``python_root``."""
        rel = target.site_packages_relpath_for(python_version)
        suffix = rel.removeprefix("python/")
        candidate = python_root / suffix
        if candidate.is_dir():
            return candidate
        if target.os_name != "windows":
            lib_dir = python_root / "lib"
            if lib_dir.is_dir():
                matches = sorted(lib_dir.glob("python*/site-packages"))
                if matches:
                    return matches[0]
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate

    @staticmethod
    def _locate_extracted_python_root(extract_dir: Path, target: TargetSpec) -> Path:
        python_rel = target.python_relpath.removeprefix("python/")
        direct = extract_dir / "python"
        if (direct / python_rel).is_file():
            return direct
        if (direct / "install" / python_rel).is_file():
            return direct / "install"
        if (extract_dir / python_rel).is_file():
            return extract_dir
        for child in sorted(extract_dir.iterdir()):
            if child.is_dir():
                if (child / python_rel).is_file():
                    return child
                if (child / "install" / python_rel).is_file():
                    return child / "install"
        msg = f"Extracted Python distribution does not contain expected executable {target.python_relpath!r}"
        raise VacpackError(msg)

    @classmethod
    def _resolve_python_pin(cls, spec: PythonConfig, target: TargetSpec) -> ArtifactPin:
        if spec.url is not None:
            if not spec.sha256:
                msg = "Custom python.url requires python.sha256 for integrity verification"
                raise VacpackError(msg)
            filename = Path(urllib.parse.urlparse(spec.url).path).name or f"python-{target.target_triple}.tar.gz"
            return ArtifactPin(url=spec.url, sha256=spec.sha256, filename=filename)
        return cls.resolve_pbs_pin(target, spec.version)

    @classmethod
    def download_python(
        cls, spec: PythonConfig, target: TargetSpec, *, offline: bool = False, cache_dir: Optional[Path] = None
    ) -> Path:
        """Download or verify the base Python distribution archive in the cache."""
        if spec.path is not None:
            local = spec.path.resolve()
            if not local.exists():
                msg = f"Local Python distribution path not found: {local}"
                raise VacpackError(msg)
            if local.is_file() and spec.sha256:
                OnefileBundler.verify_sha256(local, spec.sha256)
            return local
        pin = cls._resolve_python_pin(spec, target)
        resolved_cache = cls._default_download_cache(spec.cache_dir, cache_dir)
        return ArchiveExtractor.download_verified(
            pin.url,
            resolved_cache / pin.filename,
            pin.sha256,
            refresh=spec.refresh,
            offline=offline,
            offline_hint="Run 'vacpack download' first or pass --python-build / python.path.",
        )

    @classmethod
    def stage_python(
        cls,
        spec: PythonConfig,
        target: TargetSpec,
        staging_dir: Path,
        *,
        offline: bool = False,
        cache_dir: Optional[Path] = None,
    ) -> tuple[Path, Path]:
        """Stage a base Python distribution into ``staging_dir / 'python'``."""
        staging_dir.mkdir(parents=True, exist_ok=True)
        python_dest = staging_dir / "python"
        if python_dest.exists():
            shutil.rmtree(python_dest)

        if spec.path is not None:
            local = spec.path.resolve()
            if local.is_dir():
                shutil.copytree(local, python_dest, symlinks=(target.os_name != "windows"))
            elif local.is_file():
                if spec.sha256:
                    OnefileBundler.verify_sha256(local, spec.sha256)
                with tempfile.TemporaryDirectory(prefix="vacpack-pydist-") as tmp:
                    tmp_path = Path(tmp)
                    ArchiveExtractor.extract(local, tmp_path)
                    source_root = cls._locate_extracted_python_root(tmp_path, target)
                    shutil.copytree(source_root, python_dest, symlinks=(target.os_name != "windows"))
            else:
                msg = f"Local Python distribution path not found: {local}"
                raise VacpackError(msg)
        else:
            archive_path = cls.download_python(spec, target, offline=offline, cache_dir=cache_dir)
            with tempfile.TemporaryDirectory(prefix="vacpack-pbs-") as tmp:
                tmp_path = Path(tmp)
                ArchiveExtractor.extract(archive_path, tmp_path)
                source_root = cls._locate_extracted_python_root(tmp_path, target)
                shutil.copytree(source_root, python_dest, symlinks=(target.os_name != "windows"))

        expected_exe = staging_dir / target.python_relpath
        if not expected_exe.is_file():
            msg = f"Staged Python distribution is missing expected executable: {target.python_relpath}"
            raise VacpackError(msg)
        site_packages = cls.find_site_packages(python_dest, target, spec.version)
        return python_dest, site_packages

    @staticmethod
    def _remove_path(path: Path) -> None:
        if path.is_symlink():
            path.unlink(missing_ok=True)
        elif path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink(missing_ok=True)

    @classmethod
    def _remove_glob(cls, directory: Path, pattern: str) -> None:
        if not directory.is_dir():
            return
        for match in sorted(directory.glob(pattern)):
            cls._remove_path(match)

    @classmethod
    def prune_preinstalled_pip(cls, python_root: Path, site_packages: Path, target: TargetSpec) -> None:
        """Remove preinstalled ``pip`` and its launcher scripts before installing project dependencies."""
        cls._remove_path(site_packages / "pip")
        cls._remove_glob(site_packages, "pip-*.dist-info")
        scripts_dir = python_root / ("Scripts" if target.os_name == "windows" else "bin")
        patterns = _WINDOWS_PIP_SCRIPT_GLOBS if target.os_name == "windows" else _POSIX_PIP_SCRIPT_GLOBS
        for pattern in patterns:
            cls._remove_glob(scripts_dir, pattern)

    @classmethod
    def prune_python(
        cls,
        python_root: Path,
        site_packages: Path,
        target: TargetSpec,
        *,
        mode: PythonSize,
        keep_vacpack_launchers: bool = False,
    ) -> None:
        """Trim unused developer, test, and optional GUI files from a staged CPython distribution."""
        if mode == "full":
            return
        stdlib = site_packages.parent
        direct_paths = [
            python_root / "include",
            python_root / "share" / "man",
            python_root / "lib" / "pkgconfig",
            python_root / "libs",
            stdlib / "test",
            stdlib / "idlelib",
            stdlib / "turtledemo",
            stdlib / "ensurepip",
            stdlib / "lib2to3" / "tests",
        ]
        glob_targets: list[tuple[Path, str]] = [
            (python_root / "lib", "libpython*.a"),
            (stdlib, "config-*"),
            (stdlib / "lib-dynload", "_test*"),
            (stdlib / "lib-dynload", "_xxtestfuzz*"),
            (python_root / "DLLs", "_test*"),
            (python_root / "DLLs", "_xxtestfuzz*"),
        ]
        if target.os_name == "windows":
            glob_targets.append((python_root / "Scripts", "idle*"))
        else:
            glob_targets.extend([(python_root / "bin", "idle*"), (python_root / "bin", "python*-config")])
        if not keep_vacpack_launchers:
            glob_targets.append((site_packages / "vacpack" / "_launchers", "vacpack-launcher-*"))

        if mode == "minimal":
            direct_paths.extend([stdlib / "tkinter", stdlib / "turtle.py", python_root / "share" / "terminfo"])
            if target.os_name == "windows":
                direct_paths.extend([python_root / "tcl", python_root / "DLLs" / "_tkinter.pyd"])
                glob_targets.extend((python_root / "DLLs", pattern) for pattern in _MINIMAL_WINDOWS_DLL_GLOBS)
            else:
                glob_targets.append((stdlib / "lib-dynload", "_tkinter*"))
                glob_targets.extend((python_root / "lib", pattern) for pattern in _MINIMAL_POSIX_LIB_GLOBS)

        for entry in direct_paths:
            cls._remove_path(entry)
        for directory, pattern in glob_targets:
            cls._remove_glob(directory, pattern)
        for cache_dir in sorted(python_root.rglob("__pycache__")):
            cls._remove_path(cache_dir)

    @staticmethod
    def _elf_requires_libpython(path: Path) -> bool:
        if ElfInspector.extract_machine(path) is None:
            return False
        if not ElfInspector.has_section_headers(path):
            return True
        return any(needed.rsplit("/", 1)[-1].startswith("libpython") for needed in ElfInspector.extract_needed(path))

    @classmethod
    def prune_unused_libpython(cls, staging_dir: Path, python_root: Path, target: TargetSpec) -> None:
        """Remove ``python/lib/libpython*.so*`` on Linux when no staged ELF binary links against it."""
        lib_dir = python_root / "lib"
        if target.os_name != "linux" or not lib_dir.is_dir():
            return
        candidates = sorted(p for p in lib_dir.glob("libpython*.so*") if p.exists() or p.is_symlink())
        python_exe = staging_dir / target.python_relpath
        if (
            not candidates
            or not ElfInspector.has_section_headers(python_exe)
            or cls._elf_requires_libpython(python_exe)
        ):
            return
        resolved_lib = lib_dir.resolve()
        resolved_candidates = {p.resolve() for p in candidates if p.exists()}
        for path in sorted(staging_dir.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            resolved_path = path.resolve()
            is_libpython = resolved_path in resolved_candidates or (
                resolved_path.parent == resolved_lib and resolved_path.name.startswith("libpython")
            )
            if not is_libpython and cls._elf_requires_libpython(path):
                return
        for candidate in candidates:
            cls._remove_path(candidate)

    @staticmethod
    def _validate_wheel_target_compatibility(wheel_path: Path, target: TargetSpec) -> None:
        stem = wheel_path.stem
        parts = stem.split("-")
        if len(parts) < _WHEEL_MIN_TAG_PARTS:
            return
        platform_tag = parts[-1].lower()
        if platform_tag == "any":
            return
        tags = platform_tag.split(".")
        if target.os_name == "linux":
            prefixes: tuple[str, ...] = ("musllinux",) if target.abi == "musl" else ("manylinux", "linux_")
        elif target.os_name == "darwin":
            prefixes = ("macosx",)
        else:
            prefixes = ("win",)
        arch_markers = {"x86_64": ("x86_64", "amd64", "universal2"), "aarch64": ("aarch64", "arm64", "universal2")}
        markers = arch_markers.get(target.arch)
        if markers is None or not any(tag.startswith(prefixes) and any(tok in tag for tok in markers) for tag in tags):
            msg = (
                f"Built or supplied wheel {wheel_path.name!r} (platform tag {platform_tag!r}) "
                f"is not compatible with target {target.target_triple}"
            )
            raise VacpackError(msg)

    @staticmethod
    def detect_lockfile(project_dir: Path) -> Optional[Path]:
        """Return the auto-detected lockfile path for ``project_dir``, or ``None``."""
        found = _detect_lockfile(project_dir)
        return found.path if found is not None else None

    @staticmethod
    def _run_tool(cmd: list[str], cwd: Optional[Path], env: Optional[dict[str, str]], label: str) -> CommandResult:
        redacted_timeout: Optional[str] = None
        proc: Optional[subprocess.CompletedProcess[str]] = None
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
                timeout=_DEFAULT_TOOL_TIMEOUT_SECS,
                cwd=str(cwd) if cwd is not None else None,
                env=env,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired as exc:
            formatted, was_redacted = redact_command(cmd)
            msg = f"{label} command timed out after {_DEFAULT_TOOL_TIMEOUT_SECS:.0f}s ({formatted})"
            if not was_redacted:
                raise VacpackError(msg) from exc
            exc.cmd = formatted
            redacted_timeout = msg
        if redacted_timeout is not None or proc is None:
            raise VacpackError(redacted_timeout or f"{label} command timed out")
        return CommandResult(returncode=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)

    @staticmethod
    def _has_module(name: str) -> bool:
        return importlib.util.find_spec(name) is not None

    @staticmethod
    def _marker_full_version(python_version: str) -> str:
        cleaned = python_version.strip()
        meta = _PBS_FULL_VERSIONS.get(cleaned)
        if meta is not None:
            parsed = Pep440Version.parse(meta[0])
            return parsed.base_version.public_str if parsed is not None else meta[0]
        base = cleaned.removesuffix("t")
        return base if base.count(".") >= _FULL_VERSION_DOTS else f"{base}.0"

    @classmethod
    def _build_dependency_context(
        cls, target: TargetSpec, spec: PackConfig, *, uv_platform: Optional[str], python_executable: Optional[Path]
    ) -> DependencyContext:
        host_triple: Optional[str]
        try:
            host_triple = TargetSpec.detect_host()
        except VacpackError:
            host_triple = None
        is_native = host_triple == target.target_triple
        if spec.allow_source and not is_native:
            msg = (
                f"allow_source=True is not supported when cross-targeting {target.target_triple} "
                f"from host {host_triple or 'unknown'}. Pass target wheels via --wheels-dir or build natively."
            )
            raise VacpackError(msg)
        default_platform, effective_glibc = spec.effective_target_settings(target)
        effective_macos = spec.effective_min_macos(target)
        explicit_root = spec.cache_dir
        explicit_cache = explicit_root is not None or bool(os.environ.get("VACPACK_CACHE_DIR", "").strip())
        cache_root = explicit_root.resolve() if explicit_root is not None else RuntimeCache.default_download_root()
        host = ToolHost(
            which=shutil.which,
            run=cls._run_tool,
            has_module=cls._has_module,
            python_executable=sys.executable,
            validate_wheel=cls._validate_wheel_target_compatibility,
        )
        return DependencyContext(
            spec=spec,
            target=target,
            uv_platform=uv_platform or default_platform,
            max_glibc=effective_glibc,
            min_macos=effective_macos,
            python_full_version=cls._marker_full_version(spec.python.version),
            python_executable=python_executable if is_native else None,
            is_native=is_native,
            cache_root=cache_root,
            explicit_cache=explicit_cache,
            host=host,
        )

    @classmethod
    def download_dependencies(
        cls, target: TargetSpec, spec: PackConfig, *, uv_platform: Optional[str] = None
    ) -> DependencyRunResult:
        """Download or verify project dependencies in the local cache without staging a bundle."""
        ctx = cls._build_dependency_context(target, spec, uv_platform=uv_platform, python_executable=None)
        return DependencyRunner(ctx).execute(None, download_only=True)

    @classmethod
    def install_dependencies(
        cls,
        site_packages: Path,
        target: TargetSpec,
        spec: PackConfig,
        *,
        uv_platform: Optional[str] = None,
        python_executable: Optional[Path] = None,
    ) -> None:
        """Install project, wheel, package, lockfile, or requirements dependencies into ``site_packages``."""
        if (
            spec.project is None
            and spec.wheel is None
            and spec.requirements is None
            and spec.lockfile is None
            and not spec.packages
        ):
            return
        ctx = cls._build_dependency_context(target, spec, uv_platform=uv_platform, python_executable=python_executable)
        DependencyRunner(ctx).execute(site_packages, download_only=False)

    @staticmethod
    def _run_compileall(cmd: list[str], *, allow_partial: bool) -> None:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=_DEFAULT_TOOL_TIMEOUT_SECS)
        except subprocess.TimeoutExpired as exc:
            msg = f"Bytecode compilation timed out after {_DEFAULT_TOOL_TIMEOUT_SECS:.0f}s"
            raise VacpackError(msg) from exc
        ok_codes = {0, 1} if allow_partial else {0}
        if proc.returncode not in ok_codes:
            snippet = (proc.stderr or proc.stdout or "").strip()
            msg = f"Bytecode compilation failed: {snippet}"
            raise VacpackError(msg)

    @classmethod
    def compile_bytecode(cls, python_exe: Path, staging_dir: Path, *, mode: BytecodeMode = "none") -> None:
        """Optionally precompile ``.pyc`` files under ``staging_dir`` using ``python_exe``."""
        if mode == "none":
            return
        if not python_exe.is_file():
            msg = f"Python executable not found for bytecode compilation: {python_exe}"
            raise VacpackError(msg)
        root = staging_dir.resolve()
        base_cmd = [
            str(python_exe),
            "-I",
            "-B",
            "-m",
            "compileall",
            "-j",
            "0",
            f"--invalidation-mode={mode}",
            "-s",
            str(root),
        ]
        python_dir = root / "python"
        if python_dir.is_dir():
            cls._run_compileall([*base_cmd, "-qq", "-x", _STDLIB_TEST_EXCLUDE_RE, str(python_dir)], allow_partial=True)
            siblings = [
                str(child)
                for child in sorted(root.iterdir())
                if child.name != "python" and (child.is_dir() or child.suffix == ".py")
            ]
            if siblings:
                cls._run_compileall([*base_cmd, "-q", *siblings], allow_partial=False)
            return
        cls._run_compileall([*base_cmd, "-q", "-x", _STDLIB_TEST_EXCLUDE_RE, str(root)], allow_partial=False)


def resolve_pbs_pin(target: TargetSpec, python_version: str) -> ArtifactPin:
    """Return the curated ``python-build-standalone`` pin for ``target`` and ``python_version``."""
    return DistributionStager.resolve_pbs_pin(target, python_version)


def safe_extract_archive(archive_path: Path, dest_dir: Path) -> None:
    """Extract ``archive_path`` into ``dest_dir`` with strict confinement checks."""
    ArchiveExtractor.extract(archive_path, dest_dir)


def find_site_packages(python_root: Path, target: TargetSpec, python_version: str) -> Path:
    """Locate or create the staged ``site-packages`` directory under ``python_root``."""
    return DistributionStager.find_site_packages(python_root, target, python_version)


def stage_python_distribution(
    spec: PythonConfig,
    target: TargetSpec,
    staging_dir: Path,
    *,
    offline: bool = False,
    cache_dir: Optional[Path] = None,
) -> tuple[Path, Path]:
    """Stage a base Python distribution into ``staging_dir / 'python'`` and return ``(python_root, site_packages)``."""
    return DistributionStager.stage_python(spec, target, staging_dir, offline=offline, cache_dir=cache_dir)


def install_dependencies(
    site_packages: Path,
    target: TargetSpec,
    spec: PackConfig,
    *,
    uv_platform: Optional[str] = None,
    python_executable: Optional[Path] = None,
) -> None:
    """Install project, wheel, lockfile, or requirements dependencies into ``site_packages``."""
    DistributionStager.install_dependencies(
        site_packages, target, spec, uv_platform=uv_platform, python_executable=python_executable
    )


def compile_staged_bytecode(python_exe: Path, staging_dir: Path, *, mode: BytecodeMode = "none") -> None:
    """Optionally precompile ``.pyc`` files under ``staging_dir`` using ``python_exe``."""
    DistributionStager.compile_bytecode(python_exe, staging_dir, mode=mode)
