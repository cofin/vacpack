"""Unit tests for cross-platform binary and artifact signing facade."""

import stat
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from tests.conftest import build_synthetic_elf64_verneed
from tests.unit.test_macho import _build_minimal_macho64_launcher
from tests.unit.test_pe import _build_pe64_with_trailer
from vacpack.config import SignConfig
from vacpack.exceptions import VacpackError
from vacpack.macho import create_fat_macho, inject_macho_payload
from vacpack.signing import (
    ArtifactSigner,
    sign_artifact,
    sign_staged_macho_binaries,
    sign_staged_pe_binaries,
    verify_signature,
)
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
        if "xcrun" in cmd[0] and "notarytool" in cmd and "submit" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='{"id": "sub-1", "status": "Accepted"}', stderr="")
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
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path / "no-sdk-x86"))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "no-sdk"))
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
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path / "no-sdk-x86"))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "no-sdk"))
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


def test_notarytool_rejects_invalid_status_adhoc_and_includes_inner_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact = tmp_path / "demo"
    artifact.write_bytes(_build_minimal_macho64_launcher())
    inner = tmp_path / "python3"
    inner.write_bytes(b"inner-macho")
    keychain = tmp_path / "ci.keychain-db"
    recorded: list[list[str]] = []
    zip_entries: list[str] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert kwargs.get("stdin") is subprocess.DEVNULL
        recorded.append(cmd)
        if "notarytool" in cmd and "submit" in cmd:
            with zipfile.ZipFile(cmd[cmd.index("submit") + 1], "r") as zf:
                zip_entries.extend(sorted(zf.namelist()))
            return subprocess.CompletedProcess(cmd, 0, stdout='{"id": "sub-99", "status": "Invalid"}', stderr="")
        if "notarytool" in cmd and "log" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='{"issues": ["missing timestamp"]}', stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(
        "vacpack.signing.shutil.which", lambda name: f"/usr/bin/{name}" if name in {"codesign", "xcrun"} else None
    )
    monkeypatch.setattr("vacpack.signing.subprocess.run", _fake_run)

    with pytest.raises(VacpackError, match="not an ad-hoc signature"):
        sign_artifact(artifact, TargetSpec.resolve("macos-arm64"), SignConfig(mode="adhoc", notarize=True))

    with pytest.raises(VacpackError, match=r"Invalid.*sub-99.*missing timestamp"):
        ArtifactSigner.sign(
            artifact,
            TargetSpec.resolve("macos-arm64"),
            SignConfig(
                mode="sign",
                identity="Developer ID Application: Example",
                notarize=True,
                notary_profile="acme",
                notary_keychain=keychain,
            ),
            extra_notarize_paths=[(inner, "python/bin/python3")],
        )
    assert zip_entries == ["demo", "inner/python/bin/python3"]
    submit_cmd = next(c for c in recorded if "submit" in c)
    assert "--output-format" in submit_cmd
    assert "json" in submit_cmd
    assert submit_cmd[submit_cmd.index("--keychain") + 1] == str(keychain)
    log_cmd = next(c for c in recorded if "log" in c)
    assert "sub-99" in log_cmd
    assert str(keychain) in log_cmd


