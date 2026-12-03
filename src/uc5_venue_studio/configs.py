"""Load and check the UC5 config files (guardrails, jurisdictions)."""
import re
from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config" / "uc5"
GUARDRAIL_KEYS = {"max_step_pct": (int, float), "max_daily_pct": (int, float), "renewal_cap_pct": (int, float),
                  "accessible_parity": bool, "human_approval": bool, "allow_decrease": bool}
JURISDICTION_KEYS = ["state", "resale_markup_cap_pct", "fee_cap_pct", "all_in_required", "notes"]


def load_guardrails(path=None) -> dict:
    g = yaml.safe_load(Path(path or CONFIG_DIR / "guardrails.yaml").read_text(encoding="utf-8"))
    for k, ty in GUARDRAIL_KEYS.items():
        if k not in g or not isinstance(g[k], ty) or (ty is not bool and isinstance(g[k], bool)):
            raise ValueError(f"guardrails: '{k}' missing or wrong type")
    for k in ("max_step_pct", "max_daily_pct", "renewal_cap_pct"):
        if not 0 <= g[k] <= 100:
            raise ValueError(f"guardrails: {k} must be 0-100")
    return g


def load_edit_resolvers(path=None) -> dict:
    """Section/row naming patterns and the reason synonym table for the plain-English edit resolvers."""
    c = yaml.safe_load(Path(path or CONFIG_DIR / "edit_resolvers.yaml").read_text(encoding="utf-8"))
    for k in ("section_codes", "section_words", "row_labels", "row_stopwords", "reason_synonyms", "other_literal_not_before"):
        if not c.get(k):
            raise ValueError(f"edit_resolvers: '{k}' missing")
    return c


def load_explain_config(path=None) -> dict:
    c = yaml.safe_load(Path(path or CONFIG_DIR / "explain.yaml").read_text(encoding="utf-8"))
    if not c.get("placeholders") or not c.get("approval_line") or not c.get("banned_claims"):
        raise ValueError("explain.yaml: placeholders, approval_line and banned_claims are required")
    return c


def load_jurisdictions(path=None) -> list[dict]:
    raw = yaml.safe_load(Path(path or CONFIG_DIR / "jurisdictions.yaml").read_text(encoding="utf-8"))
    rows = raw["jurisdictions"]
    for r in rows:
        if list(r) != JURISDICTION_KEYS or not re.fullmatch(r"JUR-[A-Z]", str(r["state"])):
            raise ValueError(f"jurisdiction row has wrong keys or state: {r}")
        if "verify before use" not in str(r["notes"]).lower():
            raise ValueError(f"jurisdiction {r['state']}: notes must say 'verify before use'")
    if len({r["state"] for r in rows}) != len(rows):
        raise ValueError("duplicate state in jurisdictions")
    return rows
