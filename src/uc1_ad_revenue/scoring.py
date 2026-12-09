"""UC1 scoring suites (pure pandas). Truth comes from generator parameters, never from engine output; floors are fixed before a run.

Suites: gaps (per code + ALL; truth_source 'all' = planted + noise-source truth, the gated numbers; 'planted' and 'noise' are the two
segments, shown separately), size_band (recall by gap size as % of the line-month's billable $), decoys (share wrongly flagged,
per looks_like_code and per decoy kind), noise (findings on lines with no truth gap and no decoy), confidence (precision by band).
Noise-source truth rows are real leaks: they count in recall and precision. Decoy rows are scored only in the decoy suite.
"""
from __future__ import annotations

import pandas as pd

from core.eval import score

KEYS = ["order_line_id", "invoice_period"]
SIZE_BANDS = [("under 5%", 0, 5), ("5-20%", 5, 20), ("over 20%", 20, float("inf"))]
CONF_BANDS = [("high", 0.85, 1.01), ("medium", 0.60, 0.85), ("low", -1.0, 0.60)]
# Floors, fixed before any hard-mode run.
# Clean is gated on recall and precision only ($ is reported, not gated).
FLOORS = {"hard": {"recall": 0.85, "precision": 0.80, "amount_recall": 0.90, "decoy_flagged_max": 0.10},
          "clean": {"recall": 1.0, "precision": 1.0}}


PAYMENT_CODES = ("overpaid", "underpaid")
MK = "_mk"      # the match key: invoice_id for payment codes, line + month for every other code


def _n(df):
    out = df.copy()
    out["order_line_id"] = out["order_line_id"].astype(str)
    out["invoice_period"] = out["invoice_period"].astype(str).str[:10]      # a date or timestamp text -> YYYY-MM-DD
    if "gap_code" in out.columns:
        out[MK] = match_key(out)
    return out


def match_key(df) -> pd.Series:
    """Payment findings are keyed by invoice_id in both truth and engine; other codes by order line + invoice month. A payment row with no
    invoice_id (frames from before the key existed) falls back to its line + month."""
    inv = df["invoice_id"] if "invoice_id" in df.columns else pd.Series(None, index=df.index, dtype=object)
    by_line = df["order_line_id"].astype(str) + "|" + df["invoice_period"].astype(str).str[:10]
    pay = df["gap_code"].isin(PAYMENT_CODES) & inv.notna()
    return by_line.where(~pay, "INV|" + inv.astype(str))


def _row(suite, segment, code, source, planted, found, tp, ap=0.0, af=0.0):
    return {"suite": suite, "segment": segment, "code": code, "truth_source": source, "planted": int(planted),
            "found": int(found), "true_positives": int(tp),
            "recall": tp / planted if planted else None, "precision": tp / found if found else None,
            "amount_planted": round(float(ap), 2), "amount_found": round(float(af), 2)}


def _keys(df, code_col=None):
    cols = KEYS + ([code_col] if code_col else [])
    return set(tuple(map(str, r)) for r in df[cols].values) if len(df) else set()


