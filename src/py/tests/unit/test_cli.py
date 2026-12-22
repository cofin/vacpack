"""Unit tests for the vacpack CLI, module entrypoint, metadata, and clean-break exceptions."""

import hashlib
import importlib.resources
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

import vacpack
from vacpack import __metadata__
from vacpack.cli import CliApp, main
from vacpack.exceptions import VacpackError
from vacpack.signing import SignatureReport
from vacpack.targets import TARGET_SPECS
from vacpack.trailer import verify_onefile_trailer


def test_metadata_and_py_typed_exports() -> None:
    assert __metadata__.__project__ == "vacpack"
    assert __metadata__.__version__ == vacpack.__version__
    assert vacpack.__project__ == "vacpack"
    assert "__project__" in vacpack.__all__
    assert "__version__" in vacpack.__all__
    assert importlib.resources.files("vacpack").joinpath("py.typed").is_file()


def test_python_m_vacpack_help() -> None:
    result = subprocess.run([sys.executable, "-m", "vacpack", "--help"], check=False, capture_output=True, text=True)
    assert result.returncode == 0
    assert "Build standalone Python executables and relocatable archives" in result.stdout
    assert "build-stub" not in result.stdout


def test_cli_pack_verify_and_extract_roundtrip(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    stub = tmp_path / "stub"
    stub.write_bytes(b"\x7fELF-FAKE-STUB")
    archive_out = tmp_path / "dist" / "demo.tar.gz"
    binary_out = tmp_path / "dist" / "demo"

    rc = main([
        "pack",
        "--bundle-dir",
        str(staging),
        "--name",
        "demo",
        "--module",
        "demo.cli",
        "--target",
        "x86_64-unknown-linux-gnu",
        "--custom-launcher",
        str(stub),
        "--archive",
        str(archive_out),
        "--output",
        str(binary_out),
    ])
    assert rc == 0
    assert "Packed demo ->" in capsys.readouterr().out
    assert archive_out.is_file()
    assert binary_out.is_file()

    assert main(["verify", str(binary_out)]) == 0
    verify_payload = json.loads(capsys.readouterr().out)
    assert verify_payload["config"]["app_name"] == "demo"
    assert verify_payload["config"]["python_module"] == "demo.cli"

    extracted = tmp_path / "extracted.tar.gz"
    assert main(["verify", str(binary_out), "--extract-archive", str(extracted)]) == 0
    capsys.readouterr()
    assert extracted.read_bytes() == archive_out.read_bytes()


def test_cli_runtime_status_and_prune(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cache_dir = tmp_path / "cache"
    stale_hash = "c" * 64
    (cache_dir / stale_hash).mkdir(parents=True)
    (cache_dir / stale_hash / "data.txt").write_text("stale", encoding="utf-8")
    monkeypatch.setenv("DEMO_RUNTIME_HOME", str(cache_dir))

    assert main(["runtime", "status", "--name", "demo"]) == 0
    status_data = json.loads(capsys.readouterr().out)
    assert status_data["runtime_base"] == str(cache_dir.resolve())
    assert len(status_data["cache_entries"]) == 1

    assert main(["runtime", "prune", "--name", "demo", "--dry-run"]) == 0
    prune_data = json.loads(capsys.readouterr().out)
    assert prune_data["dry_run"] is True
    assert len(prune_data["pruned_paths"]) == 1
    assert (cache_dir / stale_hash).exists()


def test_cli_invalid_verify_and_missing_launcher_return_exit_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    rc_pack = main([
        "pack",
        "--bundle-dir",
        str(staging),
        "--name",
        "demo",
        "--module",
        "demo.cli",
        "--target",
        "x86_64-unknown-linux-gnu",
        "--custom-launcher",
        str(tmp_path / "missing-launcher"),
        "--archive",
        str(tmp_path / "demo.tar.gz"),
        "--output",
        str(tmp_path / "demo"),
    ])
    assert rc_pack == 1
    assert "vacpack error:" in capsys.readouterr().err

    rc_verify = main(["verify", str(tmp_path / "missing-binary")])
    assert rc_verify == 1
    assert "vacpack error:" in capsys.readouterr().err


def test_cli_pack_from_pyproject_config_and_local_python_dist(tmp_path: Path) -> None:
    py_dist = tmp_path / "py-dist"
    (py_dist / "bin").mkdir(parents=True)
    (py_dist / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    launcher = tmp_path / "launcher"
    launcher.write_bytes(b"\x7fELF" + b"\x00" * 64)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "cfg-demo"\n'
        '[tool.vacpack]\nentry_point = "cfg_demo.cli:main"\ntarget = "linux-x64"\n'
        'custom_launcher = "launcher"\ndiscover_plugins = false\n'
        '[tool.vacpack.python]\npath = "py-dist"\n',
        encoding="utf-8",
    )
    onefile_out = tmp_path / "dist" / "cfg-demo"
    rc = main(["pack", "--config", str(tmp_path), "--output", str(onefile_out)])
    assert rc == 0
    assert onefile_out.is_file()
    info = verify_onefile_trailer(onefile_out)
    assert info.config.app_name == "cfg-demo"
    assert info.config.entry_point == "cfg_demo.cli:main"


def test_cli_infers_name_and_entry_point_for_local_projects_and_packages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pkg_args = CliApp.build_parser().parse_args([
        "pack",
        "--package",
        "pyfiglet>=1.0",
        "--output",
        str(tmp_path / "pf"),
    ])
    pkg_cfg = CliApp._spec_from_pack_args(pkg_args)
    assert pkg_cfg.name == "pyfiglet"
    assert pkg_cfg.module == "pyfiglet"
    assert pkg_cfg.packages == ("pyfiglet>=1.0",)

    proj_dir = tmp_path / "myproj"
    proj_dir.mkdir()
    (proj_dir / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "cool-app"\n'
        '[project.scripts]\ncool-app = "cool_app.cli:main"\n'
        '[tool.vacpack.assets]\nmounts = { "dist" = "static" }\n',
        encoding="utf-8",
    )
    proj_args = CliApp.build_parser().parse_args(["pack", "--project", str(proj_dir)])
    proj_cfg = CliApp._spec_from_pack_args(proj_args)
    assert proj_cfg.name == "cool-app"
    assert proj_cfg.entry_point == "cool_app.cli:main"
    assert proj_cfg.assets is not None

    monkeypatch.chdir(proj_dir)
    zero_args = CliApp.build_parser().parse_args(["pack"])
    zero_cfg = CliApp._spec_from_pack_args(zero_args)
    assert zero_cfg.name == "cool-app"
    assert zero_cfg.entry_point == "cool_app.cli:main"
    assert zero_cfg.project == proj_dir.resolve()

    override_args = CliApp.build_parser().parse_args(["pack", "--module", "cool_app.alt"])
    override_cfg = CliApp._spec_from_pack_args(override_args)
    assert override_cfg.module == "cool_app.alt"
    assert override_cfg.entry_point == ""

    bundle_dir = tmp_path / "prebuilt"
    bundle_dir.mkdir()
    bundle_args = CliApp.build_parser().parse_args(["pack", "--config", str(proj_dir), "--bundle-dir", str(bundle_dir)])
    bundle_cfg = CliApp._spec_from_pack_args(bundle_args)
    assert bundle_cfg.bundle_dir == bundle_dir
    assert bundle_cfg.project is None


def test_cli_malformed_pyproject_and_verify_key_forwarding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bad_proj = tmp_path / "bad"
    bad_proj.mkdir()
    (bad_proj / "pyproject.toml").write_text("[project\nbroken = true\n", encoding="utf-8")
    assert main(["pack", "--project", str(bad_proj)]) == 1
    assert "Failed to parse TOML" in capsys.readouterr().err

    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    stub = tmp_path / "stub"
    stub.write_bytes(b"\x7fELF-FAKE-STUB")
    binary_out = tmp_path / "demo"
    assert (
        main([
            "pack",
            "--bundle-dir",
            str(staging),
            "--name",
            "demo",
            "--module",
            "demo",
            "--target",
            "linux-x64",
            "--custom-launcher",
            str(stub),
            "--output",
            str(binary_out),
        ])
        == 0
    )
    capsys.readouterr()

    assert main(["verify", "--key", "cosign.pub", str(binary_out)]) == 1
    assert "require --check-signature" in capsys.readouterr().err

    binary_out.with_name("demo.sig").write_text("unverified-sig", encoding="utf-8")
    assert main(["verify", "--check-signature", "--json", str(binary_out)]) == 1
    unverified_payload = json.loads(capsys.readouterr().out)
    assert unverified_payload["signature"]["signed"] is True
    assert unverified_payload["signature"]["verified"] is False
    assert unverified_payload["signature"]["tool"] == "static-inspect"

    seen_kwargs: dict[str, object] = {}

    def _fake_verify(path: Path, **kwargs: object) -> SignatureReport:
        seen_kwargs.update(kwargs)
        return SignatureReport(
            target_os="linux",
            signed=True,
            tool="cosign",
            details="Valid.",
            signature_path=path.with_name("demo.sig"),
            verified=True,
        )

    monkeypatch.setattr("vacpack.cli.ArtifactSigner.verify", _fake_verify)
    assert main(["verify", "--check-signature", "--key", "cosign.pub", "--json", str(binary_out)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert seen_kwargs["key"] == "cosign.pub"
    assert payload["signature"]["verified"] is True


def test_cli_tty_formatting_warnings_no_color_and_json_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    staging = tmp_path / "staging"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    stub = tmp_path / "stub"
    stub.write_bytes(b"\x7fELF-FAKE-STUB")
    binary_out = tmp_path / "dist" / "tty-demo"

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    assert CliApp._display_path(binary_out) == "./dist/tty-demo"
    assert CliApp._display_path(tmp_path) == "."
    assert CliApp._display_path(None) == ""

    rc = main([
        "pack",
        "--bundle-dir",
        str(staging),
        "--name",
        "tty-demo",
        "--entry-point",
        "tty_demo.cli:main",
        "--target",
        "x86_64-unknown-linux-gnu",
        "--custom-launcher",
        str(stub),
        "--skip-compat-check",
        "--output",
        str(binary_out),
    ])
    assert rc == 0
    captured = capsys.readouterr()
    assert "Sealed tty-demo" in captured.out
    assert "./dist/tty-demo" in captured.out
    assert "x86_64-unknown-linux-gnu" in captured.out
    assert "Compatibility checks were skipped" in captured.err

    assert main(["verify", "--check-signature", str(binary_out)]) == 1
    tty_verify_out = capsys.readouterr().out
    assert "Verified ./dist/tty-demo" in tty_verify_out
    assert "tty_demo.cli:main" in tty_verify_out
    assert "✗ none" in tty_verify_out

    assert main(["verify", "--json", "--check-signature", str(binary_out)]) == 1
    json_payload = json.loads(capsys.readouterr().out)
    assert json_payload["config"]["app_name"] == "tty-demo"
    assert json_payload["config"]["entry_point"] == "tty_demo.cli:main"
    assert json_payload["signature"]["signed"] is False
    assert json_payload["signature"]["verified"] is False

    monkeypatch.setenv("NO_COLOR", "1")
    assert main(["verify", str(binary_out)]) == 0
    no_color_payload = json.loads(capsys.readouterr().out)
    assert no_color_payload["config"]["app_name"] == "tty-demo"


def test_cli_pack_compression_and_prune_flags(tmp_path: Path) -> None:
    args = CliApp.build_parser().parse_args([
        "pack",
        "--name",
        "demo",
        "--module",
        "demo",
        "--compression",
        "zstd",
        "--compression-level",
        "12",
        "--prune-python",
        "minimal",
    ])
    cfg = CliApp._spec_from_pack_args(args)
    assert cfg.compression == "zstd"
    assert cfg.compression_level == 12
    assert cfg.python.prune == "minimal"

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text(
        '[project]\nname = "demo"\n[tool.vacpack]\nmodule = "demo"\n', encoding="utf-8"
    )
    inferred_args = CliApp.build_parser().parse_args([
        "pack",
        "--config",
        str(proj),
        "--archive",
        str(tmp_path / "demo.tar.zst"),
    ])
    assert CliApp._spec_from_pack_args(inferred_args).compression == "zstd"

    (proj / "pyproject.toml").write_text(
        '[project]\nname = "demo"\n[tool.vacpack]\nmodule = "demo"\narchive = "dist/demo.tar.zst"\n', encoding="utf-8"
    )
    gz_override_args = CliApp.build_parser().parse_args([
        "pack",
        "--config",
        str(proj),
        "--archive",
        str(tmp_path / "demo.tar.gz"),
    ])
    assert CliApp._spec_from_pack_args(gz_override_args).compression == "gzip"

    (proj / "pyproject.toml").write_text(
        '[project]\nname = "demo"\n[tool.vacpack]\nmodule = "demo"\ncompression = "gzip"\n', encoding="utf-8"
    )
    with pytest.raises(VacpackError, match="conflicts with compression"):
        CliApp._spec_from_pack_args(inferred_args)


def test_cli_launcher_status_and_fetch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    launchers_dir = tmp_path / "launchers"
    launchers_dir.mkdir()
    cache_dir = tmp_path / "cache"
    filenames = sorted({spec.launcher_filename for spec in TARGET_SPECS.values()})
    payloads = {name: f"stub-{name}".encode() for name in filenames}
    manifest = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in payloads.items())
    (launchers_dir / "SHA256SUMS").write_text(manifest, encoding="utf-8")
    (launchers_dir / "vacpack-launcher-linux-amd64").write_bytes(payloads["vacpack-launcher-linux-amd64"])

    class _FakeOpener:
        def open(self, req: object, timeout: float = 0) -> io.BytesIO:
            _ = timeout
            url = req.full_url if hasattr(req, "full_url") else str(req)
            return io.BytesIO(payloads[url.rsplit("/", 1)[-1]])

    monkeypatch.setattr("vacpack.bundler._LAUNCHER_DIR", launchers_dir)
    monkeypatch.setattr("vacpack._download.urllib.request.build_opener", _FakeOpener)
    monkeypatch.setenv("VACPACK_LAUNCHER_BASE_URL", "https://mirror.example/rel")

    assert main(["launcher", "status", "--cache-dir", str(cache_dir)]) == 0
    status = json.loads(capsys.readouterr().out)
    by_name = {item["filename"]: item["status"] for item in status["launchers"]}
    assert len(by_name) == 6
    assert by_name["vacpack-launcher-linux-amd64"] == "bundled"
    assert by_name["vacpack-launcher-darwin-arm64"] == "missing"

    assert main(["launcher", "status", "--all"]) == 1
    assert "only valid with" in capsys.readouterr().err

    assert main(["launcher", "fetch", "--all", "--target", "linux-x64"]) == 1
    assert "not both" in capsys.readouterr().err

    assert main(["launcher", "fetch", "--target", "darwin-arm64", "--offline", "--cache-dir", str(cache_dir)]) == 1
    assert "Offline mode is enabled" in capsys.readouterr().err

    assert main(["launcher", "fetch", "--target", "darwin-arm64", "--cache-dir", str(cache_dir)]) == 0
    fetched = json.loads(capsys.readouterr().out)
    assert [(item["filename"], item["status"]) for item in fetched["launchers"]] == [
        ("vacpack-launcher-darwin-arm64", "cached")
    ]

    assert main(["launcher", "fetch", "--all", "--cache-dir", str(cache_dir)]) == 0
    all_fetched = json.loads(capsys.readouterr().out)
    assert len(all_fetched["launchers"]) == 6
    assert all(item["status"] in {"bundled", "cached"} for item in all_fetched["launchers"])
