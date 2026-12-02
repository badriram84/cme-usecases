import re
from pathlib import Path

import pandas as pd
import pytest

from core.sqlrun import load_statements
from uc1_ad_revenue.jobs import build, score

ROOT = Path(__file__).resolve().parents[1]
VALUES = {"catalog": "c", "schema": "s", **build.band_params()}


def test_band_params_come_from_the_yaml():
    p = build.band_params()
    assert (p["p1p3_green_max"], p["p1p3_amber_max"]) == (5, 10)
    assert (p["delivery_green_min"], p["delivery_amber_min"]) == (100, 95)
    assert (p["billed_green_max_pct"], p["billed_green_abs_max"], p["billed_amber_max_pct"]) == (0.5, 1.0, 2)
    assert p["paid_overpaid_below"] == 0
    assert [p["rec_d1"], p["rec_f1"], p["rec_d2"], p["rec_f2"], p["rec_d3"], p["rec_f3"], p["rec_f4"]] == \
           [30, 1.0, 60, 0.7, 90, 0.4, 0.1]


def test_every_sql_file_renders_and_splits():
    files = build.sql_files()
    assert [f.name for f in files][:2] == ["10_match.sql", "20_ledger.sql"] and files[-1].name == "30_priority.sql"
    for f in files:
        assert f.exists(), f
        stmts = load_statements(f, VALUES)   # raises on an unknown ${placeholder}
        assert stmts, f
        for s in stmts:
            assert re.match(r"(CREATE OR REPLACE|INSERT|DELETE|MERGE)\b", s), (f.name, s[:60])


def test_one_rule_file_per_code():
    names = {f.name.split("_")[0] for f in (ROOT / "sql/uc1/rules").glob("*.sql")}
    assert names == {"L01", "L02", "L03", "L04", "L06", "L10", "L11", "L12", "L99"}


def test_rules_never_write_green_and_have_no_hardcoded_thresholds():
    for f in (ROOT / "sql/uc1/rules").glob("*.sql"):
        text = f.read_text(encoding="utf-8")
        assert "'green'" not in text, f.name
        assert re.search(r"INSERT INTO \$\{catalog\}\.\$\{schema\}\.gold_gap_findings", text), f.name
        code = re.search(r"WHERE gap_code = '(\w+)'", text).group(1)
        assert code in text.split("INSERT INTO", 1)[1] or code == "overpaid"
        body = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("--"))
        # band cut-offs must be parameters: no literal 0.5 / 2 / 5 / 10 / 95 / 100 comparisons
        assert not re.search(r"(<=|>=|<|>)\s*(0\.5|2|5|10|95|100)\b(?!\.)", body), f.name


def test_overpaid_is_never_recoverable_in_priority_sql():
    text = (ROOT / "sql/uc1/transform/30_priority.sql").read_text(encoding="utf-8")
    assert "WHEN x.band = 'overpaid' THEN 0.0" in text


def test_jobs_are_in_the_bundle():
    res = (ROOT / "resources/uc1_jobs.yml").read_text(encoding="utf-8")
    assert "uc1_build:" in res and "jobs/build.py" in res and "uc1_score:" in res and "jobs/score.py" in res


def test_score_rows_and_targets():
    truth = pd.DataFrame({"order_line_id": ["A", "B", "C"], "invoice_period": ["2027-01-01"] * 3,
                          "gap_code": ["L1", "L1", "overpaid"], "expected_gap_amt": [10.0, 20.0, 5.0]})
    found = pd.DataFrame({"order_line_id": ["A", "B", "C", "D"], "invoice_period": ["2027-01-01"] * 4,
                          "gap_code": ["L1", "L1", "overpaid", "L2"], "gap_amt": [9.0, 21.0, 5.0, 1.0]})
    per, overall = score.score_frames(found, truth)
    rows = score.result_rows(per, overall)
    assert [r[0] for r in rows] == ["L1", "L2", "overpaid", "ALL"]
    l2 = rows[1]
    assert l2[1:4] == (0, 1, 0) and l2[4] is None and l2[5] == 0.0   # nothing planted: recall None, precision 0
    all_ = rows[-1]
    assert all_[1:4] == (3, 4, 3) and all_[4] == 1.0 and all_[5] == 0.75
    assert not score.targets_met(overall)
    assert score.targets_met({"recall": 0.95, "precision": 0.85})
