"""Runnable offline example: pack a staged directory via PackConfig/pack() and verify its trailer."""

import tempfile
from pathlib import Path

from vacpack import PackConfig, pack, verify_onefile_trailer


def main() -> None:
    """Create a staged runtime, assemble a onefile binary via PackConfig, and verify its trailer."""
    with tempfile.TemporaryDirectory(prefix="vacpack-example-") as tmp_str:
        root = Path(tmp_str)
        staging = root / "staging"
        py_bin = staging / "python" / "bin" / "python3"
        py_bin.parent.mkdir(parents=True)
        py_bin.write_text("#!/bin/sh\necho hello from vacpack\n", encoding="utf-8")
        py_bin.chmod(0o755)

        launcher_path = root / "launcher"
        launcher_path.write_bytes(b"\x7fELF-EXAMPLE-LAUNCHER")

        config = PackConfig(
            app_name="demo",
            module="demo.cli",
            target="linux-x64",
            staging_dir=staging,
            launcher_path=launcher_path,
            archive_output=root / "demo.tar.gz",
            onefile_output=root / "demo",
            discover_plugins=False,
        )
        result = pack(config)
        assert result.onefile_path is not None
        assert result.archive_sha256 is not None

        info = verify_onefile_trailer(result.onefile_path)
        assert info.sha256 == result.archive_sha256
        print(f"Verified {result.onefile_path.name} ({(result.onefile_sha256 or '')[:12]}...) -> app={info.config.app_name}")


if __name__ == "__main__":
    main()
