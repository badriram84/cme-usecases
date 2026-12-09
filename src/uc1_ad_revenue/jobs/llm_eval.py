"""uc1_llm_eval: run the case explainer (small tier) and draft note (mid tier) on the dev set and the gate set, write eval_results suites llm_explain and
llm_draft (gate rows carry met / missed, dev rows info), log every call to llm_calls and one MLflow run (metrics, token totals).
Path: per-call (core calls, 2 workers, backoff). A one-row ai_query probe records whether batch inference with a JSON response format is available;
batch is not used for the eval because ai_query returns no token counts and takes no reasoning_effort, so budgets and est_dbu could not be enforced."""
import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import llm  # noqa: E402
from core import reader  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402
from uc1_ad_revenue.explain import cards as C, judge as J, runner, sets  # noqa: E402
from uc1_ad_revenue.explain.config import load_clauses, load_explain_config  # noqa: E402
from uc1_ad_revenue.jobs.score import STAGE_DDL  # noqa: E402

ROOT = SRC.parent
SQL = ROOT / "sql" / "uc1"
EXPERIMENT = "cme_uc1_llm_eval"
CLAUSE_DDL = "clause_id STRING, section_ref STRING, applies_code STRING, title STRING, summary STRING, offers_makegood BOOLEAN"


def load_inputs(spark, catalog, schema):
    values = {"catalog": catalog, "schema": schema}
    clauses = load_clauses()
    reader.to_spark_df(spark, pd.DataFrame(clauses)[["clause_id", "section_ref", "applies_code", "title", "summary", "offers_makegood"]], CLAUSE_DDL) \
        .createOrReplaceTempView("stg_clauses")
    spark.sql(f"INSERT OVERWRITE {catalog}.{schema}.ref_clause_library SELECT * FROM stg_clauses")
    one = lambda f: spark.sql(load_statements(SQL / "cards" / f, values)[0]).toPandas()  # noqa: E731
    base, evidence = one("10_case_base.sql"), one("20_evidence_rows.sql")
    base = base[base["gap_code"] != "L13"].reset_index(drop=True)      # PDF cases are shown in the app, not part of the U1-4a explainer sets
    truth = spark.sql(f"SELECT order_line_id, CAST(invoice_period AS STRING) AS invoice_period, gap_code, invoice_id FROM {catalog}.{schema}.truth_planted_gaps "
                      f"WHERE source = 'planted'").toPandas()
    return base, evidence, truth, clauses


def expected_clauses(cards, base, truth, clauses) -> dict:
    """Expected clause per case from the generator truth code at the case's line-month (payment codes: invoice); a case with no truth row falls back to the engine code."""
    cl = {c["applies_code"]: c["clause_id"] for c in clauses}
    keys = base.drop_duplicates(["case_key", "gap_code"]).set_index(["case_key", "gap_code"])
    tl = truth.assign(k=truth["order_line_id"] + "|" + truth["invoice_period"].str[:10])
    out = {}
    for c in cards:
        code, r = c["rule_code"], keys.loc[(c["case_key"], c["rule_code"])]
        if code in ("underpaid", "overpaid"):
            t = truth[truth["invoice_id"] == r["invoice_id"]]
        else:
            t = tl[tl["k"] == f"{r['order_line_id']}|{str(r['invoice_period'])[:10]}"]
        tc = set(t["gap_code"])
        out[(c["case_key"], code)] = cl[code if (code in tc or not tc) else sorted(tc)[0]]
    return out


def ai_query_probe(spark, endpoint: str) -> str:
    """Is batch inference (ai_query with a JSON response format) usable here? Recorded, not used."""
    try:
        r = spark.sql("SELECT ai_query('" + endpoint + "', 'Reply with a JSON object with key text and value ok.', "
                      "responseFormat => '{\"type\":\"json_object\"}') AS r").collect()[0]["r"]
        return f"ai_query available, JSON response format accepted: {str(r)[:80]!r}; no token counts returned, no reasoning_effort control"
    except Exception as e:  # noqa: BLE001
        return f"ai_query not usable here: {type(e).__name__}: {str(e)[:160]}"


