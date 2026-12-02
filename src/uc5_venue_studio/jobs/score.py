"""uc5_score: score everything UC5 against the planted truth and write one run to eval_results. Exits 1 if any target is missed.

Suites:
  manifest_checks  checks M1-M11 against truth_manifest_errors (match: event + section + row + code). Recall and precision
                   targets from config/uc5/manifest_checks.yaml. Decoys (truth_decoys) are valid data that looks like an error:
                   a finding on one is a decoy false positive, reported on its own rows (DECOY_FP, DECOY:<type>) and it must be 0.
                   MESSY_ALL / MESSY_DECOY_FP: the same checks run on the messy client_x copy of the events that have one.
  waterfall        every event's waterfall adds up exactly.
  forecast         event-level MAPE of final sell-through at 30, 14 and 7 days out (generated season treated as played), the
                   method that produced gold_sellthrough_forecast, and how often the cautious (p80) forecast was reached.
  pricing          sections planted over-priced should get a decrease, under-priced an increase (config/uc5/pricing_targets).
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
def pricing_rows(signals: pd.DataFrame, truth: pd.DataFrame, targets: dict) -> list[tuple]:
    """Planted over-priced sections should get a decrease, under-priced an increase. Recall = planted pairs with the right
    direction / planted; precision = right-direction recommendations / all decrease+increase recommendations."""
    s = signals[signals["direction"].isin(["decrease", "increase"])][["event_id", "section", "direction"]]
    t = truth.assign(expected=truth["planted"].map(PLANTED_TO_DIRECTION))
    out = []
    for code, sub_t, sub_s in [("over", t[t["planted"] == "over"], s[s["direction"] == "decrease"]),
                               ("under", t[t["planted"] == "under"], s[s["direction"] == "increase"]),
                               ("ALL", t, s)]:
        hit = sub_t.merge(sub_s, left_on=["event_id", "section", "expected"], right_on=["event_id", "section", "direction"])
        rec = len(hit) / len(sub_t) if len(sub_t) else None
        prec = len(hit) / len(sub_s) if len(sub_s) else None
        met = (rec or 0) >= targets["recall"] and (prec or 0) >= targets["precision"]
        out.append(_row("pricing", code, len(sub_t), len(sub_s), len(hit), rec, prec, met))
    return out


def run(spark, catalog: str, schema: str, volume: str) -> bool:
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
    signals = q(f"SELECT event_id, section, direction FROM {fq}.gold_price_section_signal")
    ptruth = q(f"SELECT event_id, section, planted FROM {fq}.truth_pricing_planted")
    rows += pricing_rows(signals, ptruth, ptargets)
    spark.createDataFrame(rows, STAGE_DDL).createOrReplaceTempView("stg_eval")
    for stmt in load_statements(SCORE_SQL / "10_write_eval.sql", values):
        spark.sql(stmt)
    shown = q(f"SELECT suite, code, planted, found, true_positives, recall, precision, metric_value, target_met, detail "
              f"FROM {fq}.eval_results e WHERE run_ts = (SELECT MAX(run_ts) FROM {fq}.eval_results x WHERE x.suite = e.suite) "
              f"AND suite IN ('manifest_checks', 'waterfall', 'forecast', 'pricing', 'forecast_methods') "
              f"ORDER BY suite, CASE WHEN code LIKE '%ALL' THEN 99 ELSE 0 END, length(code), code")
    pd.set_option("display.width", 250, "display.max_colwidth", 70)
    print(shown.drop(columns="detail").to_string(index=False))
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
    a = p.parse_args()
    from pyspark.sql import SparkSession
    if not run(SparkSession.builder.getOrCreate(), a.catalog, a.schema, a.volume):
        raise SystemExit(1)  # job shows as failed when targets are missed


if __name__ == "__main__":
    main()
