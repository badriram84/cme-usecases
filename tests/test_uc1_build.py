import re
from pathlib import Path

import pandas as pd
import pytest

from core.sqlrun import load_statements
from uc1_ad_revenue.jobs import build, score

ROOT = Path(__file__).resolve().parents[1]
VALUES = {"catalog": "c", "schema": "s", "as_of_date": "latest", **build.band_params()}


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
    assert [f.name for f in files][:4] == ["10_match.sql", "12_day_sources.sql", "15_day_terms.sql", "20_ledger.sql"] and files[-1].name == "40_catalog_metadata.sql" and files[-2].name == "30_priority.sql"
    for f in files:
        assert f.exists(), f
        stmts = load_statements(f, VALUES)   # raises on an unknown ${placeholder}
        assert stmts, f
        for s in stmts:
            assert re.match(r"(CREATE OR REPLACE|INSERT|DELETE|MERGE|COMMENT ON TABLE|ALTER VIEW)\b", s), (f.name, s[:60])


def test_one_rule_file_per_code():
    names = {f.name.split("_")[0] for f in (ROOT / "sql/uc1/rules").glob("*.sql")}
    assert names == {"L01", "L02", "L03", "L04", "L06", "L10", "L11", "L12", "L13", "L98", "L99"}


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
    res = (ROOT / "uc1/resources/uc1_jobs.yml").read_text(encoding="utf-8")
    assert "uc1_build:" in res and "jobs/build.py" in res and "uc1_score:" in res and "jobs/score.py" in res


def test_score_rows_and_floors():
    from uc1_ad_revenue import scoring
    truth = pd.DataFrame({"order_line_id": ["A", "B", "C"], "invoice_period": ["2027-01-01"] * 3,
                          "gap_code": ["L1", "L1", "overpaid"], "expected_gap_amt": [10.0, 20.0, 5.0], "source": ["planted"] * 3})
    found = pd.DataFrame({"order_line_id": ["A", "B", "C", "D"], "invoice_period": ["2027-01-01"] * 4,
                          "gap_code": ["L1", "L1", "overpaid", "L2"], "gap_amt": [9.0, 21.0, 5.0, 1.0], "confidence": [0.9] * 4})
    none = pd.DataFrame(columns=["order_line_id", "invoice_period", "looks_like_code"])
    ledger = pd.DataFrame({"order_line_id": ["A"], "invoice_period": ["2027-01-01"], "billable_amt": [100.0]})
    rows = scoring.score_all(found, truth, none, ledger)
    out = score.result_rows(rows, "clean")
    assert all(r[0] == "clean" for r in out)
    all_ = next(r for r in rows if r["suite"] == "gaps" and r["code"] == "ALL")
    assert (all_["planted"], all_["found"], all_["true_positives"]) == (3, 4, 3) and all_["precision"] == 0.75
    assert not scoring.floors_met(rows, "hard")
    ok = [r for r in rows if not (r["suite"] == "gaps" and r["code"] == "ALL")]
    ok.append({**all_, "precision": 0.85, "recall": 0.9, "amount_planted": 10, "amount_found": 10})
    assert scoring.floors_met(ok, "hard") and not scoring.floors_met(ok, "clean")

# ---- U1-2.1 -----------------------------------------------------------------------------------------------------

def test_as_of_date_param():
    assert build.normalize_as_of(None) == build.normalize_as_of("") == build.normalize_as_of("Latest") == "latest"
    assert build.normalize_as_of("2027-04-15") == "2027-04-15"
    with pytest.raises(ValueError):
        build.normalize_as_of("15/04/2027")
    sql = load_statements(ROOT / "sql/uc1/transform/30_priority.sql", {**VALUES, "as_of_date": "2027-04-15"})[0]
    assert "'2027-04-15' = 'latest'" in sql and "MAX(payment_date)" in sql   # default path still uses the data
    res = (ROOT / "uc1/resources/uc1_jobs.yml").read_text(encoding="utf-8")
    assert "--as-of-date" in res and "${var.as_of_date}" in res


