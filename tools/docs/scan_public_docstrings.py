"""Verify every public class and function in ``vacpack.__all__`` has a docstring."""

import inspect
import sys

import vacpack

__all__ = ("main",)


def main() -> int:
    """Scan ``vacpack.__all__`` and exit ``1`` if any public class or callable lacks a docstring."""
    missing: list[str] = []
    for name in vacpack.__all__:
        obj = getattr(vacpack, name)
        if (inspect.isclass(obj) or callable(obj)) and not inspect.getdoc(obj):
            missing.append(name)

    if missing:
        sys.stderr.write("Public symbols missing docstrings:\n")
        for symbol in missing:
            sys.stderr.write(f"  - vacpack.{symbol}\n")
        return 1

    print(f"Verified docstrings for {len(vacpack.__all__)} public exports.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
