"""UC1 scoring suites (pure pandas). Truth comes from generator parameters, never from engine output; floors are fixed before a run.

Suites: gaps (per code + ALL, truth source planted | noise), size_band (recall by gap size as % of the line-month's billable $),
decoys (share wrongly flagged per looks_like_code), noise (findings on lines with no truth gap and no decoy), confidence
(precision by confidence band). Decoy rows are scored only in the decoy suite; findings that match a noise-source truth row are
shown under truth_source = noise and are not counted against precision.
"""
from __future__ import annotations

import pandas as pd

from core.eval import score

KEYS = ["order_line_id", "invoice_period"]
SIZE_BANDS = [("under 5%", 0, 5), ("5-20%", 5, 20), ("over 20%", 20, float("inf"))]
CONF_BANDS = [("high", 0.85, 1.01), ("medium", 0.60, 0.85), ("low", -1.0, 0.60)]
# Floors, fixed before any hard-mode run.
FLOORS = {"hard": {"recall": 0.85, "precision": 0.80, "amount_recall": 0.90, "decoy_flagged_max": 0.10},
          "clean": {"recall": 1.0, "precision": 1.0, "amount_recall": 1.0, "decoy_flagged_max": 0.0}}


def _n(df):
    out = df.copy()
    for c in KEYS:
        out[c] = out[c].astype(str).str[:10]
    return out


def _row(suite, segment, code, source, planted, found, tp, ap=0.0, af=0.0):
    return {"suite": suite, "segment": segment, "code": code, "truth_source": source, "planted": int(planted),
            "found": int(found), "true_positives": int(tp),
            "recall": tp / planted if planted else None, "precision": tp / found if found else None,
            "amount_planted": round(float(ap), 2), "amount_found": round(float(af), 2)}


def _keys(df, code_col=None):
    cols = KEYS + ([code_col] if code_col else [])
    return set(tuple(map(str, r)) for r in df[cols].values) if len(df) else set()


def score_all(findings, truth, decoys, ledger) -> list[dict]:
    """findings: order_line_id, invoice_period, gap_code, gap_amt, confidence. truth: + expected_gap_amt, source.
    decoys: order_line_id, invoice_period, looks_like_code. ledger: order_line_id, invoice_period, billable_amt."""
    f = _n(findings.dropna(subset=["order_line_id"]).drop_duplicates(KEYS + ["gap_code"]))
    t = _n(truth)
    t["source"] = t["source"].fillna("planted")
    d = _n(decoys)
    planted, noise_t = t[t["source"] == "planted"], t[t["source"] == "noise"]
    f["_k"] = [tuple(map(str, r)) for r in f[KEYS + ["gap_code"]].values]
    all_k = set(f["_k"])
    is_decoy = f["_k"].isin(_keys(d, "looks_like_code"))
    is_noise_t = f["_k"].isin(_keys(noise_t, "gap_code")) & ~is_decoy
    f_plant = f[~is_decoy & ~is_noise_t]          # findings scored against planted gaps

    rows = []
    per_code, overall = score(f_plant, planted, keys=KEYS, code_col="gap_code", truth_code_col="gap_code",
                              amount_col="gap_amt", truth_amount_col="expected_gap_amt")
    for r in [*per_code.to_dict("records"), overall]:
        rows.append(_row("gaps", None, r["code"], "planted", r["planted"], r["found"], r["matched"],
                         r["planted_amount"], r["found_amount"]))
    for code in sorted(set(noise_t["gap_code"])) + (["ALL"] if len(noise_t) else []):
        nt = noise_t if code == "ALL" else noise_t[noise_t["gap_code"] == code]
        hit = f[is_noise_t & f["_k"].isin(_keys(nt, "gap_code"))]
        rows.append(_row("gaps", None, code, "noise", len(nt), len(hit), len(hit),
                         pd.to_numeric(nt["expected_gap_amt"]).sum(), pd.to_numeric(hit["gap_amt"]).sum()))

    # size bands: recall of planted gaps by gap $ as a share of the line-month billable $
    bill = _n(ledger)[KEYS + ["billable_amt"]].drop_duplicates(KEYS)
    pt = planted.merge(bill, on=KEYS, how="left")
    billable = pd.to_numeric(pt["billable_amt"])
    pt["pct"] = pd.to_numeric(pt["expected_gap_amt"]) * 100 / billable.where(billable > 0)
    hit_k = _keys(f_plant, "gap_code")
    pt["hit"] = [tuple(map(str, r)) in hit_k for r in pt[KEYS + ["gap_code"]].values]
    amt = pd.to_numeric(pt["expected_gap_amt"])
    for name, lo, hi in SIZE_BANDS:
        m = (pt["pct"] >= lo) & (pt["pct"] < hi)
        rows.append(_row("size_band", name, "ALL", "planted", m.sum(), (m & pt["hit"]).sum(), (m & pt["hit"]).sum(),
                         amt[m].sum(), amt[m & pt["hit"]].sum()))
    m = pt["pct"].isna()
    if m.any():
        rows.append(_row("size_band", "no billable $", "ALL", "planted", m.sum(), (m & pt["hit"]).sum(), (m & pt["hit"]).sum()))

    # decoys: share wrongly flagged per looks_like_code (a finding on the decoy's line-month with the code it looks like)
    for code in sorted(set(d["looks_like_code"])) + (["ALL"] if len(d) else []):
        dd = d if code == "ALL" else d[d["looks_like_code"] == code]
        flagged = sum(tuple(map(str, r)) in all_k for r in dd[KEYS + ["looks_like_code"]].values)
        rows.append(_row("decoys", code, code, None, len(dd), flagged, flagged))

    # noise: findings on lines with no truth gap (planted or noise) and no decoy
    truth_lines = _keys(t) | _keys(d)
    nz = f[[tuple(map(str, r)) not in truth_lines for r in f[KEYS].values]]
    rows.append(_row("noise", None, "ALL", None, 0, len(nz), 0, 0, pd.to_numeric(nz["gap_amt"]).sum()))
    for code, g in nz.groupby("gap_code"):
        rows.append(_row("noise", None, code, None, 0, len(g), 0, 0, pd.to_numeric(g["gap_amt"]).sum()))

    # confidence: precision by band over findings scored against planted gaps
    tpk = _keys(planted, "gap_code")
    conf = pd.to_numeric(f_plant["confidence"], errors="coerce")
    for name, lo, hi in CONF_BANDS:
        g = f_plant[(conf >= lo) & (conf < hi)]
        rows.append(_row("confidence", name, "ALL", None, 0, len(g), sum(k in tpk for k in g["_k"])))
    return rows


def headline(rows) -> dict:
    g = next(r for r in rows if r["suite"] == "gaps" and r["code"] == "ALL" and r["truth_source"] == "planted")
    dec = next((r for r in rows if r["suite"] == "decoys" and r["code"] == "ALL"), None)
    return {"recall": g["recall"] or 0.0, "precision": g["precision"] or 0.0,
            "amount_recall": (g["amount_found"] / g["amount_planted"]) if g["amount_planted"] else 0.0,
            "decoy_flagged": (dec["found"] / dec["planted"]) if dec and dec["planted"] else 0.0}


def floors_met(rows, mode: str) -> bool:
    h, f = headline(rows), FLOORS[mode]
    return (h["recall"] >= f["recall"] and h["precision"] >= f["precision"] and h["amount_recall"] >= f["amount_recall"]
            and h["decoy_flagged"] <= f["decoy_flagged_max"])
