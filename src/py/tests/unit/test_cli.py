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
from tests.unit.test_macho import _build_minimal_macho64_launcher
from tests.unit.test_pe import _build_pe64_with_trailer
from vacpack import __metadata__
from vacpack.bundler import assemble_onefile
from vacpack.cli import CliApp, main
from vacpack.config import DownloadResult
from vacpack.exceptions import VacpackError
from vacpack.signing import SignatureReport
from vacpack.targets import TARGET_SPECS, TargetSpec
from vacpack.trailer import LaunchConfig, verify_onefile_trailer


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
        "--python-size",
        "minimal",
    ])
    cfg = CliApp._spec_from_pack_args(args)
    assert cfg.compression == "zstd"
    assert cfg.compression_level == 12
    assert cfg.python.size == "minimal"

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


def test_cli_download_status_and_launchers(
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
    monkeypatch.setenv("VACPACK_LAUNCHER_URL", "https://mirror.example/rel")

    assert main(["download", "--status", "--cache-dir", str(cache_dir)]) == 0
    status = json.loads(capsys.readouterr().out)
    by_name = {item["filename"]: item["status"] for item in status["launchers"]}
    assert len(by_name) == 6
    assert by_name["vacpack-launcher-linux-amd64"] == "bundled"
    assert by_name["vacpack-launcher-darwin-arm64"] == "missing"

    assert main(["download", "--status", "--all"]) == 1
    assert "cannot be combined" in capsys.readouterr().err

    assert main(["download", "--all"]) == 1
    assert "only valid with --launchers" in capsys.readouterr().err

    assert main(["download", "--launchers", "--all", "--target", "linux-x64"]) == 1
    assert "not both" in capsys.readouterr().err

    assert main(["download", "--launchers", "--target", "macos-arm64", "--offline", "--cache-dir", str(cache_dir)]) == 1
    assert "Offline mode is enabled" in capsys.readouterr().err

    assert main(["download", "--launchers", "--target", "macos-arm64", "--cache-dir", str(cache_dir)]) == 0
    fetched = json.loads(capsys.readouterr().out)
    assert [(item["filename"], item["status"]) for item in fetched["launchers"]] == [
        ("vacpack-launcher-darwin-arm64", "cached")
    ]

    assert main(["download", "--launchers", "--all", "--cache-dir", str(cache_dir)]) == 0
    all_fetched = json.loads(capsys.readouterr().out)
    assert len(all_fetched["launchers"]) == 6
    launcher_cache = cache_dir / "launchers" / vacpack.__version__
    assert sorted(p.name for p in launcher_cache.iterdir()) == filenames


def test_cli_new_pack_flags_overrides_download_multi_target_and_sign(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / ".python-version").write_text("3.12.8\n", encoding="utf-8")
    (proj / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["poetry-core"]\nbuild-backend = "poetry.core.masonry.api"\n'
        '[tool.poetry]\nname = "demo"\n'
        '[tool.poetry.scripts]\ndemo = { callable = "demo.cli:main" }\n',
        encoding="utf-8",
    )
    zero_args = CliApp.build_parser().parse_args(["pack", "--project", str(proj)])
    zero_cfg = CliApp._spec_from_pack_args(zero_args)
    assert zero_cfg.name == "demo"
    assert zero_cfg.entry_point == "demo.cli:main"
    assert zero_cfg.python.version == "3.12"

    (proj / "pyproject.toml").write_text(
        '[project]\nname = "demo"\n'
        '[tool.vacpack]\nmodule = "demo"\nextras = ["pg"]\n'
        '[tool.vacpack.targets.macos-arm64]\nextras = ["redis"]\n'
        '[tool.vacpack.targets.macos-arm64.sign]\nmode = "sign"\nidentity = "DevID"\nnotarize = true\n',
        encoding="utf-8",
    )
    pack_args = CliApp.build_parser().parse_args([
        "pack",
        "--config",
        str(proj),
        "--extra",
        "sqlite",
        "--group",
        "ops",
        "--lockfile",
        str(tmp_path / "pylock.toml"),
        "--cache-dir",
        str(tmp_path / "cache"),
        "--index-url",
        "https://idx.example/simple",
        "--extra-index-url",
        "https://extra.example/simple",
        "--min-macos",
        "15.0",
        "--installer",
        "pip",
        "--builder",
        "build",
        "--sign-mode",
        "adhoc",
    ])
    cfg = CliApp._spec_from_pack_args(pack_args)
    mac = TargetSpec.resolve("macos-arm64")
    assert cfg.effective_extras(mac) == ("sqlite",)
    assert cfg.groups == ("ops",)
    assert cfg.min_macos_version == (15, 0)
    assert cfg.installer == "pip"
    assert cfg.builder == "build"
    assert cfg.index_url == "https://idx.example/simple"
    assert cfg.extra_index_urls == ("https://extra.example/simple",)
    assert cfg.effective_sign(mac).mode == "adhoc"
    assert cfg.effective_sign(mac).notarize is False

    seen_targets: list[str] = []

    def _fake_download(self: object, *, include_python: bool = False) -> DownloadResult:
        _ = include_python
        spec = self._config
        target = TargetSpec.resolve(spec.target)
        seen_targets.append(target.target_triple)
        return DownloadResult(spec.name, target, tmp_path / "cache", None, None, (), None, "uv", None, ())

    monkeypatch.setattr("vacpack.cli.Packer.download", _fake_download)
    assert (
        main([
            "download",
            "--project",
            str(proj),
            "--target",
            "linux-x64",
            "--target",
            "windows-x64",
            "--cache-dir",
            str(tmp_path / "cache"),
        ])
        == 0
    )
    assert seen_targets == ["x86_64-unknown-linux-gnu", "x86_64-pc-windows-msvc"]
    out = capsys.readouterr().out
    assert "Downloaded demo (x86_64-unknown-linux-gnu)" in out
    assert "Downloaded demo (x86_64-pc-windows-msvc)" in out

    exe = tmp_path / "app.exe"
    exe.write_bytes(_build_pe64_with_trailer(b"CODE"))
    sidecar = tmp_path / "app.exe.sha256"
    sidecar.write_text("0" * 64 + "  app.exe\n", encoding="utf-8")
    seen_sign: dict[str, object] = {}

    def _fake_sign(path: Path, target: TargetSpec, sign_cfg: object) -> SignatureReport:
        seen_sign["target"] = target.target_triple
        seen_sign["command"] = sign_cfg.command
        path.write_bytes(path.read_bytes() + b"SIGNED")
        return SignatureReport(
            target_os="windows", signed=True, tool="command", details="ok", signature_path=None, verified=False
        )

    monkeypatch.setattr("vacpack.cli.ArtifactSigner.sign", _fake_sign)
    assert main(["sign", str(exe), "--sign-command", "jsign --name app {file}"]) == 0
    capsys.readouterr()
    assert seen_sign["target"] == "x86_64-pc-windows-msvc"
    assert seen_sign["command"] == ("jsign", "--name", "app", "{file}")
    expected_sha = hashlib.sha256(exe.read_bytes()).hexdigest()
    assert sidecar.read_text(encoding="utf-8") == f"{expected_sha}  app.exe\n"


def test_cli_python_build_keeps_cwd_project_unless_name_given(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text(
        '[build-system]\nrequires = []\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "demo"\n[project.scripts]\ndemo = "demo:main"\n',
        encoding="utf-8",
    )
    py_tar = tmp_path / "py.tar.gz"
    py_tar.write_bytes(b"fake")
    monkeypatch.chdir(proj)
    parser = CliApp.build_parser()

    auto_spec = CliApp._spec_from_pack_args(parser.parse_args(["pack", "--python-build", str(py_tar)]))
    assert auto_spec.name == "demo"
    assert auto_spec.project == proj.resolve()

    bare_spec = CliApp._spec_from_pack_args(
        parser.parse_args(["pack", "--name", "bare", "--module", "http.server", "--python-build", str(py_tar)])
    )
    assert bare_spec.name == "bare"
    assert bare_spec.project is None

    alt_spec = CliApp._spec_from_pack_args(
        parser.parse_args(["pack", "--module", "demo.alt", "--python-build", str(py_tar)])
    )
    assert alt_spec.name == "demo"
    assert alt_spec.module == "demo.alt"
    assert alt_spec.project == proj.resolve()

    lock_spec = CliApp._spec_from_pack_args(parser.parse_args(["pack", "--lockfile", "pylock.prod.toml"]))
    assert lock_spec.name == "demo"
    assert lock_spec.project == proj.resolve()


def test_cli_download_overrides_bundle_clear_and_sign_command_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text(
        '[build-system]\nrequires = []\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "demo"\n'
        '[tool.vacpack]\nlockfile = "pylock.prod.toml"\nrequire_hashes = true\n'
        '[tool.vacpack.python]\ncache_dir = "old-py-cache"\n'
        '[tool.vacpack.targets.macos-arm64]\nmin_macos_version = "15.0"\n',
        encoding="utf-8",
    )
    parser = CliApp.build_parser()
    dl_spec = CliApp._spec_from_pack_args(
        parser.parse_args([
            "download",
            "--config",
            str(proj),
            "--cache-dir",
            str(tmp_path / "c"),
            "--min-macos",
            "14.0",
        ]),
        for_download=True,
    )
    assert dl_spec.name == "demo"
    assert dl_spec.module == "download"
    assert dl_spec.project == proj.resolve()
    assert dl_spec.python.cache_dir is None
    assert dl_spec.effective_min_macos(TargetSpec.resolve("macos-arm64")) == (14, 0)

    (proj / "pyproject.toml").write_text(
        (proj / "pyproject.toml")
        .read_text(encoding="utf-8")
        .replace("[tool.vacpack]\n", '[tool.vacpack]\nmodule = "demo"\npackages = ["extra"]\n'),
        encoding="utf-8",
    )
    bundle_spec = CliApp._spec_from_pack_args(
        parser.parse_args(["pack", "--config", str(proj), "--bundle-dir", str(tmp_path)])
    )
    assert bundle_spec.project is None
    assert bundle_spec.packages == ()
    assert bundle_spec.lockfile is None
    assert bundle_spec.require_hashes is False

    seen_include: list[bool] = []

    def _fake_dl(self: object, *, include_python: bool = False) -> DownloadResult:
        seen_include.append(include_python)
        target = TargetSpec.resolve(self._config.target)
        return DownloadResult(self._config.name, target, tmp_path / "c", None, None, (), None, None, None, ())

    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)
    monkeypatch.setattr("vacpack.cli.Packer.download", _fake_dl)
    assert main(["download", "--python", "3.12", "--target", "windows-x64"]) == 0
    assert seen_include == [True]
    capsys.readouterr()

    exe = tmp_path / "app.exe"
    exe.write_bytes(_build_pe64_with_trailer(b"CODE"))
    assert main(["sign", str(exe), "--sign-command", "   "]) == 1
    assert "must not be empty" in capsys.readouterr().err
    assert main(["sign", str(exe), "--sign-command", '"unterminated {file}']) == 1
    assert "Invalid --sign-command" in capsys.readouterr().err


def test_cli_download_plain_config_and_named_lockfile_ignores_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text('[project]\nname = "plain"\nversion = "0.1.0"\n', encoding="utf-8")
    parser = CliApp.build_parser()
    cfg_spec = CliApp._spec_from_pack_args(
        parser.parse_args(["download", "--config", str(proj / "pyproject.toml")]), for_download=True
    )
    assert cfg_spec.name == "plain"
    assert cfg_spec.module == "download"

    other_lock = tmp_path / "other" / "pylock.toml"
    other_lock.parent.mkdir()
    other_lock.write_text('lock-version = "1.0"\n', encoding="utf-8")
    monkeypatch.chdir(proj)
    bare_spec = CliApp._spec_from_pack_args(
        parser.parse_args(["download", "--name", "bare", "--lockfile", str(other_lock)]), for_download=True
    )
    assert bare_spec.name == "bare"
    assert bare_spec.project is None
    assert bare_spec.lockfile == other_lock


def test_cli_combine_verify_arch_verify_only_and_universal_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    arm_l = tmp_path / "arm-l"
    x64_l = tmp_path / "x64-l"
    arm_l.write_bytes(_build_minimal_macho64_launcher(0x0100000C))
    x64_l.write_bytes(_build_minimal_macho64_launcher(0x01000007))
    arm_p = tmp_path / "arm.tar.gz"
    x64_p = tmp_path / "x64.tar.gz"
    arm_p.write_bytes(b"arm-bytes")
    x64_p.write_bytes(b"x64-bytes")
    arm_bin, _ = assemble_onefile(
        arm_p,
        tmp_path / "arm",
        LaunchConfig(app_name="demo", python_module="demo.arm"),
        launcher_path=arm_l,
        target="macos-arm64",
    )
    x64_bin, _ = assemble_onefile(
        x64_p,
        tmp_path / "x64",
        LaunchConfig(app_name="demo", python_module="demo.x64"),
        launcher_path=x64_l,
        target="macos-x64",
    )
    univ = tmp_path / "demo-univ"
    assert main(["combine", str(arm_bin), str(x64_bin), "-o", str(univ)]) == 0
    assert "Combined 2 inputs" in capsys.readouterr().out

    assert main(["verify", "--json", str(univ)]) == 0
    verified = json.loads(capsys.readouterr().out)
    assert set(verified["slices"]) == {"aarch64", "x86_64"}

    assert main(["verify", "--json", "--arch", "arm64", str(univ)]) == 0
    arm_only = json.loads(capsys.readouterr().out)
    assert "slices" not in arm_only
    assert arm_only["config"]["python_module"] == "demo.arm"

    staging = tmp_path / "stage"
    (staging / "python" / "bin").mkdir(parents=True)
    (staging / "python" / "bin" / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    assert (
        main([
            "pack",
            "--name",
            "demo",
            "--module",
            "demo",
            "--target",
            "linux-x64",
            "--bundle-dir",
            str(staging),
            "--verify-only",
        ])
        == 0
    )
    assert "Verified demo (x86_64-unknown-linux-gnu)" in capsys.readouterr().out

    seen_targets: list[object] = []

    def _fake_dl(self: object, *, include_python: bool = False) -> DownloadResult:
        _ = include_python
        seen_targets.append(self._config.target)
        return DownloadResult(
            self._config.name,
            TargetSpec.resolve(self._config.target),
            tmp_path / "c",
            None,
            None,
            (),
            None,
            None,
            None,
            (),
        )

    monkeypatch.setattr("vacpack.cli.Packer.download", _fake_dl)
    assert main(["download", "--target", "macos-universal", "--target", "macos-arm64"]) == 0
    assert seen_targets == ["aarch64-apple-darwin", "x86_64-apple-darwin"]
