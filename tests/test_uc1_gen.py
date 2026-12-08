import re
from pathlib import Path

import pandas as pd
import pytest
import yaml

from core import messy
from core.sqlrun import render_sql, split_statements
from uc1_ad_revenue.gen.model import TABLES, TRUTH_COLUMNS, build_dataset, load_gen_config
from uc1_ad_revenue.gen.writer import MAPPINGS, TEMPLATES, ingest_set, write_all

ROOT = Path(__file__).resolve().parents[1]
CODES = {"L1", "L2", "L3", "L4", "L6", "L10", "L11", "L12", "overpaid", "underpaid"}


@pytest.fixture(scope="module")
def small():
    return build_dataset(load_gen_config(small=True))


@pytest.fixture(scope="module")
def written(small, tmp_path_factory):
    root = tmp_path_factory.mktemp("uc1")
    write_all(small, root)
    return root


def test_config_and_small_flag():
    full, sm = load_gen_config(), load_gen_config(small=True)
    assert full["targets"]["order_lines"] == 600 and sm["targets"]["order_lines"] == 60
    assert sm["targets"]["delivery_rows"] == 16500 and sm["targets"]["agencies"] == 3
    assert abs(sum(full["planted"]["weights"].values()) - 1) < 1e-9


def test_row_counts_within_10_percent(small):
    t, rows = small.cfg["targets"], small.stats["rows"]
    for table, key in [("orders", "order_lines"), ("delivery_1p", "delivery_rows"), ("as_run", "spots"),
                       ("invoices", "invoice_lines"), ("payments", "payments")]:
        assert abs(rows[table] - t[key]) <= 0.10 * t[key], (table, rows[table], t[key])
    assert small.tables["orders"]["order_id"].nunique() == t["orders"]
    assert small.tables["orders"]["advertiser_id"].nunique() <= t["advertisers"]
    assert len(small.tables["orders"]["agency_id"].dropna().unique()) <= 3
    dates = small.tables["delivery_1p"]["date"]
    assert min(dates).isoformat() >= "2027-01-01" and max(dates).isoformat() <= "2027-03-31"


def test_planted_total_is_3_to_5_percent_of_billings(small):
    tf = small.truth.to_frame()
    gaps = tf[~tf["gap_code"].isin(["overpaid", "underpaid"])]["expected_gap_amt"].sum()
    billed = small.tables["invoices"]["billed_amount"].sum()
    assert 3.0 <= 100 * gaps / billed <= 5.0, 100 * gaps / billed
    assert abs(100 * gaps / billed - small.stats["planted_pct"]) < 0.01


def test_truth_covers_all_codes_and_columns(small, written):
    tf = small.truth.to_frame()
    assert set(tf["gap_code"]) == CODES and list(tf.columns) == TRUTH_COLUMNS
    assert (tf["expected_gap_amt"] > 0).all()
    on_disk = pd.read_csv(written / "truth" / "planted_gaps.csv")
    assert list(on_disk.columns) == TRUTH_COLUMNS and len(on_disk) == len(tf)
    lines = set(small.tables["orders"]["order_line_id"])
    assert set(tf["order_line_id"]) <= lines


def test_same_seed_repeats():
    a = build_dataset(load_gen_config(small=True))
    b = build_dataset(load_gen_config(small=True))
    assert a.stats == b.stats
    pd.testing.assert_frame_equal(a.tables["invoices"], b.tables["invoices"])


def test_normal_noise_and_planted_signals(small):
    d1 = small.tables["delivery_1p"].groupby("ad_server_line_id")["impressions"].sum().astype(float)
    d3 = small.tables["verification_3p"].groupby("ad_server_line_id")["measured_impressions"].sum().astype(float)
    gap = ((d1 - d3) / d1 * 100)
    assert (gap > 0).all() and (gap < 8).mean() > 0.85   # most lines carry the 1-4% noise; the rest are planted L3/L4 lines (53 lines at small scale, so the share moves with the stream)
    tf = small.truth.to_frame()
    inv = small.tables["invoices"]
    # L12: planted invoice lines have a missing or unknown order reference
    unknown = ~inv["order_line_id"].isin(set(small.tables["orders"]["order_line_id"]))
    assert unknown.sum() == (tf["gap_code"] == "L12").sum()
    # overpaid: payments exceed billed on those invoices only
    billed = inv.groupby("invoice_id")["billed_amount"].sum().round(2)
    paid = small.tables["payments"].groupby("remittance_invoice_id")["amount"].sum().round(2)
    diff = (paid - billed).round(2)
    assert (diff > 0).sum() == (tf["gap_code"] == "overpaid").sum()
    # underpaid: 3-5 invoices paid short by 0.3-6% of the invoice, each above the $1 rounding tolerance
    under = tf[tf["gap_code"] == "underpaid"]
    assert 3 <= len(under) <= 5 and (diff < 0).sum() == len(under)
    short = (-diff[diff < 0])
    pct = short / billed[short.index] * 100
    assert (short > 1.0).all() and (pct > 0.29).all() and (pct < 6.01).all()
    assert sorted(short.round(2)) == sorted(under["expected_gap_amt"].round(2))


def test_files_written(written, small):
    for t in TABLES:
        assert (written / "standard" / f"{t}.csv").exists()
    assert (written / "client_x" / "client_x_recipe.yaml").exists()
    assert len(list((written / "client_x").glob("orders_*.csv"))) == 3     # split by channel
    assert len(list((written / "pdf_legacy").glob("*.pdf"))) == min(20, len(small.station_invoices))
    assert (written / "pdf_legacy" / "STN-0001.pdf").read_bytes().startswith(b"%PDF")


