"""Unit tests verifying CLI reference synchronization and runnable documentation examples."""

import argparse
import re
import subprocess
import sys
from pathlib import Path

from tools.docs.generate_cli_docs import _format_help, render_cli_markdown
from vacpack.config import PackConfig, TomlReader

_REPO_ROOT = Path(__file__).resolve().parents[4]

_RETIRED_ALL_DOC_TERMS = (
    "build-stub",
    "build-stubs",
    "~/.<app_name>/runtime",
    "find_links",
    "onefile_output",
    "onefile_sha256",
    "archive_output",
    "dir_output",
    "launcher_path",
    "bin_relpath",
    "no_index",
    "wheelhouse",
    "--app-name",
    "--python-dist",
    "--staging-dir",
    "staging_dir =",
)
_RETIRED_USER_ONLY_TERMS = ("exec_relpath", "python_script")
_RETIRED_LAUNCHER_FLAG_RE = re.compile(r"(?<![A-Za-z0-9-])--launcher(?![A-Za-z0-9-])")


def test_cli_reference_markdown_is_up_to_date() -> None:
    cli_md = _REPO_ROOT / "docs" / "reference" / "cli.md"
    assert cli_md.read_text(encoding="utf-8") == render_cli_markdown()


def test_format_help_normalizes_py39_to_py315_differences() -> None:
    class _FakeParser(argparse.ArgumentParser):
        def format_help(self) -> str:
            return (
                "usage: vacpack pack [-h]\n\n"
                "optional arguments:\n"
                "  --python PYTHON_VERSION, --python-minor PYTHON_VERSION\n"
                "  -o OUTPUT, --output OUTPUT\n"
                "  --output OUTPUT, --onefile OUTPUT\n"
            )

    normalized = _format_help(_FakeParser())
    assert "\noptions:\n" in normalized
    assert "\noptional arguments:\n" not in normalized
    assert "--python, --python-minor PYTHON_VERSION" in normalized
    assert "-o, --output OUTPUT" in normalized
    assert "--output, --onefile OUTPUT" in normalized

    real_parser = argparse.ArgumentParser(prog="vacpack combine")
    real_parser.add_argument("-o", "--output", help="Output path.")
    real_help = _format_help(real_parser)
    assert "  -o, --output OUTPUT  Output path." in real_help
    assert real_parser.formatter_class is argparse.HelpFormatter


def test_user_docs_have_no_retired_terms() -> None:
    user_docs = [
        _REPO_ROOT / "README.md",
        _REPO_ROOT / "docs" / "index.md",
        *sorted((_REPO_ROOT / "docs" / "getting-started").rglob("*.md")),
        *sorted((_REPO_ROOT / "docs" / "usage").rglob("*.md")),
        *sorted((_REPO_ROOT / "docs" / "examples").rglob("*.py")),
    ]
    arch_docs = sorted((_REPO_ROOT / "docs" / "architecture").rglob("*.md"))
    for path in [*user_docs, *arch_docs]:
        text = path.read_text(encoding="utf-8")
        assert _RETIRED_LAUNCHER_FLAG_RE.search(text) is None, f"Retired '--launcher' flag found in {path}"
        for term in _RETIRED_ALL_DOC_TERMS:
            assert term not in text, f"Retired term {term!r} found in {path}"
    for path in user_docs:
        text = path.read_text(encoding="utf-8")
        for term in _RETIRED_USER_ONLY_TERMS:
            assert term not in text, f"Retired term {term!r} found in {path}"


def test_documented_pyproject_examples_parse_cleanly(tmp_path: Path) -> None:
    full_config_docs = {
        _REPO_ROOT / "docs" / "usage" / "configuration-and-plugins.md",
        _REPO_ROOT / "docs" / "usage" / "custom-python-and-provenance.md",
    }
    parsed_count = 0
    for doc_path in sorted((_REPO_ROOT / "docs").rglob("*.md")):
        doc_text = doc_path.read_text(encoding="utf-8")
        for match in re.finditer(r"```toml\n(.*?)```", doc_text, re.DOTALL):
            parsed = TomlReader.loads(match.group(1), source=str(doc_path))
            tool_table = parsed.get("tool", {})
            assert isinstance(tool_table, dict)
            vacpack_table = tool_table.get("vacpack")
            if vacpack_table is None:
                parsed_count += 1
                continue
            assert isinstance(vacpack_table, dict)
            project_table = parsed.get("project")
            table_to_validate = (
                vacpack_table if doc_path in full_config_docs else {"name": "demo", "module": "demo", **vacpack_table}
            )
            config = PackConfig.from_mapping(
                table_to_validate, base_dir=tmp_path, project=project_table if isinstance(project_table, dict) else None
            )
            assert config.name
            if doc_path == _REPO_ROOT / "docs" / "usage" / "configuration-and-plugins.md" and parsed_count == 0:
                assert config.name == "myapp"
                assert config.entry_point == "myapp.cli:main"
                assert config.sign.mode == "adhoc"
            parsed_count += 1
    assert parsed_count >= 5


def test_readme_uses_uvx_and_links_existing_demo_gif() -> None:
    readme_text = (_REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "uvx vacpack" in readme_text
    assert "pip install" not in readme_text
    assert "uv add" not in readme_text
    demo_gif = _REPO_ROOT / "docs" / "assets" / "demos" / "pack-demo.gif"
    assert "docs/assets/demos/pack-demo.gif" in readme_text
    assert demo_gif.is_file()
    assert demo_gif.stat().st_size > 0


def test_pack_and_verify_example_runs_cleanly() -> None:
    example = _REPO_ROOT / "docs" / "examples" / "pack_and_verify.py"
    proc = subprocess.run([sys.executable, str(example)], check=False, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert "Verified demo" in proc.stdout