def test_sign_staged_macho_entitlements_order_adhoc_and_readonly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staging = tmp_path / "stage"
    exe = staging / "python" / "bin" / "python3"
    dylib = staging / "python" / "lib" / "deep" / "ext.so"
    exe.parent.mkdir(parents=True)
    dylib.parent.mkdir(parents=True)
    exe.write_bytes(struct.pack("<IIIIIIII", 0xFEEDFACF, 0x0100000C, 0, 2, 0, 0, 0, 0))
    dylib.write_bytes(struct.pack("<IIIIIIII", 0xFEEDFACF, 0x0100000C, 0, 6, 0, 0, 0, 0))
    if sys.platform != "win32":
        exe.chmod(0o555)
    ent = tmp_path / "ent.plist"
    ent.write_text("<plist/>", encoding="utf-8")

    recorded: list[list[str]] = []
    saw_writable: list[bool] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        target_path = Path(cmd[-1])
        saw_writable.append(bool(stat.S_IMODE(target_path.stat().st_mode) & stat.S_IWUSR))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(
        "vacpack.signing.shutil.which", lambda name: "/usr/bin/codesign" if name == "codesign" else None
    )
    monkeypatch.setattr("vacpack.signing.subprocess.run", _fake_run)

    count = sign_staged_macho_binaries(
        staging,
        SignConfig(mode="sign", identity="Developer ID Application: Example", entitlements=ent, sign_inner_macho=True),
    )
    assert count == 2
    assert [c[-1] for c in recorded] == [str(dylib), str(exe)]
    assert "--entitlements" not in recorded[0]
    assert "--entitlements" in recorded[1]
    assert str(ent) in recorded[1]
    assert all(saw_writable)
    if sys.platform != "win32":
        assert stat.S_IMODE(exe.stat().st_mode) == 0o555
        exe.chmod(0o755)

    recorded.clear()
    adhoc_count = sign_staged_macho_binaries(
        staging, SignConfig(mode="adhoc", identity="Developer ID Application: Example", sign_inner_macho=True)
    )
    assert adhoc_count == 2
    assert len(recorded) == 2
    assert all(c[c.index("--sign") + 1] == "-" and "--options=runtime" not in c for c in recorded)


@pytest.mark.parametrize(
    ("identity", "expected_flag"), [("cert.pfx", "/f"), ("cert.P12", "/f"), ("a" * 40, "/sha1"), ("Example Corp", "/n")]
)
def test_signtool_identity_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, identity: str, expected_flag: str
) -> None:
    artifact = tmp_path / "app.exe"
    artifact.write_bytes(_build_pe64_with_trailer(b"CODE"))
    recorded: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        recorded.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.delenv("VACPACK_SIGN_PASSWORD", raising=False)
    monkeypatch.setattr("vacpack.signing.shutil.which", lambda name: "/bin/signtool" if name == "signtool" else None)
    monkeypatch.setattr("vacpack.signing.subprocess.run", _fake_run)
    sign_artifact(artifact, TargetSpec.resolve("windows-x64"), SignConfig(mode="sign", identity=identity))
    assert expected_flag in recorded[0]
    assert recorded[0][recorded[0].index(expected_flag) + 1] == identity


