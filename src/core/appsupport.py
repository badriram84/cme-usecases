"""Small helpers shared by Streamlit apps (no Streamlit import, so jobs and tests use them): TTL cache with a first/cached timing log, and Delta
reads through the SQL warehouse as whoever the Databricks client is signed in as."""
import functools
import time

import pandas as pd

TIMINGS: list[dict] = []
_STORE: dict = {}
_INT, _FLT = {"INT", "LONG", "SHORT", "BYTE", "BIGINT"}, {"DOUBLE", "FLOAT", "DECIMAL"}


def clear():
    _STORE.clear()


def ttl_cache(name: str, ttl_s: float, clock=time.monotonic):
    def deco(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            key, t0 = (name, repr(a), repr(sorted(k.items()))), time.perf_counter()
            hit = _STORE.get(key)
            if hit and clock() - hit[0] < ttl_s:
                TIMINGS.append({"call": name, "kind": "cached", "s": time.perf_counter() - t0})
                return hit[1]
            val = fn(*a, **k)
            _STORE[key] = (clock(), val)
            TIMINGS.append({"call": name, "kind": "first", "s": time.perf_counter() - t0})
            return val
        return inner
    return deco


def run_sql(w, warehouse_id: str, sql: str) -> pd.DataFrame:
    """One statement on the warehouse -> DataFrame (integer and float columns typed)."""
    r = w.statement_execution.execute_statement(warehouse_id=warehouse_id, statement=sql, wait_timeout="50s")
    if r.status.state.value != "SUCCEEDED":
        raise RuntimeError(f"SQL failed: {r.status.state.value} {getattr(r.status.error, 'message', '')}")
    cols = [(c.name, c.type_name.value if c.type_name else "STRING") for c in (r.manifest.schema.columns if r.manifest and r.manifest.schema else [])]
    rows = list(r.result.data_array) if r.result and r.result.data_array else []
    nxt = r.result.next_chunk_index if r.result else None
    while nxt is not None:            # large results arrive in chunks
        ch = w.statement_execution.get_statement_result_chunk_n(r.statement_id, nxt)
        rows += ch.data_array or []
        nxt = ch.next_chunk_index
    df = pd.DataFrame(rows, columns=[c for c, _ in cols])
    for c, t in cols:
        if t in _INT:
            df[c] = pd.to_numeric(df[c]).astype("Int64")
        elif t in _FLT:
            df[c] = pd.to_numeric(df[c])
        elif t == "BOOLEAN":
            df[c] = df[c].map(lambda v: None if v is None else str(v).lower() == "true").astype(object)
    return df


def sql_lit(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("\\", "\\\\").replace("'", "''") + "'"
