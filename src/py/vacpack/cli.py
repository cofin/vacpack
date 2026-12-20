"""Command-line interface for vacpack."""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from vacpack.bundler import archive_distribution, assemble_onefile, check_staged_glibc, compile_go_launcher
from vacpack.exceptions import VacpackError
from vacpack.runtime_cache import inspect_runtime_environment, prune_runtime_cache
from vacpack.targets import resolve_target
from vacpack.trailer import LaunchConfig, extract_payload_archive, verify_onefile_trailer

__all__ = ("main",)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vacpack", description="Hermetic standalone Python packager.")
    sub = parser.add_subparsers(dest="command", required=True)

    pack = sub.add_parser("pack", help="Pack a staged directory into an archive and optional onefile executable.")
    pack.add_argument("--staging-dir", type=Path, required=True, help="Directory to archive.")
    pack.add_argument("--app-name", required=True, help="Application directory and default cache name.")
    pack.add_argument("--module", required=True, help="Python module executed with -m.")
    pack.add_argument("--python-minor", default="3.13", help="Bundled CPython major.minor version.")
    pack.add_argument("--env-prefix", default="", help="Environment variable prefix (defaults to uppercased app name).")
    pack.add_argument("--target", default=None, help="Target triple (defaults to active host).")
    pack.add_argument("--stub", type=Path, default=None, help="Explicit path to a prebuilt Go launcher stub.")
    pack.add_argument("--archive-output", type=Path, required=True, help="Output .tar.gz path.")
    pack.add_argument("--output", type=Path, default=None, help="Output onefile executable path.")
    pack.add_argument("--skip-glibc-check", action="store_true", help="Skip ELF glibc symbol ceiling inspection.")

    verify = sub.add_parser("verify", help="Verify a vacpack onefile executable trailer and SHA-256.")
    verify.add_argument("binary", type=Path, help="Path to the onefile executable.")
    verify.add_argument("--extract-archive", type=Path, default=None, help="Extract embedded .tar.gz to this path.")

    stub = sub.add_parser("build-stub", help="Compile a static Go launcher stub for a target triple.")
    stub.add_argument("--launcher-dir", type=Path, required=True, help="Directory containing go.mod and main.go.")
    stub.add_argument("--target", required=True, help="Target triple (e.g. x86_64-unknown-linux-gnu).")
    stub.add_argument("--output", type=Path, required=True, help="Destination path for the stub binary.")

    runtime = sub.add_parser("runtime", help="Inspect or prune vacpack runtime caches.")
    runtime.add_argument("action", choices=("status", "prune"))
    runtime.add_argument("--app-name", required=True, help="Application name owning the cache.")
    runtime.add_argument("--env-prefix", default=None, help="Optional environment prefix override.")
    runtime.add_argument("--dry-run", action="store_true", help="Preview prune deletions without removing files.")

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
                assemble_onefile(archive_path, args.output, launch, stub_path=args.stub, target=spec)
            return 0

        if args.command == "verify":
            info = (
                extract_payload_archive(args.binary, args.extract_archive)
                if args.extract_archive is not None
                else verify_onefile_trailer(args.binary)
            )
            print(json.dumps(asdict(info), indent=2))
            return 0

        if args.command == "build-stub":
            spec = resolve_target(args.target)
            compile_go_launcher(args.launcher_dir, args.output, spec)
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
