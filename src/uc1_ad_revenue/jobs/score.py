"""uc1_score: run the scoring suites (uc1_ad_revenue/scoring.py) over gold_gap_findings and the truth tables, append to eval_results.

Match key: order_line_id + invoice_period + gap code. Mode (clean | hard) comes from the hard_mode job parameter; floors are fixed in
scoring.py before a run. The truth is never changed; if a code misses, the rule is fixed.
"""
import argparse
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core.sqlrun import load_statements  # noqa: E402
from uc1_ad_revenue import scoring, scoring_docs as SD  # noqa: E402

WRITE_SQL = SRC.parent / "sql" / "uc1" / "score" / "10_write_eval.sql"
GEN_YAML = SRC.parent / "config" / "uc1" / "gen.yaml"
STAGE_DDL = ("mode STRING, suite STRING, segment STRING, code STRING, truth_source STRING, planted BIGINT, found BIGINT, "
             "true_positives BIGINT, recall DOUBLE, precision DOUBLE, amount_planted DOUBLE, amount_found DOUBLE")
EXPERIMENT_NAME = "cme_uc1_scoring"


def result_rows(rows, mode) -> list[tuple]:
    def nn(x):
        return None if x is None or x != x else float(x)
    return [(mode, r["suite"], r["segment"], r["code"], r["truth_source"], r["planted"], r["found"], r["true_positives"],
             nn(r["recall"]), nn(r["precision"]), r["amount_planted"], r["amount_found"]) for r in rows]


def log_mlflow(spark, mode, rows, params, job_run_id=None) -> str:
    """One experiment for UC1 scoring, one run per mode. The path is built from the current user at runtime (nothing in the repo)."""
    import mlflow
    user = spark.sql("SELECT current_user()").collect()[0][0]
    mlflow.set_experiment(f"/Users/{user}/{EXPERIMENT_NAME}")
    if job_run_id:      # one MLflow run per Databricks job run: skip logging when a run with this tag exists
        found = mlflow.search_runs(filter_string=f"tags.job_run_id = '{job_run_id}'", output_format="list")
        if found:
            return f"skipped (run {found[0].info.run_id} already has job_run_id {job_run_id})"
    with mlflow.start_run(run_name=mode, tags={"job_run_id": str(job_run_id)} if job_run_id else None):
        mlflow.log_params({**params, "mode": mode, "hard_mode": mode == "hard"})
        for k, v in scoring.headline(rows).items():
            mlflow.log_metric(k, float(v))
        for r in rows:
            if r["suite"] in ("size_band", "decoys", "confidence") and r["segment"]:
                key = f"{r['suite']}_{r['segment']}".replace(" ", "_").replace("%", "pct").replace("-", "_").replace("$", "usd")
                for m, v in (("recall", r["recall"]), ("precision", r["precision"]), ("found", r["found"])):
                    if v is not None:
                        mlflow.log_metric(f"{key}_{m}", float(v))
            elif r["suite"] == "noise" and r["code"] == "ALL":
                mlflow.log_metric("noise_findings", float(r["found"]))
        return mlflow.active_run().info.run_id


def run(spark, catalog: str, schema: str, mode: str, params: dict | None = None, job_run_id=None) -> bool:
    fq = f"{catalog}.{schema}"
    q = lambda sql: spark.sql(sql).toPandas()
    findings = q(f"SELECT order_line_id, CAST(invoice_period AS STRING) AS invoice_period, gap_code, "
                 f"CAST(gap_amt AS DOUBLE) AS gap_amt, confidence, invoice_id FROM {fq}.gold_gap_findings")
    findings_all = findings
    findings = findings[findings["gap_code"] != "L13"]       # L13 (PDF vs billing) is scored in its own suite, so the other suites stay comparable with main
    truth = q(f"SELECT order_line_id, CAST(invoice_period AS STRING) AS invoice_period, gap_code, "
              f"CAST(expected_gap_amt AS DOUBLE) AS expected_gap_amt, source, invoice_id FROM {fq}.truth_planted_gaps")
    decoys = q(f"SELECT decoy_id, order_line_id, CAST(invoice_period AS STRING) AS invoice_period, looks_like_code, COALESCE(holdout, false) AS holdout "
               f"FROM {fq}.truth_decoys_planted")
    ledger = q(f"SELECT order_line_id, CAST(invoice_period AS STRING) AS invoice_period, "
               f"CAST(billable_amt AS DOUBLE) AS billable_amt FROM {fq}.gold_revenue_ledger")
    rows = scoring.score_all(findings, truth, decoys, ledger, any_findings=findings_all)
    planted = q(f"SELECT doc_file, kind, invoice_id, order_line_id, invoice_period, expected_gap_amt, expect FROM {fq}.truth_pdf_planted")
    drows = SD.l13_rows(findings_all, planted) if len(planted) else []
    rows = rows + [{**r, "truth_source": r["truth_source"]} for r in drows]
    spark.createDataFrame(result_rows(rows, mode), STAGE_DDL).createOrReplaceTempView("stg_eval")
    for stmt in load_statements(WRITE_SQL, {"catalog": catalog, "schema": schema}):
        spark.sql(stmt)
    import pandas as pd
    pd.set_option("display.width", 250)
    print(pd.DataFrame(rows).to_string(index=False))
    per, biggest = scoring.amount_diffs(findings, truth)
    print("-- finding $ minus truth $ per code (matched pairs)\n" + per.to_string(index=False))
    print("-- 5 biggest per-finding $ differences\n" + biggest.to_string(index=False))
    h, fl = scoring.headline(rows), scoring.FLOORS[mode]
    ok = scoring.floors_met([r for r in rows if r["suite"] != "docs_l13"], mode)
    dg = SD.l13_gates(drows) if drows else {}
    print("-- L13 (PDF vs billing) gates:", dg, "MET" if dg and all(dg.values()) else "MISSED")
    ok = ok and (not dg or all(dg.values()))
    print(f"mode={mode} {h} floors={fl}: {'FLOORS MET' if ok else 'FLOORS MISSED'}")
    try:
        print("mlflow run:", log_mlflow(spark, mode, rows, params or {}, job_run_id))
    except Exception as e:  # scoring must not fail because tracking is unavailable
        print("mlflow skipped:", repr(e)[:300])
    return ok


def main() -> None:
    import yaml
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--hard-mode", choices=["true", "false"], default="false")
    p.add_argument("--gen-scale", default="full")
    p.add_argument("--as-of-date", default="latest")
    p.add_argument("--job-run-id", default=None, help="Databricks job run id (tags the MLflow run)")
    a = p.parse_args()
    from pyspark.sql import SparkSession
    mode = "hard" if a.hard_mode == "true" else "clean"
    params = {"gen_scale": a.gen_scale, "seed": int(yaml.safe_load(GEN_YAML.read_text(encoding="utf-8"))["seed"]),
              "as_of_date": a.as_of_date}
    if not run(SparkSession.builder.getOrCreate(), a.catalog, a.schema, mode, params, a.job_run_id if a.job_run_id and "{" not in a.job_run_id else None):
        raise SystemExit(1)  # job shows as failed when floors are missed


if __name__ == "__main__":
    main()
