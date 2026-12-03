"""uc5_llm_eval: run both LLM features on their sets, write eval_results suites llm_edits and llm_explain, log every call to llm_calls and
one MLflow run (metrics plus token totals). Edits run against EVT-2001 rebuilt in process (clean mode, same seed as the golden set);
"why this price" runs on the top 50 of the ranked list at the gate day (30) and the info day (14), config/uc5/explain.yaml.
Prints peak calls in flight and per-call latency per phase."""
import argparse
import json
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pandas as pd
import yaml

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import llm  # noqa: E402
from core.llm import flight  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402
from uc5_venue_studio.configs import load_guardrails  # noqa: E402
from uc5_venue_studio.forecast.comparables import load_forecast_config  # noqa: E402
from uc5_venue_studio.gen.model import build_dataset, load_gen_config  # noqa: E402
from uc5_venue_studio.jobs.score import STAGE_DDL  # noqa: E402
from uc5_venue_studio.llm.cards import build_card_ex, card_consistency, rank_top  # noqa: E402
from uc5_venue_studio.llm.edits import dry_run, propose_edits  # noqa: E402
from uc5_venue_studio.llm.explain import check_shown, explain  # noqa: E402
from uc5_venue_studio.configs import load_explain_config  # noqa: E402
from uc5_venue_studio.llm.resolvers import provenance_resolvers  # noqa: E402
from uc5_venue_studio.manifest.inputs import inputs_from_dataset  # noqa: E402
from uc5_venue_studio.manifest.model import build  # noqa: E402
from uc5_venue_studio.manifest.ops import validate_ops  # noqa: E402
from uc5_venue_studio.manifest.store import MemoryStore  # noqa: E402
from uc5_venue_studio.scoring.llm_suite import HOLDOUT, HOLDOUT_V2, edit_rows, explain_rows, judge_edit, load_golden, usage_summary  # noqa: E402

ROOT = SRC.parent
SQL = ROOT / "sql" / "uc5"
BUDGETS = {"edits": {"in": 2300, "out": 150}, "explain": {"in": 1200, "out": 200}}
WORKERS = 4


def base_manifest(event_id: str):
    ds = build_dataset(load_gen_config(small=True, hard_mode=False), keep_ticketer=True, limit_events=1)
    inp = next(inputs_from_dataset(ds, [event_id]))
    return build(inp)


def run_edits(golden, state, llm_cfg, log, client=None):
    def one(g):
        store = MemoryStore()
        v = store.add_version(g["event_id"], state, created_by="eval")
        p = propose_edits(store, v.version_id, g["request"], today=date.fromisoformat(g["today"]), llm_cfg=llm_cfg, log=log, client=client,
                          confirm=True, created_by="llm_eval", request_id=g["id"])
        bad = prov = 0
        if p.status == "applied":     # independent re-check: the applied ops must pass the schema and a dry run from the same start, and every value must trace
            bad = int(bool(validate_ops(p.edits)) or bool(dry_run(store, v.version_id, p.edits).rejected))
            prov = int(bool(llm.check_provenance(p.edits, p.text, provenance_resolvers())))
        return judge_edit(g, p, ), bad, p, prov
    with ThreadPoolExecutor(WORKERS) as ex:
        return list(ex.map(one, golden))


class _Inputs(list):
    """The (event, section, card) list; `.dropped` maps a card to the reason codes the card build removed because its own numbers contradict them."""

    def __init__(self):
        super().__init__()
        self.dropped = {}


def explain_inputs(spark, fq: str, d: int, n: int):
    q = lambda sql: spark.sql(sql).toPandas()  # noqa: E731
    sig = q(f"SELECT event_id, section, direction, CAST(raw_change_pct AS DOUBLE) AS raw_change_pct, CAST(change_pct AS DOUBLE) AS change_pct, reason_codes, "
            f"CAST(pace_ratio AS DOUBLE) AS pace_ratio, CAST(resale_ratio AS DOUBLE) AS resale_ratio, CAST(current_face AS DOUBLE) AS current_face, "
            f"CAST(recommended_face AS DOUBLE) AS recommended_face FROM {fq}.gold_price_section_signal WHERE days_out = {d}")
    cells = q(f"SELECT event_id, section, CAST(seats AS INT) AS seats, CAST(sold_to_date AS INT) AS sold, CAST(face_sum AS DOUBLE) AS face_sum FROM {fq}.gold_sales_pace WHERE days_out = {d}")
    st = cells.groupby(["event_id", "section"], as_index=False).agg(seats=("seats", "sum"), sold=("sold", "sum"), face=("face_sum", "sum"))
    st = st.assign(avg_face=st["face"] / st["seats"].clip(lower=1), unsold=st["seats"] - st["sold"])
    ctx = {r["event_id"]: r for r in q(f"SELECT event_id, dow, CAST(month AS INT) AS month, CAST(team_form AS DOUBLE) AS team_form, competing, weather, artist_tier "
                                        f"FROM {fq}.silver_event_context").to_dict("records")}
    sig["resale_vs_event_median"] = sig["resale_ratio"] / sig.groupby("event_id")["resale_ratio"].transform("median")   # the card compares with peers, as the engine does
    top = rank_top(sig, st, n)
    step = load_guardrails()["max_step_pct"]
    out = _Inputs()
    for r in top.to_dict("records"):
        card, dropped = build_card_ex(r, ctx.get(r["event_id"]), d, step)
        out.append((r["event_id"], r["section"], card))
        if dropped:
            out.dropped[(r["event_id"], r["section"])] = dropped
    return out


