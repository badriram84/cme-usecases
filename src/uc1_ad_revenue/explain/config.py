"""config/uc1/explain.yaml and config/uc1/clauses.yaml."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]


def load_explain_config(path=None) -> dict:
    return yaml.safe_load(Path(path or ROOT / "config" / "uc1" / "explain.yaml").read_text(encoding="utf-8"))


def load_clauses(path=None) -> list[dict]:
    return yaml.safe_load(Path(path or ROOT / "config" / "uc1" / "clauses.yaml").read_text(encoding="utf-8"))["clauses"]


def clause_for_code(code: str, clauses=None) -> dict | None:
    return next((c for c in (clauses or load_clauses()) if c["applies_code"] == code), None)
