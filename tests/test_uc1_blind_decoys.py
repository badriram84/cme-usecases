"""Blind decoys (gen/decoys_blind.py): legitimate look-alikes with evidence only in source rows; hard mode only."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent))

import uc1_digest  # noqa: E402
from uc1_ad_revenue.gen import decoys_blind  # noqa: E402
from uc1_ad_revenue.gen.model import build_dataset, load_gen_config  # noqa: E402
from uc1_ad_revenue.gen.writer import ingest_set, write_all  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def hard():
    return build_dataset(load_gen_config(small=True, hard_mode=True))


@pytest.fixture(scope="module")
def blind(hard):
    d = hard.decoys
    return d[d["decoy_id"].str.startswith("B_")]


def test_every_registered_kind_produced_a_decoy(blind):
    kinds = set(blind["decoy_id"].str.rsplit("-", n=1).str[0].str[2:])
    assert {f.kind for f in decoys_blind.BLIND_KINDS} == kinds
    assert len(decoys_blind.BLIND_KINDS) >= 11 and blind["why_legit"].str.len().min() > 20


def test_decoys_do_not_overlap_planted_truth_or_each_other(hard, blind):
    tf = hard.truth.to_frame()
    truth = set(zip(tf["order_line_id"], tf["invoice_period"].astype(str)))
    keys = list(zip(blind["order_line_id"], blind["invoice_period"].astype(str)))
    assert not truth & set(keys)
    old = hard.decoys[~hard.decoys["decoy_id"].str.startswith("B_")]
    assert not set(zip(old["order_line_id"], old["invoice_period"].astype(str))) & set(keys)
    assert len(keys) == len(set(keys))


def test_evidence_is_in_source_rows(hard, blind):
    o, inv, pay = hard.tables["orders"].set_index("order_line_id"), hard.tables["invoices"], hard.tables["payments"]
    ids = lambda k: blind[blind["decoy_id"].str.startswith(f"B_{k}-")]
    assert o.loc[ids("L2_cap")["order_line_id"], "billing_cap_pct"].notna().all()
    assert o.loc[ids("L2_bonus")["order_line_id"], "bonus_units"].notna().all()
    assert (o.loc[ids("L10_seller_cancel")["order_line_id"], "cancelled_by"] == "seller").all()
    mg = hard.tables["makegoods"]
    assert mg["approval_type"].notna().sum() == len(ids("L6_preapproved")) > 0
    assert set(hard.tables["io_amendment"]["field"]) >= {"booked_units"}
    for r in ids("L12_normalized").itertuples():
        norm = lambda s: "".join(ch for ch in s.upper() if ch.isalnum()).replace("ORD", "")
        got = inv[(inv["period_start"].astype(str) == r.invoice_period) & inv["order_line_id"].notna()
                  & (inv["order_line_id"] != r.order_line_id)]["order_line_id"]
        assert any(g != r.order_line_id and int(norm(g)) == int(norm(r.order_line_id)) for g in got), r
    assert (pay["remittance_invoice_id"].str.contains("INV-.*[;,/].*INV-")).sum() == len(ids("PAY_two_invoices")) // 2 > 0
    assert pay["deduction_amount"].notna().sum() == len(ids("PAY_bank_fee")) > 0
    assert o["payment_tolerance_pct"].notna().any() and o["early_pay_discount_pct"].notna().any()
    cm = hard.tables["credit_memo"]
    assert cm["credit_memo_id"].str.startswith("CM-9").sum() == len(ids("PAY_credit_deduction")) > 0


def test_new_fields_pass_intake_validation(hard, tmp_path):
    write_all(hard, tmp_path)
    for t, (clean, rejects) in ingest_set(tmp_path, "standard").items():
        assert len(rejects) == 0, (t, rejects.get("reject_reason", pd.Series()).head(3).tolist())
        assert len(clean) == len(hard.tables[t]), t
    for col in ("billing_cap_pct", "early_pay_days", "cancelled_by"):
        assert col in ingest_set(tmp_path, "standard", ["orders"])["orders"][0].columns


def test_clean_mode_untouched_and_digest_pinned():
    import json
    assert uc1_digest.clean_digest() == json.loads((ROOT / "tests/fixtures/uc1_clean_digest.json").read_text(encoding="utf-8"))
    clean = build_dataset(load_gen_config(small=True, hard_mode=False))
    assert "billing_cap_pct" not in clean.tables["orders"].columns and not clean.decoys["decoy_id"].str.startswith("B_").any()


def test_switch_turns_a_kind_off():
    cfg = load_gen_config(small=True, hard_mode=True)
    cfg["hard"]["blind_decoys"]["kinds"]["L2_cap"] = False
    ds = build_dataset(cfg)
    assert not ds.decoys["decoy_id"].str.startswith("B_L2_cap-").any()