def run_explain(inputs, llm_cfg, log, client=None):
    def one(x):
        eid, sec, card = x
        out = explain(card, llm_cfg, log, client=client, request_id=f"{eid}:{sec}")
        return {"event_id": eid, "section": sec, **shown_item(card, out)}
    with ThreadPoolExecutor(WORKERS) as ex:
        return list(ex.map(one, inputs))


def log_mlflow(experiment: str, metrics: dict, params: dict) -> str:
    try:
        import mlflow
        from databricks.sdk import WorkspaceClient
        mlflow.set_tracking_uri("databricks")
        mlflow.set_experiment(f"/Users/{WorkspaceClient().current_user.me().user_name}/{experiment}")
        with mlflow.start_run(run_name="uc5_llm_eval"):
            mlflow.log_params(params)
            mlflow.log_metrics(metrics)
        return "MLflow run logged"
    except Exception as e:  # tracking is a convenience
        return f"MLflow not logged: {str(e)[:200]}"


def timed(label: str, n: int, fn, log, phases: list):
    """Run fn() and record its wall time, time per request, peak calls in flight and per-call latency (from the call log)."""
    flight.reset()
    k0, t0 = len(log.rows), time.time()
    out = fn()
    wall, snap = time.time() - t0, flight.snapshot()
    lat = sorted(r["latency_ms"] for r in log.rows[k0:] if r["tokens_out"] > 0)
    row = {"phase": label, "requests": n, "wall_s": round(wall, 1), "s_per_request": round(wall / max(1, n), 2), "max_in_flight": snap["max_in_flight"], "calls": snap["calls"],
           "latency_ms_p50": lat[len(lat) // 2] if lat else 0, "latency_ms_p95": lat[int(0.95 * (len(lat) - 1))] if lat else 0, "latency_ms_max": lat[-1] if lat else 0}
    phases.append(row)
    print("PHASE", json.dumps(row))
    return out


def shown_item(card, out):
    return {**out, "card": card, "passed": check_shown(out["text"], card)}


def run(spark, catalog: str, schema: str, days_out: int | None = None, endpoints: dict | None = None, client=None) -> bool:
    t0 = time.time()
    fq = f"{catalog}.{schema}"
    values = {"catalog": catalog, "schema": schema}
    llm_cfg = llm.load_llm_config(endpoints=endpoints)
    ev = load_explain_config()["eval"]
    log, phases = llm.CallLog(llm_cfg), []
    v2, v1, dev = load_golden(HOLDOUT_V2), load_golden(HOLDOUT), load_golden()
    state0 = base_manifest(v2[0]["event_id"])
    res = {}
    for name, gold in (("v2", v2), ("v1", v1), ("dev", dev)):
        res[name] = timed(f"edits_{name}", len(gold), lambda g=gold: run_edits(g, state0, llm_cfg, log, client), log, phases)
    shown, incons, dropped = {}, {}, {}
    for tag, d in (("d_gate", ev["gate_days_out"]), ("d_info", ev["info_days_out"])):
        inputs = explain_inputs(spark, fq, d, ev["top_n"])
        shown[tag] = timed(f"explain_days_out_{d}", len(inputs), lambda i=inputs: run_explain(i, llm_cfg, log, client), log, phases)
        incons[tag] = [(x["event_id"], x["section"], card_consistency(x["card"])) for x in shown[tag] if card_consistency(x["card"])]
        dropped[tag] = len(inputs.dropped)
    print(f"CARD CONSISTENCY violations: { {k: len(v) for k, v in incons.items()} }; cards with codes dropped by the card build: {dropped}")
    for tag in shown:
        print(f"BANNED-CLAIM hits in model replies ({tag}): {[(x['section'], x['banned']) for x in shown[tag] if x.get('banned')]}")

    def er(rs, suite):
        return edit_rows([r[0] for r in rs], sum(r[1] for r in rs), sum(r[3] for r in rs), suite=suite)
    rows = (er(res["v2"], "llm_edits") + er(res["v1"], "llm_edits_holdout_v1") + er(res["dev"], "llm_edits_dev")
            + explain_rows(shown["d_gate"], len(incons["d_gate"]), suite="llm_explain") + explain_rows(shown["d_info"], len(incons["d_info"]), suite="llm_explain_info_d14"))
    for name, rs, gold in (("V2", res["v2"], v2), ("V1", res["v1"], v1), ("DEV", res["dev"], dev)):
        blocks = [r[0] for r in rs if r[0]["block"] == "provenance"]
        esc = [r[0] for r in rs if r[0]["escalated"]]
        print(f"{name}: provenance blocks {len(blocks)}; escalations to mid {len(esc)} -> outcomes {[(e['id'], e['status'], 'ok' if e['ok'] else 'WRONG') for e in esc]}")
    spark.createDataFrame(rows, STAGE_DDL).createOrReplaceTempView("stg_eval")
    for stmt in load_statements(SQL / "score" / "10_write_eval.sql", values):
        spark.sql(stmt)
    log.flush(spark, SQL / "llm" / "10_write_llm_calls.sql", values)
    pd.set_option("display.width", 250, "display.max_colwidth", 110)
    print(pd.DataFrame(rows, columns=[c.split()[0] for c in STAGE_DDL.split(", ")])[["suite", "code", "planted", "found", "true_positives", "metric_value", "target_met"]].to_string(index=False))
    for name, rs, gold in (("v2", res["v2"], v2), ("v1", res["v1"], v1), ("dev", res["dev"], dev)):
        for grp in ("valid", "ambiguous", "conflict"):
            bad = [r[0] for r in rs if r[0]["group"] == grp and not r[0]["ok"]]
            print(f"FAILED {name} {grp}: {len(bad)}")
            for r in bad[:15]:
                print("  ", r["id"], r["status"], "|", next(g["request"] for g in gold if g["id"] == r["id"])[:110], "|", r["detail"][:420])
    usage = usage_summary(log.rows, BUDGETS)
    print("USAGE", json.dumps(usage, indent=1))
    print("USAGE_TOTAL", json.dumps({"calls": len(log.rows), "tokens_in": sum(r["tokens_in"] for r in log.rows), "tokens_out": sum(r["tokens_out"] for r in log.rows),
                                      "est_dbu": round(sum(r["est_dbu"] or 0 for r in log.rows), 6), "est_cost": round(sum(r["est_cost"] or 0 for r in log.rows), 4)}))
    items = shown["d_gate"]
    for x in random.Random(5).sample(items, min(5, len(items))):
        print(f"--- {x['event_id']} {x['section']} [{x['source']}{'' if not x['reason'] else ': ' + x['reason']}]\nMODEL {x.get('template')}\nSHOWN {x['text']}")
    flat = {f"{u['feature']}_{k}": float(u[k]) for u in usage for k in ("attempts", "tokens_in", "tokens_out", "small", "mid") if u[k] is not None}
    flat.update({f"{r[0]}_{r[1]}": r[8] for r in rows if r[8] is not None})
    flat.update({f"{p['phase']}_{k}": float(p[k]) for p in phases for k in ("s_per_request", "max_in_flight")})
    print(log_mlflow(yaml.safe_load((ROOT / "config" / "uc5" / "forecast.yaml").read_text(encoding="utf-8"))["mlflow"]["experiment"], flat,
                     {"small": llm_cfg["tiers"]["small"]["endpoint"], "mid": llm_cfg["tiers"]["mid"]["endpoint"], "explain_days_out": ev["gate_days_out"]}))
    for r in rows:
        print(("MET " if r[7] else "MISSED ") + f"{r[0]} {r[1]} value={r[8]}")
    print(f"total {time.time() - t0:.0f}s")
    return True


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--days-out", type=int, default=None)
    p.add_argument("--llm-small", default=None)
    p.add_argument("--llm-mid", default=None)
    a = p.parse_args()
    from pyspark.sql import SparkSession
    run(SparkSession.builder.getOrCreate(), a.catalog, a.schema, a.days_out, {"small": a.llm_small, "mid": a.llm_mid})


if __name__ == "__main__":
    main()
