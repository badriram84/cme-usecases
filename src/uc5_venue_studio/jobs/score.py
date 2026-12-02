"""uc5_score: score everything UC5 against the planted truth and write one run to eval_results. Exits 1 if any target is missed.

Suites:
  manifest_checks  checks M1-M11 against truth_manifest_errors (match: event + section + row + code). Recall and precision
                   targets from config/uc5/manifest_checks.yaml. Decoys (truth_decoys) are valid data that looks like an error:
                   a finding on one is a decoy false positive, reported on its own rows (DECOY_FP, DECOY:<type>) and it must be 0.
                   MESSY_ALL / MESSY_DECOY_FP: the same checks run on the messy client_x copy of the events that have one.
  waterfall        every event's waterfall adds up exactly.
  forecast         event-level MAPE of final sell-through at 30, 14 and 7 days out (generated season treated as played), the
                   method that produced gold_sellthrough_forecast, and how often the cautious (p80) forecast was reached.
  guardrails       truth/guardrail_planted: each guardrail (step_cap, jurisdiction_cap, deal_floor, ada_parity) must fire where it was
                   planted (recall) and every firing must be explained by the limit actually binding (precision). Firings on other
                   events are natural clamps and are counted in the detail. Target 100%.
  pricing          sections planted over-priced should get a decrease, under-priced an increase (config/uc5/pricing_targets), scored on
                   everything except the sections and levels planted for a guardrail scenario (those count in the guardrails suite only).
                   Also recall/precision by planted gap size (under 15%, 15-25%, 25% and over) and $-weighted recall.
If a check misses, the check is fixed; the truth is never changed.
"""
import argparse
import sys
from pathlib import Path

import pandas as pd
import yaml

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core.eval import score as core_score  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402
from uc5_venue_studio.configs import load_guardrails  # noqa: E402
from uc5_venue_studio.forecast.comparables import load_forecast_config  # noqa: E402
from uc5_venue_studio.manifest.checks import CODES, check_event, load_check_config  # noqa: E402
from uc5_venue_studio.manifest.inputs import KEYS, TICKET_COLS, event_inputs, score_issues, seat_maps  # noqa: E402

ROOT = SRC.parent
SCORE_SQL = ROOT / "sql" / "uc5" / "score"
PRICING_TARGETS = ROOT / "config" / "uc5" / "pricing_targets.yaml"
STAGE_DDL = ("suite STRING, code STRING, planted BIGINT, found BIGINT, true_positives BIGINT, recall DOUBLE, "
             "precision DOUBLE, target_met BOOLEAN, metric_value DOUBLE, detail STRING")
STAGE_COLS = [c.split()[0] for c in STAGE_DDL.split(", ")]
PLANTED_TO_DIRECTION = {"over": "decrease", "under": "increase"}


def _nn(x):
    return None if x is None or x != x else float(x)


def _row(suite, code, planted, found, tp, recall, precision, met, value=None, detail=None):
    return (suite, str(code), int(planted), int(found), int(tp), _nn(recall), _nn(precision), bool(met), _nn(value), detail)


# --------------------------------------------------------------------------- manifest checks and decoys
def decoy_false_positives(found: pd.DataFrame, decoys: pd.DataFrame, truth: pd.DataFrame) -> pd.DataFrame:
    """Findings that sit on a decoy (same event, section, row and check code) and not on a real planted error."""
    k = KEYS + ["check_code"]

    def norm(df):
        out = df[k].copy()
        for c in ("section", "row"):
            out[c] = out[c].where(out[c].notna(), "").astype(str).str.strip()
        return out.drop_duplicates()

    f, d, t = norm(found), norm(decoys), norm(truth)
    hit = f.merge(d, on=k, how="inner").merge(t.assign(_real=1), on=k, how="left")
    return hit[hit["_real"].isna()].drop(columns="_real")