def log_mlflow(user_fn, metrics: dict, params: dict) -> str:
    try:
        import mlflow
        mlflow.set_experiment(f"/Users/{user_fn()}/{EXPERIMENT}")
        with mlflow.start_run(run_name="uc1_llm_eval"):
            mlflow.log_params(params)
            mlflow.log_metrics(metrics)
            return mlflow.active_run().info.run_id
    except Exception as e:  # noqa: BLE001
        return f"MLflow not logged: {str(e)[:200]}"


def show(r, kind):
    c = r["card"]
    o = r[kind]
    print(f"--- {kind} {c['case_key']} {c['rule_code']} [{o.get('source') or o.get('status')}{'' if not o.get('reason') else ': ' + o['reason'][:140]}]")
    print("CARD", json.dumps({"values": c["values"], "direction": c["direction"], "systems": c["systems_disagree"], "clause": c["clause"]["clause_id"],
                              "priority": round(c["priority"], 2)}))
    print("MODEL", o.get("template"))
    print("SHOWN", o.get("text"))


def docs_suite(spark, catalog, schema, root) -> list[tuple]:
    """Judge the invoice-PDF reading (done by uc1_doc_parse) against the generator truth; print the report; return eval_results rows."""
    from uc1_ad_revenue.docs import judge as DJ
    fq = f"{catalog}.{schema}"
    q = lambda sql: spark.sql(sql).toPandas()  # noqa: E731
    run_id = spark.sql(f"SELECT run_id FROM {fq}.llm_calls WHERE feature = 'doc_parse' AND run_id IS NOT NULL ORDER BY ts DESC LIMIT 1").collect()[0]["run_id"]
    print("DOCS run_id", run_id)
    calls = q(f"SELECT tier, tokens_in, tokens_out, latency_ms, outcome, CAST(est_dbu AS DOUBLE) AS est_dbu, CAST(est_cost AS DOUBLE) AS est_cost FROM {fq}.llm_calls "
              f"WHERE feature = 'doc_parse' AND run_id = '{run_id}'").to_dict("records")
    r = DJ.judge(q(f"SELECT * FROM {fq}.truth_pdf_docs"), q(f"SELECT * FROM {fq}.truth_pdf_lines"),
                 q(f"SELECT doc_file, kind, invoice_id, order_line_id, invoice_period, expected_gap_amt, expect FROM {fq}.truth_pdf_planted"),
                 q(f"SELECT * FROM {fq}.silver_invoice_docs"), q(f"SELECT * FROM {fq}.silver_invoice_doc_lines"), q(f"SELECT * FROM {fq}.silver_doc_review_queue"),
                 q(f"SELECT evidence FROM {fq}.gold_gap_findings WHERE gap_code = 'L13'"), calls, Path(root) / "pdf")
    print("DOCS accuracy", json.dumps(r["acc"], default=str))
    print("DOCS queue reasons", json.dumps(r["queue_reasons"]), "| unexpected in queue:", r["acc"]["queued_unexpected"])
    print("DOCS usage", json.dumps(r["usage"]))
    print("DOCS gates", json.dumps(r["gates"]), "-> ALL MET" if r["all_met"] else "-> MISSED", f"(findings from queued docs {r['from_queued']}, provenance failures {r['prov_bad']})")
    return r["rows"]


