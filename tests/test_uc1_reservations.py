"""Reservation registry: holdout on vs off on the same seed leaves truth and every truth source row untouched, and no
truth/decoy pair shares a line-month (payment codes keyed on an invoice's first line included)."""
import pandas as pd
import pytest

from uc1_ad_revenue.gen.model import build_dataset, load_gen_config
from uc1_ad_revenue.gen.reservations import Reservations, invoice_of


def _build(holdout, small):
    return build_dataset(load_gen_config(small=small, hard_mode=True, holdout=holdout))


def _rows(df):
    return set(map(tuple, df.astype(object).where(df.notna(), "NA").astype(str).values.tolist()))


@pytest.mark.parametrize("small", [True, False])
def test_holdout_does_not_touch_truth(small):
    off, on = _build(False, small), _build(True, small)
    tf = off.truth.to_frame()
    assert tf.equals(on.truth.to_frame())
    tk = set(zip(tf["order_line_id"], tf["invoice_period"].astype(str)))
    hd = on.decoys[~on.decoys["decoy_id"].isin(off.decoys["decoy_id"])]
    assert len(hd) > 0 or small           # the 10% data set has no room left for holdout decoys
    # overlap count 0: holdout vs truth, and all decoys (main, blind, noise, holdout) vs truth
    assert not tk & set(zip(hd["order_line_id"], hd["invoice_period"].astype(str)))
    assert not tk & set(zip(on.decoys["order_line_id"], on.decoys["invoice_period"].astype(str)))
    # truth recall cannot move if every source row behind a truth line-month or truth invoice is identical on and off
    inv = off.tables["invoices"].assign(ps=lambda d: d["period_start"].astype(str))
    inv["k"] = list(zip(inv["order_line_id"], inv["ps"]))
    truth_inv = set(inv.loc[inv["k"].isin(tk), "invoice_id"])
    ids = set(inv.loc[inv["invoice_id"].isin(truth_inv), "invoice_line_id"])
    a, b = off.tables["invoices"], on.tables["invoices"]
    assert _rows(a[a["invoice_line_id"].isin(ids)]) == _rows(b[b["invoice_line_id"].isin(ids)])
    a, b = off.tables["payments"], on.tables["payments"]
    m = lambda d: d["remittance_invoice_id"].isin(truth_inv)
    assert _rows(a[m(a)]) == _rows(b[m(b)])
    # line-level source rows (amendments, credit memos, makegoods, waivers) of every truth line are identical on and off
    tl = set(tf["order_line_id"])
    for t in ("io_amendment", "credit_memo", "makegoods", "fee_waiver"):
        a, b = off.tables[t], on.tables[t]
        assert _rows(a[a["order_line_id"].isin(tl)]) == _rows(b[b["order_line_id"].isin(tl)]), t
    orders = off.tables["orders"]
    asid = dict(zip(orders["ad_server_line_id"], orders["order_line_id"]))
    for t in ("delivery_1p", "verification_3p"):
        a, b = off.tables[t], on.tables[t]
        key = lambda d: list(zip(d["ad_server_line_id"].map(asid), pd.to_datetime(d["date"]).dt.strftime("%Y-%m-01")))
        sel = lambda d: d[[k in tk for k in key(d)]]
        assert _rows(sel(a)) == _rows(sel(b)), t


def test_registry_conflict_and_invoice_siblings():
    r = Reservations()
    assert r.reserve("ORD-1001-01", "2027-01-01", "truth", invoice=True)
    assert not r.reserve("ORD-1001-01", "2027-01-01", "decoy")
    assert ("ORD-1001-02", "2027-01-01") in r                 # same invoice
    assert ("ORD-1001-02", "2027-02-01") not in r             # other month
    r.sync(pd.DataFrame({"order_line_id": ["ORD-1005-01"], "invoice_period": ["2027-01-01"]}), "truth")
    assert ("ORD-1005-01", "2027-03-01") in r                # same line, other month
    assert ("ORD-1005-03", "2027-03-01") not in r             # other line of the order, other month
    assert invoice_of("ORD-1001-02", "2027-01-01") == ("ORD-1001", "2027-01-01")
