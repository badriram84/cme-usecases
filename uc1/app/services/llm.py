"""Rephrase (small tier, tier selector) and draft note (mid tier) through the UC1 explainer and draft modules. Every call is logged to llm_calls.
A hung endpoint is cut at the configured timeout and tried once more; if that fails too the template stays and the result says so."""
import time

from services import paths, settings, warehouse  # noqa: F401
from core import llm
from uc1_ad_revenue.explain import draft as D, explainer as E
from uc1_ad_revenue.explain.config import load_clauses, load_explain_config

_ready: dict = {}


def llm_cfg(tier: str = "small") -> dict:
    cfg = llm.load_llm_config(endpoints=settings.endpoints())
    app = load_explain_config()["app"]
    if not _ready:
        llm.base.configure_client(timeout_s=app["llm_timeout_s"], max_retries=0)     # visible timeout; the retry is ours, below
        llm.base._local.client = None
        _ready["on"] = True
    if tier == "mid":      # the explainer calls the 'small' slot; the selector points that slot at the mid endpoint
        cfg["tiers"]["small"] = dict(cfg["tiers"]["mid"])
    return cfg


def _tag(rows: list[dict]) -> list[dict]:
    """Tier column = the tier of the endpoint actually called (the selector may point the small slot at the mid endpoint)."""
    mid = settings.endpoints()["mid"]
    for r in rows:
        r["tier"] = "mid" if r["model"] == mid else "small"
    return rows


def _timed_out(res: dict) -> bool:
    return "endpoint error" in (res.get("reason") or "")


def _once(fn, cfg, retries):
    log = llm.CallLog(cfg)
    t0, res, tries = time.perf_counter(), None, 0
    for tries in range(1, retries + 2):
        res = fn(log)
        if not _timed_out(res):
            break
    rows = _tag(log.rows)
    warehouse.insert_llm_calls(rows)
    return {**res, "timed_out": _timed_out(res), "tries": tries, "seconds": round(time.perf_counter() - t0, 1), "rows": rows}


def rephrase(card: dict, tier: str, request_id: str) -> dict:
    """Result of the explainer: text (shown), source 'llm' or 'fallback', timed_out, rows. Fallback = the template."""
    cfg, ecfg, lib = llm_cfg(tier), load_explain_config(), load_clauses()
    return _once(lambda log: E.explain(card, cfg, ecfg, lib, log, request_id=request_id), cfg, ecfg["app"]["llm_retries"])


def draft(card: dict, request_id: str) -> dict:
    """Result of the draft module (always the mid tier): text with the DRAFT marker or None (withheld, with reason)."""
    cfg, ecfg, lib = llm_cfg("small"), load_explain_config(), load_clauses()
    return _once(lambda log: D.draft(card, cfg, ecfg, lib, log, request_id=request_id), cfg, ecfg["app"]["llm_retries"])
