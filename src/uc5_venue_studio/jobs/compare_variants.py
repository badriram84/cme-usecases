"""uc5_compare_variants: the registered pricing variants on the same data, the same oracle and the same simulator seeds, side by side.
Reads the generated season; changes no table. Prints one table (recall / precision / precision@N / $ recall / recall by gap size /
uplift capture / revenue change / events losing). The default variant (config pricing.yaml: variant) is the one with the highest
uplift capture; the gates are in config/uc5/pricing_targets.yaml and were set before this run."""
import argparse
import sys
from pathlib import Path

import pandas as pd
import yaml

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from uc5_venue_studio.configs import load_guardrails  # noqa: E402
from uc5_venue_studio.forecast import comparables as cmp_mod  # noqa: E402
from uc5_venue_studio.jobs.price import read_context  # noqa: E402
from uc5_venue_studio.pricing import engine, variants  # noqa: E402
from uc5_venue_studio.scoring import frames  # noqa: E402
from uc5_venue_studio.scoring.pricing_suite import oracle_rows  # noqa: E402
from uc5_venue_studio.scoring.simulator import metrics, simulate  # noqa: E402

TARGETS = SRC.parent / "config" / "uc5" / "pricing_targets.yaml"


def compare(spark, catalog: str, schema: str, days_out: int | None = None) -> pd.DataFrame:
    fq = f"{catalog}.{schema}"
    fcfg, pcfg, guard = cmp_mod.load_forecast_config(), engine.load_pricing_config(), load_guardrails()
    d = int(days_out if days_out is not None else fcfg["decision_days_out"])
    t = yaml.safe_load(TARGETS.read_text(encoding="utf-8"))
    sec = frames.section_inputs(spark, catalog, schema, d)
    ctx = read_context(spark, catalog, schema)
    oracle = spark.sql(f"SELECT event_id, section_id, CAST(gap_pct AS DOUBLE) AS gap_pct, gap_source, "
                       f"CAST(true_value_price AS DOUBLE) AS true_value_price FROM {fq}.truth_pricing_oracle").toPandas()
    stakes = frames.stakes(spark, fq, d)
    rows = []
    for name in variants.VARIANTS:
        sig = engine.section_signals(sec, pcfg, guard, fcfg["comparables"]["weekday_max"], days_out=d, context=ctx, variant=name)
        r = {x[1]: x for x in oracle_rows(sig.assign(engine_price=sig["recommended_face"]), oracle, t, stakes=stakes)}
        sim = frames.simulator_frame(spark, catalog, schema, d, sec, sig[["event_id", "section"]].assign(engine_price=sig["recommended_face"]), oracle)
        m = metrics(simulate(sim, guard["max_step_pct"], frames.elasticity()))
        rows.append({"variant": name, "flags": r["ORACLE_ALL"][3], "recall": r["ORACLE_ALL"][5], "precision": r["ORACLE_ALL"][6],
                     "p_at_200": r["P_AT_200"][6], "usd_recall": r["RECALL_USD"][8],
                     **{c: r[c][5] for c in ("ORC_GAP_15_20", "ORC_GAP_20_25", "ORC_GAP_25_35", "ORC_GAP_35_UP")},
                     "uplift_capture": m["uplift_capture"], "revenue_change": m["revenue_change"], "events_losing": m["events_losing"],
                     "rev_current": m["current"], "rev_engine": m["engine"], "rev_oracle": m["oracle"]})
    return pd.DataFrame(rows)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--days-out", type=int, default=None)
    a = p.parse_args()
    from pyspark.sql import SparkSession
    out = compare(SparkSession.builder.getOrCreate(), a.catalog, a.schema, a.days_out)
    pd.set_option("display.width", 250, "display.max_columns", 30)
    print(out.round(4).T.to_string())
    print("BEST BY UPLIFT CAPTURE:", out.sort_values("uplift_capture", ascending=False).iloc[0]["variant"])


if __name__ == "__main__":
    main()
