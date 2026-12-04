"""Lakebase (Postgres) access: events, manifest versions, rollback, price decisions. OAuth token for the app's own identity; nothing stored.
Postgres role = env PGUSER (set by the app's database resource), else the identity's client id (service principal) or user name."""
import os

from services import settings
from services.cache import ttl_cache

_state: dict = {}


def _connect():
    from uc5_venue_studio.db import migrate
    lb = migrate.lakebase_config()
    w = migrate._client()
    host = os.environ.get("PGHOST") or lb["host"]
    user = os.environ.get("PGUSER") or os.environ.get("CME_LAKEBASE_USER") or w.config.client_id or w.current_user.me().user_name
    token = migrate.get_token(lb, workspace_client=w)
    conn = migrate.connect(**migrate.connection_params({**lb, "host": host, "user": user}, token))
    return conn, lb


def conn():
    """A live connection (reopened when the token has expired or the link dropped)."""
    c = _state.get("conn")
    try:
        if c is not None and not c.closed:
            cur = c.cursor()
            cur.execute("SELECT 1")
            c.commit()
            return c
    except Exception:  # noqa: BLE001
        pass
    c, lb = _connect()
    c.cursor().execute(f"SET search_path TO {lb['schema']}")
    c.commit()
    _state["conn"], _state["lb"] = c, lb
    return c


def store():
    """A PgStore on the live connection (deal capacity from Delta, read once)."""
    from uc5_venue_studio.manifest.store import PgStore
    from services import warehouse
    c = conn()
    if _state.get("store_conn") is not c:
        _state["store"] = PgStore(c, _state["lb"]["schema"], deal_capacity=warehouse.deal_capacity())
        _state["store_conn"] = c
    return _state["store"]


def _rows(sql, args=()):
    c = conn()
    try:
        cur = c.cursor()
        cur.execute(sql, args)
        out = cur.fetchall()
        c.commit()
        return out
    except Exception:
        c.rollback()
        raise


@ttl_cache("lb.events", 15)
def events() -> list[dict]:
    rows = _rows("SELECT e.event_id, e.event_date::text, e.configuration_id, c.name, max(v.version_no), count(v.version_id) "
                 "FROM event e JOIN configuration c ON c.configuration_id = e.configuration_id "
                 "LEFT JOIN manifest m ON m.event_id = e.event_id LEFT JOIN manifest_version v ON v.manifest_id = m.manifest_id "
                 "GROUP BY e.event_id, e.event_date, e.configuration_id, c.name HAVING count(v.version_id) > 0 ORDER BY e.event_date, e.event_id")
    return [dict(event_id=r[0], event_date=r[1], configuration_id=r[2], configuration=r[3], latest_version_no=r[4], versions=r[5]) for r in rows]


def versions(event_id: str) -> list[dict]:
    return store().versions(event_id)


def latest_version(event_id: str) -> dict:
    return versions(event_id)[-1]


def version_summary(version_id: int) -> dict:
    """Seat counts by status, by price level (sellable seats) and by section, read from manifest_seat."""
    by_status = {r[0]: r[1] for r in _rows("SELECT status, count(*) FROM manifest_seat WHERE version_id = %s GROUP BY status", (version_id,))}
    by_level = {r[0]: r[1] for r in _rows("SELECT price_level, count(*) FROM manifest_seat WHERE version_id = %s AND status = 'sellable' GROUP BY price_level ORDER BY price_level", (version_id,))}
    sections = _rows("SELECT sec.name, count(DISTINCT s.row_label), count(*) FILTER (WHERE ms.status = 'sellable'), count(*) FILTER (WHERE ms.status = 'hold'), "
                     "count(*) FILTER (WHERE ms.status = 'kill'), count(*) FILTER (WHERE ms.status IN ('ada', 'ops')) "
                     "FROM manifest_seat ms JOIN seat s ON s.seat_id = ms.seat_id JOIN section sec ON sec.section_id = s.section_id "
                     "WHERE ms.version_id = %s GROUP BY sec.name ORDER BY sec.name", (version_id,))
    return {"by_status": by_status, "by_level": by_level,
            "sections": [dict(section=r[0], rows=r[1], sellable=r[2], hold=r[3], kill=r[4], other=r[5]) for r in sections]}


def rollback(event_id: str, to_version_id: int, user: str) -> dict:
    """A new (published, not draft) version copied from an older one. Nothing is deleted or overwritten; the new version's parent is the one copied."""
    st = store()
    old = st.get(to_version_id)
    if old.event_id != event_id:
        raise ValueError("version belongs to a different event")
    new = st.add_version(event_id, old.state, parent_version_id=to_version_id, status="published", created_by=user, note=f"rollback: copy of version {old.version_no}")
    return new.meta()


def record_decision(event_id, section, days_out, decision, user, note=None, recommended_face=None, card_hash=None) -> int:
    if decision not in ("approve", "reject", "note"):
        raise ValueError("decision must be approve, reject or note")
    return _rows("INSERT INTO price_decisions (event_id, section, days_out, decision, note, recommended_face, card_hash, decided_by) "
                 "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING decision_id",
                 (event_id, section, int(days_out), decision, note, recommended_face, card_hash, user))[0][0]


def decisions(event_id: str, days_out: int) -> list[dict]:
    rows = _rows("SELECT section, decision, note, decided_by, decided_at::text FROM price_decisions WHERE event_id = %s AND days_out = %s ORDER BY decided_at DESC",
                 (event_id, int(days_out)))
    return [dict(section=r[0], decision=r[1], note=r[2], by=r[3], at=r[4]) for r in rows]


def diag_recorder():
    from core.app_diag import pg_recorder
    return pg_recorder(conn())


def diag_history(limit: int = 30) -> list[dict]:
    return [dict(run_id=r[0], who=r[1], step=f"{r[2]}. {r[3]}", ok=r[4], seconds=float(r[5] or 0), ts=str(r[6])[:19])
            for r in _rows("SELECT run_id, who, step_no, step, ok, seconds, ts FROM app_diagnostics ORDER BY diag_id DESC LIMIT %s", (limit,))]