def score_all(findings, truth, decoys, ledger, any_findings=None) -> list[dict]:
    """findings: order_line_id, invoice_period, gap_code, gap_amt, confidence. truth: + expected_gap_amt, source.
    decoys: order_line_id, invoice_period, looks_like_code. ledger: order_line_id, invoice_period, billable_amt."""
    f = _n(findings.dropna(subset=["order_line_id"]))
    f = f.drop_duplicates([MK, "gap_code"])
    t = _n(truth)
    t["source"] = t["source"].fillna("planted")
    d_all = _n(decoys)
    # held-out decoys (written blind, scored once) are marked holdout: they join no main suite and no false-positive count; own "holdout" suite
    hold = d_all["holdout"].fillna(False).astype(bool) if "holdout" in d_all.columns else pd.Series(False, index=d_all.index)
    d, d_hold = d_all[~hold].copy(), d_all[hold].copy()
    planted, noise_t = t[t["source"] == "planted"], t[t["source"] == "noise"]
    f["_k"] = [tuple(map(str, r)) for r in f[KEYS + ["gap_code"]].values]      # line-month + code: decoys and noise are line-level
    all_k = set(f["_k"])
    af = _n(any_findings.dropna(subset=["order_line_id"])) if any_findings is not None else f       # every code incl. L13
    any_k = {tuple(map(str, r)) for r in af[KEYS].values}                                              # any code on the line-month (U1-D1)
    is_decoy = f["_k"].isin(_keys(d_all, "looks_like_code"))
    f["_tk"] = [(a, b) for a, b in zip(f[MK], f["gap_code"])]                  # truth match key + code
    f_plant = f[~is_decoy]                        # findings scored against all truth (planted + noise source)

    rows = []
    per_code, overall = score(f_plant, t, keys=[MK], code_col="gap_code", truth_code_col="gap_code",
                              amount_col="gap_amt", truth_amount_col="expected_gap_amt")
    for r in [*per_code.to_dict("records"), overall]:
        rows.append(_row("gaps", None, r["code"], "all", r["planted"], r["found"], r["matched"],
                         r["planted_amount"], r["found_amount"]))
    for src, seg in (("planted", planted), ("noise", noise_t)):      # the two segments: recall only (precision is in 'all')
        for code in sorted(set(seg["gap_code"])) + (["ALL"] if len(seg) else []):
            st = seg if code == "ALL" else seg[seg["gap_code"] == code]
            hit = f_plant[f_plant["_tk"].isin(set(zip(st[MK], st["gap_code"])))]
            if code != "ALL":
                hit = hit[hit["gap_code"] == code]
            r = _row("gaps", None, code, src, len(st), len(hit), len(hit),
                     pd.to_numeric(st["expected_gap_amt"]).sum(), pd.to_numeric(hit["gap_amt"]).sum())
            r["precision"] = None
            rows.append(r)

    # size bands: recall of planted gaps by gap $ as a share of the line-month billable $
    bill = _n(ledger)[KEYS + ["billable_amt"]].drop_duplicates(KEYS)
    pt = t.merge(bill, on=KEYS, how="left")
    billable = pd.to_numeric(pt["billable_amt"])
    pt["pct"] = pd.to_numeric(pt["expected_gap_amt"]) * 100 / billable.where(billable > 0)
    hit_k = set(f_plant["_tk"])
    pt["hit"] = [(a, b) in hit_k for a, b in zip(pt[MK], pt["gap_code"])]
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
    if "decoy_id" in d.columns and len(d):             # per decoy kind (the id prefix), e.g. L4_amend
        d["kind"] = d["decoy_id"].str.rsplit("-", n=1).str[0]
        for kind in sorted(set(d["kind"])):
            dd = d[d["kind"] == kind]
            flagged = sum(tuple(map(str, r)) in all_k for r in dd[KEYS + ["looks_like_code"]].values)
            rows.append(_row("decoys", kind, dd["looks_like_code"].iloc[0], None, len(dd), flagged, flagged))

    if len(d_hold):                                    # held-out decoys: share wrongly flagged per kind and overall (report only)
        d_hold["kind"] = d_hold["decoy_id"].str.rsplit("-", n=1).str[0]
        for kind in ["ALL", *sorted(set(d_hold["kind"]))]:
            dd = d_hold if kind == "ALL" else d_hold[d_hold["kind"] == kind]
            flagged = sum(tuple(map(str, r)) in all_k for r in dd[KEYS + ["looks_like_code"]].values)
            rows.append(_row("holdout", kind, "ALL" if kind == "ALL" else dd["looks_like_code"].iloc[0], None, len(dd), flagged, flagged))
            any_flagged = sum(tuple(map(str, r)) in any_k for r in dd[KEYS].values)      # any-code: a finding with any code on the decoy's line-month
            rows.append(_row("holdout_any", kind, "ALL" if kind == "ALL" else dd["looks_like_code"].iloc[0], None, len(dd), any_flagged, any_flagged))

    # noise: findings on lines with no truth gap (planted or noise) and no decoy
    truth_lines = _keys(t) | _keys(d_all)
    t_tk = set(zip(t[MK], t["gap_code"]))
    nz = f[[tuple(map(str, r)) not in truth_lines and tk not in t_tk for r, tk in zip(f[KEYS].values, f["_tk"])]]
    rows.append(_row("noise", None, "ALL", None, 0, len(nz), 0, 0, pd.to_numeric(nz["gap_amt"]).sum()))
    for code, g in nz.groupby("gap_code"):
        rows.append(_row("noise", None, code, None, 0, len(g), 0, 0, pd.to_numeric(g["gap_amt"]).sum()))

    # confidence: precision by band over findings scored against planted gaps
    tpk = set(zip(t[MK], t["gap_code"]))
    conf = pd.to_numeric(f_plant["confidence"], errors="coerce")
    for name, lo, hi in CONF_BANDS:
        g = f_plant[(conf >= lo) & (conf < hi)]
        rows.append(_row("confidence", name, "ALL", None, 0, len(g), sum(k in tpk for k in g["_tk"])))
    return rows


def headline(rows) -> dict:
    g = next(r for r in rows if r["suite"] == "gaps" and r["code"] == "ALL" and r["truth_source"] == "all")
    dec = next((r for r in rows if r["suite"] == "decoys" and r["code"] == "ALL"), None)
    return {"recall": g["recall"] or 0.0, "precision": g["precision"] or 0.0,
            "amount_recall": (g["amount_found"] / g["amount_planted"]) if g["amount_planted"] else 0.0,
            "decoy_flagged": (dec["found"] / dec["planted"]) if dec and dec["planted"] else 0.0}


def floors_met(rows, mode: str) -> bool:
    h, f = headline(rows), FLOORS[mode]
    return (h["recall"] >= f["recall"] and h["precision"] >= f["precision"]
            and h["amount_recall"] >= f.get("amount_recall", 0.0) and h["decoy_flagged"] <= f.get("decoy_flagged_max", 1.0))


def amount_diffs(findings, truth, top: int = 5):
    """Finding amount minus truth amount on matched (line-month, code) pairs, planted + noise truth. Returns (per_code, biggest)."""
    f = _n(findings.dropna(subset=["order_line_id"])).drop_duplicates([MK, "gap_code"])
    m = _n(truth).merge(f[[MK, "gap_code", "gap_amt"]], on=[MK, "gap_code"], how="inner")
    m["diff"] = pd.to_numeric(m["gap_amt"]) - pd.to_numeric(m["expected_gap_amt"])
    m["abs_diff"] = m["diff"].abs()
    per = (m.groupby("gap_code").agg(n=("diff", "size"), truth_usd=("expected_gap_amt", "sum"), found_usd=("gap_amt", "sum"),
                                     net_diff=("diff", "sum"), max_abs=("abs_diff", "max"), over_1usd=("abs_diff", lambda x: int((x > 1).sum())))
           .round(2).reset_index())
    cols = KEYS + ["gap_code", "expected_gap_amt", "gap_amt", "diff"]
    return per, m.sort_values("abs_diff", ascending=False).head(top)[cols].round(2)
