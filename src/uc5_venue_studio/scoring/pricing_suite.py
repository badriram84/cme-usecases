"""Pricing scorer suites: the planted-only line (pricing_planted) and the oracle line (pricing) with precision at N, $-weighted
recall, sigma table and the merge-rule row. Pure functions on frames; no Spark."""
import numpy as np
import pandas as pd

from uc5_venue_studio.scoring.rows import _row

PLANTED_TO_DIRECTION = {"over": "decrease", "under": "increase"}

GAP_BANDS = [("GAP_LT15", "gap under 15%", 0.0, 15.0), ("GAP_15_25", "gap 15-25%", 15.0, 25.0), ("GAP_GE25", "gap 25% and over", 25.0, float("inf"))]
def _drop_pairs(df: pd.DataFrame, pairs: set) -> tuple[pd.DataFrame, int]:
    if not pairs or df.empty:
        return df, 0
    hit = pd.Series(list(zip(df["event_id"], df["section"])), index=df.index).isin(pairs)
    return df[~hit], int(hit.sum())


def pricing_rows(signals: pd.DataFrame, truth: pd.DataFrame, targets: dict, excluded: set | None = None,
                 stakes: pd.DataFrame | None = None) -> list[tuple]:
    """Planted over-priced sections should get a decrease, under-priced an increase. Recall = planted pairs with the right
    direction / planted; precision = right-direction recommendations / all decrease+increase recommendations.
    excluded: (event, section) pairs planted for a guardrail scenario; dropped from truth and findings (scored in the guardrails suite).
    Also: recall and precision by planted gap size (GAP_*; band precision = right-direction findings on sections planted in the band /
    all findings on them) and $-weighted recall (RECALL_USD): value at stake = gap % x average face price x unsold seats
    (stakes: event_id, section, avg_face, unsold)."""
    sig_all = signals[signals["direction"].isin(["decrease", "increase"])][["event_id", "section", "direction"]]
    truth, n_t_out = _drop_pairs(truth, excluded or set())
    s, n_s_out = _drop_pairs(sig_all, excluded or set())
    t = truth.assign(expected=truth["planted"].map(PLANTED_TO_DIRECTION))
    out = []

    def hits(sub_t, sub_s):
        return sub_t.merge(sub_s, left_on=["event_id", "section", "expected"], right_on=["event_id", "section", "direction"])

    for code, sub_t, sub_s in [("over", t[t["planted"] == "over"], s[s["direction"] == "decrease"]),
                               ("under", t[t["planted"] == "under"], s[s["direction"] == "increase"]),
                               ("ALL", t, s)]:
        hit = hits(sub_t, sub_s)
        rec = len(hit) / len(sub_t) if len(sub_t) else None
        prec = len(hit) / len(sub_s) if len(sub_s) else None
        out.append(_row("pricing_planted", code, len(sub_t), len(sub_s), len(hit), rec, prec, True))
    if "magnitude_pct" in t.columns:
        for code, label, lo, hi in GAP_BANDS:
            sub_t = t[(t["magnitude_pct"] >= lo) & (t["magnitude_pct"] < hi)]
            on_band = s.merge(sub_t[["event_id", "section"]], on=["event_id", "section"])
            hit = hits(sub_t, s)
            out.append(_row("pricing_planted", code, len(sub_t), len(on_band), len(hit), len(hit) / len(sub_t) if len(sub_t) else None,
                            len(hit) / len(on_band) if len(on_band) else None, True,
                            detail=f"{label}: recall = planted sections in the band with the right direction; precision = right "
                                   f"direction / all findings on sections planted in the band (informational)"))
        if stakes is not None:
            v = t.merge(stakes, on=["event_id", "section"], how="left")
            v["value"] = v["magnitude_pct"] / 100.0 * v["avg_face"].fillna(0) * v["unsold"].fillna(0).clip(lower=0)
            got = hits(v, s)[["event_id", "section"]].assign(_hit=1)
            v = v.merge(got, on=["event_id", "section"], how="left")
            total, caught = float(v["value"].sum()), float(v.loc[v["_hit"].notna(), "value"].sum())
            out.append(_row("pricing_planted", "RECALL_USD", len(t), len(s), int(v["_hit"].notna().sum()), None, None, True,
                            caught / total if total else None,
                            detail=f"$-weighted recall: value at stake = gap % x average face x unsold seats; caught ${caught:,.0f} of ${total:,.0f}"))
    out.append(_row("pricing_planted", "SCOPE_EXCLUDED", n_t_out, n_s_out, 0, None, None, True,
                    detail=f"{n_t_out} planted sections and {n_s_out} findings moved to the guardrails suite (planted for a guardrail scenario)"))
    return out


SIGMAS = (1.5, 2.0, 2.5, 3.0)
ORACLE_BANDS = [("15_20", 15.0, 20.0), ("20_25", 20.0, 25.0), ("25_35", 25.0, 35.0), ("35_UP", 35.0, float("inf"))]


