"""uc5_forecast: sales pace and the sell-through forecast per event x section x price level.

1. SQL builds gold_sales_pace (sold by days-before-event) and gold_sales_daily.
2. The comparables pace-curve model (plain Python, comparables.py) always runs. ai_forecast (SQL warehouse, daily sales per
   event and price level) runs only when asked (--run-ai-forecast true, job parameter run_ai_forecast, default false): it is the
   slow part, so the routine forecast stays short and the backtest turns it on to compare the two methods in MLflow.
3. Both are backtested on the generated season treated as played (each event forecast from the sales before its cut-off,
   against its final sales): event-level MAPE at 30, 14 and 7 days out. ai_forecast is used when it ran and its MAPE at the
   decision day is within config ai_max_mape_ratio of the comparables; otherwise the comparables model is used. The method
   name goes on every row.
4. gold_sellthrough_forecast gets every event x section x price level at the backtest days-out points.
"""
import argparse
import sys
import time
from pathlib import Path

import pandas as pd

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import reader  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402
from uc5_venue_studio.forecast import ai as ai_mod  # noqa: E402
from uc5_venue_studio.forecast import comparables as cmp_mod  # noqa: E402

SQL = SRC.parent / "sql" / "uc5" / "forecast"
STAGE_DDL = ("event_id STRING, section STRING, price_level BIGINT, days_out BIGINT, sold_to_date BIGINT, "
             "forecast_p50 BIGINT, forecast_p80 BIGINT, method STRING")
STAGE_COLS = [c.split()[0] for c in STAGE_DDL.split(", ")]
METHOD_DDL = "suite STRING, code STRING, planted BIGINT, found BIGINT, metric_value DOUBLE, detail STRING"


def sql_values(catalog, schema, **extra):
    return {"catalog": catalog, "schema": schema, **extra}


def backtest(cells_by_d: dict, comp: cmp_mod.Comparables, actual: pd.DataFrame) -> dict:
    """{d: {n, mape, coverage_p80}} over events that have at least min_comps finished similar events."""
    out = {}
    for d, cells in cells_by_d.items():
        tot = cmp_mod.event_totals(cells)
        ok = [e for e in tot["event_id"] if comp.comps(e, d)[1] != "all other events"]
        out[d] = cmp_mod.mape(tot[tot["event_id"].isin(ok)], actual)
    return out


def choose_method(cfg: dict, ai_bt: dict | None, cmp_bt: dict, ai_requested: bool = True) -> tuple[str, str]:
    """ai_forecast first. It is kept only if, at every backtest day, its MAPE is within ai_max_mape_ratio of the comparables'."""
    if "ai_forecast" not in cfg["method_preference"]:
        return cmp_mod.METHOD, "ai_forecast not preferred"
    if not ai_requested:
        return cmp_mod.METHOD, "ai_forecast not requested (run_ai_forecast=false); comparables pace curve used"
    if ai_bt is None:
        return cmp_mod.METHOD, "ai_forecast did not run"
    ratios = {d: (ai_bt[d]["mape"] / cmp_bt[d]["mape"] if cmp_bt[d]["mape"] else float("inf")) for d in cfg["backtest_days_out"]}
    worst_d = max(ratios, key=ratios.get)
    detail = ", ".join(f"{d}d {ratios[d]:.2f}x" for d in sorted(ratios, reverse=True))
    if ratios[worst_d] <= cfg["ai_max_mape_ratio"]:
        return ai_mod.METHOD, f"ai_forecast MAPE vs comparables: {detail} (limit {cfg['ai_max_mape_ratio']}x at every point)"
    return cmp_mod.METHOD, f"ai_forecast MAPE vs comparables: {detail}; worse than the limit {cfg['ai_max_mape_ratio']}x at {worst_d} days"


