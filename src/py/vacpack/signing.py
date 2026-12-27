"""Cross-platform binary and artifact signing and signature verification facade."""

import contextlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Optional

from vacpack.compat import _ELF_MACHINE_MAP, _LAUNCHER_BUNDLE_DIR, _PACKAGING_TEMPLATE_DIRS, CompatibilityChecker
from vacpack.config import SignConfig
from vacpack.elf import ElfInspector
from vacpack.exceptions import VacpackError
from vacpack.macho import MachOBinary
from vacpack.pe import PEBinary
from vacpack.targets import TargetSpec
from vacpack.trailer import validate_rel_posix

__all__ = (
    "ArtifactSigner",
    "SignatureReport",
    "sign_artifact",
    "sign_staged_macho_binaries",
    "sign_staged_pe_binaries",
    "verify_signature",
)

_DEFAULT_SIGN_TIMEOUT_SECS: Final[float] = 120.0
_SIGNTOOL_SECS_PER_FILE: Final[float] = 15.0
_DEFAULT_NOTARIZE_TIMEOUT_SECS: Final[float] = 600.0
_SIGNTOOL_BATCH_SIZE: Final[int] = 50
_SHA1_HEX_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-fA-F]{40}$")
_PFX_SUFFIXES: Final[tuple[str, ...]] = (".pfx", ".p12")
_SIGN_ENV_KEY: Final[str] = "VACPACK_SIGN_PASSWORD"


@dataclass(frozen=True)
class SignatureReport:
    """Outcome of a signing or signature-verification operation.

    Attributes:
        target_os: Target operating system name (``darwin``, ``windows``, or ``linux``).
        signed: Whether a signature or Authenticode certificate table is present.
        verified: Whether a native verification tool cryptographically checked the signature.
        tool: Tool used for signing, verification, or ``static-inspect`` when presence-only.
        details: Human-readable status or tool output.
        signature_path: Detached signature path when applicable.
    """

    __slots__ = ("details", "signature_path", "signed", "target_os", "tool", "verified")

    target_os: str
    signed: bool
    tool: str
    details: str
    signature_path: Optional[Path]
    verified: bool


