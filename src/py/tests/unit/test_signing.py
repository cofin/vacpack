"""Unit tests for cross-platform binary and artifact signing facade."""

import subprocess
from pathlib import Path

import pytest

from vacpack.config import SignConfig
from vacpack.exceptions import VacpackError
from vacpack.signing import sign_artifact, verify_signature
from vacpack.targets import TargetSpec


def test_sign_artifact_dispatches_codesign_signtool_cosign_and_gpg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact = tmp_path / "demo"
    artifact.write_bytes(b"binary-bytes")
    recorded: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        if "cosign" in cmd[0]:
            artifact.with_name("demo.sig").write_text("sig", encoding="utf-8")
        if "gpg" in cmd[0]:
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
    assert darwin_rep.tool == "codesign"
    assert any("codesign" in c[0] and "--options=runtime" in c for c in recorded)
    assert any("xcrun" in c[0] and "notarytool" in c for c in recorded)

    win_rep = sign_artifact(
        artifact, TargetSpec.resolve("windows-x64"), SignConfig(mode="sign", identity="Acme Corp", tool="signtool")
    )
    assert win_rep.signed is True
    assert win_rep.tool == "signtool"

    cosign_rep = sign_artifact(artifact, TargetSpec.resolve("linux-x64"), SignConfig(mode="sign", tool="cosign"))
    assert cosign_rep.signed is True
    assert cosign_rep.signature_path == artifact.with_name("demo.sig")

    gpg_rep = sign_artifact(
        artifact, TargetSpec.resolve("linux-x64"), SignConfig(mode="sign", tool="gpg", identity="ABCD1234")
    )
    assert gpg_rep.signed is True
    assert gpg_rep.signature_path == artifact.with_name("demo.asc")

    verified = verify_signature(artifact, TargetSpec.resolve("linux-x64"))
    assert verified.signed is True
    assert verified.tool == "gpg"


def test_sign_artifact_mode_none_and_missing_tool_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    artifact = tmp_path / "demo"
    artifact.write_bytes(b"binary-bytes")

    none_rep = sign_artifact(artifact, TargetSpec.resolve("linux-x64"), SignConfig(mode="none"))
    assert none_rep.signed is False

    monkeypatch.setattr("vacpack.signing.shutil.which", lambda _name: None)
    adhoc_rep = sign_artifact(artifact, TargetSpec.resolve("darwin-arm64"), SignConfig(mode="auto"))
    assert adhoc_rep.signed is True
    assert adhoc_rep.tool == "vacpack-adhoc"

    with pytest.raises(VacpackError, match="codesign is required"):
        sign_artifact(artifact, TargetSpec.resolve("darwin-arm64"), SignConfig(mode="sign", identity="DevID"))

    with pytest.raises(VacpackError, match="Windows signing requires"):
        sign_artifact(artifact, TargetSpec.resolve("windows-x64"), SignConfig(mode="sign"))
