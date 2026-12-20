"""Runnable offline example: pack a staged directory and verify its VACPCK01 trailer."""

import tempfile
from pathlib import Path

from vacpack import (
    LaunchConfig,
    archive_distribution,
    assemble_onefile,
    verify_onefile_trailer,
)


def main() -> None:
    """Create a staged runtime, assemble a onefile binary, and verify its trailer."""
    with tempfile.TemporaryDirectory(prefix="vacpack-example-") as tmp_str:
        root = Path(tmp_str)
        staging = root / "staging"
        py_bin = staging / "python" / "bin" / "python3"
        py_bin.parent.mkdir(parents=True)
        py_bin.write_text("#!/bin/sh\necho hello from vacpack\n", encoding="utf-8")
        py_bin.chmod(0o755)

        archive_path, archive_sha = archive_distribution(staging, root / "demo.tar.gz", root_name="demo")

        launcher_path = root / "launcher"
        launcher_path.write_bytes(b"\x7fELF-EXAMPLE-LAUNCHER")

        binary_path, binary_sha = assemble_onefile(
            archive_path,
            root / "demo",
            LaunchConfig(app_name="demo", python_module="demo.cli", python_minor="3.13"),
            launcher_path=launcher_path,
            target="x86_64-unknown-linux-gnu",
        )

        info = verify_onefile_trailer(binary_path)
        assert info.sha256 == archive_sha
        print(f"Verified {binary_path.name} ({binary_sha[:12]}...) -> app={info.config.app_name}")


if __name__ == "__main__":
    main()