def test_standard_and_client_x_ingest_identically(written, small):
    std, cx = ingest_set(written, "standard"), ingest_set(written, "client_x")
    for t in TABLES:
        a, ra = std[t]
        b, rb = cx[t]
        assert len(ra) == 0 and len(rb) == 0, (t, rb.get("reject_reason", pd.Series()).head(2).tolist())
        assert len(a) == len(b) == len(small.tables[t]), t
        for c in a.columns:
            if pd.api.types.is_numeric_dtype(a[c]) and a[c].dtype != bool:
                assert round(float(a[c].sum()), 2) == round(float(b[c].sum()), 2), (t, c)
        key = list(a.columns)
        pd.testing.assert_frame_equal(a.sort_values(key).reset_index(drop=True),
                                      b.sort_values(key).reset_index(drop=True), check_dtype=False)


def test_messy_format_and_value_maps():
    df = pd.DataFrame({"n": [1500000.0, None], "p": [15.0, 12.5], "k": ["a", "b"]})
    out = messy.make_messy(df, {"format_columns": {"n": "{:,.0f}", "p": "{:.2f}%"},
                                "value_maps_out": {"k": {"a": "Alpha"}}, "rename": {"k": "Key"}})[0][1]
    assert out["n"].tolist() == ["1,500,000", ""] and out["p"].tolist() == ["15.00%", "12.50%"]
    assert out["Key"].tolist() == ["Alpha", "b"]


def test_load_sql_casts_match_silver_ddl():
    ddl = (ROOT / "sql/uc1/ddl/10_silver.sql").read_text(encoding="utf-8")
    ddl = ddl.replace("net_rate DECIMAL", "gross_rate DECIMAL")  # renamed by 80_rename_net_rate_to_gross_rate.sql
    assert "RENAME COLUMN net_rate TO gross_rate" in (ROOT / "sql/uc1/ddl/80_rename_net_rate_to_gross_rate.sql").read_text(encoding="utf-8")
    load = (ROOT / "sql/uc1/load/10_load_silver.sql").read_text(encoding="utf-8")
    stmts = split_statements(render_sql(load, {"catalog": "c", "schema": "s", "source_dir": "/v"}))
    assert len(stmts) == 13
    for m in re.finditer(r"^\s*(\w+) (DECIMAL\(\d+,\d+\))", ddl, re.M):
        assert f"CAST({m.group(1)} AS {m.group(2)}) AS {m.group(1)}" in load, m.group(0)
    assert "DECIMAL(18,2)" in load and "FLOAT" not in load.upper()


def test_every_table_has_both_mappings():
    for variant in ("standard", "client_x"):
        for t in TABLES:
            m = yaml.safe_load((MAPPINGS / variant / f"{t}.yaml").read_text(encoding="utf-8"))
            assert m["target_template"] == t and (TEMPLATES / f"{t}.yaml").exists()


def test_placement_key_unique_and_matches_template(small):
    d1 = small.tables["delivery_1p"]
    assert list(d1.columns) == ["date", "ad_server_line_id", "placement_id", "impressions", "clicks"]
    assert not d1.duplicated(["date", "ad_server_line_id", "placement_id"]).any()
    assert d1["placement_id"].notna().all()
    assert d1.groupby(["date", "ad_server_line_id"]).size().eq(small.cfg["delivery_splits"]).all()


def test_gross_rate_and_billing_formula(small):
    o = small.tables["orders"]
    assert "gross_rate" in o.columns and "net_rate" not in o.columns
    # a normal digital line-month bills units x gross_rate / 1000 x (1 - commission%)
    inv = small.tables["invoices"].merge(o, on="order_line_id", how="inner", suffixes=("", "_o"))
    ok = inv[(inv["rate_type"] == "cpm") & (inv["rate_used"] == inv["gross_rate"])
             & (inv["commission_pct_used"].fillna(0) == inv["agency_commission_pct"].fillna(0))
             & inv["billed_units"].notna()]
    assert len(ok) > 20
    calc = (ok["billed_units"] / 1000 * ok["gross_rate"] * (1 - ok["agency_commission_pct"].fillna(0) / 100)).round(2)
    assert (calc - ok["billed_amount"]).abs().lt(0.011).all()


def test_ddl_files_for_placement_and_rename_are_alter_only():
    add = (ROOT / "sql/uc1/ddl/70_add_placement_id.sql").read_text(encoding="utf-8")
    ren = (ROOT / "sql/uc1/ddl/80_rename_net_rate_to_gross_rate.sql").read_text(encoding="utf-8")
    assert "ADD COLUMN placement_id STRING" in add
    assert "RENAME COLUMN net_rate TO gross_rate" in ren
    for t in (add, ren):
        stmts = " ".join(split_statements(t)).upper()
        assert "DROP" not in stmts


def test_rename_rerun_is_skipped_but_other_errors_raise():
    from core.ddl import run_ddl

    class Fake:
        def __init__(self, err):
            self.err = err

        def sql(self, s):
            if "RENAME COLUMN" in s and self.err:
                raise RuntimeError(self.err)
            return self

        def collect(self):
            return []

    d = ROOT / "sql/uc1/ddl"
    assert run_ddl(Fake("[UNRESOLVED_COLUMN] A column net_rate cannot be resolved"), "c", "s", d) == []
    with pytest.raises(RuntimeError):
        run_ddl(Fake("syntax error near RENAME"), "c", "s", d)


def test_add_column_rerun_is_skipped():
    from core.ddl import run_ddl

    class Fake:
        def sql(self, s):
            if "ADD COLUMN" in s:
                raise RuntimeError("[FIELD_ALREADY_EXISTS] Column placement_id already exists")
            return self

        def collect(self):
            return []

    assert run_ddl(Fake(), "c", "s", ROOT / "sql/uc1/ddl") == []
