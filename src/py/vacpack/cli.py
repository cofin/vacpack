"""Command-line interface for vacpack."""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from vacpack.bundler import archive_distribution, assemble_onefile, check_staged_glibc
from vacpack.exceptions import VacpackError
from vacpack.runtime_cache import inspect_runtime_environment, prune_runtime_cache
from vacpack.targets import resolve_target
from vacpack.trailer import LaunchConfig, extract_payload_archive, verify_onefile_trailer

__all__ = ("main",)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vacpack", description="Build standalone Python executables and relocatable archives."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    pack = sub.add_parser(
        "pack", help="Bundle a staged Python runtime into a relocatable archive and optional standalone executable."
    )
    pack.add_argument("--staging-dir", type=Path, required=True, help="Staged Python runtime directory to bundle.")
    pack.add_argument("--app-name", required=True, help="Application name used for the archive root and runtime cache.")
    pack.add_argument("--module", required=True, help="Python module executed via -m at startup.")
    pack.add_argument("--python-minor", default="3.13", help="Bundled CPython major.minor version.")
    pack.add_argument("--env-prefix", default="", help="Environment variable prefix (defaults to uppercased app name).")
    pack.add_argument("--target", default=None, help="Target platform triple (defaults to active host).")
    pack.add_argument("--launcher", type=Path, default=None, help="Path to a custom prebuilt native launcher binary.")
    pack.add_argument("--archive-output", type=Path, required=True, help="Output .tar.gz archive path.")
    pack.add_argument("--output", type=Path, default=None, help="Output standalone executable path.")
    pack.add_argument("--skip-glibc-check", action="store_true", help="Skip ELF glibc compatibility check.")

    verify = sub.add_parser(
        "verify", help="Verify a standalone executable's integrity and metadata, or extract its archive."
    )
    verify.add_argument("binary", type=Path, help="Path to the standalone executable.")
    verify.add_argument(
        "--extract-archive", type=Path, default=None, help="Write the embedded .tar.gz archive to this path."
    )

    runtime = sub.add_parser("runtime", help="Inspect or prune extracted runtime caches.")
    runtime.add_argument("action", choices=("status", "prune"))
    runtime.add_argument("--app-name", required=True, help="Application name owning the runtime cache.")
    runtime.add_argument("--env-prefix", default=None, help="Override the environment variable prefix.")
    runtime.add_argument("--dry-run", action="store_true", help="Preview cache deletions without removing files.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the vacpack CLI and return an exit status code."""
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "pack":
            spec = resolve_target(args.target)
            if not args.skip_glibc_check:
                check_staged_glibc(args.staging_dir, spec)
            archive_path, _ = archive_distribution(args.staging_dir, args.archive_output, root_name=args.app_name)
            if args.output is not None:
                launch = LaunchConfig(
                    app_name=args.app_name,
                    python_module=args.module,
                    python_minor=args.python_minor,
                    env_prefix=args.env_prefix,
                )
                assemble_onefile(archive_path, args.output, launch, launcher_path=args.launcher, target=spec)
            return 0

        if args.command == "verify":
            info = (
                extract_payload_archive(args.binary, args.extract_archive)
                if args.extract_archive is not None
                else verify_onefile_trailer(args.binary)
            )
            print(json.dumps(asdict(info), indent=2))
            return 0

        if args.command == "runtime":
            if args.action == "status":
                report = inspect_runtime_environment(args.app_name, env_prefix=args.env_prefix)
                print(json.dumps(asdict(report), indent=2))
            else:
                prune_report = prune_runtime_cache(args.app_name, env_prefix=args.env_prefix, dry_run=args.dry_run)
                print(json.dumps(asdict(prune_report), indent=2))
            return 0
    except VacpackError as exc:
        print(f"vacpack error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
