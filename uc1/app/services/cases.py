"""Review queue, case card and ledger numbers for the pages: plain pandas over Delta results (SQL does the money maths; here only grouping, filtering and
formatting). No Streamlit. A case is one order line (or unmatched invoice line) plus rule code; case_id = case_key|rule_code."""
import json

import pandas as pd

from services import paths, settings, warehouse  # noqa: F401
from core.appsupport import ttl_cache
from uc1_ad_revenue.explain import cards as C, fields as F, text as T
from uc1_ad_revenue.explain.config import load_explain_config

BANDS = ("red", "amber", "overpaid")


def case_id(case_key: str, code: str) -> str:
    return f"{case_key}|{code}"


def queue() -> pd.DataFrame:
    """One row per case, highest priority first: rule code, advertiser, first invoice period, age, band, gap and recoverable totals."""
    b = warehouse.case_base().copy()
    b["advertiser"] = b["advertiser_name"].fillna("(no advertiser)")
    b = b.sort_values(["priority_score", "gap_amt"], ascending=False)
    g = b.groupby(["case_key", "gap_code"], sort=False)
    q = g.agg(advertiser=("advertiser", "first"), order_line_id=("order_line_id", "first"), invoice_period=("invoice_period", "min"), months=("invoice_period", "nunique"),
              age_days=("age_days", "max"), band=("band", "first"), priority=("priority_score", "max"), gap=("gap_amt", "sum"), recoverable=("recoverable_amt", "sum")).reset_index()
    q = q.rename(columns={"gap_code": "rule_code"})
    q["case_id"] = [case_id(k, c) for k, c in zip(q["case_key"], q["rule_code"])]
    q["invoice_period"] = q["invoice_period"].astype(str).str[:7]
    return q.sort_values(["priority", "case_key"], ascending=[False, True]).reset_index(drop=True)


def age_buckets() -> dict:
    edges = load_explain_config()["app"]["age_buckets"]
    out, lo = {}, 0
    for e in edges:
        out[f"{lo}-{e} days"] = (lo, e)
        lo = e + 1
    out[f"{lo}+ days"] = (lo, 10**6)
    return out


def filtered(q: pd.DataFrame, codes=(), advertisers=(), periods=(), ages=(), bands=(), status: dict | None = None, statuses=()) -> pd.DataFrame:
    m = pd.Series(True, index=q.index)
    for col, vals in (("rule_code", codes), ("advertiser", advertisers), ("invoice_period", periods), ("band", bands)):
        if vals:
            m &= q[col].isin(vals)
    if ages:
        bk = age_buckets()
        m &= pd.concat([q["age_days"].between(*bk[a]) for a in ages], axis=1).any(axis=1)
    out = q[m].copy()
    out["status"] = [(status or {}).get(c, ("open", None))[0] for c in out["case_id"]]
    return out[out["status"].isin(statuses)] if statuses else out


def totals(q: pd.DataFrame) -> dict:
    return {"cases": int(len(q)), "gap": float(q["gap"].sum()), "recoverable": float(q["recoverable"].sum())}


def _ids(rows: pd.DataFrame) -> list[str]:
    ids = {i for i in rows["invoice_id"].dropna()}
    for e in rows["evidence"].dropna():
        try:
            v = json.loads(e).get("invoice_id")
        except (ValueError, AttributeError):
            v = None
        if v:
            ids.add(v)
    return sorted(ids)


def card(cid: str) -> dict:
    """The card of one case: facts, per-month table (multi-month), evidence rows and the clause, built by the UC1 card builder."""
    key, code = cid.rsplit("|", 1)
    b = warehouse.case_base()
    rows = b[(b["case_key"] == key) & (b["gap_code"] == code)]
    if rows.empty:
        raise KeyError(f"no such case: {cid}")
    top = rows.sort_values("priority_score", ascending=False).iloc[0]
    ev = warehouse.evidence_for(top["order_line_id"] if isinstance(top["order_line_id"], str) else None, _ids(rows))
    c = C.build_card(rows, ev, month_facts=warehouse.month_facts() if len(rows) > 1 else None)
    c["case_id"] = cid
    return c


def template(c: dict) -> dict:
    """The default explanation (zero tokens): the rule's template text without the next step, and the next step shown on its own."""
    full, nxt = T.fallback_explanation(c), F.next_action(c)
    return {"text": full[: -len(nxt)].rstrip() if full.endswith(nxt) else full, "next_step": nxt}


def split_next_step(text: str, c: dict) -> str:
    nxt = F.next_action(c)
    return text[: -len(nxt)].rstrip() if text.endswith(nxt) else text


def doc_queue() -> pd.DataFrame:
    """PDFs waiting for a person, by reason (never findings)."""
    return warehouse.doc_queue()


def l13_side_by_side(c: dict) -> pd.DataFrame:
    """One row per PDF line of an L13 case: what the PDF says (with its source text) next to the billing line and the as-run match."""
    tol = yaml_rate_tol()
    d = warehouse.l13_pdf_lines(c["order_line_id"] or "", c["invoice_period"], tol).copy()
    d["differs"] = [("rate" if abs(r.pdf_rate - r.billing_rate) > tol else "") + ("spot not in as-run" if r.is_spot and r.as_run_rows == 0 else "") for r in d.itertuples()]
    return d


def yaml_rate_tol() -> float:
    import yaml
    return float(yaml.safe_load((paths.ROOT / "config" / "uc1" / "docs.yaml").read_text(encoding="utf-8"))["extract"]["rate_match_tol"])


def stages() -> list[tuple[str, float]]:
    r = warehouse.ledger_summary().iloc[0]
    return [(k, float(r[k])) for k in ("booked", "served", "verified", "billable", "billed", "paid")]


def recoverable_by(q: pd.DataFrame, col: str) -> pd.DataFrame:
    return q.groupby(col, as_index=False).agg(cases=("case_id", "count"), recoverable=("recoverable", "sum"), gap=("gap", "sum")).sort_values("recoverable", ascending=False)


queue = ttl_cache("cases.queue", 120)(queue)
card = ttl_cache("cases.card", 120)(card)
