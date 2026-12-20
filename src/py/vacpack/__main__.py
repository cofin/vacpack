"""Module entrypoint for ``python -m vacpack``."""

from typing import NoReturn

from vacpack.cli import main

__all__ = ("run_cli",)


def run_cli() -> NoReturn:
    """Execute the vacpack CLI and exit with its status code."""
    raise SystemExit(main())


if __name__ == "__main__":
    run_cli()