def manifest_rows(found, truth, decoys, targets, suite="manifest_checks", prefix="") -> list[tuple]:
    per, overall = score_issues(found, truth)
    rows = []
    rec_t, prec_t = targets["recall"], targets["precision"]
    for r in ([*per.to_dict("records"), overall] if not prefix else [overall]):
        met = (r["recall"] or 0) >= rec_t and (r["precision"] or 0) >= prec_t
        code = r["code"] if not prefix else f"{prefix}ALL"
        rows.append(_row(suite, code, r["planted"], r["found"], r["matched"], r["recall"], r["precision"], met))
    fp = decoy_false_positives(found, decoys, truth)
    types = decoys.merge(fp, on=KEYS + ["check_code"], how="inner") if len(fp) else decoys.iloc[0:0]
    code = f"{prefix}DECOY_FP"
    rows.append(_row(suite, code, len(decoys), len(fp), len(decoys) - len(fp),
                     (len(decoys) - len(fp)) / len(decoys) if len(decoys) else None, None, len(fp) == 0,
                     detail="decoys that a check flagged (valid data that looks like an error); target 0"))
    if not prefix:
        for t, g in decoys.groupby("decoy_type"):
            n_fp = int((types["decoy_type"] == t).sum()) if len(types) else 0
            rows.append(_row(suite, f"DECOY:{t}", len(g), n_fp, len(g) - n_fp, (len(g) - n_fp) / len(g), None, n_fp == 0))
    return rows


def waterfall_row(wf_events: int, wf_ok: int) -> tuple:
    ratio = wf_ok / wf_events if wf_events else None
    return _row("waterfall", "RECONCILE", wf_events, wf_ok, wf_ok, ratio, ratio, wf_events > 0 and wf_ok == wf_events)


# --------------------------------------------------------------------------- messy client copy
def messy_found(out) -> tuple[pd.DataFrame, list[str]]:
    """Run the checks on the messy client_x copy (ingested with the mappings) for the events that have a messy ticketer file.
    Returns (issues with event_id, event ids checked)."""
    from uc5_venue_studio.gen.writer import folders, ingest_table
    _, cx, _ = folders(out)
    ids = sorted(p.stem[len("ticketer_export_"):] for p in cx.glob("ticketer_export_*.csv"))
    t = {n: ingest_table(out, "client_x", n)[0] for n in ("events", "seats", "deal_sheet", "kill_sheet", "holds")}
    maps = seat_maps(t["seats"])
    cfg = load_check_config()
    kills = {k: g for k, g in t["kill_sheet"].groupby("event_id")}
    holds = {k: g for k, g in t["holds"].groupby("event_id")}
    deals = {r["event_id"]: r for r in t["deal_sheet"].to_dict("records")}
    found = []
    for eid in ids:
        ev = t["events"][t["events"]["event_id"] == eid].iloc[0].to_dict()
        tk = ingest_table(out, "client_x", "ticketer_export", f"ticketer_export_{eid}*")[0]
        inp = event_inputs(ev, maps, kills.get(eid, t["kill_sheet"].iloc[0:0]), holds.get(eid, t["holds"].iloc[0:0]),
                           deals[eid], tk[TICKET_COLS])
        iss = check_event(inp, cfg)[2]
        found.append(iss.assign(event_id=eid))
    return (pd.concat(found, ignore_index=True) if found else pd.DataFrame(columns=KEYS + ["check_code"])), ids


# --------------------------------------------------------------------------- forecast
def forecast_rows(fc: pd.DataFrame, actual: pd.DataFrame, events: pd.DataFrame, cfg: dict, method: str) -> list[tuple]:
    """fc: event_id, days_out, forecast_p50, forecast_p80 per event (summed over cells). actual: event_id, final_sold."""
    from uc5_venue_studio.forecast.comparables import mape
    ev = events.assign(dt=pd.to_datetime(events["event_date"]))
    rows = []
    for d, tgt in sorted(cfg["targets"]["mape_event"].items(), reverse=True):
        # only events that had at least min_comps finished events to learn from (the season's first events do not)
        finished = {r.event_id: int(((ev["dt"] <= r.dt - pd.Timedelta(days=d)) & (ev["event_id"] != r.event_id)).sum())
                    for r in ev.itertuples()}
        ids = [e for e, n in finished.items() if n >= cfg["comparables"]["min_comps"]]
        sub = fc[(fc["days_out"] == d) & fc["event_id"].isin(ids)]
        m = mape(sub, actual)
        rows.append(_row("forecast", f"MAPE_{d}", m["n"], m["n"], m["n"], None, None, m["mape"] <= tgt, m["mape"],
                         f"method {method}; event-level MAPE of final sell-through {d} days out; target {tgt:.0%}"))
        rows.append(_row("forecast", f"COVER_P80_{d}", m["n"], m["n"], m["n"], None, None, True, m["coverage_p80"],
                         f"share of events whose final sales reached the p80 forecast (about 80% expected); method {method}"))
    return rows


