"""uc1_score: compare gold_gap_findings with truth_planted_gaps (core.eval) and append to eval_results.

Match key: order_line_id + invoice_period + gap code. Targets: overall recall >= 90%, precision >= 80%.
The truth is never changed; if a code misses, the rule is fixed.
"""
import argparse
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core.eval import score  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402

WRITE_SQL = SRC.parent / "sql" / "uc1" / "score" / "10_write_eval.sql"
KEYS = ["order_line_id", "invoice_period"]
TARGET_RECALL, TARGET_PRECISION = 0.90, 0.80
STAGE_DDL = ("code STRING, planted BIGINT, found BIGINT, true_positives BIGINT, recall DOUBLE, precision DOUBLE, "
             "amount_planted DOUBLE, amount_found DOUBLE")


def score_frames(findings, truth):
    """(per_code_df, overall_dict) using core.eval; amounts come from gap_amt and expected_gap_amt."""
    return score(findings, truth, keys=KEYS, code_col="gap_code", truth_code_col="gap_code",
                 amount_col="gap_amt", truth_amount_col="expected_gap_amt")


def result_rows(per_code, overall) -> list[tuple]:
    """Rows for eval_results (without run_ts): per code, then ALL."""
    def nn(x):
        return None if x is None or x != x else float(x)
    rows = []
    for r in [*per_code.to_dict("records"), overall]:
        rows.append((str(r["code"]), int(r["planted"]), int(r["found"]), int(r["matched"]), nn(r["recall"]),
                     nn(r["precision"]), float(r["planted_amount"]), float(r["found_amount"])))
    return rows


def targets_met(overall) -> bool:
    return (overall["recall"] or 0) >= TARGET_RECALL and (overall["precision"] or 0) >= TARGET_PRECISION


def run(spark, catalog: str, schema: str) -> bool:
    fq = f"{catalog}.{schema}"
    findings = spark.sql(f"SELECT order_line_id, CAST(invoice_period AS STRING) AS invoice_period, gap_code, "
                         f"CAST(gap_amt AS DOUBLE) AS gap_amt FROM {fq}.gold_gap_findings").toPandas()
    truth = spark.sql(f"SELECT order_line_id, CAST(invoice_period AS STRING) AS invoice_period, gap_code, "
                      f"CAST(expected_gap_amt AS DOUBLE) AS expected_gap_amt FROM {fq}.truth_planted_gaps").toPandas()
    per_code, overall = score_frames(findings, truth)
    rows = result_rows(per_code, overall)
    spark.createDataFrame(rows, STAGE_DDL).createOrReplaceTempView("stg_eval")
    for stmt in load_statements(WRITE_SQL, {"catalog": catalog, "schema": schema}):
        spark.sql(stmt)
    shown = spark.sql(f"SELECT code, planted, found, true_positives, recall, precision, amount_planted, amount_found "
                      f"FROM {fq}.eval_results WHERE run_ts = (SELECT MAX(run_ts) FROM {fq}.eval_results) "
                      f"ORDER BY CASE WHEN code = 'ALL' THEN 1 ELSE 0 END, code").toPandas()
    print(shown.to_string(index=False))
    ok = targets_met(overall)
    print(f"overall recall {overall['recall']:.1%} (target >= {TARGET_RECALL:.0%}), "
          f"precision {overall['precision']:.1%} (target >= {TARGET_PRECISION:.0%}): "
          f"{'TARGETS MET' if ok else 'TARGETS MISSED'}")
    return ok


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    a = p.parse_args()
    from pyspark.sql import SparkSession
    if not run(SparkSession.builder.getOrCreate(), a.catalog, a.schema):
        raise SystemExit(1)  # job shows as failed when targets are missed


if __name__ == "__main__":
    main()
