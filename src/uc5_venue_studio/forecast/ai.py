"""ai_forecast on the SQL warehouse (Databricks SQL), then the plain-Python step that turns its output into cell forecasts.

ai_forecast forecasts daily tickets sold per event and price level from the on-sale date to the cut-off. The warehouse call
writes gold_ai_forecast_raw; sql/uc5/forecast/35_ai_remaining.sql sums the sales still to come; allocate() splits that over the
sections of the price level in proportion to seats left x sales rate so far, never above the seats left. If the warehouse call
fails or times out, uc5_forecast uses the comparables model (comparables.py) and says so.
"""
import time

import numpy as np
import pandas as pd

METHOD = "ai_forecast"
EPOCH = pd.Timestamp("2000-01-01")


class AiForecastUnavailable(RuntimeError):
    pass


def run_statement(w, warehouse_id: str, sql: str, timeout_s: int) -> None:
    """Run one statement on the SQL warehouse and wait for it. Raises AiForecastUnavailable on failure or timeout."""
    from databricks.sdk.service.sql import ExecuteStatementRequestOnWaitTimeout, StatementState
    r = w.statement_execution.execute_statement(statement=sql, warehouse_id=warehouse_id, wait_timeout="30s",
                                                on_wait_timeout=ExecuteStatementRequestOnWaitTimeout.CONTINUE)
    t0 = time.time()
    while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
        if time.time() - t0 > timeout_s:
            w.statement_execution.cancel_execution(r.statement_id)
            raise AiForecastUnavailable(f"warehouse statement timed out after {timeout_s}s")
        time.sleep(5)
        r = w.statement_execution.get_statement(r.statement_id)
    if r.status.state != StatementState.SUCCEEDED:
        err = r.status.error.message if r.status.error else str(r.status.state)
        raise AiForecastUnavailable(err[:500])


def allocate(cells: pd.DataFrame, remaining: pd.DataFrame) -> pd.DataFrame:
    """cells: event_id, section, price_level, days_out, seats, sold_to_date. remaining: event_id, price_level, rem_p50, rem_p80.
    Returns cells with forecast_p50 / forecast_p80 / method."""
    rem = remaining.set_index(["event_id", "price_level"])
    parts = []
    for (eid, L), g in cells.groupby(["event_id", "price_level"]):
        left = (g["seats"] - g["sold_to_date"]).clip(lower=0).to_numpy(float)
        rate = g["sold_to_date"].to_numpy(float) / np.maximum(g["seats"].to_numpy(float), 1) + 0.05
        wgt = left * rate
        out = g[["event_id", "section", "price_level", "days_out", "seats", "sold_to_date"]].copy()
        for col, key in (("forecast_p50", "rem_p50"), ("forecast_p80", "rem_p80")):
            total = float(rem[key].get((eid, L), 0.0)) if (eid, L) in rem.index else 0.0
            add = np.zeros(len(g))
            for _ in range(4):           # spill what a full section cannot take over the others
                room = left - add
                w = wgt * (room > 1e-9)
                if w.sum() <= 0 or total <= 1e-9:
                    break
                step = np.minimum(total * w / w.sum(), room)
                add += step
                total -= step.sum()
            out[col] = np.rint(g["sold_to_date"].to_numpy(float) + add).astype("int64")
        out["forecast_p80"] = np.minimum(out["forecast_p80"], out["forecast_p50"])
        parts.append(out)
    res = pd.concat(parts, ignore_index=True)
    res["method"] = METHOD
    return res