# --------------------------------------------------------------------------- pricing
GAP_BANDS = [("GAP_LT15", "gap under 15%", 0.0, 15.0), ("GAP_15_25", "gap 15-25%", 15.0, 25.0), ("GAP_GE25", "gap 25% and over", 25.0, float("inf"))]
SECTION_SCENARIOS = ("step_cap", "jurisdiction_cap", "deal_floor")


def guardrail_scope(gtruth: pd.DataFrame, cells: pd.DataFrame) -> set:
    """(event, section) pairs planted for a guardrail scenario: they are scored in the guardrails suite only. Sections named in
    the scenario truth, plus (ada_parity) every section that holds seats of the two planted price levels.
    cells: event_id, section, price_level (any number of rows per pair)."""
    pairs = {(r.event_id, r.section) for r in gtruth.itertuples() if r.guardrail in SECTION_SCENARIOS and r.section}
    for r in gtruth[gtruth["guardrail"] == "ada_parity"].itertuples():
        lv = {int(r.price_level) - 1, int(r.price_level)}
        sub = cells[(cells["event_id"] == r.event_id) & cells["price_level"].isin(lv)]
        pairs |= set(zip(sub["event_id"], sub["section"]))
    return pairs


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
        met = (rec or 0) >= targets["recall"] and (prec or 0) >= targets["precision"]
        out.append(_row("pricing", code, len(sub_t), len(sub_s), len(hit), rec, prec, met))
    if "magnitude_pct" in t.columns:
        for code, label, lo, hi in GAP_BANDS:
            sub_t = t[(t["magnitude_pct"] >= lo) & (t["magnitude_pct"] < hi)]
            on_band = s.merge(sub_t[["event_id", "section"]], on=["event_id", "section"])
            hit = hits(sub_t, s)
            out.append(_row("pricing", code, len(sub_t), len(on_band), len(hit), len(hit) / len(sub_t) if len(sub_t) else None,
                            len(hit) / len(on_band) if len(on_band) else None, True,
                            detail=f"{label}: recall = planted sections in the band with the right direction; precision = right "
                                   f"direction / all findings on sections planted in the band (informational)"))
        if stakes is not None:
            v = t.merge(stakes, on=["event_id", "section"], how="left")
            v["value"] = v["magnitude_pct"] / 100.0 * v["avg_face"].fillna(0) * v["unsold"].fillna(0).clip(lower=0)
            got = hits(v, s)[["event_id", "section"]].assign(_hit=1)
            v = v.merge(got, on=["event_id", "section"], how="left")
            total, caught = float(v["value"].sum()), float(v.loc[v["_hit"].notna(), "value"].sum())
            out.append(_row("pricing", "RECALL_USD", len(t), len(s), int(v["_hit"].notna().sum()), None, None, True,
                            caught / total if total else None,
                            detail=f"$-weighted recall: value at stake = gap % x average face x unsold seats; caught ${caught:,.0f} of ${total:,.0f}"))
    out.append(_row("pricing", "SCOPE_EXCLUDED", n_t_out, n_s_out, 0, None, None, True,
                    detail=f"{n_t_out} planted sections and {n_s_out} findings moved to the guardrails suite (planted for a guardrail scenario)"))
    return out


