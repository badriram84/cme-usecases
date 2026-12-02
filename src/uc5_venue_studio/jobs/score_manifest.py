"""uc5_score_manifest: score the manifest checks against truth_manifest_errors (core.eval) and check the waterfall.

Match key: event_id + section + row + check code (the checks report ranges and rows). Targets (config/uc5/manifest_checks.yaml):
recall 100% and precision >= 95% for every check code and overall, and every event's waterfall adds up exactly
(capacity - kills_confirmed - kills_pending - accessible_ops - holds = sellable, recomputed here from the stored columns).
If a check misses, the check is fixed; the truth is never changed. Exits 1 when a target is missed.
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core.sqlrun import load_statements  # noqa: E402
from uc5_venue_studio.manifest.checks import load_check_config  # noqa: E402
from uc5_venue_studio.manifest.inputs import score_issues  # noqa: E402

ROOT = SRC.parent
WRITE_SQL = ROOT / "sql" / "uc5" / "score" / "10_write_eval.sql"
WATERFALL_SQL = ROOT / "sql" / "uc5" / "score" / "05_waterfall_check.sql"
STAGE_DDL = ("suite STRING, code STRING, planted BIGINT, found BIGINT, true_positives BIGINT, recall DOUBLE, "
             "precision DOUBLE, target_met BOOLEAN")


def _nn(x):
    return None if x is None or x != x else float(x)


def result_rows(per_code: pd.DataFrame, overall: dict, wf_events: int, wf_ok: int, targets: dict) -> list[tuple]:
    """Rows for eval_results (without run_ts): per check code, ALL, then the waterfall."""
    rec_t, prec_t = targets["recall"], targets["precision"]
    rows = []
    for r in [*per_code.to_dict("records"), overall]:
        met = (r["recall"] or 0) >= rec_t and (r["precision"] or 0) >= prec_t
        rows.append(("manifest_checks", str(r["code"]), int(r["planted"]), int(r["found"]), int(r["matched"]),
                     _nn(r["recall"]), _nn(r["precision"]), bool(met)))
    ratio = wf_ok / wf_events if wf_events else None
    rows.append(("waterfall", "RECONCILE", int(wf_events), int(wf_ok), int(wf_ok), _nn(ratio), _nn(ratio),
                 bool(wf_events > 0 and wf_ok == wf_events)))
    return rows


def run(spark, catalog: str, schema: str) -> bool:
    fq = f"{catalog}.{schema}"
    targets = load_check_config()["targets"]
    found = spark.sql(f"SELECT event_id, check_code, COALESCE(section, '') AS section, COALESCE(`row`, '') AS `row` "
                      f"FROM {fq}.gold_manifest_issues WHERE version_no = 1").toPandas()
    truth = spark.sql(f"SELECT event_id, check_code, section, `row` FROM {fq}.truth_manifest_errors").toPandas()
    per_code, overall = score_issues(found, truth)
    wf = spark.sql(load_statements(WATERFALL_SQL, {"catalog": catalog, "schema": schema})[0]).collect()[0]
    rows = result_rows(per_code, overall, int(wf["events"] or 0), int(wf["reconciled"] or 0), targets)
    spark.createDataFrame(rows, STAGE_DDL).createOrReplaceTempView("stg_eval")
    for stmt in load_statements(WRITE_SQL, {"catalog": catalog, "schema": schema}):
        spark.sql(stmt)
    shown = spark.sql(f"SELECT suite, code, planted, found, true_positives, recall, precision, target_met FROM {fq}.eval_results "
                      f"WHERE run_ts = (SELECT MAX(run_ts) FROM {fq}.eval_results) "
                      f"ORDER BY suite, CASE WHEN code = 'ALL' THEN 99 ELSE 0 END, length(code), code").toPandas()
    print(shown.to_string(index=False))
    ok = all(r[-1] for r in rows)
    print(f"checks: recall target {targets['recall']:.0%}, precision target {targets['precision']:.0%}; waterfall: "
          f"{int(wf['reconciled'] or 0)}/{int(wf['events'] or 0)} events reconcile -> {'TARGETS MET' if ok else 'TARGETS MISSED'}")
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
