"""Verify built Zensical site artifacts and internal HTML links."""

import argparse
import sys
import tomllib
from collections.abc import Mapping, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

__all__ = ("main", "verify_site")

_REQUIRED_ARTIFACTS = ("index.html", "sitemap.xml", "llms.txt")
_SEARCH_CANDIDATES = ("search.json", "search/search_index.json")


class _LinkCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag != "a":
            return
        for key, value in attrs:
            if key == "href" and value:
                self.hrefs.append(value)


def _site_base_path(config_path: Path) -> str:
    if not config_path.is_file():
        return "/"
    data = tomllib.loads(config_path.read_text(encoding="utf-8"))
    project = data.get("project")
    site_url = str(project.get("site_url", "")) if isinstance(project, Mapping) else ""
    path = urlsplit(site_url).path.strip("/")
    return f"/{path}/" if path else "/"


def _link_exists(site_dir: Path, html_file: Path, href: str, base_path: str) -> bool:
    parsed = urlsplit(href)
    if parsed.scheme or parsed.netloc or not parsed.path:
        return True
    raw_path = parsed.path
    if raw_path.startswith("/"):
        if base_path != "/" and raw_path.startswith(base_path):
            raw_path = raw_path[len(base_path) :]
        else:
            raw_path = raw_path.lstrip("/")
        target = site_dir / raw_path
    else:
        target = html_file.parent / raw_path
    resolved = target.resolve()
    if resolved.is_file():
        return True
    return resolved.is_dir() and (resolved / "index.html").is_file()


def verify_site(site_dir: Path, *, config_path: Path = Path("zensical.toml")) -> list[str]:
    """Return a list of missing artifacts or broken internal links under ``site_dir``."""
    if not site_dir.is_dir():
        return [f"Built site directory not found: {site_dir}"]

    base_path = _site_base_path(config_path)
    errors: list[str] = [
        f"Missing required site artifact: {rel}" for rel in _REQUIRED_ARTIFACTS if not (site_dir / rel).is_file()
    ]
    if not any((site_dir / cand).is_file() for cand in _SEARCH_CANDIDATES):
        errors.append(f"Missing search index artifact (expected one of {_SEARCH_CANDIDATES})")

    for html_file in sorted(site_dir.rglob("*.html")):
        collector = _LinkCollector()
        collector.feed(html_file.read_text(encoding="utf-8"))
        rel_html = html_file.relative_to(site_dir)
        errors.extend(
            f"Broken link in {rel_html}: {href}"
            for href in collector.hrefs
            if not _link_exists(site_dir, html_file, href, base_path)
        )
    return errors


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint for verifying built Zensical site artifacts."""
    parser = argparse.ArgumentParser(description="Verify built Zensical site artifacts and internal links.")
    parser.add_argument("--site-dir", type=Path, default=Path("site"))
    args = parser.parse_args(argv)

    issues = verify_site(args.site_dir)
    if issues:
        for issue in issues:
            sys.stderr.write(f"Docs verification error: {issue}\n")
        return 1

    print(f"Docs artifacts and internal links verified in {args.site_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