def guardrail_rows(sig: pd.DataFrame, rec: pd.DataFrame, truth: pd.DataFrame, step_pct: float) -> list[tuple]:
    """sig: section signals (event_id, section, reason_codes, raw_change_pct, change_pct). rec: level recommendations (event_id,
    price_level, reason_codes, current_face, recommended_face, floor). truth: guardrail, event_id, section, price_level."""
    has = lambda df, code: df[df["reason_codes"].fillna("").str.split(",").map(lambda c: code in c)]  # noqa: E731
    fired = {"step_cap": has(sig, "GUARDRAIL_CAPPED"), "jurisdiction_cap": has(sig, "JURISDICTION_CAP"),
             "deal_floor": has(rec, "DEAL_FLOOR"), "ada_parity": has(rec, "ADA_PARITY")}
    explained = {
        "step_cap": lambda d: (d["raw_change_pct"].abs() > step_pct + 1e-6) & (d["change_pct"].abs() <= step_pct + 1e-6),
        "jurisdiction_cap": lambda d: (d["raw_change_pct"] > d["change_pct"] + 1e-6) & (d["change_pct"] > 0),
        "deal_floor": lambda d: (d["recommended_face"] - d["floor"]).abs() < 0.011,
        "ada_parity": lambda d: d["recommended_face"] <= d["current_face"] * (1 + step_pct / 100) + 0.011,
    }
    keys = {"step_cap": ["event_id", "section"], "jurisdiction_cap": ["event_id", "section"],
            "deal_floor": ["event_id"], "ada_parity": ["event_id"]}
    out = []
    for g in ("step_cap", "jurisdiction_cap", "deal_floor", "ada_parity"):
        t = truth[truth["guardrail"] == g]
        f = fired[g]
        k = keys[g]
        f_keys = f[k].drop_duplicates()
        if g in ("step_cap", "jurisdiction_cap"):
            # a scenario is one event with two planted sections: it fired if the guardrail clipped either of them
            t_keys = t[["event_id"]].drop_duplicates()
            hit = t_keys.merge(f_keys[["event_id"]].drop_duplicates(), on="event_id")
            k = ["event_id"]
            natural_keys = f_keys[["event_id"]].drop_duplicates()
        else:
            t_keys = t[k].drop_duplicates()
            hit = t_keys.merge(f_keys, on=k)
            natural_keys = f_keys
        ok = int(explained[g](f).sum()) if len(f) else 0
        natural = len(natural_keys) - len(hit)
        rec_ = len(hit) / len(t_keys) if len(t_keys) else None
        prec = ok / len(f) if len(f) else None
        met = (rec_ is not None and rec_ >= 1.0) and (prec is None or prec >= 1.0)
        unit = "scenarios (events)" if g in ("step_cap", "jurisdiction_cap") else "scenarios"
        out.append(_row("guardrails", g, len(t_keys), len(natural_keys), len(hit), rec_, prec, met, None,
                        f"fired where planted {len(hit)} of {len(t_keys)} {unit}; {len(f)} firings, {ok} explained by the limit binding; "
                        f"{natural} firings on unplanted {'/'.join(k)} (natural clamps, not errors)"))
    return out


