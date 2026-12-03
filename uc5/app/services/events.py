"""Events list with M1-M11 status, joined from Lakebase (versions) and Delta (the checks the build job ran)."""
from services import lakebase, warehouse
from services.cache import ttl_cache

CODES = [f"M{i}" for i in range(1, 12)]


@ttl_cache("events.list", 30)
def event_rows() -> list[dict]:
    st = warehouse.check_status()
    by_event = {}
    for r in st.itertuples():
        by_event.setdefault(r.event_id, {})[r.check_code] = (r.severity, int(r.n))
    out = []
    for e in lakebase.events():
        checks = by_event.get(e["event_id"], {})
        e = {**e, "checks": {c: (checks[c][1] if c in checks else 0) for c in CODES}}
        e["open_codes"] = [c for c in CODES if e["checks"][c]]
        out.append(e)
    return out
