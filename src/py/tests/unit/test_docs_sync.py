"""Unit tests verifying CLI reference synchronization and runnable documentation examples."""

import re
import subprocess
import sys
from pathlib import Path

from tools.docs.generate_cli_docs import _format_help, render_cli_markdown
from vacpack.config import PackConfig, TomlReader

_REPO_ROOT = Path(__file__).resolve().parents[4]

_RETIRED_USER_DOC_TERMS = (
    "build-stub",
    "~/.<app_name>/runtime",
    "find_links",
    "onefile_output",
    "archive_output",
    "dir_output",
    "launcher_path",
    "bin_relpath",
    "exec_relpath",
    "python_script",
    "no_index",
    "wheelhouse",
    "--staging-dir",
    "staging_dir =",
)


def test_cli_reference_markdown_is_up_to_date() -> None:
    cli_md = _REPO_ROOT / "docs" / "reference" / "cli.md"
    assert cli_md.read_text(encoding="utf-8") == render_cli_markdown()


def test_format_help_normalizes_py39_to_py315_differences() -> None:
    class _FakeParser:
        def format_help(self) -> str:
            return (
                "usage: vacpack pack [-h]\n\n"
                "optional arguments:\n"
                "  --python PYTHON_VERSION, --python-minor PYTHON_VERSION\n"
                "  --output OUTPUT, --onefile OUTPUT\n"
            )

    normalized = _format_help(_FakeParser())  # type: ignore[arg-type]
    assert "\noptions:\n" in normalized
    assert "\noptional arguments:\n" not in normalized
    assert "--python, --python-minor PYTHON_VERSION" in normalized
    assert "--output, --onefile OUTPUT" in normalized


def test_user_docs_have_no_retired_terms() -> None:
    user_docs = [
        _REPO_ROOT / "README.md",
        *sorted((_REPO_ROOT / "docs" / "getting-started").rglob("*.md")),
        *sorted((_REPO_ROOT / "docs" / "usage").rglob("*.md")),
        *sorted((_REPO_ROOT / "docs" / "examples").rglob("*.py")),
    ]
    for path in user_docs:
        text = path.read_text(encoding="utf-8")
        for term in _RETIRED_USER_DOC_TERMS:
            assert term not in text, f"Retired term {term!r} found in {path}"


def test_documented_pyproject_example_parses_cleanly(tmp_path: Path) -> None:
    doc_text = (_REPO_ROOT / "docs" / "usage" / "configuration-and-plugins.md").read_text(encoding="utf-8")
    match = re.search(r"```toml\n(.*?)```", doc_text, re.DOTALL)
    assert match is not None
    parsed = TomlReader.loads(match.group(1))
    tool_table = parsed["tool"]
    assert isinstance(tool_table, dict)
    vacpack_table = tool_table["vacpack"]
    assert isinstance(vacpack_table, dict)
    config = PackConfig.from_mapping(vacpack_table, base_dir=tmp_path)
    assert config.name == "myapp"
    assert config.entry_point == "myapp.cli:main"
    assert config.sign.mode == "adhoc"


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