def oracle_rows(signals: pd.DataFrame, oracle: pd.DataFrame, targets: dict, excluded: set | None = None,
                stakes: pd.DataFrame | None = None) -> list[tuple]:
    """Pricing scored against the generator's value model (truth/pricing_oracle): a section is material when |gap_pct| >=
    targets['material_gap_pct']; the right call is a decrease for a negative gap, an increase for a positive one.
    ORACLE_ALL: recall = right-direction flags on material sections / material sections; precision = right-direction flags /
    all flags (a flag on a section that is not materially off is a false positive).
    P_AT_N: of the N flags with the most money at stake (|engine raw change %| x average face x unsold seats), the share that is right.
    RECALL_USD: material gap % x average face x unsold seats, caught / total. SIGMA_x: recall / precision at other thresholds,
    from the stored score (information only). MERGE_RULE is the gate set before the run.
    signals: event_id, section, direction, score, raw_change_pct (all sections). oracle: event_id, section_id, gap_pct, gap_source."""
    mat_pct, n_top = float(targets["material_gap_pct"]), int(targets.get("precision_at", 200))
    o, n_o_out = _drop_pairs(oracle.rename(columns={"section_id": "section"}), excluded or set())
    sig, _ = _drop_pairs(signals[[c for c in ("event_id", "section", "direction", "score", "raw_change_pct") if c in signals.columns]], excluded or set())
    o = o.assign(material=o["gap_pct"].abs() >= mat_pct, expected=np.where(o["gap_pct"] < 0, "decrease", "increase"))
    st = (stakes[["event_id", "section", "avg_face", "unsold"]] if stakes is not None
          else pd.DataFrame(columns=["event_id", "section", "avg_face", "unsold"]))
    k = ["event_id", "section"]
    o = o.merge(st, on=k, how="left")
    o["stake"] = o["gap_pct"].abs() / 100.0 * o["avg_face"].fillna(0) * o["unsold"].fillna(0).clip(lower=0)
    mat = o[o["material"]]
    meta = o[k + ["material", "expected"]]
    out = []

    def judge(sg: pd.DataFrame) -> pd.DataFrame:
        f = sg.merge(meta, on=k, how="left")
        f["right"] = f["material"].fillna(False).astype(bool) & (f["direction"] == f["expected"])
        return f

    def hits(f) -> int:
        return int(mat.merge(f[f["right"]][k], on=k).shape[0])

    flags = judge(sig[sig["direction"].isin(["decrease", "increase"])])
    rec = hits(flags) / len(mat) if len(mat) else 0.0
    prec = float(flags["right"].mean()) if len(flags) else 0.0
    f2 = flags.merge(st, on=k, how="left")
    f2["at_stake"] = f2["raw_change_pct"].abs() / 100.0 * f2["avg_face"].fillna(0) * f2["unsold"].fillna(0).clip(lower=0)
    top = f2.sort_values("at_stake", ascending=False, kind="stable").head(n_top)
    p_n = float(top["right"].mean()) if len(top) else 0.0
    caught_keys = flags[flags["right"]][k]
    total, caught = float(mat["stake"].sum()), float(mat.merge(caught_keys, on=k)["stake"].sum())
    usd = caught / total if total else 0.0
    a_ok = rec >= targets["oracle_recall"] and prec >= targets["oracle_precision"]
    b_ok = p_n >= targets["precision_at_n"] and usd >= targets["oracle_usd_recall"]
    out.append(_row("pricing", "ORACLE_ALL", len(mat), len(flags), hits(flags), rec, prec, True, None,
                    f"all sections outside the guardrail scenarios; material = |gap| >= {mat_pct:g}%"))
    out.append(_row("pricing", f"P_AT_{n_top}", len(top), len(top), int(top["right"].sum()), None, p_n, True, p_n,
                    f"of the {len(top)} flags with the most money at stake (of {len(flags)}), the share that is right"))
    out.append(_row("pricing", "RECALL_USD", len(mat), len(flags), hits(flags), None, None, True, usd,
                    f"$-weighted recall against the oracle: caught ${caught:,.0f} of ${total:,.0f}"))
    out.append(_row("pricing", "MERGE_RULE", len(mat), len(flags), int(flags["right"].sum()), rec, prec, a_ok or b_ok, max(rec, prec),
                    f"(a) recall >= {targets['oracle_recall']:.0%} and precision >= {targets['oracle_precision']:.0%}: {a_ok}; "
                    f"(b) P_AT_{n_top} {p_n:.1%} >= {targets['precision_at_n']:.0%} and $ recall {usd:.1%} >= {targets['oracle_usd_recall']:.0%}: {b_ok}"))
    for src, g in o.groupby("gap_source"):
        m = g[g["material"]]
        got = m.merge(caught_keys, on=k)
        out.append(_row("pricing", f"SRC_{src}", len(m), 0, len(got), len(got) / len(m) if len(m) else None, None, True, float(len(g)),
                        f"{len(g)} oracle sections from {src}, {len(m)} material; recall on the material ones"))
    for code, lo, hi in ORACLE_BANDS:
        m = mat[(mat["gap_pct"].abs() >= lo) & (mat["gap_pct"].abs() < hi)]
        got = m.merge(caught_keys, on=k)
        out.append(_row("pricing", f"ORC_GAP_{code}", len(m), 0, len(got), len(got) / len(m) if len(m) else None, None, True,
                        detail=f"material sections with |gap| in [{lo:g}, {hi:g})%: recall"))
    nm = o[~o["material"]][k]
    n_fl = int(flags.merge(nm, on=k).shape[0])
    out.append(_row("pricing", "NONMATERIAL_FLAGGED", len(nm), n_fl, n_fl, None, None, True, n_fl / len(nm) if len(nm) else None,
                    "sections that are not materially off, and how many of them were flagged (false positives)"))
    if "score" in signals.columns:
        for sg in SIGMAS:
            sc = sig.assign(direction=np.where(sig["score"] <= -sg, "decrease", np.where(sig["score"] >= sg, "increase", "none")))
            f = judge(sc[sc["direction"] != "none"])
            out.append(_row("pricing", f"SIGMA_{sg:g}", len(mat), len(f), hits(f), hits(f) / len(mat) if len(mat) else None,
                            float(f["right"].mean()) if len(f) else None, True,
                            detail=f"information only: threshold {sg:g} sigma (the engine uses the configured one)"))
    out.append(_row("pricing", "SCOPE_EXCLUDED", n_o_out, 0, 0, None, None, True,
                    detail=f"{n_o_out} oracle sections moved to the guardrails suite"))
    return out


