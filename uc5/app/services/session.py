"""Per-session usage numbers from the call rows the pages collected (no Streamlit)."""


def summarize(rows: list[dict]) -> dict:
    return {"calls": len(rows), "tokens_in": sum(r["tokens_in"] for r in rows), "tokens_out": sum(r["tokens_out"] for r in rows),
            "est_dbu": sum(r["est_dbu"] or 0 for r in rows), "est_cost": sum(r["est_cost"] or 0 for r in rows),
            "avg_latency_ms": int(sum(r["latency_ms"] for r in rows) / len(rows)) if rows else 0}
