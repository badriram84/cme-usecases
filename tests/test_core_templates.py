from datetime import date
from pathlib import Path

import pandas as pd

from core.templates import load_template, spark_ddl, validate

FIX = Path(__file__).parent / "fixtures"


def test_load_and_ddl():
    t = load_template(FIX / "template.yaml")
    assert t.name == "core_smoke" and "revenue" in t.names
    assert "`impressions` BIGINT" in spark_ddl(t)


def test_validate_clean_and_rejects():
    t = load_template(FIX / "template.yaml")
    df = pd.DataFrame({
        "line_id": ["A", "B", "", "D"],
        "event_date": ["2026-01-05", "2026-13-45", "2026-01-06", "2026-01-07"],
        "advertiser": ["x", "y", "z", "w"],
        "impressions": ["10", "20", "30", "1.5"],
        "revenue": ["1.5", "2", "3", "abc"],
    })
    clean, rej = validate(df, t)
    assert len(clean) == 1 and clean.loc[0, "line_id"] == "A"
    assert clean.loc[0, "event_date"] == date(2026, 1, 5)
    assert clean.loc[0, "impressions"] == 10 and clean.loc[0, "revenue"] == 1.5
    assert len(rej) == 3
    reasons = dict(zip(rej["line_id"], rej["reject_reason"]))
    assert "invalid date" in reasons["B"]
    assert "required value missing" in reasons[""]
    assert "invalid int" in reasons["D"] and "invalid decimal" in reasons["D"]
    assert list(clean.columns) == t.names


def test_missing_required_column_rejects_all():
    t = load_template(FIX / "template.yaml")
    clean, rej = validate(pd.DataFrame({"line_id": ["A"]}), t)
    assert clean.empty and "column missing" in rej.loc[0, "reject_reason"]


def test_bool_and_timestamp(tmp_path):
    p = tmp_path / "t.yaml"
    p.write_text("name: t\ncolumns:\n  - {name: ok, type: bool}\n  - {name: ts, type: timestamp}\n")
    clean, rej = validate(pd.DataFrame({"ok": ["yes", "0", "maybe"],
                                        "ts": ["2026-01-01T10:00:00", "2026-01-02 11:30:00", ""]}),
                          load_template(p))
    assert list(clean["ok"]) == [True, False] and len(rej) == 1
