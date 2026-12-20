"""Generate ``site/llms.txt`` summarizing Zensical navigation and pages."""

import argparse
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Optional

__all__ = ("main", "render_llms_txt")


def _walk_nav(items: list[object], base_url: str, lines: list[str]) -> None:
    for item in items:
        if isinstance(item, dict):
            for title, target in item.items():
                if isinstance(target, str):
                    slug = "" if target == "index.md" else target.removesuffix(".md").removesuffix("/index") + "/"
                    lines.append(f"- [{title}]({base_url}{slug})")
                elif isinstance(target, list):
                    lines.append(f"\n## {title}\n")
                    _walk_nav(target, base_url, lines)


def render_llms_txt(config_path: Path) -> str:
    """Render an ``llms.txt`` index from ``zensical.toml``."""
    data = tomllib.loads(config_path.read_text(encoding="utf-8"))
    project = data.get("project", {})
    site_name = str(project.get("site_name", "vacpack"))
    description = str(project.get("site_description", ""))
    site_url = str(project.get("site_url", "https://calderous.github.io/vacpack/")).rstrip("/") + "/"
    nav = project.get("nav", [])

    lines = [f"# {site_name}", "", f"> {description}", ""]
    if isinstance(nav, list):
        _walk_nav(nav, site_url, lines)
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Write ``site/llms.txt`` from ``zensical.toml``."""
    parser = argparse.ArgumentParser(description="Generate site/llms.txt after zensical build.")
    parser.add_argument("--config", type=Path, default=Path("zensical.toml"))
    parser.add_argument("--site-dir", type=Path, default=Path("site"))
    args = parser.parse_args(argv)

    args.site_dir.mkdir(parents=True, exist_ok=True)
    out = args.site_dir / "llms.txt"
    out.write_text(render_llms_txt(args.config), encoding="utf-8")
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
