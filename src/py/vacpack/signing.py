"""Cross-platform binary and artifact signing and signature verification facade."""

import platform
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Optional

from vacpack.config import SignConfig
from vacpack.exceptions import VacpackError
from vacpack.macho import MachOBinary
from vacpack.pe import PEBinary
from vacpack.targets import TargetSpec

__all__ = ("ArtifactSigner", "SignatureReport", "sign_artifact", "sign_staged_macho_binaries", "verify_signature")

_DEFAULT_SIGN_TIMEOUT_SECS: Final[float] = 120.0
_DEFAULT_NOTARIZE_TIMEOUT_SECS: Final[float] = 600.0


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
    def _run_tool(cmd: list[str], *, label: str, timeout: float = _DEFAULT_SIGN_TIMEOUT_SECS) -> str:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            msg = f"{label} timed out after {timeout:.0f}s ({' '.join(cmd)})"
            raise VacpackError(msg) from exc
        if proc.returncode != 0:
            snippet = (proc.stderr or proc.stdout or "").strip()
            msg = f"{label} failed ({' '.join(cmd)}): {snippet}"
            raise VacpackError(msg)
        return (proc.stdout or proc.stderr or "").strip()

    @classmethod
    def sign_staged_macho(cls, staging_dir: Path, config: SignConfig) -> int:
        """Optionally sign inner Mach-O binaries inside ``staging_dir`` before archiving."""
        if not config.sign_inner_macho or config.mode == "none":
            return 0
        codesign = shutil.which("codesign")
        if codesign is None:
            msg = "codesign is required to sign inner Mach-O binaries on macOS."
            raise VacpackError(msg)
        identity = config.identity or "-"
        signed_count = 0
        for path in sorted(staging_dir.rglob("*")):
            if not path.is_file() or path.is_symlink() or not MachOBinary.is_macho_or_fat(path):
                continue
            cmd = [codesign, "--force", "--sign", identity]
            if identity != "-":
                cmd.extend(["--options=runtime", "--timestamp"])
            cmd.append(str(path))
            cls._run_tool(cmd, label="codesign")
            signed_count += 1
        return signed_count

    @classmethod
    def _sign_darwin(cls, path: Path, config: SignConfig) -> SignatureReport:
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
            if config.mode == "sign" or identity != "-":
                msg = "codesign is required for macOS Developer ID signing."
                raise VacpackError(msg)
            if config.notarize:
                msg = "macOS notarization requires 'codesign' and 'xcrun' on macOS."
                raise VacpackError(msg)
            has_sig = MachOBinary.has_code_signature(path)
            if not has_sig:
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

        cmd = [codesign, "--force", "--sign", identity]
        if identity != "-":
            cmd.extend(["--options=runtime", "--timestamp"])
            if config.entitlements is not None:
                cmd.extend(["--entitlements", str(config.entitlements)])
        cmd.append(str(path))
        details = cls._run_tool(cmd, label="codesign")

        if config.notarize:
            cls._notarize_darwin(path, config.notary_profile)
        return SignatureReport(
            target_os="darwin",
            signed=True,
            tool="codesign",
            details=details or "Signed.",
            signature_path=None,
            verified=False,
        )

    @classmethod
    def _notarize_darwin(cls, path: Path, notary_profile: Optional[str]) -> None:
        xcrun = shutil.which("xcrun")
        if xcrun is None or not notary_profile:
            msg = "macOS notarization requires 'xcrun' and SignConfig.notary_profile."
            raise VacpackError(msg)
        with tempfile.TemporaryDirectory(prefix="vacpack-notary-") as tmp:
            zip_path = Path(tmp) / f"{path.name}.zip"
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.write(path, arcname=path.name)
            cls._run_tool(
                [xcrun, "notarytool", "submit", str(zip_path), "--keychain-profile", notary_profile, "--wait"],
                label="notarytool",
                timeout=_DEFAULT_NOTARIZE_TIMEOUT_SECS,
            )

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
        signtool = shutil.which("signtool")
        osslsigncode = shutil.which("osslsigncode")
        ts_url = config.timestamp_url or "http://timestamp.digicert.com"

        if (preferred in {"", "signtool"}) and signtool is not None:
            cmd = [signtool, "sign", "/fd", "SHA256", "/tr", ts_url, "/td", "SHA256"]
            if config.identity:
                cmd.extend(["/n", config.identity])
            cmd.append(str(path))
            details = cls._run_tool(cmd, label="signtool")
            return SignatureReport(
                target_os="windows",
                signed=True,
                tool="signtool",
                details=details or "Signed.",
                signature_path=None,
                verified=False,
            )

        if (preferred in {"", "osslsigncode"}) and osslsigncode is not None:
            if not config.identity:
                msg = "osslsigncode requires SignConfig.identity pointing to a PKCS#12/certificate bundle."
                raise VacpackError(msg)
            with tempfile.TemporaryDirectory(dir=str(path.parent), prefix=f".{path.name}.") as tmp_dir:
                tmp_out = Path(tmp_dir) / path.name
                cmd = [
                    osslsigncode,
                    "sign",
                    "-pkcs12",
                    config.identity,
                    "-h",
                    "sha256",
                    "-ts",
                    ts_url,
                    "-in",
                    str(path),
                    "-out",
                    str(tmp_out),
                ]
                details = cls._run_tool(cmd, label="osslsigncode")
                tmp_out.replace(path)
            return SignatureReport(
                target_os="windows",
                signed=True,
                tool="osslsigncode",
                details=details or "Signed.",
                signature_path=None,
                verified=False,
            )

        msg = "Windows signing requires 'signtool' or 'osslsigncode' on PATH."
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
    def sign(cls, path: Path, target: TargetSpec, config: SignConfig) -> SignatureReport:
        """Sign ``path`` according to ``target.os_name`` and ``config``."""
        if not path.is_file():
            msg = f"Artifact not found for signing: {path}"
            raise VacpackError(msg)
        if target.os_name == "darwin":
            return cls._sign_darwin(path, config)
        if target.os_name == "windows":
            return cls._sign_windows(path, config)
        return cls._sign_linux(path, config)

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
            else ("darwin" if MachOBinary.is_macho64(path) else ("windows" if PEBinary.is_pe64(path) else "linux"))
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
                details=details or "Valid.",
                signature_path=None,
                verified=True,
            )
        if target_os == "windows":
            signtool = shutil.which("signtool")
            if signtool is not None and platform.system().lower() == "windows":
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
