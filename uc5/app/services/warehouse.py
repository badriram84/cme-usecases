"""Delta reads (and the llm_calls insert) through the SQL warehouse, signed in as the app's service principal (OAuth from the app environment)."""
import pandas as pd

from services import settings
from services.cache import ttl_cache

TTL = 60
_INT = {"INT", "LONG", "SHORT", "BYTE", "BIGINT"}
_FLT = {"DOUBLE", "FLOAT", "DECIMAL"}
_client = None


def client():
    global _client
    if _client is None:
        from databricks.sdk import WorkspaceClient
        _client = WorkspaceClient()
    return _client


def run_sql(sql: str, w=None) -> pd.DataFrame:
    w = w or client()
    r = w.statement_execution.execute_statement(warehouse_id=settings.warehouse_id(), statement=sql, wait_timeout="50s")
    if r.status.state.value != "SUCCEEDED":
        raise RuntimeError(f"SQL failed: {r.status.state.value} {getattr(r.status.error, 'message', '')}")
    cols = [(c.name, c.type_name.value if c.type_name else "STRING") for c in (r.manifest.schema.columns if r.manifest and r.manifest.schema else [])]
    df = pd.DataFrame(r.result.data_array if r.result and r.result.data_array else [], columns=[c for c, _ in cols])
    for c, t in cols:
        if t in _INT:
            df[c] = pd.to_numeric(df[c]).astype("Int64")
        elif t in _FLT:
            df[c] = pd.to_numeric(df[c])
    return df


class QuerySession:
    """The one thing the existing card builder needs from Spark: .sql(text).toPandas()."""
    def sql(self, text):
        df = run_sql(text)
        return type("R", (), {"toPandas": staticmethod(lambda: df)})


def _q(sql):
    return run_sql(sql)


@ttl_cache("wh.events", TTL)
def events_meta() -> pd.DataFrame:
    return _q(f"SELECT event_id, CAST(event_date AS STRING) AS event_date, configuration_id FROM {settings.fq()}.silver_events ORDER BY event_date, event_id")


@ttl_cache("wh.check_status", TTL)
def check_status() -> pd.DataFrame:
    """Issues per event and check code, from the build job's checks (gold_manifest_issues)."""
    return _q(f"SELECT event_id, check_code, severity, count(*) AS n FROM {settings.fq()}.gold_manifest_issues GROUP BY event_id, check_code, severity")


@ttl_cache("wh.deal_capacity", 600)
def deal_capacity() -> dict:
    df = _q(f"SELECT event_id, deal_capacity FROM {settings.fq()}.silver_deal_sheet")
    return {r.event_id: int(r.deal_capacity) for r in df.itertuples()}


@ttl_cache("wh.levels", TTL)
def level_recs(days_out: int) -> pd.DataFrame:
    return _q(f"SELECT event_id, price_level, CAST(current_face AS DOUBLE) AS current_face, CAST(recommended_face AS DOUBLE) AS recommended_face, "
              f"CAST(change_pct AS DOUBLE) AS change_pct, seats_at_price, reason_codes FROM {settings.fq()}.gold_price_recommendation WHERE days_out = {int(days_out)}")


@ttl_cache("wh.allotment", TTL)
def allotment(days_out: int) -> pd.DataFrame:
    return _q(f"SELECT event_id, section, action, qty, CAST(floor_price AS DOUBLE) AS floor_price, CAST(by_date AS STRING) AS by_date, expected_unsold_p80, "
              f"seats_left, rationale FROM {settings.fq()}.gold_allotment_recommendation WHERE days_out = {int(days_out)} "
              f"ORDER BY expected_unsold_p80 DESC, event_id, section")


def usage_totals() -> pd.DataFrame:
    return _q(f"SELECT feature, tier, count(*) AS calls, sum(tokens_in) AS tokens_in, sum(tokens_out) AS tokens_out, CAST(avg(latency_ms) AS INT) AS avg_latency_ms, "
              f"CAST(sum(est_dbu) AS DOUBLE) AS est_dbu, CAST(sum(est_cost) AS DOUBLE) AS est_cost FROM {settings.fq()}.llm_calls GROUP BY feature, tier ORDER BY feature, tier")


def count_calls(request_prefix: str) -> int:
    p = request_prefix.replace("'", "''")
    return int(_q(f"SELECT count(*) AS n FROM {settings.fq()}.llm_calls WHERE request_id LIKE '{p}%'").n[0])


def _lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("\\", "\\\\").replace("'", "''") + "'"


def insert_llm_calls(rows: list[dict]) -> int:
    """Append the rows of a core CallLog to llm_calls (same columns as the jobs write; est_cost is USD)."""
    if not rows:
        return 0
    vals = ", ".join(f"(TIMESTAMP '{r['ts']:%Y-%m-%d %H:%M:%S}', {_lit(r['feature'])}, {_lit(r['tier'])}, {_lit(r['model'])}, {int(r['attempt'])}, "
                     f"{int(r['tokens_in'])}, {int(r['tokens_out'])}, {int(r['latency_ms'])}, {_lit(r['outcome'])}, "
                     f"CAST({_lit(r['est_cost'])} AS DECIMAL(18,6)), {_lit(r['request_id'])}, CAST({_lit(r['est_dbu'])} AS DECIMAL(18,6)))" for r in rows)
    run_sql(f"INSERT INTO {settings.fq()}.llm_calls (ts, feature, tier, model, attempt, tokens_in, tokens_out, latency_ms, outcome, est_cost, request_id, est_dbu) VALUES {vals}")
    return len(rows)
