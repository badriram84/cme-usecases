import copy

import pytest

from core import gen as coregen
from uc1_ad_revenue.gen.decoys_holdout import plant_holdout
from uc1_ad_revenue.gen.model import (_assign_special, _build_line_months, _build_lines, build_dataset,
                                      load_gen_config)


@pytest.fixture(scope="module")
def base():
    cfg = load_gen_config(small=True, hard_mode=True)
    return cfg, build_dataset(cfg)


def _fresh(cfg, ds):
    s = int(cfg["seed"])
    months, _, _, lines = _build_lines(cfg, coregen.make_rng(s + 11))
    _assign_special(cfg, coregen.make_rng(s + 12), lines)
    lms = _build_line_months(cfg, coregen.make_rng(s + 13), months, lines)
    tables = {k: v.copy(deep=True) for k, v in ds.tables.items()}
    taken = lms[0]["reg"]                                   # the one registry: truth and every decoy so far are in it
    for fr, owner in ((ds.truth.to_frame(), "truth"), (ds.decoys, "decoy")):          # exact line-months, as the unit test always used
        for r in fr.itertuples():
            taken.reserve(r.order_line_id, str(r.invoice_period), owner)
    return lms, tables, taken


def _run(cfg, ds):
    lms, tables, taken = _fresh(cfg, ds)
    return plant_holdout(cfg, lms, tables, taken), tables


def test_holdout(base):
    cfg, ds = base
    for c in (cfg, {**cfg, "scale": 1.0}):
        out, t = _run(c, ds)
        n = max(1, round(8 * c["scale"]))
        kinds = {}
        for r in out:
            kinds[r["decoy_id"].rsplit("-", 1)[0]] = kinds.get(r["decoy_id"].rsplit("-", 1)[0], 0) + 1
        assert 6 <= len(kinds) <= 8 and max(kinds.values()) <= n
        ids = [r["decoy_id"] for r in out]
        assert len(set(ids)) == len(ids)
        assert len({(r["order_line_id"], r["invoice_period"]) for r in out}) == len(out)
        inv = t["invoices"]
        keys = {(a, str(b)) for a, b in zip(inv["order_line_id"], inv["period_start"])}
        assert all((r["order_line_id"], r["invoice_period"]) in keys for r in out)
        for k, df in t.items():
            assert list(df.columns) == list(ds.tables[k].columns), k
        assert not inv["invoice_line_id"].duplicated().any()
        assert not t["payments"]["payment_id"].duplicated().any()
        key = ["date", "ad_server_line_id", "placement_id"]
        assert int(t["delivery_1p"].duplicated(key).sum()) <= int(ds.tables["delivery_1p"].duplicated(key).sum())
        assert int(t["verification_3p"].duplicated(["date", "ad_server_line_id", "file_version"]).sum()) <=             int(ds.tables["verification_3p"].duplicated(["date", "ad_server_line_id", "file_version"]).sum())
        assert not t["credit_memo"]["credit_memo_id"].duplicated().any()
        assert (t["payments"]["amount"] >= 0).all()


def test_deterministic(base):
    cfg, ds = base
    a, ta = _run(cfg, ds)
    b, tb = _run(cfg, ds)
    assert a == b
    assert ta["payments"].equals(tb["payments"]) and ta["invoices"].equals(tb["invoices"])


def test_comm_amend_bills_every_affected_month(base):
    """U1-4a.4 Part 0: from the amendment's effective date every month of the line is billed at the new commission; earlier months keep the old one."""
    cfg, ds = base
    out, t = _run({**cfg, "scale": 1.0}, ds)
    amend = t["io_amendment"]
    amend = amend[amend["field"] == "commission"]
    decoys = [r for r in out if "comm_amend" in r["decoy_id"]]
    assert decoys
    inv = t["invoices"]
    for r in decoys:
        a = amend[(amend["order_line_id"] == r["order_line_id"]) & (amend["effective_date"].astype(str) == r["invoice_period"])]
        assert len(a) == 1
        new = float(a.iloc[0]["new_value"])
        rows = inv[inv["order_line_id"] == r["order_line_id"]]
        late = rows[rows["period_start"].astype(str) >= r["invoice_period"]]
        assert len(late) and (late["commission_pct_used"].astype(float) == new).all()
