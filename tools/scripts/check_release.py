"""Build vacpack wheel/sdist into a temporary directory and smoke-test offline installation."""

import argparse
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Optional

from tools.scripts.verify_wheels import verify_wheel

__all__ = ("main",)

_SMOKE_IMPORT_CODE = (
    "import importlib.resources, sys, vacpack, vacpack.__metadata__ as m; "
    "import vacpack.assets, vacpack.bundler, vacpack.cli, vacpack.compat, vacpack.config, "
    "vacpack.distro, vacpack.elf, vacpack.exceptions, vacpack.macho, vacpack.packer, "
    "vacpack.pe, vacpack.plugins, vacpack.runtime_cache, vacpack.runtimes, vacpack.signing, "
    "vacpack.targets, vacpack.trailer; "
    "assert m.__project__ == 'vacpack'; "
    "assert m.__version__ == vacpack.__version__; "
    "assert 'hatchling' not in sys.modules; "
    "assert importlib.resources.files('vacpack').joinpath('py.typed').is_file()"
)


def _run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(f"Command failed ({result.returncode}): {' '.join(cmd)}\n")
        if result.stdout:
            sys.stderr.write(result.stdout)
        if result.stderr:
            sys.stderr.write(result.stderr)
        raise SystemExit(result.returncode)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Build distributions, verify wheel contents, and smoke-test offline wheel install."""
    parser = argparse.ArgumentParser(description="Run isolated offline release smoke test for vacpack.")
    parser.add_argument(
        "--require-launchers", action="store_true", help="Require prebuilt native launchers in the wheel."
    )
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory(prefix="vacpack-release-smoke-") as tmp_str:
        tmp_dir = Path(tmp_str)
        dist_dir = tmp_dir / "dist"
        venv_dir = tmp_dir / "venv"

        _run(["uv", "build", "--out-dir", str(dist_dir)])
        wheels = sorted(dist_dir.glob("vacpack-*.whl"))
        sdists = sorted(dist_dir.glob("vacpack-*.tar.gz"))
        if len(wheels) != 1 or len(sdists) != 1:
            sys.stderr.write(f"Expected 1 wheel and 1 sdist in {dist_dir}, found {len(wheels)} and {len(sdists)}\n")
            return 1

        issues = verify_wheel(wheels[0], require_launchers=args.require_launchers)
        if issues:
            for issue in issues:
                sys.stderr.write(f"Wheel issue: {issue}\n")
            return 1

        _run(["uv", "venv", str(venv_dir)])
        venv_python = venv_dir / "bin" / "python"
        venv_cli = venv_dir / "bin" / "vacpack"
        _run([
            "uv",
            "pip",
            "install",
            "--python",
            str(venv_python),
            "--no-deps",
            "--no-index",
            "--find-links",
            str(dist_dir),
            str(wheels[0]),
        ])
        _run([str(venv_python), "-I", "-c", _SMOKE_IMPORT_CODE])
        _run([str(venv_cli), "--help"])
        _run([str(venv_python), "-I", "-m", "vacpack", "--help"])

    print("Release smoke test passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
