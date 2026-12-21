"""Unit tests for cross-platform binary and artifact signing facade."""

import struct
import subprocess
from pathlib import Path

import pytest

from tests.unit.test_macho import _build_minimal_macho64_launcher
from vacpack.config import SignConfig
from vacpack.exceptions import VacpackError
from vacpack.signing import sign_artifact, sign_staged_macho_binaries, verify_signature
from vacpack.targets import TargetSpec


def test_sign_artifact_dispatches_codesign_signtool_cosign_and_gpg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact = tmp_path / "demo"
    artifact.write_bytes(b"binary-bytes")
    recorded: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        if "cosign" in cmd[0] and "sign-blob" in cmd:
            artifact.with_name("demo.sig").write_text("sig", encoding="utf-8")
        if "gpg" in cmd[0] and "--detach-sign" in cmd:
            artifact.with_name("demo.asc").write_text("asc", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr("vacpack.signing.subprocess.run", _fake_run)
    monkeypatch.setattr("vacpack.signing.shutil.which", lambda name: f"/usr/bin/{name}")

    darwin_rep = sign_artifact(
        artifact,
        TargetSpec.resolve("darwin-arm64"),
        SignConfig(mode="sign", identity="Developer ID Application: Test", notarize=True, notary_profile="acme"),
    )
    assert darwin_rep.signed is True
    assert darwin_rep.verified is False
    assert darwin_rep.tool == "codesign"
    assert any("codesign" in c[0] and "--options=runtime" in c for c in recorded)
    assert any("xcrun" in c[0] and "notarytool" in c for c in recorded)

    win_rep = sign_artifact(
        artifact, TargetSpec.resolve("windows-x64"), SignConfig(mode="sign", identity="Acme Corp", tool="signtool")
    )
    assert win_rep.signed is True
    assert win_rep.verified is False
    assert win_rep.tool == "signtool"

    cosign_rep = sign_artifact(artifact, TargetSpec.resolve("linux-x64"), SignConfig(mode="sign", tool="cosign"))
    assert cosign_rep.signed is True
    assert cosign_rep.verified is False
    assert cosign_rep.signature_path == artifact.with_name("demo.sig")

    gpg_rep = sign_artifact(
        artifact, TargetSpec.resolve("linux-x64"), SignConfig(mode="sign", tool="gpg", identity="ABCD1234")
    )
    assert gpg_rep.signed is True
    assert gpg_rep.verified is False
    assert gpg_rep.signature_path == artifact.with_name("demo.asc")

    verified = verify_signature(artifact, TargetSpec.resolve("linux-x64"))
    assert verified.signed is True
    assert verified.verified is True
    assert verified.tool == "gpg"


def test_verify_signature_linux_cosign_and_off_host_static_inspect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact = tmp_path / "demo"
    artifact.write_bytes(b"binary-bytes")
    sig_file = artifact.with_name("demo.sig")
    sig_file.write_text("detached-sig", encoding="utf-8")
    linux = TargetSpec.resolve("linux-x64")

    unverified = verify_signature(artifact, linux)
    assert unverified.signed is True
    assert unverified.verified is False
    assert unverified.tool == "static-inspect"

    with pytest.raises(VacpackError, match="Cannot combine key"):
        verify_signature(
            artifact,
            linux,
            key="cosign.pub",
            certificate_identity="ci@example.com",
            certificate_oidc_issuer="https://token.actions.githubusercontent.com",
        )

    with pytest.raises(VacpackError, match="both certificate_identity and certificate_oidc_issuer"):
        verify_signature(artifact, linux, certificate_identity="ci@example.com")

    recorded: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="Verified OK", stderr="")

    monkeypatch.setattr("vacpack.signing.shutil.which", lambda name: f"/usr/bin/{name}" if name == "cosign" else None)
    monkeypatch.setattr("vacpack.signing.subprocess.run", _fake_run)

    keyed = verify_signature(artifact, linux, key="cosign.pub")
    assert keyed.signed is True
    assert keyed.verified is True
    assert keyed.tool == "cosign"
    assert "--key" in recorded[-1]
    assert "cosign.pub" in recorded[-1]

    keyless = verify_signature(
        artifact,
        linux,
        certificate_identity="ci@example.com",
        certificate_oidc_issuer="https://token.actions.githubusercontent.com",
    )
    assert keyless.signed is True
    assert keyless.verified is True
    assert "--certificate-identity" in recorded[-1]
    assert "--certificate-oidc-issuer" in recorded[-1]

    monkeypatch.setattr("vacpack.signing.shutil.which", lambda _name: None)
    macho_bin = tmp_path / "demo-mac"
    macho_bin.write_bytes(_build_minimal_macho64_launcher())
    mac_rep = verify_signature(macho_bin, TargetSpec.resolve("darwin-arm64"))
    assert mac_rep.signed is True
    assert mac_rep.verified is False
    assert mac_rep.tool == "static-inspect"

    win_rep = verify_signature(artifact, TargetSpec.resolve("windows-x64"))
    assert win_rep.signed is False
    assert win_rep.verified is False
    assert win_rep.tool == "static-inspect"


