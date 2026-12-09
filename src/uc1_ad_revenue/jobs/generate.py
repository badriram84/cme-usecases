"""uc1_generate: write synthetic UC1 files to a Volume, ingest the standard set into silver, load the truth table.

Money columns are written to the silver tables by SQL (sql/uc1/load/10_load_silver.sql), which casts them
to DECIMAL; the frames are only staged as temp views. Run uc1_setup first (tables must exist).
"""
import argparse
import json
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import reader, templates  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402
from uc1_ad_revenue.gen.model import TABLES, build_dataset, load_gen_config  # noqa: E402
from uc1_ad_revenue.gen.writer import TEMPLATES, ingest_set, write_all  # noqa: E402

LOAD_SQL = SRC.parent / "sql" / "uc1" / "load" / "10_load_silver.sql"
DQ_SQL = SRC.parent / "sql" / "uc1" / "load" / "05_dq_checks.sql"
TRUTH_DDL = "`order_line_id` STRING, `invoice_period` STRING, `gap_code` STRING, `expected_gap_amt` DOUBLE, `description` STRING, `source` STRING, `invoice_id` STRING"
DECOY_DDL = "`decoy_id` STRING, `order_line_id` STRING, `invoice_period` STRING, `looks_like_code` STRING, `why_legit` STRING, `holdout` BOOLEAN"


def run_dq_checks(spark, values: dict, path=DQ_SQL) -> None:
    """Run the silver DQ queries (each returns check_name, bad_rows); fail the batch if any check has bad rows."""
    failed = []
    for stmt in load_statements(path, values):
        for r in spark.sql(stmt).collect():
            if r["bad_rows"]:
                failed.append(f"{r['check_name']}: {r['bad_rows']} rows")
    if failed:
        raise SystemExit("silver data-quality check failed, nothing loaded: " + "; ".join(failed))


PDF_TRUTH = {"pdf_planted": "file STRING, kind STRING, invoice_id STRING, order_line_id STRING, invoice_period STRING, expected_gap_amt DOUBLE, expect STRING, note STRING",
             "pdf_docs": "file STRING, kind STRING, layout STRING, invoice_id STRING, order_ref STRING, period_start STRING, period_end STRING, total DOUBLE, n_lines INT",
             "pdf_lines": "file STRING, line_no INT, order_line_id STRING, spot_id STRING, air_ts STRING, units DOUBLE, rate DOUBLE, amount DOUBLE, source_kind STRING"}


def load_pdf_truth(spark, root: str, values: dict) -> None:
    """truth/pdf_*.csv (written with the PDFs) into truth_pdf_* tables (U1-4a.5)."""
    import pandas as pd
    for name, ddl in PDF_TRUTH.items():
        df = pd.read_csv(Path(root) / "truth" / f"{name}.csv", dtype=str, keep_default_na=False).replace({"": None})
        for col in ddl.split(", "):
            c, typ = col.split()
            if typ in ("DOUBLE", "INT"):
                df[c] = pd.to_numeric(df[c])
        reader.to_spark_df(spark, df, ddl).createOrReplaceTempView(f"stg_{name}")
    for stmt in load_statements(SRC.parent / "sql" / "uc1" / "load" / "20_load_pdf_truth.sql", values):
        spark.sql(stmt)


def run(spark, catalog: str, schema: str, root: str, small: bool, config=None, hard_mode=None, holdout=None, seed=None) -> dict:
    ds = build_dataset(load_gen_config(config, small=small, hard_mode=hard_mode, holdout=holdout, seed=seed))
    print("generated:", ds.stats)
    files = write_all(ds, root)
    print(f"files written under {root}")
    results = ingest_set(root, "standard")
    for name, (clean, rejects) in results.items():
        if len(rejects):
            print(rejects["reject_reason"].head(3).tolist())
            raise SystemExit(f"{name}: {len(rejects)} rejected rows")
        ddl = templates.spark_ddl(templates.load_template(TEMPLATES / f"{name}.yaml"))
        reader.to_spark_df(spark, clean, ddl).createOrReplaceTempView(f"stg_{name}")
    reader.to_spark_df(spark, ds.truth.to_frame().astype({"invoice_period": str}), TRUTH_DDL) \
        .createOrReplaceTempView("stg_truth")
    reader.to_spark_df(spark, ds.decoys.astype({"invoice_period": str}).assign(holdout=ds.decoys["decoy_id"].str.match(r"^H\d*_")), DECOY_DDL).createOrReplaceTempView("stg_decoys")
    values = {"catalog": catalog, "schema": schema, "source_dir": f"{root.rstrip('/')}/standard"}
    run_dq_checks(spark, values)
    for stmt in load_statements(LOAD_SQL, values):
        spark.sql(stmt)
    load_pdf_truth(spark, root, values)
    import pandas as pd
    pg = pd.DataFrame([(lay, kind, n, at) for lay, kind, n, at in (files["docs"].get("pages") or {}).values()], columns=["layout", "kind", "pages", "total_read_from"])
    if len(pg):
        print("PDF PAGES per layout/kind:", json.dumps(pg.groupby(["layout", "kind"])["pages"].agg(["count", "min", "median", "max"]).reset_index().to_dict("records"), default=str))
        print("PDF TOTAL placed:", json.dumps(pg.groupby("layout")["total_read_from"].first().to_dict()))
    counts = {}
    for t in [f"silver_{n}" for n in TABLES] + ["truth_planted_gaps", "truth_decoys_planted"]:
        counts[t] = spark.sql(f"SELECT COUNT(*) AS n FROM {catalog}.{schema}.{t}").collect()[0]["n"]
        print(f"{catalog}.{schema}.{t}: {counts[t]} rows")
    return counts


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--volume", required=True)
    p.add_argument("--scale", choices=["full", "small"], default="full", help="data size (small = 10%%)")
    p.add_argument("--small", action="store_true", help="same as --scale small")
    p.add_argument("--hard-mode", choices=["true", "false", "default"], default="default",
                   help="hard-mode data (noise, edge bands, decoys); default = hard_mode in config/uc1/gen.yaml")
    p.add_argument("--holdout", choices=["true", "false", "v1", "v2", "default"], default="default",
                   help="hard mode only (v1/v2 = which held-out set): add the held-out blind decoys (decoys_holdout.py), scored once in the holdout suite")
    p.add_argument("--seed", type=int, default=None, help="override the generator seed in config/uc1/gen.yaml (0 = keep it)")
    p.add_argument("--root", default=None, help="output root (default: the Volume root)")
    a = p.parse_args()
    from pyspark.sql import SparkSession
    spark = SparkSession.builder.getOrCreate()
    root = a.root or f"/Volumes/{a.catalog}/{a.schema}/{a.volume}/"
    run(spark, a.catalog, a.schema, root, a.small or a.scale == "small",
        hard_mode=None if a.hard_mode == "default" else a.hard_mode == "true",
        holdout=None if a.holdout == "default" else (a.holdout if a.holdout in ("v1", "v2") else a.holdout == "true"), seed=a.seed or None)


if __name__ == "__main__":
    main()
