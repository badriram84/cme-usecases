"""Generic step runner for an app's Diagnostics page and its smoke job: the same named steps run as whoever is signed in (the user in a job, the
app's service principal in the app), each timed, pass or fail, and every result can be written to the app_diagnostics table in Lakebase."""
import time
import uuid
from datetime import datetime, timezone

APP_DIAG_INSERT = ("INSERT INTO app_diagnostics (run_id, who, step_no, step, ok, seconds, info) VALUES (%s, %s, %s, %s, %s, %s, %s)")


def run_steps(steps: list[tuple[str, object]], who: str, run_id: str | None = None, record=None, log=print) -> list[dict]:
    """steps = [(name, fn)], fn() -> info string. Returns [{run_id, who, n, name, ok, seconds, info}]. A failing step does not stop the run.
    record(row) is called per result; a failure there is added to the info, never raised."""
    run_id, out = run_id or uuid.uuid4().hex[:8], []
    for n, (name, fn) in enumerate(steps, 1):
        t0 = time.perf_counter()
        try:
            ok, info = True, str(fn())
        except Exception as e:  # noqa: BLE001
            ok, info = False, f"{type(e).__name__}: {str(e)[:300]}"
        row = {"run_id": run_id, "who": who, "n": n, "name": name, "ok": ok, "seconds": round(time.perf_counter() - t0, 2), "info": info[:500],
               "ts": datetime.now(timezone.utc).replace(tzinfo=None)}
        if record:
            try:
                record(row)
            except Exception as e:  # noqa: BLE001
                row["info"] += f" [not recorded: {type(e).__name__}]"
        out.append(row)
        log(f"STEP {n} {'PASS' if ok else 'FAIL'} {name} {row['seconds']:.2f}s | {row['info'][:240]}")
    return out


def pg_recorder(conn):
    """A record() that inserts into app_diagnostics on an open Lakebase connection."""
    def rec(r):
        try:
            conn.cursor().execute(APP_DIAG_INSERT, (r["run_id"], r["who"], r["n"], r["name"], r["ok"], r["seconds"], r["info"]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return rec