def run_ai(spark, catalog, schema, warehouse_id, w, cfg, days, by_d, events) -> dict:
    """ai_forecast through the SQL warehouse for each days-out point; returns {d: cell forecasts}."""
    if w is None:
        from databricks.sdk import WorkspaceClient
        w = WorkspaceClient()
    horizon = pd.to_datetime(events["event_date"]).max() - pd.to_datetime(events["on_sale_date"]).min()
    horizon_date = (ai_mod.EPOCH + horizon).date().isoformat()
    out = {}
    for d in days:
        vals = sql_values(catalog, schema, days_out=d, interval_width=cfg["ai"]["interval_width"], horizon_date=horizon_date)
        t = time.time()
        ai_mod.run_statement(w, warehouse_id, load_statements(SQL / "30_ai_forecast.sql", vals)[0], cfg["ai"]["timeout_s"])
        rem = spark.sql(load_statements(SQL / "35_ai_remaining.sql", vals)[0]).toPandas()
        if rem.empty:
            raise ai_mod.AiForecastUnavailable("ai_forecast returned no rows")
        out[d] = ai_mod.allocate(by_d[d].assign(days_out=d), rem)
        print(f"  ai_forecast days_out={d}: {len(rem)} series in {time.time() - t:.0f}s")
    return out


def log_mlflow(cfg: dict, workspace_client, backtests: dict, method: str, why: str, days_out: int) -> str:
    """One MLflow experiment in the workspace, one run per forecast method, so the method choice can be shown in the demo.
    Never fails the job: returns a short status line."""
    try:
        import mlflow
        w = workspace_client
        if w is None:
            from databricks.sdk import WorkspaceClient
            w = WorkspaceClient()
        mlflow.set_tracking_uri("databricks")
        path = f"/Users/{w.current_user.me().user_name}/{cfg['mlflow']['experiment']}"
        mlflow.set_experiment(path)
        for name, bt in backtests.items():
            if not bt:
                continue
            with mlflow.start_run(run_name=name):
                mlflow.log_params({"method": name, "chosen": name == method, "decision_days_out": days_out,
                                   "backtest_days_out": ",".join(str(d) for d in sorted(bt, reverse=True))})
                for d, v in bt.items():
                    mlflow.log_metrics({f"mape_{d}d": float(v["mape"]), f"coverage_p80_{d}d": float(v["coverage_p80"]),
                                        f"events_{d}d": float(v["n"])})
                mlflow.set_tag("choice_reason", why)
        return f"MLflow experiment {path}"
    except Exception as e:  # tracking is a convenience, not part of the forecast
        return f"MLflow not logged: {str(e)[:200]}"


