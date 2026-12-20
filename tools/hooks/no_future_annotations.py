"""Reject ``from __future__ import annotations`` across Python source files."""

import ast
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Optional

__all__ = ("main",)


def _has_future_annotations(path: Path) -> bool:
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return False
    try:
        tree = ast.parse(content, filename=str(path))
    except SyntaxError:
        return any(line.strip() == "from __future__ import annotations" for line in content.splitlines())

    return any(
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and any(alias.name == "annotations" for alias in node.names)
        for node in tree.body
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Check Python files in ``argv`` and return ``1`` if any imports future annotations."""
    raw_args = sys.argv[1:] if argv is None else argv
    bad_files: list[str] = []
    for raw in raw_args:
        path = Path(raw)
        if path.suffix != ".py":
            continue
        if _has_future_annotations(path):
            bad_files.append(str(path))

    if not bad_files:
        return 0

    sys.stderr.write("Disallowed future import found. Remove `from __future__ import annotations` from:\n")
    for file_name in bad_files:
        sys.stderr.write(f" - {file_name}\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
