"""Document model for the invoice PDFs: picks real invoices from the generated billing and as-run tables, builds each document's printed values,
and plants discrepancies. Truth (headers, lines, planted kinds) comes from these parameters, never from reading the PDFs back.
Planted kinds: rate_diff (PDF rate differs from billing), extra_spots (spots not in the as-run log), total_mismatch (PDF total disagrees with its own
lines: a document error, not a finding), decoy (same values written in another style: must not be flagged)."""
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from uc1_ad_revenue.gen.pdf_layouts import LAYOUTS

DOC_COLS = ["file", "kind", "layout", "invoice_id", "order_ref", "period_start", "period_end", "total", "n_lines"]
LINE_COLS = ["file", "line_no", "order_line_id", "spot_id", "air_ts", "units", "rate", "amount", "source_kind"]
PLANT_COLS = ["file", "kind", "invoice_id", "order_line_id", "invoice_period", "expected_gap_amt", "expect", "note"]


def _eligible(tables: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    inv, orders = tables["invoices"], tables["orders"]
    inv = inv[inv["order_line_id"].isin(orders["order_line_id"]) & ~inv["credit_memo_flag"] & (inv["billed_units"] > 0) & inv["rate_used"].notna()]
    inv = inv.merge(orders[["order_line_id", "order_id", "channel", "advertiser_name", "rate_type", "product", "agency_commission_pct"]], on="order_line_id")
    inv["comm"] = inv["commission_pct_used"].fillna(0.0)
    return inv, orders


def _digital(inv, cfg, rng, n):
    d = inv[(inv["channel"] != "linear") & (inv["rate_type"] == "cpm")]
    whole = inv.groupby("invoice_id")["invoice_line_id"].size()      # a digital document carries the whole invoice: every line digital, one commission
    ids = [i for i, g in d.groupby("invoice_id") if len(g) == whole[i] and len(g) <= cfg["max_digital_lines"] and g["comm"].nunique() == 1 and g["order_line_id"].is_unique]
    pick = [ids[i] for i in rng.permutation(len(ids))[:n]]
    out = []
    for i in pick:
        g = d[d["invoice_id"] == i].sort_values("invoice_line_id")
        lines = [{"order_line_id": r.order_line_id, "desc": str(r.product)[:26], "units": float(r.billed_units), "rate": float(r.rate_used), "basis": "cpm",
                  "amount": round(float(r.billed_units) / 1000.0 * float(r.rate_used), 2)} for r in g.itertuples()]
        h = g.iloc[0]
        out.append({"kind": "digital", "invoice_id": i, "order_ref": h["order_id"], "seller": "Northfield Digital Sales", "advertiser": h["advertiser_name"],
                    "period_start": h["period_start"], "period_end": h["period_end"], "commission_pct": float(h["comm"]), "lines": lines,
                    "billed_total": round(float(g["billed_amount"].sum()), 2), "billed_line": g.iloc[0]})
    return out


def _station(inv, as_run, cfg, rng, n):
    lin = inv[inv["channel"] == "linear"].copy()
    ar = as_run[as_run["status"] != "preempted"].copy()
    ar["m"] = ar["air_datetime"].dt.strftime("%Y-%m")
    lin["m"] = pd.to_datetime(lin["period_start"]).dt.strftime("%Y-%m")
    out, lo, hi = [], cfg["station_min_spots"], cfg["station_max_spots"]
    for j in rng.permutation(len(lin)):
        if len(out) >= n:
            break
        r = lin.iloc[int(j)]
        s = ar[(ar["order_line_id"] == r["order_line_id"]) & (ar["m"] == r["m"])].sort_values("air_datetime")
        if len(s) < lo:
            continue
        s = s.iloc[:hi]                                  # the line-month's spot run, in air order (a full month spans 1-4 pages)
        lines = [{"order_line_id": r["order_line_id"], "air": x.air_datetime.to_pydatetime(), "spot_id": x.ad_id, "rate": round(float(r["rate_used"]), 6), "amount": round(float(r["rate_used"]), 6),
                  "units": 1.0, "basis": "unit"} for x in s.itertuples()]
        out.append({"kind": "station", "invoice_id": r["invoice_id"], "order_ref": r["order_line_id"], "seller": str(r.get("station") or "KFAKE") + " Television",
                    "advertiser": r["advertiser_name"], "period_start": lines[0]["air"].date(), "period_end": lines[-1]["air"].date(), "commission_pct": 0.0,
                    "lines": lines, "billed_line": r, "as_run_all": ar[ar["order_line_id"] == r["order_line_id"]]})
    return out


def _finish(doc, total_printed=None):
    doc["subtotal"] = round(sum(x["amount"] for x in doc["lines"]), 2)
    doc["commission"] = round(doc["subtotal"] * doc["commission_pct"] / 100.0, 2)
    doc["total"] = total_printed if total_printed is not None else round(doc["subtotal"] - doc["commission"], 2)


def _plant(doc, kind, cfg, rng, plants):
    bl = doc["billed_line"]
    per = str(pd.Timestamp(bl["period_start"]).replace(day=1).date())
    rec = {"invoice_id": doc["invoice_id"], "order_line_id": bl["order_line_id"], "invoice_period": per, "expected_gap_amt": 0.0, "expect": "none", "note": ""}
    lo, hi = cfg["rate_diff_pct"]
    if kind == "rate_diff":
        pct = float(rng.uniform(lo, hi)) * (1 if rng.random() < 0.5 else -1)
        ln = doc["lines"][0]
        for x in (doc["lines"] if doc["kind"] == "station" else [ln]):
            x["rate"] = round(x["rate"] * (1 + pct / 100), 2)
            x["amount"] = x["rate"] if doc["kind"] == "station" else round(x["units"] / 1000.0 * x["rate"], 2)
        units, base = float(bl["billed_units"]), float(bl["rate_used"])
        per_unit = (units / 1000.0 if bl["rate_type"] == "cpm" else units)
        gap = abs(ln["rate"] - base) * per_unit * (1 - doc["commission_pct"] / 100.0)
        rec.update(expected_gap_amt=round(gap, 2), expect="finding", note=f"PDF rate {ln['rate']} vs billing {base}")
    elif kind == "extra_spots":
        have = set(doc["as_run_all"]["air_datetime"])
        ids = list(doc["as_run_all"]["ad_id"].unique())
        first = pd.Timestamp(doc["lines"][0]["air"])
        extra = []
        while len(extra) < cfg["extra_spots"]:
            t = (first + timedelta(minutes=int(rng.integers(5, 600)), seconds=int(rng.integers(1, 59)))).to_pydatetime()
            if pd.Timestamp(t) in have or any(e["air"] == t for e in extra):
                continue
            extra.append({"order_line_id": bl["order_line_id"], "air": t, "spot_id": str(rng.choice(ids)), "rate": doc["lines"][0]["rate"], "amount": doc["lines"][0]["rate"],
                          "units": 1.0, "basis": "unit", "extra": True})
        doc["lines"] = sorted(doc["lines"] + extra, key=lambda x: x["air"])
        doc["period_start"], doc["period_end"] = doc["lines"][0]["air"].date(), doc["lines"][-1]["air"].date()
        rec.update(expected_gap_amt=round(sum(e["amount"] for e in extra), 2), expect="finding", note=f"{len(extra)} spots not in the as-run log")
    _finish(doc)
    if kind == "total_mismatch":
        delta = float(rng.uniform(*cfg["total_mismatch_usd"]))
        _finish(doc, round(doc["total"] + delta, 2))
        rec.update(expect="review_queue", note=f"printed total off by {delta:.2f}")
    plants.append({"kind": kind, **rec})


def build_docs(tables: dict, cfg: dict, seed: int):
    """Returns (docs, planted rows, doc truth rows, line truth rows). `cfg` is the gen section of config/uc1/docs.yaml."""
    rng = np.random.default_rng(seed + 4501)
    inv, _ = _eligible(tables)
    dig = _digital(inv, cfg, rng, cfg["digital"])
    st = _station(inv[~inv["invoice_id"].isin([d["invoice_id"] for d in dig])], tables["as_run"], cfg, rng, cfg["station"])
    docs, plants = [], []
    for kind_docs, typ in ((st, "station"), (dig, "digital")):
        plan = [k for k, n in cfg["planted"][typ].items() for _ in range(n)] + ["decoy"] * cfg["decoys"][typ]
        for i, d in enumerate(kind_docs):
            what = plan[i] if i < len(plan) else None
            if what and what != "decoy":
                _plant(d, what, cfg, rng, plants)
            else:
                _finish(d, d["billed_total"] if typ == "digital" else None)
                if what == "decoy":
                    d["decoy"] = True
                    if typ == "station" and sum(1 for x in docs if x.get("break_at")) < cfg["page_break_decoys"]:
                        d["break_at"] = cfg["page_break_after_rows"]      # the spot table breaks to a new page after this many rows
                    bl = d["billed_line"]
                    plants.append({"kind": "decoy", "invoice_id": d["invoice_id"], "order_line_id": bl["order_line_id"], "expected_gap_amt": 0.0, "expect": "none",
                                   "invoice_period": str(pd.Timestamp(bl["period_start"]).replace(day=1).date()), "note": "same values, other style" + (", page break mid-table" if d.get("break_at") else "")})
            docs.append(d)
    names = list(cfg["layouts"])
    for i, d in enumerate(docs):
        d["layout"] = names[i % len(names)]
        d["file"] = f"{'STN' if d['kind'] == 'station' else 'DIG'}-{d['invoice_id']}-{i + 1:02d}.pdf"
    byfile = {d["file"]: d for d in docs}
    ptr = {(p["invoice_id"], p["order_line_id"]): p for p in plants}
    for d in docs:
        p = ptr.get((d["invoice_id"], d["billed_line"]["order_line_id"]))
        if p:
            p["file"] = d["file"]
    doc_rows = [{"file": d["file"], "kind": d["kind"], "layout": d["layout"], "invoice_id": d["invoice_id"], "order_ref": d["order_ref"],
                 "period_start": str(d["period_start"]), "period_end": str(d["period_end"]), "total": d["total"], "n_lines": len(d["lines"])} for d in docs]
    line_rows = [{"file": d["file"], "line_no": n, "order_line_id": x["order_line_id"], "spot_id": x["spot_id"] if d["kind"] == "station" else None,
                  "air_ts": x["air"].strftime("%Y-%m-%d %H:%M:%S") if d["kind"] == "station" else None, "units": x["units"], "rate": x["rate"], "amount": x["amount"],
                  "source_kind": "spot" if d["kind"] == "station" else "item"} for d in docs for n, x in enumerate(d["lines"], 1)]
    return docs, [{c: p.get(c) for c in PLANT_COLS} for p in plants], doc_rows, line_rows
