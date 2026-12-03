"""U1-4a.3 Part 0: payment findings keyed by invoice_id, one reservation registry, trims need explicit evidence, approvals cover their period."""
import re
from pathlib import Path

import pandas as pd

from uc1_ad_revenue import scoring
from uc1_ad_revenue.gen.model import build_dataset, load_gen_config

ROOT = Path(__file__).resolve().parents[1]


def test_payment_truth_key_integrity():
    """Every payment truth row names a real invoice, once; the engine key is the same invoice_id (scorer joins on it)."""
    for hard in (False, True):
        ds = build_dataset(load_gen_config(small=True, hard_mode=hard))
        tf = ds.truth.to_frame()
        pay = tf[tf["gap_code"].isin(["overpaid", "underpaid"])]
        assert len(pay) and pay["invoice_id"].notna().all()
        assert pay["invoice_id"].is_unique
        assert set(pay["invoice_id"]) <= set(ds.tables["invoices"]["invoice_id"])
        assert tf[~tf["gap_code"].isin(["overpaid", "underpaid"])]["invoice_id"].isna().all()


def test_scorer_joins_payment_codes_on_invoice_id():
    """The engine anchors a payment finding on the invoice's largest line, truth on its first line: same invoice_id still matches."""
    truth = pd.DataFrame([("ORD-1-01", "2027-01-01", "underpaid", 10.0, "planted", "INV-A"),
                          ("ORD-2-01", "2027-01-01", "L1", 5.0, "planted", None)],
                         columns=["order_line_id", "invoice_period", "gap_code", "expected_gap_amt", "source", "invoice_id"])
    find = pd.DataFrame([("ORD-1-02", "2027-01-01", "underpaid", 10.0, 0.95, "INV-A"),
                         ("ORD-2-01", "2027-01-01", "L1", 5.0, 0.9, None),
                         ("ORD-3-01", "2027-01-01", "underpaid", 7.0, 0.95, "INV-Z")],
                        columns=["order_line_id", "invoice_period", "gap_code", "gap_amt", "confidence", "invoice_id"])
    ledger = pd.DataFrame({"order_line_id": ["ORD-1-01"], "invoice_period": ["2027-01-01"], "billable_amt": [100.0]})
    dec = pd.DataFrame(columns=["decoy_id", "order_line_id", "invoice_period", "looks_like_code", "holdout"])
    rows = scoring.score_all(find, truth, dec, ledger)
    u = next(r for r in rows if r["suite"] == "gaps" and r["code"] == "underpaid" and r["truth_source"] == "all")
    assert (u["planted"], u["found"], u["true_positives"]) == (1, 2, 1)
    # same line, a different invoice: no match
    find2 = find.assign(invoice_id=["INV-B", None, "INV-Z"])
    u2 = next(r for r in scoring.score_all(find2, truth, dec, ledger) if r["suite"] == "gaps" and r["code"] == "underpaid" and r["truth_source"] == "all")
    assert u2["true_positives"] == 0


def test_no_module_keeps_a_used_flag():
    for f in (ROOT / "src" / "uc1_ad_revenue" / "gen").glob("*.py"):
        assert not re.search(r'\[\s*["\']used["\']\s*\]', f.read_text(encoding="utf-8")), f.name


def test_registry_claims_cover_every_plant_kind():
    ds = build_dataset(load_gen_config(small=False, hard_mode=True, holdout=True))
    tf = ds.truth.to_frame()
    tk = set(zip(tf["order_line_id"], tf["invoice_period"].astype(str)))
    dk = set(zip(ds.decoys["order_line_id"], ds.decoys["invoice_period"].astype(str)))
    line_truth = tf[~tf["gap_code"].isin(["overpaid", "underpaid"])]
    lk = set(zip(line_truth["order_line_id"], line_truth["invoice_period"].astype(str)))
    assert not lk & dk                                                        # overlap stays 0
    assert ds.decoys["decoy_id"].str.startswith("H_").any()


def test_makegood_approval_covers_only_its_own_period():
    sql = (ROOT / "sql" / "uc1" / "transform" / "20_ledger.sql").read_text(encoding="utf-8")
    assert "mg.shortfall_period" in sql.split("off_daypart_spots")[0]
    ds = build_dataset(load_gen_config(small=True, hard_mode=True))
    mg = ds.tables["makegoods"]
    ap = mg[mg["approval_type"].notna()]
    assert len(ap) and ap["shortfall_period"].notna().all()


def test_flight_trim_needs_an_end_date_amendment():
    cfg = load_gen_config(small=False, hard_mode=True, holdout=True)
    ds = build_dataset(cfg)
    trims = ds.decoys[ds.decoys["decoy_id"].str.startswith("H_L1_flight_trim")]
    assert len(trims)
    am = ds.tables["io_amendment"]
    am = am[am["field"] == "end_date"]
    assert set(trims["order_line_id"]) <= set(am["order_line_id"])
    orders = ds.tables["orders"].set_index("order_line_id")
    for lid in trims["order_line_id"]:     # the order keeps its booked end date: the trim is the amendment, not the booking shape
        assert pd.Timestamp(orders.loc[lid, "end_date"]) == pd.Timestamp(orders.loc[lid, "end_date"]) + pd.offsets.MonthEnd(0)


def test_payment_terms_never_sit_on_an_order_with_a_planted_payment_gap():
    """A tolerance or discount term on the order would make a planted short pay legitimate: the registry keeps them apart."""
    ds = build_dataset(load_gen_config(small=False, hard_mode=True, holdout=True))
    tf = ds.truth.to_frame()
    paid = {"ORD-" + i.split("-")[2] for i in tf[tf["gap_code"].isin(["overpaid", "underpaid"])]["invoice_id"]}
    o = ds.tables["orders"]
    termed = o[o.get("payment_tolerance_pct").notna() | o.get("early_pay_discount_pct").notna()]
    assert len(termed) and not (set(termed["order_line_id"].str.rsplit("-", n=1).str[0]) & paid)
