"""core_reader_smoke: standard CSV + messy variant -> core.reader -> Delta; sums must match."""
import argparse
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
sys.path.insert(0, str(_here.parents[2]))  # .../src, so `import core` works in a plain python task

import pandas as pd  # noqa: E402

from core import gen, messy, reader, templates  # noqa: E402

SAMPLES = _here.parents[1] / "samples"
STATUSES = ["delivered", "delivered", "undelivered"]
REGIONS = ["north", "south", "east"]


def build_standard_df(n: int = 30, seed: int = 42) -> pd.DataFrame:
    rng = gen.make_rng(seed)
    return pd.DataFrame({
        "line_id": [f"L{i:04d}" for i in range(1, n + 1)],
        "event_date": gen.random_dates(rng, n, "2026-01-01", "2026-01-31"),
        "advertiser": gen.company_names(rng, n),
        "region": gen.pick(rng, REGIONS, n),
        "status": gen.pick(rng, STATUSES, n),
        "impressions": [int(x) for x in rng.integers(1_000, 50_000, size=n)],
        "revenue": [round(float(x), 2) for x in rng.uniform(10, 5_000, size=n)],
    })


def run(root: str, spark=None, table: str | None = None) -> dict:
    """Write both variants under `root`, ingest each, compare sums, optionally write Delta."""
    root_p = Path(root)
    std_dir, messy_dir = root_p / "standard", root_p / "messy"
    df = build_standard_df()
    std_dir.mkdir(parents=True, exist_ok=True)
    df.to_csv(std_dir / "standard.csv", index=False)
    files = messy.make_messy(df, messy.load_recipe(SAMPLES / "core_smoke_messy_recipe.yaml"))
    messy.write_files(files, messy_dir)

    tpl = SAMPLES / "core_smoke_template.yaml"
    out = {}
    for name, folder, mapping in [("standard", std_dir, "core_smoke_standard_mapping.yaml"),
                                  ("messy", messy_dir, "core_smoke_messy_mapping.yaml")]:
        clean, rejects = reader.ingest(folder, SAMPLES / mapping, tpl)
        if len(rejects):
            print(f"  sample reject reasons ({name}, pandas {pd.__version__}):")
            for r in rejects["reject_reason"].head(3):
                print("   -", r)
        out[name] = {"clean": clean, "rejects": rejects,
                     "rows": len(clean), "rejected": len(rejects),
                     "impressions": int(clean["impressions"].sum()),
                     "revenue": round(float(clean["revenue"].sum()), 2)}
        print(f"{name}: {len(clean)} clean, {len(rejects)} rejects, "
              f"impressions={out[name]['impressions']}, revenue={out[name]['revenue']}")
    out["identical_sums"] = (out["standard"]["impressions"] == out["messy"]["impressions"]
                             and out["standard"]["revenue"] == out["messy"]["revenue"]
                             and out["standard"]["rows"] == out["messy"]["rows"] == len(df))

    if spark is not None and table:
        ddl = templates.spark_ddl(templates.load_template(tpl)) + ", `variant` STRING"
        both = pd.concat([out[v]["clean"].assign(variant=v) for v in ("standard", "messy")],
                         ignore_index=True)
        reader.write_delta(spark, both, table, schema=ddl)
        rows = spark.sql(f"SELECT variant, COUNT(*) n, SUM(impressions) imps, "
                         f"ROUND(SUM(revenue), 2) rev FROM {table} GROUP BY variant ORDER BY variant").collect()
        for r in rows:
            print(f"delta {table} [{r['variant']}]: rows={r['n']} impressions={r['imps']} revenue={r['rev']}")
        out["delta_identical"] = len({(r["n"], r["imps"], r["rev"]) for r in rows}) == 1
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--volume", required=True)
    a = p.parse_args()
    from pyspark.sql import SparkSession
    spark = SparkSession.builder.getOrCreate()
    root = f"/Volumes/{a.catalog}/{a.schema}/{a.volume}/core_smoke"
    res = run(root, spark, f"{a.catalog}.{a.schema}.core_smoke_bronze")
    print("IDENTICAL SUMS:", res["identical_sums"], "| delta identical:", res.get("delta_identical"))
    if not res["identical_sums"] or not res.get("delta_identical"):
        raise SystemExit("standard and messy results differ")


if __name__ == "__main__":
    main()
