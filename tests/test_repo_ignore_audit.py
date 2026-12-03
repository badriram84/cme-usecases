"""No source file under src/, sql/, config/ or tests/ may be hidden by .gitignore."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIRS = ["src", "sql", "config", "tests"]
GENERATED = ("__pycache__/", ".pyc", ".pytest_cache/")


def _ignored():
    out = subprocess.run(
        ["git", "ls-files", "--others", "--ignored", "--exclude-standard", "--", *SOURCE_DIRS],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    return [f for f in out if not any(g in f for g in GENERATED)]


def test_no_source_file_is_ignored():
    hidden = _ignored()
    assert not hidden, f"git ignores source files (anchor the .gitignore pattern): {hidden}"