def run(spark, catalog: str, schema: str, warehouse_id: str | None, workspace_client=None, days_out: int | None = None,
        run_ai_forecast: bool = False) -> dict:
    t0 = time.time()
    fq = f"{catalog}.{schema}"
    cfg = cmp_mod.load_forecast_config()
    decision = int(days_out if days_out is not None else cfg["decision_days_out"])
    days = sorted(set(cfg["backtest_days_out"]) | {decision})
    vals = sql_values(catalog, schema, grid=", ".join(str(g) for g in cfg["grid"]))
    for f in ("10_sales_pace.sql", "20_sales_daily.sql"):
        for stmt in load_statements(SQL / f, vals):
            spark.sql(stmt)
    print(f"pace and daily sales built ({time.time() - t0:.0f}s)")
    pace = spark.sql(f"SELECT event_id, section, CAST(price_level AS INT) AS price_level, CAST(days_out AS INT) AS days_out, "
                     f"CAST(seats AS INT) AS seats, CAST(sold_to_date AS INT) AS sold_to_date FROM {fq}.gold_sales_pace").toPandas()
    events = spark.sql(f"SELECT event_id, category, event_date, on_sale_date FROM {fq}.silver_events").toPandas()
    actual = pace[pace["days_out"] == 0].groupby("event_id", as_index=False)["sold_to_date"].sum() \
        .rename(columns={"sold_to_date": "final_sold"})
    comp = cmp_mod.Comparables(pace, events, cfg)
    by_d = {d: pace[pace["days_out"] == d] for d in days}
    cmp_cells = {d: cmp_mod.forecast_cells(by_d[d], comp, d) for d in days}
    cmp_bt = backtest(cmp_cells, comp, actual)
    print("comparables backtest:", {d: round(v["mape"], 4) for d, v in cmp_bt.items()}, f"({time.time() - t0:.0f}s)")

    ai_cells, ai_bt, ai_error = None, None, None
    if run_ai_forecast and "ai_forecast" in cfg["method_preference"]:
        try:
            ai_cells = run_ai(spark, catalog, schema, warehouse_id, workspace_client, cfg, days, by_d, events)
            ai_bt = backtest(ai_cells, comp, actual)
            print("ai_forecast backtest:", {d: round(v["mape"], 4) for d, v in ai_bt.items()}, f"({time.time() - t0:.0f}s)")
        except Exception as e:  # warehouse missing, ai_forecast unavailable, timeout: fall back and say why
            ai_error = str(e)[:300]
            print("ai_forecast not used:", ai_error)
    method, why = choose_method(cfg, ai_bt, cmp_bt, run_ai_forecast)
    print(f"METHOD USED: {method} ({why})")
    cells = ai_cells if method == ai_mod.METHOD else cmp_cells
    final = pd.concat([cells[d] for d in days], ignore_index=True)[STAGE_COLS]
    reader.to_spark_df(spark, final, STAGE_DDL).createOrReplaceTempView("stg_forecast")
    for stmt in load_statements(SQL / "40_write_forecast.sql", vals):
        spark.sql(stmt)
    rows = []
    for name, bt in (("comparables_pace_curve", cmp_bt), ("ai_forecast", ai_bt)):
        for d, v in (bt or {}).items():
            rows.append(("forecast_methods", f"{name}:MAPE_{d}", v["n"], v["n"], v["mape"],
                         f"event-level MAPE, p80 coverage {v['coverage_p80']:.2f}; chosen method {method}: {why}"))
    if ai_error:
        rows.append(("forecast_methods", "ai_forecast:ERROR", 0, 0, None, ai_error))
    reader.to_spark_df(spark, pd.DataFrame(rows, columns=["suite", "code", "planted", "found", "metric_value", "detail"]),
                       METHOD_DDL).createOrReplaceTempView("stg_methods")
    spark.sql(f"INSERT INTO {fq}.eval_results SELECT current_timestamp(), suite, code, planted, found, found, NULL, NULL, true, "
              f"CAST(metric_value AS DECIMAL(18,6)), detail FROM stg_methods")
    print(log_mlflow(cfg, workspace_client, {"comparables_pace_curve": cmp_bt, "ai_forecast": ai_bt}, method, why, decision))
    n = spark.sql(f"SELECT COUNT(*) AS n FROM {fq}.gold_sellthrough_forecast").collect()[0]["n"]
    print(f"gold_sellthrough_forecast: {n} rows, method {method}; done in {time.time() - t0:.0f}s")
    return {"method": method, "comparables": cmp_bt, "ai": ai_bt, "rows": n}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--warehouse-id", default=None)
    p.add_argument("--days-out", type=int, default=None, help="decision day, days before each event (default: forecast.yaml decision_days_out)")
    p.add_argument("--run-ai-forecast", choices=["true", "false"], default="false",
                   help="also run ai_forecast on the SQL warehouse and backtest it against the comparables (slow; default false)")
    a = p.parse_args()
    from pyspark.sql import SparkSession
    run(SparkSession.builder.getOrCreate(), a.catalog, a.schema, a.warehouse_id, days_out=a.days_out,
        run_ai_forecast=a.run_ai_forecast == "true")


if __name__ == "__main__":
    main()
