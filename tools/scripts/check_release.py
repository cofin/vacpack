"""Build vacpack wheels and sdist into a temporary directory and smoke-test offline installation."""

import argparse
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final, Optional

from tools.scripts.build_wheels import stamp_platform_wheels
from tools.scripts.verify_wheels import verify_distribution_set, verify_sdist, verify_wheel

__all__ = ("main",)

_LAUNCHERS_DIR: Final[Path] = Path("src/py/vacpack/_launchers")
_SMOKE_IMPORT_CODE: Final[str] = (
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
_CHECK_HOST_LAUNCHERS_CODE: Final[str] = (
    "import os, pathlib, sys, vacpack; "
    "from vacpack.targets import TargetSpec; "
    "ldir = pathlib.Path(vacpack.__file__).with_name('_launchers'); "
    "host = TargetSpec.resolve().launcher_filename; "
    "entries = {p.name for p in ldir.iterdir()}; "
    "assert entries == {host, 'SHA256SUMS'}, f'unexpected entries: {sorted(entries)}'; "
    "assert sys.platform == 'win32' or os.access(ldir / host, os.X_OK), f'not executable: {host}'"
)
_CHECK_ANY_LAUNCHERS_CODE: Final[str] = (
    "import pathlib, vacpack; "
    "ldir = pathlib.Path(vacpack.__file__).with_name('_launchers'); "
    "entries = {p.name for p in ldir.iterdir()} if ldir.is_dir() else set(); "
    "assert entries == {'SHA256SUMS'}, f'unexpected entries: {sorted(entries)}'"
)
_CHECK_NO_LAUNCHERS_CODE: Final[str] = (
    "import pathlib, vacpack; "
    "ldir = pathlib.Path(vacpack.__file__).with_name('_launchers'); "
    "bins = sorted(p.name for p in ldir.glob('vacpack-launcher-*')) if ldir.is_dir() else []; "
    "assert not bins, f'unexpected launcher binaries: {bins}'"
)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Build distributions, verify archive contents, and smoke-test offline wheel installs."""
    parser = argparse.ArgumentParser(description="Run isolated offline release smoke test for vacpack.")
    parser.add_argument(
        "--require-launchers",
        action="store_true",
        help="Stamp all 6 platform wheels and require a complete launcher manifest.",
    )
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory(prefix="vacpack-release-smoke-") as tmp_str:
        tmp_dir = Path(tmp_str)
        dist_dir = tmp_dir / "dist"

        _run(["uv", "build", "--out-dir", str(dist_dir)])
        base_wheels = sorted(dist_dir.glob("vacpack-*.whl"))
        sdists = sorted(dist_dir.glob("vacpack-*.tar.gz"))
        if len(base_wheels) != 1 or len(sdists) != 1:
            sys.stderr.write(
                f"Expected 1 base wheel and 1 sdist in {dist_dir}, found {len(base_wheels)} and {len(sdists)}\n"
            )
            return 1
        base_wheel = base_wheels[0]
        sdist = sdists[0]

        if args.require_launchers:
            try:
                stamp_platform_wheels(base_wheel, _LAUNCHERS_DIR, dist_dir)
            except ValueError as exc:
                sys.stderr.write(f"Failed to stamp platform wheels: {exc}\n")
                return 1

        issues = _verify_dist(dist_dir, sdist, require_launchers=args.require_launchers)
        if issues:
            for issue in issues:
                sys.stderr.write(f"Distribution issue: {issue}\n")
            return 1

        host_check = _CHECK_HOST_LAUNCHERS_CODE if args.require_launchers else _CHECK_NO_LAUNCHERS_CODE
        _smoke_install(tmp_dir / "venv-host", dist_dir, "vacpack", host_check)
        if args.require_launchers:
            _smoke_install(tmp_dir / "venv-any", dist_dir, str(base_wheel), _CHECK_ANY_LAUNCHERS_CODE)

    print("Release smoke test passed.")
    return 0


def _verify_dist(dist_dir: Path, sdist: Path, *, require_launchers: bool) -> list[str]:
    issues: list[str] = []
    wheels = sorted(dist_dir.glob("vacpack-*.whl"))
    for wheel in wheels:
        issues.extend(f"{wheel.name}: {msg}" for msg in verify_wheel(wheel, require_launchers=require_launchers))
    issues.extend(f"{sdist.name}: {msg}" for msg in verify_sdist(sdist, require_launchers=require_launchers))
    if require_launchers:
        artifacts = sorted(path for path in dist_dir.iterdir() if not path.name.startswith("."))
        issues.extend(verify_distribution_set(artifacts))
    return issues


def _venv_paths(venv_dir: Path) -> tuple[Path, Path]:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe", venv_dir / "Scripts" / "vacpack.exe"
    return venv_dir / "bin" / "python", venv_dir / "bin" / "vacpack"


def _smoke_install(venv_dir: Path, dist_dir: Path, requirement: str, launcher_check_code: str) -> None:
    _run(["uv", "venv", "--python", sys.executable, str(venv_dir)])
    venv_python, venv_cli = _venv_paths(venv_dir)
    _run([
        "uv",
        "pip",
        "install",
        "--python",
        str(venv_python),
        "--no-cache",
        "--no-deps",
        "--no-index",
        "--find-links",
        str(dist_dir),
        requirement,
    ])
    _run([str(venv_python), "-I", "-c", _SMOKE_IMPORT_CODE])
    _run([str(venv_python), "-I", "-c", launcher_check_code])
    _run([str(venv_cli), "--help"])
    _run([str(venv_python), "-I", "-m", "vacpack", "--help"])


def _run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(f"Command failed ({result.returncode}): {' '.join(cmd)}\n")
        if result.stdout:
            sys.stderr.write(result.stdout)
        if result.stderr:
            sys.stderr.write(result.stderr)
        raise SystemExit(result.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
