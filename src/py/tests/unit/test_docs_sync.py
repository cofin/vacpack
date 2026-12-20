"""Unit tests verifying CLI reference synchronization and runnable documentation examples."""

import re
import subprocess
import sys
from pathlib import Path

from tools.docs.generate_cli_docs import render_cli_markdown
from vacpack.config import PackConfig, TomlReader

_REPO_ROOT = Path(__file__).resolve().parents[4]


def test_cli_reference_markdown_is_up_to_date() -> None:
    cli_md = _REPO_ROOT / "docs" / "reference" / "cli.md"
    assert cli_md.read_text(encoding="utf-8") == render_cli_markdown()


def test_user_docs_have_no_retired_terms() -> None:
    doc_files = [_REPO_ROOT / "README.md", *sorted((_REPO_ROOT / "docs").rglob("*.md"))]
    for path in doc_files:
        text = path.read_text(encoding="utf-8")
        assert "build-stub" not in text, f"Retired 'build-stub' found in {path}"
        assert "~/.<app_name>/runtime" not in text, f"Stale cache path found in {path}"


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
    assert config.app_name == "myapp"
    assert config.module == "myapp.cli"
    assert config.sign.mode == "adhoc"


def test_readme_pyproject_example_parses_and_uses_uvx(tmp_path: Path) -> None:
    readme_text = (_REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "uvx vacpack" in readme_text
    assert "pip install" not in readme_text
    assert "uv add" not in readme_text
    match = re.search(r"```toml\n(.*?)```", readme_text, re.DOTALL)
    assert match is not None
    parsed = TomlReader.loads(match.group(1))
    tool_table = parsed["tool"]
    assert isinstance(tool_table, dict)
    vacpack_table = tool_table["vacpack"]
    assert isinstance(vacpack_table, dict)
    config = PackConfig.from_mapping(vacpack_table, base_dir=tmp_path)
    assert config.app_name == "myapp"
    assert config.module == "myapp.cli"


def test_pack_and_verify_example_runs_cleanly() -> None:
    example = _REPO_ROOT / "docs" / "examples" / "pack_and_verify.py"
    proc = subprocess.run([sys.executable, str(example)], check=False, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert "Verified demo" in proc.stdout
