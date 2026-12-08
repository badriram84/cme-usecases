"""Python checks on a parsed document before anything is trusted. Returns (rows, None) or (None, (reason, detail)). Thresholds come from config/uc1/docs.yaml."""
from datetime import datetime

from uc1_ad_revenue.docs import normalize as N
from uc1_ad_revenue.docs.prompt import LINE_COLS


def check_document(parsed: dict, dtype: str, cfg: dict):
    h, cols = parsed["header"], LINE_COLS[dtype]
    try:
        head = {"invoice_id": h["invoice_id"].strip(), "order_ref": h["order_ref"].strip(), "period_start": N.day(h["period_start"]), "period_end": N.day(h["period_end"]),
                "total": N.number(h["total"]), "commission_pct": N.percent(h["commission"]) if h.get("commission") else 0.0}
        rows = []
        for i, raw in enumerate(parsed["lines"], 1):
            r = dict(zip(cols, [x.strip() for x in raw]))
            row = {"line_no": i, "source_text": " | ".join(raw), "rate": N.number(r["rate"])}
            if dtype == "station":
                row.update(order_line_id=head["order_ref"], spot_id=r["spot_id"].strip(), air_ts=datetime.combine(N.day(r["air_date"]), N.clock(r["air_time"])), units=1.0, amount=row["rate"])
            else:
                row.update(order_line_id=r["order_line_id"].strip(), spot_id=None, air_ts=None, units=N.number(r["units"]), amount=N.number(r["amount"]))
            rows.append(row)
    except (ValueError, KeyError, AttributeError) as e:
        return None, ("unparseable_value", str(e)[:200])
    tol = cfg["amount_tol"]
    for r in rows:
        want = r["units"] / 1000.0 * r["rate"] if dtype == "digital" else r["rate"]
        if abs(r["amount"] - want) > tol:
            return None, ("line_amount_mismatch", f"line {r['line_no']}: amount {r['amount']:.2f} vs units x rate {want:.2f}")
    s = sum(r["amount"] for r in rows)
    net = round(s * (1 - head["commission_pct"] / 100.0), 2)
    if abs(net - head["total"]) > cfg["total_tol_per_line"] * (len(rows) + 1):
        return None, ("total_mismatch", f"lines sum to {net:.2f} after commission, printed total {head['total']:.2f}")
    return {"head": head, "rows": rows}, None