def run(spark, catalog, schema, endpoints=None, client=None, which: str = "both") -> bool:
    t0 = time.time()
    cfg = load_explain_config()
    llm_cfg = llm.load_llm_config(endpoints=endpoints)
    base, evidence, truth, clauses = load_inputs(spark, catalog, schema)
    cards = C.build_cards(base, evidence)
    dev_def = sets.load_dev(cfg)
    resolved = sets.resolve_dev(dev_def, cards, base)
    dev = [c for c in resolved.values() if c]
    v1 = sets.select_gate(cards, dev, cfg["sets"]["gate_size"])
    gate = sets.select_gate_v2(cards, dev, v1, cfg["sets"]["gate_v2_size"])
    print(f"cases {len(cards)}; dev {len(dev)}/{len(dev_def)} resolved; gate v1 (excluded) {len(v1)}; gate v2 {len(gate)} codes {sorted({c['rule_code'] for c in gate})}")
    print("PROBE", ai_query_probe(spark, llm_cfg["tiers"]["small"]["endpoint"]))
    log = llm.CallLog(llm_cfg)
    exp = expected_clauses(dev + gate, base, truth, clauses)
    res, rows, metrics = {}, [], {}
    for name, cs in (("dev", sorted(dev, key=lambda c: -c["priority"])), ("gate_v2", gate)):
        if which not in ("both", name.split("_")[0]):      # dev rounds run the dev set only: the gate set is judged once, in the final run
            continue
        k0 = len(log.rows)
        res[name] = runner.run_cases(cs, llm_cfg, cfg, clauses, log, client=client)
        j = J.judge(res[name], cfg, clauses, exp)
        rows += J.eval_rows(name, j, res[name])
        print(f"SET {name}: {json.dumps(j['metrics'])}\n  gates: {json.dumps(j['gates'])} -> {'ALL MET' if j['all_met'] else 'MISSED'}  latency {runner.latency(log.rows[k0:])}")
        metrics.update({f"{name}_{k}": float(v) for k, v in j["metrics"].items() if v is not None})
    if dev_def:      # dev set for information: rule code, gap $ and clause against the written expectations
        for d in dev_def:
            c = resolved[d["id"]]
            print(f"DEV {d['id']} {d['code']} expect gap {d['expected_gap_amt']:.2f} {d['clause_id']} | " + ("UNRESOLVED" if not c else
                  f"case code {c['rule_code']} gap {c['values']['gap_amount']} clause {c['clause']['clause_id']}"))
    if which in ("both", "gate"):
        rows += docs_suite(spark, catalog, schema, f"/Volumes/{catalog}/{schema}/raw/")
    spark.createDataFrame(rows, STAGE_DDL).createOrReplaceTempView("stg_eval")
    for stmt in load_statements(SQL / "score" / "10_write_eval.sql", {"catalog": catalog, "schema": schema}):
        spark.sql(stmt)
    log.flush(spark, SQL / "llm" / "10_write_llm_calls.sql", {"catalog": catalog, "schema": schema})
    u = runner.usage(log.rows, cfg)
    lat = runner.latency(log.rows)
    print("USAGE", json.dumps(u, indent=1))
    tot = {"calls": len(log.rows), "tokens_in": sum(r["tokens_in"] for r in log.rows), "tokens_out": sum(r["tokens_out"] for r in log.rows),
           "est_dbu": round(sum(r["est_dbu"] or 0 for r in log.rows), 6), "est_cost": round(sum(r["est_cost"] or 0 for r in log.rows), 4)}
    print("USAGE_TOTAL", json.dumps(tot), "LATENCY", json.dumps(lat), "PATH per-call, workers", cfg["workers"])
    g = res.get("gate_v2") or res["dev"]
    pick = lambda code, kind, n: [r for r in g if r["card"]["rule_code"] == code and r.get(kind)][:n]  # noqa: E731
    seen_codes = []
    for r in g:                           # one explanation per rule code, then 3 draft notes from different rule codes
        if r["card"]["rule_code"] not in seen_codes:
            seen_codes.append(r["card"]["rule_code"])
            show(r, "explain")
    drafts, dcodes = [], set()
    for r in [x for x in g if x.get("draft")]:
        if r["card"]["rule_code"] not in dcodes and len(drafts) < 3:
            dcodes.add(r["card"]["rule_code"])
            drafts.append(r)
    for r in drafts:
        show(r, "draft")
    print("MLFLOW", log_mlflow(lambda: spark.sql("SELECT current_user()").collect()[0][0], {**metrics, **{f"{x['feature']}_{k}": float(x[k]) for x in u for k in ("tokens_in", "tokens_out", "est_dbu")},
                                                                                    "latency_median_ms": float(lat["median_ms"]), "latency_p95_ms": float(lat["p95_ms"])},
                         {"small": llm_cfg["tiers"]["small"]["endpoint"], "mid": llm_cfg["tiers"]["mid"]["endpoint"], "path": "per-call"}))
    print(f"total {time.time() - t0:.0f}s")
    return True


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--llm-small", default=None)
    p.add_argument("--llm-mid", default=None)
    p.add_argument("--sets", choices=["dev", "gate", "both"], default="both")
    a = p.parse_args()
    from pyspark.sql import SparkSession
    run(SparkSession.builder.getOrCreate(), a.catalog, a.schema, endpoints={"small": a.llm_small, "mid": a.llm_mid}, which=a.sets)


if __name__ == "__main__":
    main()
