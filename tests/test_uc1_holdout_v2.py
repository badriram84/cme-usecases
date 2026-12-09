"""Holdout v2 decoys: every kind plants, ids carry H2_, no overlap with truth or other decoys, deterministic per seed."""
import pytest

from uc1_ad_revenue.gen.decoys_holdout_v2 import KINDS
from uc1_ad_revenue.gen.model import build_dataset, load_gen_config


# full size: the small set leaves one free line-month after truth (whole lines) and earlier decoys, so no kind can plant there
def _build():
    return build_dataset(load_gen_config(small=False, hard_mode=True, holdout="v2"))


@pytest.fixture(scope="module")
def ds():
    return _build()


def _h2(ds):
    return ds.decoys[ds.decoys["decoy_id"].str.startswith("H2_")]


def test_every_kind_plants(ds):
    h = _h2(ds)
    kinds = h["decoy_id"].str.rsplit("-", n=1).str[0]
    for name, code, _ in KINDS:
        sub = h[kinds == f"H2_{name}"]
        assert len(sub) >= 1, name
        assert set(sub["looks_like_code"]) == {code}
    assert not (~h["decoy_id"].str.startswith("H2_")).any()
    assert (h["why_legit"].str.len() > 0).all()
    assert h["why_legit"].nunique() >= len(KINDS)


def test_no_overlap(ds):
    tf = ds.truth.to_frame()
    tk = set(zip(tf["order_line_id"], tf["invoice_period"].astype(str)))
    keys = list(zip(ds.decoys["order_line_id"], ds.decoys["invoice_period"].astype(str)))
    assert len(keys) == len(set(keys))
    assert not tk & set(keys)
    assert not set(tf["order_line_id"]) & set(_h2(ds)["order_line_id"])


def test_invoice_lines_unique(ds):
    assert ds.tables["invoices"]["invoice_line_id"].is_unique


def test_deterministic(ds):
    again = _build()
    assert ds.decoys.equals(again.decoys)
    for t in ("invoices", "payments", "makegoods", "io_amendment", "credit_memo"):
        assert ds.tables[t].astype(str).equals(again.tables[t].astype(str)), t