def run(spark, catalog: str, schema: str, volume: str, days_out: int | None = None) -> bool:
    fq = f"{catalog}.{schema}"
    values = {"catalog": catalog, "schema": schema}
    mcfg, fcfg = load_check_config(), load_forecast_config()
    ptargets = yaml.safe_load(PRICING_TARGETS.read_text(encoding="utf-8"))
    q = lambda sql: spark.sql(sql).toPandas()  # noqa: E731
    found = q(f"SELECT event_id, check_code, COALESCE(section, '') AS section, COALESCE(`row`, '') AS `row` "
              f"FROM {fq}.gold_manifest_issues WHERE version_no = 1")
    truth = q(f"SELECT event_id, check_code, section, `row` FROM {fq}.truth_manifest_errors")
    decoys = q(f"SELECT event_id, decoy_type, check_code, section, `row` FROM {fq}.truth_decoys")
    rows = manifest_rows(found, truth, decoys, mcfg["targets"])
    mf, ids = messy_found(f"/Volumes/{catalog}/{schema}/{volume}/standard/")
    in_ids = lambda df: df[df["event_id"].isin(ids)]  # noqa: E731
    rows += manifest_rows(mf, in_ids(truth), in_ids(decoys), mcfg["targets"], prefix="MESSY_")
    wf = spark.sql(load_statements(SCORE_SQL / "05_waterfall_check.sql", values)[0]).collect()[0]
    rows.append(waterfall_row(int(wf["events"] or 0), int(wf["reconciled"] or 0)))
    fc = q(load_statements(SCORE_SQL / "20_forecast_totals.sql", values)[0])
    actual = fc[fc["days_out"] == 0][["event_id", "forecast_p50"]].rename(columns={"forecast_p50": "final_sold"})
    method = q(f"SELECT MAX(method) AS m FROM {fq}.gold_sellthrough_forecast")["m"].iloc[0]
    events = q(f"SELECT event_id, event_date FROM {fq}.silver_events")
    rows += forecast_rows(fc[fc["days_out"] > 0], actual, events, fcfg, method)
    d = int(days_out if days_out is not None else fcfg["decision_days_out"])
    signals = q(f"SELECT event_id, section, direction, reason_codes, CAST(raw_change_pct AS DOUBLE) AS raw_change_pct, "
                f"CAST(change_pct AS DOUBLE) AS change_pct FROM {fq}.gold_price_section_signal WHERE days_out = {d}")
    ptruth = q(f"SELECT event_id, section, planted, CAST(magnitude_pct AS DOUBLE) AS magnitude_pct FROM {fq}.truth_pricing_planted")
    gtruth = q(f"SELECT event_id, guardrail, section, price_level FROM {fq}.truth_guardrail_planted")
    cells = q(f"SELECT event_id, section, CAST(price_level AS INT) AS price_level, CAST(seats AS INT) AS seats, "
              f"CAST(sold_to_date AS INT) AS sold, CAST(face_sum AS DOUBLE) AS face_sum FROM {fq}.gold_sales_pace WHERE days_out = {d}")
    stakes = cells.groupby(["event_id", "section"], as_index=False).agg(seats=("seats", "sum"), sold=("sold", "sum"), face=("face_sum", "sum"))
    stakes = stakes.assign(avg_face=stakes["face"] / stakes["seats"].clip(lower=1), unsold=stakes["seats"] - stakes["sold"])
    rows += pricing_rows(signals, ptruth, ptargets, excluded=guardrail_scope(gtruth, cells), stakes=stakes)
    rec = q(f"SELECT event_id, price_level, reason_codes, CAST(current_face AS DOUBLE) AS current_face, "
            f"CAST(recommended_face AS DOUBLE) AS recommended_face, CAST(`floor` AS DOUBLE) AS `floor` "
            f"FROM {fq}.gold_price_recommendation WHERE days_out = {d}")
    rows += guardrail_rows(signals, rec, gtruth, load_guardrails()["max_step_pct"])
    spark.createDataFrame(rows, STAGE_DDL).createOrReplaceTempView("stg_eval")
    for stmt in load_statements(SCORE_SQL / "10_write_eval.sql", values):
        spark.sql(stmt)
    shown = q(f"SELECT suite, code, planted, found, true_positives, recall, precision, metric_value, target_met, detail "
              f"FROM {fq}.eval_results e WHERE run_ts = (SELECT MAX(run_ts) FROM {fq}.eval_results x WHERE x.suite = e.suite) "
              f"AND suite IN ('manifest_checks', 'waterfall', 'forecast', 'pricing', 'guardrails', 'forecast_methods') "
              f"ORDER BY suite, CASE WHEN code LIKE '%ALL' THEN 99 ELSE 0 END, length(code), code")
    pd.set_option("display.width", 250, "display.max_colwidth", 70)
    print(shown.drop(columns="detail").to_string(index=False))
    for r in rows:
        if r[0] == "pricing" and r[1] in ("RECALL_USD", "SCOPE_EXCLUDED"):
            print(f"pricing {r[1]}: {r[9]}")
    missed = [r for r in rows if not r[7]]
    for r in missed:
        print("MISSED:", r[0], r[1], f"recall={r[5]} precision={r[6]} value={r[8]}")
    print("ALL TARGETS MET" if not missed else f"TARGETS MISSED: {len(missed)}")
    return not missed


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--volume", default="raw")
    p.add_argument("--days-out", type=int, default=None, help="decision day to score (default: forecast.yaml decision_days_out)")
    a = p.parse_args()
    from pyspark.sql import SparkSession
    if not run(SparkSession.builder.getOrCreate(), a.catalog, a.schema, a.volume, a.days_out):
        raise SystemExit(1)  # job shows as failed when targets are missed


if __name__ == "__main__":
    main()
