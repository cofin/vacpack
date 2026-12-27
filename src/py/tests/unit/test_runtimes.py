"""Unit tests for opt-in bun/node/custom companion runtime staging."""

import hashlib
import re
import zipfile
from pathlib import Path

import pytest

from vacpack.config import RuntimeConfig
from vacpack.exceptions import VacpackError
from vacpack.runtimes import (
    NODE_DEFAULT_VERSION,
    SUPPORTED_JS_RUNTIMES,
    RuntimeStager,
    resolve_runtime_pin,
    stage_companion_runtimes,
)
from vacpack.targets import TARGET_SPECS, TargetSpec


@pytest.mark.parametrize("target", list(TARGET_SPECS.values()), ids=list(TARGET_SPECS.keys()))
def test_resolve_runtime_pin_covers_bun_and_node(target: TargetSpec) -> None:
    assert SUPPORTED_JS_RUNTIMES == ("bun", "node")
    bun_pin = resolve_runtime_pin("bun", target)
    assert len(bun_pin.sha256) == 64
    assert "oven-sh/bun" in bun_pin.url

    assert re.fullmatch(r"26\.\d+\.\d+", NODE_DEFAULT_VERSION)
    assert tuple(int(part) for part in NODE_DEFAULT_VERSION.split(".")) >= (26, 15, 1)
    if target.target_triple == "aarch64-unknown-linux-musl":
        with pytest.raises(VacpackError, match=r"--runtime-path.*\[\[tool\.vacpack\.runtimes\]\]"):
            resolve_runtime_pin("node", target)
    else:
        node_pin = resolve_runtime_pin("node", target)
        assert len(node_pin.sha256) == 64
        assert f"nodejs.org/dist/v{NODE_DEFAULT_VERSION}/" in node_pin.url


def test_resolve_runtime_pin_rejects_deno_and_unpinned_custom_version() -> None:
    with pytest.raises(VacpackError, match="Deno is not a built-in"):
        resolve_runtime_pin("deno", TargetSpec.resolve("linux-x64"))

    with pytest.raises(VacpackError, match="requires an explicit sha256"):
        resolve_runtime_pin("bun", TargetSpec.resolve("linux-x64"), version="9.9.9")


def test_stage_companion_runtimes_from_local_archive_and_binary(tmp_path: Path) -> None:
    linux_target = TargetSpec.resolve("linux-x64")
    bun_zip = tmp_path / "bun-linux-x64.zip"
    with zipfile.ZipFile(bun_zip, "w") as zf:
        zf.writestr("bun-linux-x64/bun", b"#!/bin/sh\necho bun\n")

    custom_bin = tmp_path / "mytool"
    custom_bin.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")

    staging = tmp_path / "staging"
    prepends = stage_companion_runtimes(
        [RuntimeConfig(name="bun", path=bun_zip), RuntimeConfig(name="mytool", path=custom_bin)], linux_target, staging
    )
    assert prepends == ["runtimes/bun", "runtimes/mytool/bin"]
    assert (staging / "runtimes" / "bun" / "bun").is_file()
    assert (staging / "runtimes" / "mytool" / "bin" / "mytool").is_file()

    with pytest.raises(VacpackError, match="Invalid companion runtime name"):
        stage_companion_runtimes([RuntimeConfig(name="../escape", path=custom_bin)], linux_target, staging)

    with pytest.raises(VacpackError, match="escapes runtime root"):
        stage_companion_runtimes(
            [RuntimeConfig(name="bun", path=bun_zip, executable="../../etc/passwd")], linux_target, staging
        )

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (extract_dir / "link").symlink_to(outside)
    assert RuntimeStager._unwrap_single_root(extract_dir) == extract_dir


def test_download_all_uses_cache_dir_and_verifies_local_and_file_url(tmp_path: Path) -> None:
    target = TargetSpec.resolve("linux-x64")
    local_bin = tmp_path / "mytool"
    local_bin.write_bytes(b"tool-bytes")
    local_sha = hashlib.sha256(b"tool-bytes").hexdigest()

    mirror = tmp_path / "mirror"
    mirror.mkdir()
    remote_zip = mirror / "bun-custom.zip"
    remote_zip.write_bytes(b"zip-bytes")
    remote_sha = hashlib.sha256(b"zip-bytes").hexdigest()

    cache_dir = tmp_path / "rt-cache"
    paths = RuntimeStager.download_all(
        [
            RuntimeConfig(name="mytool", path=local_bin, sha256=local_sha),
            RuntimeConfig(name="bun", url=remote_zip.as_uri(), sha256=remote_sha),
        ],
        target,
        cache_dir=cache_dir,
    )
    assert paths == [local_bin.resolve(), (cache_dir / "bun-custom.zip").resolve()]
    assert (cache_dir / "bun-custom.zip").read_bytes() == b"zip-bytes"

    offline_paths = RuntimeStager.download_all(
        [RuntimeConfig(name="bun", url=remote_zip.as_uri(), sha256=remote_sha)],
        target,
        cache_dir=cache_dir,
        offline=True,
    )
    assert offline_paths == [(cache_dir / "bun-custom.zip").resolve()]