def test_windows_password_redaction_osslsigncode_sdk_lookup_and_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact = tmp_path / "app.exe"
    artifact.write_bytes(_build_pe64_with_trailer(b"CODE"))
    monkeypatch.setenv("VACPACK_SIGN_PASSWORD", "top-secret-pw")
    monkeypatch.setattr("vacpack.signing.shutil.which", lambda name: "/bin/signtool" if name == "signtool" else None)

    def _fail_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="bad top-secret-pw")

    monkeypatch.setattr("vacpack.signing.subprocess.run", _fail_run)
    with pytest.raises(VacpackError) as exc_info:
        sign_artifact(artifact, TargetSpec.resolve("windows-x64"), SignConfig(mode="sign", identity="cert.pfx"))
    assert "top-secret-pw" not in str(exc_info.value)
    assert "***" in str(exc_info.value)

    seen_pass: list[str] = []
    seen_mode: list[int] = []

    def _fake_ossl(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        pass_path = Path(cmd[cmd.index("-readpass") + 1])
        seen_pass.append(pass_path.read_text(encoding="utf-8"))
        seen_mode.append(stat.S_IMODE(pass_path.stat().st_mode))
        Path(cmd[cmd.index("-out") + 1]).write_bytes(b"signed-pe")
        return subprocess.CompletedProcess(cmd, 0, stdout="Succeeded", stderr="")

    monkeypatch.setattr(
        "vacpack.signing.shutil.which", lambda name: "/bin/osslsigncode" if name == "osslsigncode" else None
    )
    monkeypatch.setattr("vacpack.signing.subprocess.run", _fake_ossl)
    rep = sign_artifact(
        artifact, TargetSpec.resolve("windows-x64"), SignConfig(mode="sign", tool="osslsigncode", identity="cert.pfx")
    )
    assert rep.tool == "osslsigncode"
    assert seen_pass == ["top-secret-pw"]
    if sys.platform != "win32":
        assert seen_mode == [0o600]
    assert artifact.read_bytes() == b"signed-pe"

    custom_cmds: list[list[str]] = []

    def _fake_custom(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        custom_cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="custom-ok", stderr="")

    monkeypatch.setattr("vacpack.signing.subprocess.run", _fake_custom)
    cmd_rep = sign_artifact(
        artifact,
        TargetSpec.resolve("windows-x64"),
        SignConfig(mode="sign", command=("jsign", "--name", "demo", "{file}")),
    )
    assert cmd_rep.tool == "command"
    assert custom_cmds == [["jsign", "--name", "demo", str(artifact)]]

    sdk_root = tmp_path / "pf86"
    old_st = sdk_root / "Windows Kits" / "10" / "bin" / "10.0.19041.0" / "x64" / "signtool.exe"
    new_st = sdk_root / "Windows Kits" / "10" / "bin" / "10.0.26100.0" / "x64" / "signtool.exe"
    old_st.parent.mkdir(parents=True)
    new_st.parent.mkdir(parents=True)
    old_st.write_bytes(b"old")
    new_st.write_bytes(b"new")
    monkeypatch.setattr("vacpack.signing.shutil.which", lambda _name: None)
    monkeypatch.setattr("vacpack.signing.platform.system", lambda: "Windows")
    monkeypatch.setattr("vacpack.signing.platform.machine", lambda: "AMD64")
    monkeypatch.setenv("PROGRAMFILES(X86)", str(sdk_root))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "empty"))
    assert ArtifactSigner.find_signtool() == str(new_st)


def test_sign_staged_pe_skips_signed_and_templates_and_batches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    staging = tmp_path / "stage"
    (staging / "python" / "DLLs").mkdir(parents=True)
    unsigned = _build_pe64_with_trailer(b"CODE")
    for idx in range(52):
        (staging / "python" / "DLLs" / f"mod{idx:02d}.pyd").write_bytes(unsigned)
    (staging / "python" / "already.dll").write_bytes(_build_pe64_with_trailer(b"CODE", cert_blob=b"CERT"))
    tmpl = staging / "python" / "Lib" / "site-packages" / "distlib" / "t64.exe"
    tmpl.parent.mkdir(parents=True)
    tmpl.write_bytes(unsigned)

    batches: list[int] = []
    timeouts: list[object] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        files = [part for part in cmd if part.endswith(".pyd")]
        batches.append(len(files))
        timeouts.append(kwargs.get("timeout"))
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr("vacpack.signing.shutil.which", lambda name: "/bin/signtool" if name == "signtool" else None)
    monkeypatch.setattr("vacpack.signing.subprocess.run", _fake_run)
    count = sign_staged_pe_binaries(staging, SignConfig(mode="sign", identity="Example Corp", sign_inner_pe=True))
    assert count == 52
    assert batches == [50, 2]
    assert timeouts == [750.0, 120.0]


