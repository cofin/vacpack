"""Base Python distribution staging, confined archive extraction, and ``uv`` wheel installation."""

import contextlib
import importlib
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
import urllib.parse
import zipfile
from pathlib import Path
from types import ModuleType
from typing import Final, Optional

from vacpack._download import download_verified as _download_verified
from vacpack.bundler import OnefileBundler
from vacpack.config import BytecodeMode, PackConfig, PruneMode, PythonConfig
from vacpack.elf import ElfInspector
from vacpack.exceptions import VacpackError, VacpackIntegrityError
from vacpack.runtime_cache import RuntimeCache
from vacpack.targets import PBS_RELEASE_TAG, ArtifactPin, TargetSpec

__all__ = (
    "PBS_SUPPORTED_VERSIONS",
    "ArchiveExtractor",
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
    "3.11": ("3.11.15", ""),
    "3.12": ("3.12.13", ""),
    "3.13": ("3.13.15", ""),
    "3.14": ("3.14.7", ""),
    "3.14t": ("3.14.7", "-freethreaded"),
    "3.15": ("3.15.0rc1", ""),
    "3.15t": ("3.15.0rc1", "-freethreaded"),
}

_PBS_SHA256: Final[dict[tuple[str, str], str]] = {
    ("3.11", "x86_64-unknown-linux-gnu"): "69dfac9d0f15a0b9281a38486f212cbf76421609228c184dc0d34a0533d57ba6",
    ("3.11", "aarch64-unknown-linux-gnu"): "2290f3a9115ee2cd0928a7fc1f3f918142705fba3efa04dc64ffe6e5bae3245f",
    ("3.11", "x86_64-unknown-linux-musl"): "2e7a9e43b63e6c784ba39e5c83a6a06f7d2d534869b3601e85142dc541b67d1e",
    ("3.11", "aarch64-unknown-linux-musl"): "526baa436026247fe3b53a067733fc70bb4a10b678d1d4fc4b0faa8fa331a924",
    ("3.11", "x86_64-apple-darwin"): "c4c06e1f2ce49eba8159ae43fe3df6a741d93b826a3ba6b114ad34a4e393dac8",
    ("3.11", "aarch64-apple-darwin"): "76b27e15a5be9539b830fc698e2646d001b84a66500eeb5228cee46909d6f2cf",
    ("3.11", "x86_64-pc-windows-msvc"): "ebfd13f290b79fc0cd874304e80944d81a368edc2c7cd94994a7d5104cc0c6b3",
    ("3.11", "aarch64-pc-windows-msvc"): "6d074a0795d6e8db0bedbb55549e1a0afa48bc1cffa106288660bdb2ffd45332",
    ("3.12", "x86_64-unknown-linux-gnu"): "506191be3ee7bd190a8834dcdc1b3bc70aab50608deccc711935aa007239cabd",
    ("3.12", "aarch64-unknown-linux-gnu"): "11e713ae1f969385907a76533cc554f6b2e3f1a84896009f91c3fc871034a170",
    ("3.12", "x86_64-unknown-linux-musl"): "dbe1e98775846b1503e0135353bbd47c51f02b0fc3dcf822ea82386921af1fbd",
    ("3.12", "aarch64-unknown-linux-musl"): "0c9164b6f4ab0768bbcdf84683aabd680e8d75fa8347c6cecfdc5dad817ffd08",
    ("3.12", "x86_64-apple-darwin"): "127053f1736f721e391ddb46f07585d05756e15bb8d757d3bbc0519738998ba1",
    ("3.12", "aarch64-apple-darwin"): "25baa97c65b3f0aa90e21131b4f9e80aef8899e8144006db8a9d2c1ab9e807e3",
    ("3.12", "x86_64-pc-windows-msvc"): "18bcc65b17921806b72cdc88bcf000bf67a2c99a8fc381fe1629f2b9ba56858d",
    ("3.12", "aarch64-pc-windows-msvc"): "07bd1b23b9193e778a7ddb031f5dc3b12a73d47990064126d97b46fc4f64c40f",
    ("3.13", "x86_64-unknown-linux-gnu"): "faae10a9faa9bec06da009ac69326cc1d9691dc138fec6a1b69159dff1781f35",
    ("3.13", "aarch64-unknown-linux-gnu"): "1dfc9565c26f8892a33202b5966bdf9ff45c56a57b06e8fa65fecf05030afe5b",
    ("3.13", "x86_64-unknown-linux-musl"): "00613f7203052c2605f0a8f8f837d5858771f663bdadf3c17d51f40aabf280f3",
    ("3.13", "aarch64-unknown-linux-musl"): "05e5f536da0990e707545631b2b871e2a590d773771fbab24f663d72d43f9e6e",
    ("3.13", "x86_64-apple-darwin"): "187eed2282e9c3a5b6b14953d564ee25a9f35cf2c209c9fa292186ee48b0e4a1",
    ("3.13", "aarch64-apple-darwin"): "dbadb0ffe46f8bace50daaf8a0c5fc6903c003690776da9eb5269e33c856bb53",
    ("3.13", "x86_64-pc-windows-msvc"): "44bf9ae71f4b45e3ba3104ae331c6eff3f7002593c26fd12453eb9310c4f259a",
    ("3.13", "aarch64-pc-windows-msvc"): "aa90bcd4eccbec2753cd6e134d7a0477b23f2f972d83c7894e507bbc874c4fef",
    ("3.14", "x86_64-unknown-linux-gnu"): "a2478d654ed51d443bae21ec20ad927f116b4f5aae4094ab74918a6aa38f0575",
    ("3.14", "aarch64-unknown-linux-gnu"): "4dba8d7e06199f841a9d6b54e4eb58d446a5c20c65085a916190dd0162c6e93b",
    ("3.14", "x86_64-unknown-linux-musl"): "1fe25b50644b50b3333afa0d4013cc9cbab4dde4284c0154aebef4f53523ed99",
    ("3.14", "aarch64-unknown-linux-musl"): "10be7fe15ba5d1e5cfee1c2d8a9c720f29621b873e1f147f0b0a07f23de20d1a",
    ("3.14", "x86_64-apple-darwin"): "9964e2d618ebea03be8ea3e65ab0ecc0f2b030ce203345b8f92654641fd4de66",
    ("3.14", "aarch64-apple-darwin"): "532645be202d3df8510ab318ca5faed92060a694c8327144e14fa81f31af0f6d",
    ("3.14", "x86_64-pc-windows-msvc"): "840e368318d1630bd8efbd3f7de8fab32cb4bbd735baef733f9034f2676c6a92",
    ("3.14", "aarch64-pc-windows-msvc"): "e43662b655c4a236e46e6e232fc40527422e7745f2bda9dba6051faa4f430bcb",
    ("3.14t", "x86_64-unknown-linux-gnu"): "13f80b7fc242814c0be4e2a4d8283f39c7e1c0f3f0d8f6d6a15cedb5b62eb6d3",
    ("3.14t", "aarch64-unknown-linux-gnu"): "eb387d7111219f29ffcaf73f7997a7e5ed0bcf6eb10210003bd621c5b0d6d095",
    ("3.14t", "x86_64-unknown-linux-musl"): "3aededfc8e221543dfb6434d01d8890ee88bbc4714b52bffd30b22213c29b0d4",
    ("3.14t", "aarch64-unknown-linux-musl"): "db14f5705a0a7454e7f9cfa9e51e2cfe20d494c444a103861416a35da02ea3e7",
    ("3.14t", "x86_64-apple-darwin"): "746207f0d2644c5c98619f9d0ed37824d9871ea8d27640edc779a46d85038b3b",
    ("3.14t", "aarch64-apple-darwin"): "618fe8d34b0704ce4a8aa2cfa6fa96063d6aa48970a131f19e1591d9785d1111",
    ("3.14t", "x86_64-pc-windows-msvc"): "c8323293c9e76e8b244a0e533894512f067dac2a6aa2dfcb3494cbe74b3af58e",
    ("3.14t", "aarch64-pc-windows-msvc"): "ced01854a8c4c9d86d7ef42aecda8d62f24ab18c4c7a931396f74f5ad35d34ce",
    ("3.15", "x86_64-unknown-linux-gnu"): "aeb0d2cfe5e7028170039a95b96d74aa6830efe2fc49808122aa8f835d6e9f31",
    ("3.15", "aarch64-unknown-linux-gnu"): "6bd4ef6d6d9e3fd814934bdad4823818fe16c234c93a69ccd3da9bdabb101c62",
    ("3.15", "x86_64-unknown-linux-musl"): "f4af53769a951bf2e3b787c0a58400d22834193ff2478e661437d8906ba1daa9",
    ("3.15", "aarch64-unknown-linux-musl"): "7834cc9e89ee5bdbeb0e39d9c4d8d5aa04a409450e5681cc6ee7392af9c3b770",
    ("3.15", "x86_64-apple-darwin"): "f36c0921d03468747ed74c434e4b04749a35593718cd641d0f08fa01e9c7885e",
    ("3.15", "aarch64-apple-darwin"): "bfd0fa8be7d7dfb5c75f6848757feb4bb9e4274da634e97e77aa00c8e521a6a0",
    ("3.15", "x86_64-pc-windows-msvc"): "bc0d0f3c7b88873688f30bc78da8387a6653a5493424951d3a84c658c973198e",
    ("3.15", "aarch64-pc-windows-msvc"): "4ea49395967dcd08a5250c3686461aa4b929f00b11e6dfdf49263139b10b908a",
    ("3.15t", "x86_64-unknown-linux-gnu"): "c04c940dbf8eca39c66c73d8c51330341a5a7f9b3b13f689ec14521c6357a44d",
    ("3.15t", "aarch64-unknown-linux-gnu"): "cc0cccbe8d4d395e8eecd8d88f5997ab1db91c469ff8e2812d7ac56a2a628efd",
    ("3.15t", "x86_64-unknown-linux-musl"): "2bc81971a6f42c07fe2b2ae5248a9029ad9383a2905e3fff62aa020b2475d131",
    ("3.15t", "aarch64-unknown-linux-musl"): "d344a766a63ce9cdb6015fa01cae6bcf58053753ffd46d2c48a18662cd5d407e",
    ("3.15t", "x86_64-apple-darwin"): "69beed4659c78b3683f1ea56c12956c7234f16e0417edf24f7f69c5a9f7b09ec",
    ("3.15t", "aarch64-apple-darwin"): "7dc7e3758b6a77358b24d795e0a7eee3b5f3d9bc5fa0e3e3c65db52898f07815",
    ("3.15t", "x86_64-pc-windows-msvc"): "e5998e014f16074ac9f6d61eb2a31ff8ac8bc331b61da2c5acf7d15abf4a2650",
    ("3.15t", "aarch64-pc-windows-msvc"): "13573b0606ec3d121d22d8812398b8058b7f0b1b11f90cc85e366b19a2ac4301",
}