@pytest.mark.parametrize("setting", ["measured", "measured_net_ivt"])
def test_billable_basis_3p_setting(tmp_path, setting):
    text = (ROOT / "config/uc1/tolerance_bands.yaml").read_text(encoding="utf-8")
    assert "billable_basis_3p: measured\n" in text.replace("\r\n", "\n")   # default matches the generator
    cfg = tmp_path / "bands.yaml"
    cfg.write_text(text.replace("billable_basis_3p: measured", f"billable_basis_3p: {setting}"), encoding="utf-8")
    p = build.band_params(cfg)
    assert p["billable_basis_3p"] == setting
    stmts = load_statements(ROOT / "sql/uc1/transform/20_ledger.sql", {"catalog": "c", "schema": "s", "billable_basis_3p": setting})
    lp = next(s for s in stmts if "TEMP VIEW l_parts" in s)
    assert f"'{setting}' = 'measured_net_ivt'" in lp and "u.measured_units - CASE" in lp
    assert f"'{setting}' = 'measured_net_ivt'" in lp.split("AS basis_units")[0] and "AS basis_amt" in lp


def test_billable_basis_3p_rejects_unknown(tmp_path):
    text = (ROOT / "config/uc1/tolerance_bands.yaml").read_text(encoding="utf-8")
    cfg = tmp_path / "bands.yaml"
    cfg.write_text(text.replace("billable_basis_3p: measured", "billable_basis_3p: gross"), encoding="utf-8")
    with pytest.raises(ValueError):
        build.band_params(cfg)


def test_underpaid_rule_and_constraints():
    rule = (ROOT / "sql/uc1/rules/L98_underpaid.sql").read_text(encoding="utf-8")
    assert "gap_code = 'underpaid'" in rule and "${paid_amber_max_pct}" in rule and "'green'" not in rule
    assert build.band_params()["paid_amber_max_pct"] == 1
    ddl = (ROOT / "sql/uc1/ddl/96_underpaid_and_inferred_match.sql").read_text(encoding="utf-8")
    assert "'underpaid'" in ddl and "DROP TABLE" not in ddl.upper() and "inferred_match BOOLEAN" in ddl
    prio = (ROOT / "sql/uc1/transform/30_priority.sql").read_text(encoding="utf-8")
    assert "WHEN x.band = 'overpaid' THEN 0.0" in prio   # underpaid is aged like any gap, so it adds to recoverable


def test_l12_sets_inferred_match():
    text = (ROOT / "sql/uc1/rules/L12_missing_or_wrong_order_reference.sql").read_text(encoding="utf-8")
    assert "created_at, inferred_match)" in text and "line_id IS NOT NULL" in text


def test_score_job_exits_nonzero_when_targets_missed(monkeypatch):
    import sys
    import types
    monkeypatch.setattr(score, "run", lambda *a, **k: False)
    fake = types.SimpleNamespace(SparkSession=types.SimpleNamespace(builder=types.SimpleNamespace(getOrCreate=lambda: None)))
    monkeypatch.setitem(sys.modules, "pyspark", types.SimpleNamespace(sql=fake))
    monkeypatch.setitem(sys.modules, "pyspark.sql", fake)
    monkeypatch.setattr(sys, "argv", ["score.py", "--catalog", "c", "--schema", "s"])
    with pytest.raises(SystemExit) as e:
        score.main()
    assert e.value.code == 1
    monkeypatch.setattr(score, "run", lambda *a, **k: True)
    score.main()   # targets met: returns normally


def test_review_cases_view_rolls_findings_up_per_line_and_code():
    text = (ROOT / "sql/uc1/transform/30_priority.sql").read_text(encoding="utf-8")
    view = text.split("gold_review_cases AS", 1)[1]
    assert "GROUP BY case_key, gap_code" in view and "COUNT(*) AS n_findings" in view
    assert "SUM(gap_amt)" in view and "SUM(recoverable_amt)" in view and "MAX(priority_score)" in view
    assert "MAX(inferred_match)" in view and "concat('unmatched:'" in view   # a finding with no order line stays its own case
    assert "DECIMAL(18,2)" in view and "DELETE" not in text.upper().replace("DELETE FROM", "")


def test_gen_scale_variable_reaches_uc1_generate():
    from uc1_ad_revenue.jobs import generate  # noqa: F401  (import check)
    assert "gen_scale:" in (ROOT / "uc1/databricks.yml").read_text(encoding="utf-8")
    res = (ROOT / "uc1/resources/uc1_jobs.yml").read_text(encoding="utf-8")
    assert "- --scale\n              - ${var.gen_scale}" in res.replace("\r\n", "\n")
