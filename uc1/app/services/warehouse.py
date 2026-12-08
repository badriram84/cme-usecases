"""Delta reads and the llm_calls insert through the SQL warehouse, signed in as the app's identity (OAuth from the app environment)."""
import pandas as pd

from services import paths, settings
from core import appsupport
from core.appsupport import sql_lit, ttl_cache
from core.sqlrun import load_statements

_client = None


def client():
    global _client
    if _client is None:
        from databricks.sdk import WorkspaceClient
        _client = WorkspaceClient()
    return _client


def run(sql: str) -> pd.DataFrame:
    return appsupport.run_sql(client(), settings.warehouse_id(), sql)


def run_file(folder: str, name: str, extra: dict | None = None) -> pd.DataFrame:
    return run(load_statements(paths.SQL / folder / name, {**settings.values(), **(extra or {})})[0])


def case_base() -> pd.DataFrame:
    return run_file("cards", "10_case_base.sql")


def month_facts() -> pd.DataFrame:
    return run_file("cards", "30_month_facts.sql")


def evidence_for(order_line_id: str | None, invoice_ids: list[str]) -> pd.DataFrame:
    ids = ", ".join(sql_lit(i) for i in invoice_ids) or "''"
    return run_file("app", "30_evidence_for_case.sql", {"order_line_id": (order_line_id or "").replace("'", "''"), "invoice_ids": ids})


def ledger_summary() -> pd.DataFrame:
    return run_file("app", "40_ledger_summary.sql")


def doc_queue() -> pd.DataFrame:
    return run_file("app", "70_doc_queue.sql")


def l13_pdf_lines(order_line_id: str, invoice_period: str, rate_tol: float) -> pd.DataFrame:
    return run_file("app", "80_l13_pdf_lines.sql", {"order_line_id": order_line_id.replace("'", "''"), "invoice_period": invoice_period[:10], "rate_tol": rate_tol})


def usage_totals() -> pd.DataFrame:
    return run_file("app", "50_usage.sql")


def count_calls(prefix: str) -> dict:
    r = run_file("app", "60_count_calls.sql", {"prefix": prefix.replace("'", "''")}).iloc[0]
    return {"n": int(r.n or 0), "tokens_in": int(r.tokens_in or 0), "tokens_out": int(r.tokens_out or 0), "est_dbu": float(r.est_dbu or 0), "est_cost": float(r.est_cost or 0)}


def insert_llm_calls(rows: list[dict]) -> int:
    """Append the rows of a core CallLog to llm_calls (same columns as the jobs write; est_cost is USD)."""
    if not rows:
        return 0
    vals = ", ".join(f"(TIMESTAMP '{r['ts']:%Y-%m-%d %H:%M:%S}', {sql_lit(r['feature'])}, {sql_lit(r['tier'])}, {sql_lit(r['model'])}, {int(r['attempt'])}, "
                     f"{int(r['tokens_in'])}, {int(r['tokens_out'])}, {int(r['latency_ms'])}, {sql_lit(r['outcome'])}, "
                     f"CAST({sql_lit(r['est_cost'])} AS DECIMAL(18,6)), {sql_lit(r['request_id'])}, CAST({sql_lit(r['est_dbu'])} AS DECIMAL(18,6)))" for r in rows)
    run(f"INSERT INTO {settings.fq()}.llm_calls (ts, feature, tier, model, attempt, tokens_in, tokens_out, latency_ms, outcome, est_cost, request_id, est_dbu) VALUES {vals}")
    return len(rows)


case_base = ttl_cache("wh.case_base", 120)(case_base)
month_facts = ttl_cache("wh.month_facts", 120)(month_facts)
ledger_summary = ttl_cache("wh.ledger", 120)(ledger_summary)
doc_queue = ttl_cache("wh.doc_queue", 120)(doc_queue)