_WHEEL_MIN_TAG_PARTS: Final[int] = 5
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
    """Resolve and stage base Python distributions, install dependencies via ``uv``, and compile bytecode."""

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
    def _default_download_cache(explicit_cache: Optional[Path]) -> Path:
        if explicit_cache is not None:
            return explicit_cache.resolve()
        return RuntimeCache.default_base("vacpack").parent / "downloads" / "python"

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
    def stage_python(
        cls, spec: PythonConfig, target: TargetSpec, staging_dir: Path, *, offline: bool = False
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
            if spec.url is not None:
                if not spec.sha256:
                    msg = "Custom python.url requires python.sha256 for integrity verification"
                    raise VacpackError(msg)
                filename = Path(urllib.parse.urlparse(spec.url).path).name or f"python-{target.target_triple}.tar.gz"
                pin = ArtifactPin(url=spec.url, sha256=spec.sha256, filename=filename)
            else:
                pin = cls.resolve_pbs_pin(target, spec.version)
            cache_dir = cls._default_download_cache(spec.cache_dir)
            archive_path = ArchiveExtractor.download_verified(
                pin.url, cache_dir / pin.filename, pin.sha256, refresh=spec.refresh, offline=offline
            )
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
        mode: PruneMode,
        keep_vacpack_launchers: bool = False,
    ) -> None:
        """Trim unused developer, test, and optional GUI files from a staged CPython distribution."""
        if mode == "none":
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
        if not any(tag.startswith(prefixes) and any(tok in tag for tok in arch_markers[target.arch]) for tag in tags):
            msg = (
                f"Built or supplied wheel {wheel_path.name!r} (platform tag {platform_tag!r}) "
                f"is not compatible with target {target.target_triple}"
            )
            raise VacpackError(msg)

    @staticmethod
    def _run_uv(cmd: list[str]) -> None:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=_DEFAULT_TOOL_TIMEOUT_SECS)
        except subprocess.TimeoutExpired as exc:
            msg = f"uv command timed out after {_DEFAULT_TOOL_TIMEOUT_SECS:.0f}s ({' '.join(cmd)})"
            raise VacpackError(msg) from exc
        if proc.returncode != 0:
            snippet = (proc.stderr or proc.stdout or "").strip()
            msg = f"uv command failed ({' '.join(cmd)}): {snippet}"
            raise VacpackError(msg)

    @staticmethod
    def _append_uv_python_args(cmd: list[str], python_version: str, python_exe: Optional[Path]) -> None:
        py_ver = python_version.strip()
        if py_ver.endswith("t"):
            if python_exe is not None and python_exe.is_file():
                cmd.extend(["--python", str(python_exe)])
            else:
                cmd.extend(["--python", py_ver])
            return
        cmd.extend(["--python-version", py_ver])
        if python_exe is not None and python_exe.is_file():
            cmd.extend(["--python", str(python_exe)])

    @classmethod
    def _build_uv_install_cmd(
        cls, uv_bin: str, site_packages: Path, spec: PackConfig, effective_platform: str, python_exe: Optional[Path]
    ) -> list[str]:
        cmd = [uv_bin, "pip", "install", "--target", str(site_packages), "--python-platform", effective_platform]
        cls._append_uv_python_args(cmd, spec.python.version, python_exe)
        if not spec.allow_source:
            cmd.append("--only-binary=:all:")
        if spec.offline:
            cmd.append("--offline")
        if spec.effective_no_pypi:
            cmd.append("--no-index")
        if spec.require_hashes:
            cmd.append("--require-hashes")
        if spec.index_url:
            cmd.extend(["--index-url", spec.index_url])
        for extra_url in spec.extra_index_urls:
            cmd.extend(["--extra-index-url", extra_url])
        for link_dir in spec.wheels_dir:
            cmd.extend(["--find-links", str(link_dir)])
        if spec.requirements is not None:
            cmd.extend(["-r", str(spec.requirements.resolve())])
        return cmd

    @classmethod
    def _build_uv_local_wheel_cmd(
        cls, uv_bin: str, site_packages: Path, spec: PackConfig, effective_platform: str, python_exe: Optional[Path]
    ) -> list[str]:
        cmd = [
            uv_bin,
            "pip",
            "install",
            "--target",
            str(site_packages),
            "--python-platform",
            effective_platform,
            "--no-deps",
            "--no-index",
        ]
        cls._append_uv_python_args(cmd, spec.python.version, python_exe)
        if spec.offline:
            cmd.append("--offline")
        return cmd

    @classmethod
    def _build_project_wheel(cls, uv_bin: str, project_dir: Path, out_dir: Path, spec: PackConfig) -> Path:
        build_cmd = [uv_bin, "build", "--wheel", "--out-dir", str(out_dir), str(project_dir.resolve())]
        if spec.offline:
            build_cmd.append("--offline")
        if spec.effective_no_pypi:
            build_cmd.append("--no-index")
        if spec.index_url:
            build_cmd.extend(["--index-url", spec.index_url])
        for extra_url in spec.extra_index_urls:
            build_cmd.extend(["--extra-index-url", extra_url])
        for link_dir in spec.wheels_dir:
            build_cmd.extend(["--find-links", str(link_dir)])
        cls._run_uv(build_cmd)
        built_wheels = sorted(out_dir.glob("*.whl"))
        if not built_wheels:
            msg = f"uv build produced no wheel for project {project_dir}"
            raise VacpackError(msg)
        return built_wheels[0]

    @classmethod
    def _dispatch_uv_install(
        cls,
        uv_bin: str,
        site_packages: Path,
        spec: PackConfig,
        wheel_to_install: Optional[Path],
        env_opts: tuple[str, Optional[Path]],
    ) -> None:
        effective_platform, effective_py = env_opts
        install_cmd = cls._build_uv_install_cmd(uv_bin, site_packages, spec, effective_platform, effective_py)
        if spec.require_hashes and wheel_to_install is not None:
            if spec.packages:
                install_cmd.extend(spec.packages)
            cls._run_uv(install_cmd)
            local_cmd = cls._build_uv_local_wheel_cmd(uv_bin, site_packages, spec, effective_platform, effective_py)
            local_cmd.append(str(wheel_to_install))
            cls._run_uv(local_cmd)
            return
        if wheel_to_install is not None:
            install_cmd.append(str(wheel_to_install))
        if spec.packages:
            install_cmd.extend(spec.packages)
        cls._run_uv(install_cmd)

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
        """Install project, wheel, package, or requirements dependencies into ``site_packages`` using ``uv``."""
        if spec.project is None and spec.wheel is None and spec.requirements is None and not spec.packages:
            return
        uv_bin = shutil.which("uv")
        if uv_bin is None:
            msg = "The 'uv' executable is required to install project, wheel, or requirements dependencies."
            raise VacpackError(msg)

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

        wheel_to_install: Optional[Path] = spec.wheel.resolve() if spec.wheel is not None else None
        tmp_wheel_dir: Optional[tempfile.TemporaryDirectory[str]] = None
        try:
            if spec.project is not None and wheel_to_install is None:
                tmp_wheel_dir = tempfile.TemporaryDirectory(prefix="vacpack-wheel-")
                wheel_to_install = cls._build_project_wheel(uv_bin, spec.project, Path(tmp_wheel_dir.name), spec)
            if wheel_to_install is not None:
                cls._validate_wheel_target_compatibility(wheel_to_install, target)
            env_opts = (uv_platform or target.uv_platform, python_executable if is_native else None)
            cls._dispatch_uv_install(uv_bin, site_packages, spec, wheel_to_install, env_opts)
        finally:
            if tmp_wheel_dir is not None:
                tmp_wheel_dir.cleanup()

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
    spec: PythonConfig, target: TargetSpec, staging_dir: Path, *, offline: bool = False
) -> tuple[Path, Path]:
    """Stage a base Python distribution into ``staging_dir / 'python'`` and return ``(python_root, site_packages)``."""
    return DistributionStager.stage_python(spec, target, staging_dir, offline=offline)


def install_dependencies(
    site_packages: Path,
    target: TargetSpec,
    spec: PackConfig,
    *,
    uv_platform: Optional[str] = None,
    python_executable: Optional[Path] = None,
) -> None:
    """Install project, wheel, or requirements dependencies into ``site_packages`` using ``uv``."""
    DistributionStager.install_dependencies(
        site_packages, target, spec, uv_platform=uv_platform, python_executable=python_executable
    )


def compile_staged_bytecode(python_exe: Path, staging_dir: Path, *, mode: BytecodeMode = "none") -> None:
    """Optionally precompile ``.pyc`` files under ``staging_dir`` using ``python_exe``."""
    DistributionStager.compile_bytecode(python_exe, staging_dir, mode=mode)