def test_sign_artifact_mode_none_missing_tool_and_fat_macho(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    artifact = tmp_path / "demo"
    artifact.write_bytes(b"binary-bytes")

    none_rep = sign_artifact(artifact, TargetSpec.resolve("linux-x64"), SignConfig(mode="none"))
    assert none_rep.signed is False
    assert none_rep.verified is False

    monkeypatch.setattr("vacpack.signing.shutil.which", lambda _name: None)
    with pytest.raises(VacpackError, match=r"requires SignConfig\.identity"):
        sign_artifact(artifact, TargetSpec.resolve("darwin-arm64"), SignConfig(mode="sign"))

    with pytest.raises(VacpackError, match="lacks an embedded LC_CODE_SIGNATURE"):
        sign_artifact(artifact, TargetSpec.resolve("darwin-arm64"), SignConfig(mode="auto"))

    macho_bin = tmp_path / "signed-mac"
    macho_bin.write_bytes(_build_minimal_macho64_launcher())
    adhoc_rep = sign_artifact(macho_bin, TargetSpec.resolve("darwin-arm64"), SignConfig(mode="auto"))
    assert adhoc_rep.signed is True
    assert adhoc_rep.verified is False
    assert adhoc_rep.tool == "vacpack-adhoc"

    with pytest.raises(VacpackError, match="notarization requires 'codesign'"):
        sign_artifact(macho_bin, TargetSpec.resolve("darwin-arm64"), SignConfig(mode="adhoc", notarize=True))

    with pytest.raises(VacpackError, match="codesign is required"):
        sign_artifact(macho_bin, TargetSpec.resolve("darwin-arm64"), SignConfig(mode="sign", identity="DevID"))

    with pytest.raises(VacpackError, match="Windows signing requires"):
        sign_artifact(artifact, TargetSpec.resolve("windows-x64"), SignConfig(mode="sign"))

    staging = tmp_path / "stage"
    staging.mkdir()
    slice_bytes = struct.pack(">I", 0xCFFAEDFE) + b"\x00" * 28
    fat = staging / "universal.so"
    fat.write_bytes(
        struct.pack(">II", 0xCAFEBABE, 1) + struct.pack(">IIIII", 0x0100000C, 0, 28, len(slice_bytes), 0) + slice_bytes
    )
    java_class = staging / "Sample.class"
    java_class.write_bytes(struct.pack(">IHH", 0xCAFEBABE, 0, 61) + b"\x00" * 64)
    signed_paths: list[str] = []
    monkeypatch.setattr(
        "vacpack.signing.shutil.which", lambda name: "/usr/bin/codesign" if name == "codesign" else None
    )

    def _fake_codesign(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        signed_paths.append(cmd[-1])
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.signing.subprocess.run", _fake_codesign)
    assert sign_staged_macho_binaries(staging, SignConfig(mode="adhoc", sign_inner_macho=True)) == 1
    assert signed_paths == [str(fat)]


def test_signing_timeout_converts_to_vacpack_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    artifact = tmp_path / "demo"
    artifact.write_bytes(b"binary-bytes")
    seen_timeouts: list[tuple[str, object]] = []

    def _timeout_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen_timeouts.append((Path(cmd[0]).name, kwargs.get("timeout")))
        raise subprocess.TimeoutExpired(cmd, timeout=float(kwargs.get("timeout") or 0))

    monkeypatch.setattr("vacpack.signing.shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr("vacpack.signing.subprocess.run", _timeout_run)
    with pytest.raises(VacpackError, match="codesign timed out"):
        sign_artifact(artifact, TargetSpec.resolve("darwin-arm64"), SignConfig(mode="adhoc"))
    assert seen_timeouts == [("codesign", 120.0)]

    seen_timeouts.clear()

    def _timeout_notary(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        tool = Path(cmd[0]).name
        seen_timeouts.append((tool, kwargs.get("timeout")))
        if tool == "xcrun":
            raise subprocess.TimeoutExpired(cmd, timeout=float(kwargs.get("timeout") or 0))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("vacpack.signing.subprocess.run", _timeout_notary)
    with pytest.raises(VacpackError, match="notarytool timed out"):
        sign_artifact(
            artifact,
            TargetSpec.resolve("darwin-arm64"),
            SignConfig(mode="sign", identity="DevID", notarize=True, notary_profile="acme"),
        )
    assert ("xcrun", 600.0) in seen_timeouts