class ArtifactSigner:
    """Sign and verify standalone executables and release archives across macOS, Windows, and Linux."""

    __slots__ = ()

    @staticmethod
    def _format_cmd(cmd: Sequence[str], redact: Sequence[str]) -> str:
        secrets = {item for item in redact if item}
        rendered: list[str] = []
        hide_next = False
        for part in cmd:
            if hide_next or part in secrets:
                rendered.append("***")
                hide_next = False
                continue
            rendered.append(part)
            if part == "/p":
                hide_next = True
        return " ".join(rendered)

    @classmethod
    def _run_tool(
        cls, cmd: list[str], *, label: str, timeout: float = _DEFAULT_SIGN_TIMEOUT_SECS, redact: Sequence[str] = ()
    ) -> str:
        redacted_timeout: Optional[str] = None
        proc: Optional[subprocess.CompletedProcess[str]] = None
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, check=False, timeout=timeout, stdin=subprocess.DEVNULL
            )
        except FileNotFoundError as exc:
            msg = f"{label} executable not found: {cmd[0]}"
            raise VacpackError(msg) from exc
        except subprocess.TimeoutExpired as exc:
            formatted = cls._format_cmd(cmd, redact)
            msg = f"{label} timed out after {timeout:.0f}s ({formatted})"
            if not redact and "/p" not in cmd:
                raise VacpackError(msg) from exc
            exc.cmd = formatted
            redacted_timeout = msg
        if redacted_timeout is not None or proc is None:
            raise VacpackError(redacted_timeout or f"{label} timed out")
        if proc.returncode != 0:
            snippet = (proc.stderr or proc.stdout or "").strip()
            for secret in redact:
                if secret:
                    snippet = snippet.replace(secret, "***")
            msg = f"{label} failed ({cls._format_cmd(cmd, redact)}): {snippet}"
            raise VacpackError(msg)
        return (proc.stdout or proc.stderr or "").strip()

    @staticmethod
    @contextlib.contextmanager
    def _writable_file(path: Path) -> Iterator[None]:
        orig_mode: Optional[int] = None
        try:
            mode = stat.S_IMODE(path.stat().st_mode)
            if not (mode & stat.S_IWUSR):
                path.chmod(mode | stat.S_IWUSR)
                orig_mode = mode
        except OSError:
            orig_mode = None
        try:
            yield
        finally:
            if orig_mode is not None:
                with contextlib.suppress(OSError):
                    path.chmod(orig_mode)

    @classmethod
    def _run_custom_command(cls, path: Path, config: SignConfig) -> str:
        cmd = [part.replace("{file}", str(path)) for part in config.command]
        if cmd[0].lower() in {"signtool", "signtool.exe"}:
            cmd[0] = cls.find_signtool() or cmd[0]
        else:
            cmd[0] = shutil.which(cmd[0]) or cmd[0]
        with cls._writable_file(path):
            return cls._run_tool(cmd, label="sign command")

    @staticmethod
    def find_signtool() -> Optional[str]:
        """Locate ``signtool`` on ``PATH`` or under the installed Windows 10/11 SDK."""
        found = shutil.which("signtool")
        if found is not None:
            return found
        if platform.system().lower() != "windows":
            return None
        arch = "arm64" if platform.machine().lower() in {"arm64", "aarch64"} else "x64"
        arch_order = (arch, "x64") if arch != "x64" else ("x64",)
        roots = [
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
            os.environ.get("PROGRAMFILES", r"C:\Program Files"),
        ]
        for root in roots:
            if not root:
                continue
            bin_root = Path(root) / "Windows Kits" / "10" / "bin"
            if not bin_root.is_dir():
                continue
            versions = sorted(
                (child for child in bin_root.iterdir() if child.is_dir() and child.name.startswith("10.")),
                key=lambda child: tuple(int(part) for part in child.name.split(".") if part.isdigit()),
                reverse=True,
            )
            for ver_dir in versions:
                for arch_dir in arch_order:
                    candidate = ver_dir / arch_dir / "signtool.exe"
                    if candidate.is_file():
                        return str(candidate)
        return None

    @staticmethod
    def detect_target(path: Path) -> TargetSpec:
        """Infer a ``TargetSpec`` from ``path``'s binary header, falling back to the host target."""
        if path.is_file():
            macho_info = CompatibilityChecker.extract_macho_info(path)
            if macho_info is not None:
                arches, _ = macho_info
                arch = "aarch64" if "aarch64" in arches else "x86_64"
                return TargetSpec.resolve(f"{arch}-apple-darwin")
            pe_arch = CompatibilityChecker.extract_pe_machine(path)
            if pe_arch is not None:
                return TargetSpec.resolve(f"{pe_arch}-pc-windows-msvc")
            elf_machine = ElfInspector.extract_machine(path)
            if elf_machine in _ELF_MACHINE_MAP:
                return TargetSpec.resolve(f"{_ELF_MACHINE_MAP[elf_machine]}-unknown-linux-gnu")
        return TargetSpec.resolve()

    @staticmethod
    def collect_staged_macho(staging_dir: Path) -> list[Path]:
        """Return all Mach-O and fat 64-bit files under ``staging_dir``, sorted deepest first."""
        found = [
            path
            for path in staging_dir.rglob("*")
            if path.is_file()
            and not path.is_symlink()
            and _LAUNCHER_BUNDLE_DIR not in f"/{path.relative_to(staging_dir).as_posix()}"
            and MachOBinary.is_macho_or_fat(path)
        ]
        found.sort(key=lambda item: (-len(item.parts), item.as_posix()))
        return found

    @classmethod
    def sign_staged_macho(cls, staging_dir: Path, config: SignConfig) -> int:
        """Optionally sign inner Mach-O binaries inside ``staging_dir`` before archiving."""
        cfg = config.validated()
        if not cfg.sign_inner_macho or cfg.mode == "none":
            return 0
        candidates = cls.collect_staged_macho(staging_dir)
        if cfg.command and cfg.mode != "adhoc":
            for path in candidates:
                cls._run_custom_command(path, cfg)
            return len(candidates)
        if cfg.mode == "sign" and not cfg.identity:
            msg = "macOS mode='sign' requires SignConfig.identity."
            raise VacpackError(msg)
        codesign = shutil.which("codesign")
        if codesign is None:
            msg = "codesign is required to sign inner Mach-O binaries on macOS."
            raise VacpackError(msg)
        identity = "-" if cfg.mode == "adhoc" else (cfg.identity or "-")
        for path in candidates:
            cmd = [codesign, "--force", "--sign", identity]
            if identity != "-":
                cmd.extend(["--options=runtime", "--timestamp"])
                if cfg.entitlements is not None and MachOBinary.is_executable(path):
                    cmd.extend(["--entitlements", str(cfg.entitlements)])
            cmd.append(str(path))
            with cls._writable_file(path):
                cls._run_tool(cmd, label="codesign")
        return len(candidates)

    @staticmethod
    def _collect_unsigned_pe(staging_dir: Path) -> list[Path]:
        found: list[Path] = []
        for path in staging_dir.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            rel = f"/{path.relative_to(staging_dir).as_posix()}"
            if _LAUNCHER_BUNDLE_DIR in rel:
                continue
            if rel.lower().endswith(".exe") and any(marker in rel for marker in _PACKAGING_TEMPLATE_DIRS):
                continue
            if PEBinary.is_pe64(path) and not PEBinary.has_signature(path):
                found.append(path)
        found.sort(key=lambda item: (-len(item.parts), item.as_posix()))
        return found

    @classmethod
    def _sign_pe_batch_signtool(cls, signtool: str, candidates: Sequence[Path], cfg: SignConfig) -> None:
        base_cmd, redact = cls._build_signtool_cmd(signtool, cfg)
        for start in range(0, len(candidates), _SIGNTOOL_BATCH_SIZE):
            chunk = candidates[start : start + _SIGNTOOL_BATCH_SIZE]
            batch_timeout = max(_DEFAULT_SIGN_TIMEOUT_SECS, len(chunk) * _SIGNTOOL_SECS_PER_FILE)
            with contextlib.ExitStack() as stack:
                for item in chunk:
                    stack.enter_context(cls._writable_file(item))
                cls._run_tool(
                    [*base_cmd, *(str(item) for item in chunk)], label="signtool", timeout=batch_timeout, redact=redact
                )

    @classmethod
    def sign_staged_pe(cls, staging_dir: Path, config: SignConfig) -> int:
        """Optionally sign unsigned inner 64-bit Windows PE files inside ``staging_dir``."""
        cfg = config.validated()
        is_unconfigured = cfg.mode == "auto" and not (cfg.identity or cfg.tool or cfg.command)
        if not cfg.sign_inner_pe or cfg.mode in {"none", "adhoc"} or is_unconfigured:
            return 0
        candidates = cls._collect_unsigned_pe(staging_dir)
        if not candidates:
            return 0
        if cfg.command:
            for path in candidates:
                cls._run_custom_command(path, cfg)
            return len(candidates)
        preferred = (cfg.tool or "").strip().lower()
        signtool = cls.find_signtool()
        if preferred in {"", "signtool"} and signtool is not None:
            cls._sign_pe_batch_signtool(signtool, candidates, cfg)
            return len(candidates)
        osslsigncode = shutil.which("osslsigncode")
        if preferred in {"", "osslsigncode"} and osslsigncode is not None:
            for path in candidates:
                with cls._writable_file(path):
                    cls._sign_with_osslsigncode(osslsigncode, path, cfg)
            return len(candidates)
        msg = "Windows signing requires 'signtool' or 'osslsigncode' on PATH (or sign.command)."
        raise VacpackError(msg)

    @staticmethod
    def _sign_darwin_without_codesign(path: Path, config: SignConfig, identity: str) -> SignatureReport:
        if config.mode == "sign" or identity != "-":
            msg = "codesign is required for macOS Developer ID signing."
            raise VacpackError(msg)
        if config.notarize:
            msg = "macOS notarization requires 'codesign' and 'xcrun' on macOS."
            raise VacpackError(msg)
        if not MachOBinary.has_code_signature(path):
            msg = f"codesign is unavailable and {path} lacks an embedded LC_CODE_SIGNATURE."
            raise VacpackError(msg)
        return SignatureReport(
            target_os="darwin",
            signed=True,
            tool="vacpack-adhoc",
            details="Embedded pure-Python ad-hoc LC_CODE_SIGNATURE.",
            signature_path=None,
            verified=False,
        )

    @classmethod
    def _sign_darwin(
        cls, path: Path, config: SignConfig, extra_notarize_paths: Sequence[tuple[Path, str]] = ()
    ) -> SignatureReport:
        if config.mode == "none":
            return SignatureReport(
                target_os="darwin",
                signed=False,
                tool="none",
                details="Signing disabled.",
                signature_path=None,
                verified=False,
            )
        if config.mode == "sign" and not config.identity:
            msg = "macOS mode='sign' requires SignConfig.identity."
            raise VacpackError(msg)
        codesign = shutil.which("codesign")
        identity = "-" if config.mode == "adhoc" else (config.identity or "-")
        if codesign is None:
            return cls._sign_darwin_without_codesign(path, config, identity)

        if config.notarize and identity == "-":
            msg = "macOS notarization requires a Developer ID identity, not an ad-hoc signature."
            raise VacpackError(msg)

        cmd = [codesign, "--force", "--sign", identity]
        if identity != "-":
            cmd.extend(["--options=runtime", "--timestamp"])
            if config.entitlements is not None:
                cmd.extend(["--entitlements", str(config.entitlements)])
        cmd.append(str(path))
        with cls._writable_file(path):
            details = cls._run_tool(cmd, label="codesign")

        if config.notarize:
            cls._notarize_darwin(path, config, extra_notarize_paths)
        return SignatureReport(
            target_os="darwin",
            signed=True,
            tool="codesign",
            details=details or "Signed.",
            signature_path=None,
            verified=False,
        )

    @classmethod
    def _create_notary_zip(cls, path: Path, extra_paths: Sequence[tuple[Path, str]], tmp_dir: Path) -> Path:
        validated = [
            (src, validate_rel_posix(rel_posix, "extra_notarize_paths", allow_empty=False))
            for src, rel_posix in extra_paths
        ]
        zip_path = tmp_dir / f"{path.name}.zip"
        ditto = shutil.which("ditto")
        inner_prefix = "_inner" if path.name.lower() == "inner" else "inner"
        if ditto is not None:
            submit_dir = tmp_dir / "submit"
            submit_dir.mkdir()
            shutil.copy2(path, submit_dir / path.name)
            for src, rel_posix in validated:
                dest = submit_dir / inner_prefix / rel_posix
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
            cls._run_tool([ditto, "-c", "-k", str(submit_dir), str(zip_path)], label="ditto")
            return zip_path
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(path, arcname=path.name)
            for src, rel_posix in validated:
                zf.write(src, arcname=f"{inner_prefix}/{rel_posix}")
        return zip_path

    @classmethod
    def _notarize_darwin(cls, path: Path, config: SignConfig, extra_paths: Sequence[tuple[Path, str]] = ()) -> None:
        xcrun = shutil.which("xcrun")
        if xcrun is None or not config.notary_profile:
            msg = "macOS notarization requires 'xcrun' and SignConfig.notary_profile."
            raise VacpackError(msg)
        auth_args = ["--keychain-profile", config.notary_profile]
        if config.notary_keychain is not None:
            auth_args.extend(["--keychain", str(config.notary_keychain)])
        with tempfile.TemporaryDirectory(prefix="vacpack-notary-") as tmp:
            zip_path = cls._create_notary_zip(path, extra_paths, Path(tmp))
            raw_out = cls._run_tool(
                [xcrun, "notarytool", "submit", str(zip_path), *auth_args, "--output-format", "json", "--wait"],
                label="notarytool",
                timeout=_DEFAULT_NOTARIZE_TIMEOUT_SECS,
            )
        try:
            payload = json.loads(raw_out)
        except json.JSONDecodeError as exc:
            msg = f"Failed to parse notarytool JSON output: {raw_out}"
            raise VacpackError(msg) from exc
        if not isinstance(payload, dict):
            msg = f"Unexpected notarytool JSON output: {raw_out}"
            raise VacpackError(msg)
        status = str(payload.get("status") or "")
        if status == "Accepted":
            return
        sub_id = str(payload.get("id") or "")
        log_detail = "No submission ID returned."
        if sub_id:
            log_cmd = [xcrun, "notarytool", "log", sub_id, *auth_args]
            try:
                log_detail = cls._run_tool(log_cmd, label="notarytool log")
            except VacpackError:
                log_detail = f"Inspect details with: {' '.join(log_cmd)}"
        msg = (
            f"macOS notarization failed with status {status or 'unknown'!r} "
            f"(submission {sub_id or 'unknown'}): {log_detail}"
        )
        raise VacpackError(msg)

    @staticmethod
    def _build_signtool_cmd(signtool: str, config: SignConfig) -> tuple[list[str], tuple[str, ...]]:
        ts_url = config.timestamp_url or "http://timestamp.digicert.com"
        cmd = [signtool, "sign", "/fd", "SHA256", "/tr", ts_url, "/td", "SHA256"]
        redact: list[str] = []
        if config.identity:
            ident = config.identity.strip()
            if ident.lower().endswith(_PFX_SUFFIXES):
                cmd.extend(["/f", ident])
                if _SIGN_ENV_KEY in os.environ:
                    password = os.environ[_SIGN_ENV_KEY]
                    cmd.extend(["/p", password])
                    if password:
                        redact.append(password)
            elif _SHA1_HEX_RE.fullmatch(ident):
                cmd.extend(["/sha1", ident])
            else:
                cmd.extend(["/n", ident])
        return cmd, tuple(redact)

    @classmethod
    def _sign_with_osslsigncode(cls, osslsigncode: str, path: Path, config: SignConfig) -> str:
        if not config.identity:
            msg = "osslsigncode requires SignConfig.identity pointing to a PKCS#12/certificate bundle."
            raise VacpackError(msg)
        ts_url = config.timestamp_url or "http://timestamp.digicert.com"
        with tempfile.TemporaryDirectory(dir=str(path.parent), prefix=f".{path.name}.") as tmp_dir:
            tmp_root = Path(tmp_dir)
            tmp_out = tmp_root / path.name
            cmd = [osslsigncode, "sign", "-pkcs12", config.identity]
            if _SIGN_ENV_KEY in os.environ:
                pass_file = tmp_root / "pass.txt"
                fd = os.open(str(pass_file), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(os.environ[_SIGN_ENV_KEY])
                cmd.extend(["-readpass", str(pass_file)])
            cmd.extend(["-h", "sha256", "-ts", ts_url, "-in", str(path), "-out", str(tmp_out)])
            details = cls._run_tool(cmd, label="osslsigncode")
            tmp_out.replace(path)
        return details

    @classmethod
    def _sign_windows(cls, path: Path, config: SignConfig) -> SignatureReport:
        if config.mode in {"none", "adhoc"} or (config.mode == "auto" and not config.identity and not config.tool):
            return SignatureReport(
                target_os="windows",
                signed=False,
                tool="none",
                details="Unsigned Windows binary.",
                signature_path=None,
                verified=False,
            )
        preferred = (config.tool or "").strip().lower()
        signtool = cls.find_signtool()
        osslsigncode = shutil.which("osslsigncode")

        if (preferred in {"", "signtool"}) and signtool is not None:
            cmd, redact = cls._build_signtool_cmd(signtool, config)
            cmd.append(str(path))
            with cls._writable_file(path):
                details = cls._run_tool(cmd, label="signtool", redact=redact)
            return SignatureReport(
                target_os="windows",
                signed=True,
                tool="signtool",
                details=details or "Signed.",
                signature_path=None,
                verified=False,
            )

        if (preferred in {"", "osslsigncode"}) and osslsigncode is not None:
            with cls._writable_file(path):
                details = cls._sign_with_osslsigncode(osslsigncode, path, config)
            return SignatureReport(
                target_os="windows",
                signed=True,
                tool="osslsigncode",
                details=details or "Signed.",
                signature_path=None,
                verified=False,
            )

        msg = "Windows signing requires 'signtool' or 'osslsigncode' on PATH (or sign.command)."
        raise VacpackError(msg)

    @classmethod
    def _sign_linux(cls, path: Path, config: SignConfig) -> SignatureReport:
        if config.mode in {"none", "adhoc"} or (config.mode == "auto" and not config.identity and not config.tool):
            return SignatureReport(
                target_os="linux",
                signed=False,
                tool="none",
                details="Unsigned Linux artifact.",
                signature_path=None,
                verified=False,
            )
        preferred = (config.tool or "cosign").strip().lower()
        if preferred == "cosign":
            cosign = shutil.which("cosign")
            if cosign is None:
                msg = "Linux signing with cosign requires 'cosign' on PATH."
                raise VacpackError(msg)
            sig_path = path.with_name(f"{path.name}.sig")
            cmd = [cosign, "sign-blob", "--yes", "--output-signature", str(sig_path)]
            if config.identity:
                cmd.extend(["--key", config.identity])
            cmd.append(str(path))
            details = cls._run_tool(cmd, label="cosign")
            return SignatureReport(
                target_os="linux",
                signed=True,
                tool="cosign",
                details=details or "Signed.",
                signature_path=sig_path,
                verified=False,
            )
        if preferred == "gpg":
            gpg = shutil.which("gpg")
            if gpg is None:
                msg = "Linux signing with gpg requires 'gpg' on PATH."
                raise VacpackError(msg)
            sig_path = path.with_name(f"{path.name}.asc")
            cmd = [gpg, "--batch", "--yes", "--armor", "--detach-sign", "--output", str(sig_path)]
            if config.identity:
                cmd.extend(["--local-user", config.identity])
            cmd.append(str(path))
            details = cls._run_tool(cmd, label="gpg")
            return SignatureReport(
                target_os="linux",
                signed=True,
                tool="gpg",
                details=details or "Signed.",
                signature_path=sig_path,
                verified=False,
            )
        msg = f"Unsupported Linux signing tool: {preferred!r} (expected 'cosign' or 'gpg')."
        raise VacpackError(msg)

    @classmethod
    def sign(
        cls,
        path: Path,
        target: TargetSpec,
        config: SignConfig,
        *,
        extra_notarize_paths: Sequence[tuple[Path, str]] = (),
    ) -> SignatureReport:
        """Sign ``path`` according to ``target.os_name`` and ``config``."""
        cfg = config.validated()
        if not path.is_file():
            msg = f"Artifact not found for signing: {path}"
            raise VacpackError(msg)
        if cfg.command and cfg.mode not in {"none", "adhoc"}:
            if target.os_name == "darwin" and cfg.notarize and cfg.identity == "-":
                msg = "macOS notarization requires a Developer ID identity, not an ad-hoc signature."
                raise VacpackError(msg)
            details = cls._run_custom_command(path, cfg)
            if target.os_name == "darwin" and cfg.notarize:
                cls._notarize_darwin(path, cfg, extra_notarize_paths)
            return SignatureReport(
                target_os=target.os_name,
                signed=True,
                tool="command",
                details=details or "Signed.",
                signature_path=None,
                verified=False,
            )
        if target.os_name == "darwin":
            return cls._sign_darwin(path, cfg, extra_notarize_paths)
        if target.os_name == "windows":
            return cls._sign_windows(path, cfg)
        return cls._sign_linux(path, cfg)

    @classmethod
    def _describe_codesign(cls, codesign: str, path: Path, fallback: str) -> str:
        try:
            info = cls._run_tool([codesign, "-dvv", str(path)], label="codesign -dvv")
        except VacpackError:
            return fallback or "Valid."
        authority = ""
        team = ""
        for raw_line in info.splitlines():
            line = raw_line.strip()
            if line == "Signature=adhoc":
                return "Valid ad-hoc signature (not trusted by Gatekeeper)."
            if line.startswith("Authority=") and not authority:
                authority = line.split("=", 1)[1].strip()
            elif line.startswith("TeamIdentifier="):
                val = line.split("=", 1)[1].strip()
                if val and val.lower() != "not set":
                    team = val
        if authority:
            suffix = f" (Team {team})" if team and team not in authority else ""
            return f"Valid signature: {authority}{suffix}."
        return fallback or "Valid."

    @classmethod
    def _verify_linux(
        cls,
        path: Path,
        *,
        key: Optional[str] = None,
        certificate_identity: Optional[str] = None,
        certificate_oidc_issuer: Optional[str] = None,
    ) -> SignatureReport:
        if key and (certificate_identity or certificate_oidc_issuer):
            msg = "Cannot combine key with certificate_identity or certificate_oidc_issuer."
            raise VacpackError(msg)
        if bool(certificate_identity) != bool(certificate_oidc_issuer):
            msg = "Keyless cosign verification requires both certificate_identity and certificate_oidc_issuer."
            raise VacpackError(msg)
        sig_asc = path.with_name(f"{path.name}.asc")
        if sig_asc.is_file() and not key and not certificate_identity:
            gpg = shutil.which("gpg")
            if gpg is None:
                msg = f"Found detached signature {sig_asc} but 'gpg' is not on PATH."
                raise VacpackError(msg)
            details = cls._run_tool([gpg, "--verify", str(sig_asc), str(path)], label="gpg --verify")
            return SignatureReport(
                target_os="linux",
                signed=True,
                tool="gpg",
                details=details or "Valid.",
                signature_path=sig_asc,
                verified=True,
            )
        sig_blob = path.with_name(f"{path.name}.sig")
        if sig_blob.is_file():
            if not key and not certificate_identity:
                return SignatureReport(
                    target_os="linux",
                    signed=True,
                    tool="static-inspect",
                    details=(
                        "Detached cosign signature present but not verified; "
                        "pass --key or --certificate-identity and --certificate-oidc-issuer."
                    ),
                    signature_path=sig_blob,
                    verified=False,
                )
            cosign = shutil.which("cosign")
            if cosign is None:
                msg = f"Found detached signature {sig_blob} but 'cosign' is not on PATH."
                raise VacpackError(msg)
            cmd = [cosign, "verify-blob", "--signature", str(sig_blob)]
            if key:
                cmd.extend(["--key", key])
            elif certificate_identity and certificate_oidc_issuer:
                cmd.extend([
                    "--certificate-identity",
                    certificate_identity,
                    "--certificate-oidc-issuer",
                    certificate_oidc_issuer,
                ])
            cmd.append(str(path))
            details = cls._run_tool(cmd, label="cosign verify-blob")
            return SignatureReport(
                target_os="linux",
                signed=True,
                tool="cosign",
                details=details or "Valid.",
                signature_path=sig_blob,
                verified=True,
            )
        return SignatureReport(
            target_os="linux",
            signed=False,
            tool="none",
            details="No detached signature found.",
            signature_path=None,
            verified=False,
        )

    @classmethod
    def verify(
        cls,
        path: Path,
        target: Optional[TargetSpec] = None,
        *,
        key: Optional[str] = None,
        certificate_identity: Optional[str] = None,
        certificate_oidc_issuer: Optional[str] = None,
    ) -> SignatureReport:
        """Verify the native or detached signature attached to ``path``."""
        if not path.is_file():
            msg = f"Artifact not found for signature verification: {path}"
            raise VacpackError(msg)
        target_os = (
            target.os_name
            if target is not None
            else ("darwin" if MachOBinary.is_macho_or_fat(path) else ("windows" if PEBinary.is_pe64(path) else "linux"))
        )
        if target_os == "darwin":
            codesign = shutil.which("codesign")
            if codesign is None:
                has_sig = MachOBinary.has_code_signature(path)
                return SignatureReport(
                    target_os="darwin",
                    signed=has_sig,
                    tool="static-inspect",
                    details=(
                        "codesign unavailable on non-macOS host; checked LC_CODE_SIGNATURE presence only."
                        if has_sig
                        else "No LC_CODE_SIGNATURE found."
                    ),
                    signature_path=None,
                    verified=False,
                )
            details = cls._run_tool([codesign, "--verify", "--strict", str(path)], label="codesign --verify")
            return SignatureReport(
                target_os="darwin",
                signed=True,
                tool="codesign",
                details=cls._describe_codesign(codesign, path, details),
                signature_path=None,
                verified=True,
            )
        if target_os == "windows":
            signtool = cls.find_signtool() if platform.system().lower() == "windows" else None
            if signtool is not None:
                details = cls._run_tool([signtool, "verify", "/pa", str(path)], label="signtool verify")
                return SignatureReport(
                    target_os="windows",
                    signed=True,
                    tool="signtool",
                    details=details or "Valid.",
                    signature_path=None,
                    verified=True,
                )
            end_off = PEBinary.find_trailer_end(path)
            has_cert = end_off is not None and end_off < path.stat().st_size
            return SignatureReport(
                target_os="windows",
                signed=has_cert,
                tool="static-inspect",
                details=(
                    "signtool unavailable; checked Authenticode certificate table presence only."
                    if has_cert
                    else "No Authenticode signature found."
                ),
                signature_path=None,
                verified=False,
            )
        return cls._verify_linux(
            path, key=key, certificate_identity=certificate_identity, certificate_oidc_issuer=certificate_oidc_issuer
        )


def sign_staged_macho_binaries(staging_dir: Path, config: SignConfig) -> int:
    """Optionally sign inner Mach-O binaries inside ``staging_dir`` before archiving."""
    return ArtifactSigner.sign_staged_macho(staging_dir, config)


def sign_staged_pe_binaries(staging_dir: Path, config: SignConfig) -> int:
    """Optionally sign unsigned inner 64-bit Windows PE binaries inside ``staging_dir`` before archiving."""
    return ArtifactSigner.sign_staged_pe(staging_dir, config)


def sign_artifact(path: Path, target: TargetSpec, config: SignConfig) -> SignatureReport:
    """Sign ``path`` according to ``target.os_name`` and ``config``."""
    return ArtifactSigner.sign(path, target, config)


def verify_signature(
    path: Path,
    target: Optional[TargetSpec] = None,
    *,
    key: Optional[str] = None,
    certificate_identity: Optional[str] = None,
    certificate_oidc_issuer: Optional[str] = None,
) -> SignatureReport:
    """Verify the native or detached signature attached to ``path``."""
    return ArtifactSigner.verify(
        path,
        target=target,
        key=key,
        certificate_identity=certificate_identity,
        certificate_oidc_issuer=certificate_oidc_issuer,
    )
