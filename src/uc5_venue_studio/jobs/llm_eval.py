"""uc5_llm_eval: run both LLM features on their sets, write eval_results suites llm_edits and llm_explain, log every call to llm_calls and
one MLflow run (metrics plus token totals). Edits run against EVT-2001 rebuilt in process (clean mode, same seed as the golden set);
"why this price" runs on the top 50 of the ranked list (days_out 14) from the Delta pricing tables."""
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
from core.sqlrun import load_statements  # noqa: E402
from uc5_venue_studio.configs import load_guardrails  # noqa: E402
from uc5_venue_studio.forecast.comparables import load_forecast_config  # noqa: E402
from uc5_venue_studio.gen.model import build_dataset, load_gen_config  # noqa: E402
from uc5_venue_studio.jobs.score import STAGE_DDL  # noqa: E402
from uc5_venue_studio.llm.cards import build_card_ex, card_consistency, rank_top  # noqa: E402
from uc5_venue_studio.llm.edits import dry_run, propose_edits  # noqa: E402
from uc5_venue_studio.llm.explain import explain  # noqa: E402
from uc5_venue_studio.llm.resolvers import provenance_resolvers  # noqa: E402
from uc5_venue_studio.manifest.inputs import inputs_from_dataset  # noqa: E402
from uc5_venue_studio.manifest.model import build  # noqa: E402
from uc5_venue_studio.manifest.ops import validate_ops  # noqa: E402
from uc5_venue_studio.manifest.store import MemoryStore  # noqa: E402
from uc5_venue_studio.scoring.llm_suite import HOLDOUT, edit_rows, explain_rows, judge_edit, load_golden, usage_summary  # noqa: E402

ROOT = SRC.parent
SQL = ROOT / "sql" / "uc5"
BUDGETS = {"edits": {"in": 2000, "out": None}, "explain": {"in": 1200, "out": 200}}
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
        ok, _ = llm.number_check(out["text"], card)
        return {"event_id": eid, "section": sec, "card": card, **out, "passed": ok}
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


def run(spark, catalog: str, schema: str, days_out: int | None = None, endpoints: dict | None = None, client=None, n_explain: int = 50) -> bool:
    t0 = time.time()
    fq = f"{catalog}.{schema}"
    values = {"catalog": catalog, "schema": schema}
    llm_cfg = llm.load_llm_config(endpoints=endpoints)
    d = int(days_out if days_out is not None else load_forecast_config()["decision_days_out"])
    log = llm.CallLog(llm_cfg)
    hold, dev = load_golden(HOLDOUT), load_golden()
    state0 = base_manifest(hold[0]["event_id"])
    results = run_edits(hold, state0, llm_cfg, log, client)
    print(f"holdout edits: {len(results)} requests in {time.time() - t0:.0f}s")
    t_dev = time.time()
    dev_results = run_edits(dev, state0, llm_cfg, log, client)
    print(f"dev edits: {len(dev_results)} requests in {time.time() - t_dev:.0f}s")
    t1 = time.time()
    inputs = explain_inputs(spark, fq, d, n_explain)
    shown = run_explain(inputs, llm_cfg, log, client)
    print(f"explain: {len(shown)} cards in {time.time() - t1:.0f}s")
    inconsistent = [(x["event_id"], x["section"], card_consistency(x["card"])) for x in shown if card_consistency(x["card"])]
    print(f"CARD CONSISTENCY violations: {len(inconsistent)} {inconsistent[:5]}; codes dropped by the card build: {len(inputs.dropped)} cards {dict(list(inputs.dropped.items())[:8])}")
    print(f"BANNED-PHRASE hits: {[(x['section'], x['banned']) for x in shown if x.get('banned')]}")
    rows = (edit_rows([r[0] for r in results], sum(r[1] for r in results), sum(r[3] for r in results))
            + edit_rows([r[0] for r in dev_results], sum(r[1] for r in dev_results), sum(r[3] for r in dev_results), suite="llm_edits_dev")
            + explain_rows(shown, len(inconsistent)))
    for name, rs in (("HOLDOUT", results), ("DEV", dev_results)):
        blocks = [r[0] for r in rs if r[0]["block"] == "provenance"]
        esc = [r[0] for r in rs if r[0]["escalated"]]
        print(f"{name}: provenance blocks {len(blocks)}; escalations to mid {len(esc)} -> outcomes {[(e['id'], e['status'], 'ok' if e['ok'] else 'WRONG') for e in esc]}")
        for b in blocks[:5]:
            print(f"   BLOCK {b['id']}: {b['untraced']} | {next(g['request'] for g in (hold if name == 'HOLDOUT' else dev) if g['id'] == b['id']) [:100]}")
    spark.createDataFrame(rows, STAGE_DDL).createOrReplaceTempView("stg_eval")
    for stmt in load_statements(SQL / "score" / "10_write_eval.sql", values):
        spark.sql(stmt)
    log.flush(spark, SQL / "llm" / "10_write_llm_calls.sql", values)
    pd.set_option("display.width", 250, "display.max_colwidth", 110)
    print(pd.DataFrame(rows, columns=[c.split()[0] for c in STAGE_DDL.split(", ")])[["suite", "code", "planted", "found", "true_positives", "metric_value", "target_met"]].to_string(index=False))
    for name, rs, gold in (("holdout", results, hold), ("dev", dev_results, dev)):
        for grp in ("valid", "ambiguous", "conflict"):
            bad = [r[0] for r in rs if r[0]["group"] == grp and not r[0]["ok"]]
            print(f"FAILED {name} {grp}: {len(bad)}")
            for r in bad[:12]:
                print("  ", r["id"], r["status"], "|", next(g["request"] for g in gold if g["id"] == r["id"])[:110], "|", r["detail"][:420])
    usage = usage_summary(log.rows, BUDGETS)
    print("USAGE", json.dumps(usage, indent=1))
    for x in random.Random(5).sample(shown, min(10, len(shown))):
        print(f"--- {x['event_id']} {x['section']} [{x['source']}{'' if not x['reason'] else ': ' + x['reason']}]\nCARD {json.dumps(x['card'])}\nTEXT {x['text']}")
    flat = {f"{u['feature']}_{k}": float(u[k]) for u in usage for k in ("attempts", "tokens_in", "tokens_out", "small", "mid") if u[k] is not None}
    flat.update({f"{r[0]}_{r[1]}": r[8] for r in rows if r[8] is not None})
    print(log_mlflow(yaml.safe_load((ROOT / "config" / "uc5" / "forecast.yaml").read_text(encoding="utf-8"))["mlflow"]["experiment"], flat,
                     {"small": llm_cfg["tiers"]["small"]["endpoint"], "mid": llm_cfg["tiers"]["mid"]["endpoint"], "days_out": d}))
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
