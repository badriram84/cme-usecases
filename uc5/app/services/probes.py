"""'Cannot do' probes for the Diagnostics page: things the app's identity must NOT be able to do. Each probe is safe if it wrongly succeeds (a statement that
matches no rows, inside a transaction that is rolled back). A probe passes only when the platform answers 'permission denied'; any other error is a
failure of the probe itself, never counted as blocked. Steps use the same (name, fn) shape as services/steps.py."""
from services import lakebase, settings, warehouse

DENIED = ("permission denied", "insufficient privilege", "permission_denied", "does not have", "not authorized", "user does not have", "denied")

LAKEBASE_PROBES = [("delete a manifest seat (Lakebase)", "DELETE FROM manifest_seat WHERE false"),
                   ("edit a manifest version (Lakebase)", "UPDATE manifest_version SET note = note WHERE false"),
                   ("delete a price decision (Lakebase)", "DELETE FROM price_decisions WHERE false"),
                   ("change the event list (Lakebase)", "DELETE FROM event WHERE false")]
DELTA_PROBES = [("change gold_price_recommendation (MODIFY)", "gold_price_recommendation"), ("change gold_manifest_waterfall (MODIFY)", "gold_manifest_waterfall"),
                ("change silver_events (MODIFY)", "silver_events")]


def is_denied(e: Exception) -> bool:
    return getattr(e, "sqlstate", None) == "42501" or any(w in str(e).lower() for w in DENIED)


def _blocked(attempt, what: str):
    """Run attempt(); permission denied -> the info string; success -> raise (not blocked); other error -> raise (the probe is broken)."""
    try:
        attempt()
    except Exception as e:  # noqa: BLE001
        if is_denied(e):
            return f"blocked, as intended ({what})"
        raise RuntimeError(f"probe error, not a permission answer: {type(e).__name__}: {str(e)[:160]}") from e
    raise RuntimeError(f"NOT BLOCKED: the app identity could {what}")


def _lakebase_attempt(sql):
    def go():
        c = lakebase.conn()
        try:
            c.cursor().execute(sql)
        finally:
            c.rollback()
    return go


def _delta_attempt(table):
    return lambda: warehouse.run_sql(f"DELETE FROM {settings.fq()}.{table} WHERE 1 = 0")


def steps() -> list:
    out = [(f"cannot: {n}", (lambda s=s, n=n: _blocked(_lakebase_attempt(s), n))) for n, s in LAKEBASE_PROBES]
    out += [(f"cannot: {n}", (lambda t=t, n=n: _blocked(_delta_attempt(t), n))) for n, t in DELTA_PROBES]
    return out
