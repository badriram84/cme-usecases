"""Lakebase (Postgres) state: case status, decisions, draft versions, diagnostics. OAuth token for the app's own identity; nothing stored.
Role = env PGUSER (set by the app's database resource), else CME_LAKEBASE_USER, else the identity's client id or user name."""
from services import paths, settings  # noqa: F401
from core import lakebase as lb_core

_state: dict = {}
DECISIONS = {"approve": "approved", "reject": "rejected", "needs_info": "needs_info"}


def conn():
    """A live connection (reopened when the token has expired or the link dropped)."""
    c = _state.get("conn")
    try:
        if c is not None and not c.closed:
            c.cursor().execute("SELECT 1")
            c.commit()
            return c
    except Exception:  # noqa: BLE001
        pass
    _state["conn"] = lb_core.connect_lakebase(lb_core.lakebase_config(settings.cfg(), "uc1"))
    return _state["conn"]


def _run(sql, args=(), fetch=True):
    c = conn()
    try:
        cur = c.cursor()
        cur.execute(sql, args)
        out = cur.fetchall() if fetch else None
        c.commit()
        return out
    except Exception:
        c.rollback()
        raise


def states() -> dict:
    """{case_id: (status, assignee)} for cases someone has acted on."""
    return {r[0]: (r[1], r[2]) for r in _run("SELECT case_id, status, assignee FROM review_case_state")}


def set_status(case_id: str, status: str, user: str) -> None:
    _run("INSERT INTO review_case_state (case_id, status, assignee, updated_at) VALUES (%s, %s, %s, now()) "
         "ON CONFLICT (case_id) DO UPDATE SET status = EXCLUDED.status, assignee = EXCLUDED.assignee, updated_at = now()", (case_id, status, user), fetch=False)


def record_decision(case_id: str, decision: str, note: str, user: str) -> int:
    if decision not in DECISIONS:
        raise ValueError("decision must be approve, reject or needs_info")
    did = _run("INSERT INTO review_decisions (case_id, decision, note, user_name) VALUES (%s, %s, %s, %s) RETURNING decision_id", (case_id, decision, note or None, user))[0][0]
    set_status(case_id, DECISIONS[decision], user)
    return did


def decisions(case_id: str) -> list[dict]:
    return [dict(decision=r[0], note=r[1], user=r[2], ts=str(r[3])[:19]) for r in
            _run("SELECT decision, note, user_name, ts FROM review_decisions WHERE case_id = %s ORDER BY ts DESC", (case_id,))]


def drafts(case_id: str) -> list[dict]:
    return [dict(version=r[0], text=r[1], source=r[2], user=r[3], ts=str(r[4])[:19]) for r in
            _run("SELECT version, text, source, user_name, ts FROM draft_versions WHERE case_id = %s ORDER BY version", (case_id,))]


def add_draft_version(case_id: str, text: str, source: str, user: str) -> int:
    """A new version (max + 1). Existing versions are never touched."""
    return _run("INSERT INTO draft_versions (case_id, version, text, source, user_name) "
                "VALUES (%s, COALESCE((SELECT max(version) FROM draft_versions WHERE case_id = %s), 0) + 1, %s, %s, %s) RETURNING version",
                (case_id, case_id, text, source, user))[0][0]


def diag_recorder():
    from core.app_diag import pg_recorder
    return pg_recorder(conn())


def diag_history(limit: int = 30) -> list[dict]:
    return [dict(run_id=r[0], who=r[1], step=f"{r[2]}. {r[3]}", ok=r[4], seconds=float(r[5] or 0), ts=str(r[6])[:19]) for r in
            _run("SELECT run_id, who, step_no, step, ok, seconds, ts FROM app_diagnostics ORDER BY diag_id DESC LIMIT %s", (limit,))]