def test_detect_target_and_codesign_verify_details(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mac_arm = tmp_path / "mac"
    mac_arm.write_bytes(_build_minimal_macho64_launcher(0x0100000C))
    win_x64 = tmp_path / "win.exe"
    win_x64.write_bytes(_build_pe64_with_trailer(b"CODE"))
    elf_arm = tmp_path / "linux"
    elf_arm.write_bytes(build_synthetic_elf64_verneed([], e_machine=0xB7))
    assert ArtifactSigner.detect_target(mac_arm).target_triple == "aarch64-apple-darwin"
    assert ArtifactSigner.detect_target(win_x64).target_triple == "x86_64-pc-windows-msvc"
    assert ArtifactSigner.detect_target(elf_arm).target_triple == "aarch64-unknown-linux-gnu"

    dvv_text = "Identifier=demo\nSignature=adhoc\nTeamIdentifier=not set\n"

    def _fake_cs(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if "-dvv" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr=dvv_text)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(
        "vacpack.signing.shutil.which", lambda name: "/usr/bin/codesign" if name == "codesign" else None
    )
    monkeypatch.setattr("vacpack.signing.subprocess.run", _fake_cs)
    adhoc_rep = verify_signature(mac_arm, TargetSpec.resolve("macos-arm64"))
    assert adhoc_rep.verified is True
    assert "ad-hoc" in adhoc_rep.details

    dvv_text = "Authority=Developer ID Application: Example Corp (TEAM123)\nTeamIdentifier=TEAM123\n"
    dev_rep = verify_signature(mac_arm, TargetSpec.resolve("macos-arm64"))
    assert dev_rep.verified is True
    assert "Developer ID Application: Example Corp (TEAM123)" in dev_rep.details


def test_signtool_timeout_redacts_password_and_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    artifact = tmp_path / "app.exe"
    artifact.write_bytes(_build_pe64_with_trailer(b"CODE"))
    monkeypatch.setenv("VACPACK_SIGN_PASSWORD", "top-secret-pw")
    monkeypatch.setattr("vacpack.signing.shutil.which", lambda name: "/bin/signtool" if name == "signtool" else None)

    def _timeout(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd, timeout=float(kwargs.get("timeout") or 0))

    monkeypatch.setattr("vacpack.signing.subprocess.run", _timeout)
    with pytest.raises(VacpackError, match="signtool timed out") as exc_info:
        sign_artifact(artifact, TargetSpec.resolve("windows-x64"), SignConfig(mode="sign", identity="cert.pfx"))
    assert "top-secret-pw" not in str(exc_info.value)
    assert exc_info.value.__cause__ is None
    assert exc_info.value.__context__ is None


def test_signing_macho_guards_ditto_and_sdk_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    artifact = tmp_path / "app.exe"
    artifact.write_bytes(_build_pe64_with_trailer(b"CODE"))
    staging = tmp_path / "stage"
    bundled = staging / "python" / "lib" / "python3.13" / "site-packages" / "vacpack" / "_launchers" / "launcher"
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(_build_minimal_macho64_launcher())
    app_bin = staging / "python" / "bin" / "python3"
    app_bin.parent.mkdir(parents=True)
    app_bin.write_bytes(_build_minimal_macho64_launcher())
    assert ArtifactSigner.collect_staged_macho(staging) == [app_bin]
    with pytest.raises(VacpackError, match=r"requires SignConfig\.identity"):
        sign_staged_macho_binaries(staging, SignConfig(mode="sign", sign_inner_macho=True))

    with pytest.raises(VacpackError, match="not an ad-hoc signature"):
        sign_artifact(
            app_bin,
            TargetSpec.resolve("macos-arm64"),
            SignConfig(mode="sign", identity="-", command=("rcodesign", "{file}"), notarize=True, notary_profile="p"),
        )

    ditto_files: list[str] = []

    def _fake_ditto(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd[0].endswith("ditto"):
            src_dir = Path(cmd[3])
            ditto_files.extend(sorted(p.relative_to(src_dir).as_posix() for p in src_dir.rglob("*") if p.is_file()))
            Path(cmd[4]).write_bytes(b"zip")
        return subprocess.CompletedProcess(cmd, 0, stdout='{"id": "s1", "status": "Accepted"}', stderr="")

    inner_named = tmp_path / "Inner"
    inner_named.write_bytes(_build_minimal_macho64_launcher())
    monkeypatch.setattr("vacpack.signing.shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr("vacpack.signing.subprocess.run", _fake_ditto)
    ArtifactSigner.sign(
        inner_named,
        TargetSpec.resolve("macos-arm64"),
        SignConfig(mode="sign", identity="Developer ID Application: Ex", notarize=True, notary_profile="p"),
        extra_notarize_paths=[(app_bin, "python/bin/python3")],
    )
    assert ditto_files == ["Inner", "_inner/python/bin/python3"]

    sdk_root = tmp_path / "pf86"
    sdk_st = sdk_root / "Windows Kits" / "10" / "bin" / "10.0.26100.0" / "x64" / "signtool.exe"
    sdk_st.parent.mkdir(parents=True)
    sdk_st.write_bytes(b"st")
    seen_cmd: list[list[str]] = []

    def _record(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen_cmd.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr("vacpack.signing.shutil.which", lambda _name: None)
    monkeypatch.setattr("vacpack.signing.platform.system", lambda: "Windows")
    monkeypatch.setattr("vacpack.signing.platform.machine", lambda: "AMD64")
    monkeypatch.setenv("PROGRAMFILES(X86)", str(sdk_root))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "empty"))
    monkeypatch.setattr("vacpack.signing.subprocess.run", _record)
    sign_artifact(
        artifact, TargetSpec.resolve("windows-x64"), SignConfig(mode="sign", command=("signtool", "sign", "{file}"))
    )
    assert seen_cmd == [[str(sdk_st), "sign", str(artifact)]]


@pytest.mark.parametrize("bad_rel", ["../escape", "/abs/path", "a/../../escape", ""])
@pytest.mark.parametrize("has_ditto", [True, False])
def test_notarize_rejects_invalid_extra_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_rel: str, *, has_ditto: bool
) -> None:
    app_bin = tmp_path / "app"
    app_bin.write_bytes(_build_minimal_macho64_launcher())
    monkeypatch.setattr(
        "vacpack.signing.shutil.which", lambda name: None if (name == "ditto" and not has_ditto) else f"/usr/bin/{name}"
    )
    monkeypatch.setattr(
        "vacpack.signing.subprocess.run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, stdout='{"status": "Accepted"}', stderr=""),
    )
    with pytest.raises(VacpackError, match="extra_notarize_paths"):
        ArtifactSigner.sign(
            app_bin,
            TargetSpec.resolve("macos-arm64"),
            SignConfig(mode="sign", identity="Developer ID Application: Ex", notarize=True, notary_profile="p"),
            extra_notarize_paths=[(app_bin, bad_rel)],
        )


def test_verify_signature_static_inspect_fat_macho(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("vacpack.signing.shutil.which", lambda _name: None)
    arm_launcher = tmp_path / "arm-l"
    x64_launcher = tmp_path / "x64-l"
    arm_launcher.write_bytes(_build_minimal_macho64_launcher(0x0100000C))
    x64_launcher.write_bytes(_build_minimal_macho64_launcher(0x01000007))
    arm_signed = inject_macho_payload(arm_launcher, b"A", tmp_path / "arm", identifier="demo", adhoc_sign=True)
    x64_signed = inject_macho_payload(x64_launcher, b"X", tmp_path / "x64", identifier="demo", adhoc_sign=True)
    x64_unsigned = inject_macho_payload(x64_launcher, b"X", tmp_path / "x64-u", identifier="demo", adhoc_sign=False)

    fat_signed = create_fat_macho([arm_signed, x64_signed], tmp_path / "fat-signed")
    rep_signed = verify_signature(fat_signed)
    assert rep_signed.target_os == "darwin"
    assert rep_signed.signed is True
    assert rep_signed.verified is False
    assert rep_signed.tool == "static-inspect"

    fat_partial = create_fat_macho([arm_signed, x64_unsigned], tmp_path / "fat-partial")
    rep_partial = verify_signature(fat_partial)
    assert rep_partial.target_os == "darwin"
    assert rep_partial.signed is False
