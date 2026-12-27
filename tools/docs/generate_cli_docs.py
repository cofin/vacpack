"""Generate or verify ``docs/reference/cli.md`` from ``CliApp.build_parser()``."""

import argparse
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final, Optional

from vacpack.cli import CliApp

__all__ = ("main", "render_cli_markdown")

_DEFAULT_OUTPUT = Path("docs/reference/cli.md")
_REPEATED_METAVAR_RE: Final[re.Pattern[str]] = re.compile(
    r"(-{1,2}[A-Za-z0-9-]+) ([A-Z][A-Z0-9_]*), (-{1,2}[A-Za-z0-9-]+) \2\b"
)


class _NormalizedHelpFormatter(argparse.HelpFormatter):
    """Match Python 3.13+ argparse option formatting across Python 3.9 to 3.15."""

    def _format_action_invocation(self, action: argparse.Action) -> str:
        if not action.option_strings or action.nargs == 0:
            return super()._format_action_invocation(action)
        default = self._get_default_metavar_for_optional(action)
        args_string = self._format_args(action, default)
        return f"{', '.join(action.option_strings)} {args_string}"


def _extract_subparsers(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    return {
        name: sub
        for action in parser._actions  # noqa: SLF001
        if isinstance(action, argparse._SubParsersAction)  # noqa: SLF001
        for name, sub in action.choices.items()
        if isinstance(sub, argparse.ArgumentParser)
    }


def _format_help(parser: argparse.ArgumentParser) -> str:
    has_formatter = hasattr(parser, "formatter_class")
    prev_formatter = parser.formatter_class if has_formatter else None
    if has_formatter:
        parser.formatter_class = _NormalizedHelpFormatter
    try:
        text = parser.format_help().rstrip().replace("\noptional arguments:\n", "\noptions:\n")
    finally:
        if has_formatter and prev_formatter is not None:
            parser.formatter_class = prev_formatter
    return _REPEATED_METAVAR_RE.sub(r"\1, \3 \2", text)


def render_cli_markdown() -> str:
    """Render reproducible Markdown reference documentation for the vacpack CLI."""
    prev_columns = os.environ.get("COLUMNS")
    prev_no_color = os.environ.get("NO_COLOR")
    os.environ["COLUMNS"] = "100"
    os.environ["NO_COLOR"] = "1"
    try:
        parser = CliApp.build_parser()
        lines = [
            "# CLI Reference",
            "",
            "Generated from `CliApp.build_parser()`. Regenerate with:",
            "",
            "```bash",
            "uv run --no-sync python tools/docs/generate_cli_docs.py",
            "```",
            "",
            "## `vacpack`",
            "",
            "```text",
            _format_help(parser),
            "```",
        ]
        for name, subparser in _extract_subparsers(parser).items():
            lines.extend(["", f"## `vacpack {name}`", "", "```text", _format_help(subparser), "```"])
        lines.append("")
        return "\n".join(lines)
    finally:
        if prev_columns is None:
            os.environ.pop("COLUMNS", None)
        else:
            os.environ["COLUMNS"] = prev_columns
        if prev_no_color is None:
            os.environ.pop("NO_COLOR", None)
        else:
            os.environ["NO_COLOR"] = prev_no_color


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Generate ``docs/reference/cli.md`` or check for drift when ``--check`` is set."""
    cli = argparse.ArgumentParser(description="Generate or verify CLI reference Markdown.")
    cli.add_argument("--output", type=Path, default=_DEFAULT_OUTPUT, help="Target CLI reference Markdown path.")
    cli.add_argument("--check", action="store_true", help="Fail if target file differs from generated output.")
    args = cli.parse_args(argv)

    rendered = render_cli_markdown()
    if args.check:
        if not args.output.is_file() or args.output.read_text(encoding="utf-8") != rendered:
            sys.stderr.write(f"CLI reference out of date: {args.output}\n")
            return 1
        print(f"CLI reference up to date: {args.output}")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")
    print(f"Wrote CLI reference: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
