"""One document: text -> small-tier call (mid only as the one escalation) -> Python checks. Pure functions over page text and an LLM config; no Spark."""
from core import llm
from core.llm import calls
from uc1_ad_revenue.docs import checks, prompt


def parse_document(file: str, text: str, llm_cfg: dict, log, docs_cfg: dict, client=None, max_out: int = 400) -> dict:
    """{'file', 'status': 'parsed'|'review', 'reason', 'detail', 'doc': {'head','rows'}|None, 'tier'}. A failed call or check is a review item, never a finding."""
    dtype = prompt.doc_type(text)
    msgs = prompt.messages(text, dtype)
    res = calls.run_policy("doc_parse", [(t, False) for t in docs_cfg["tier_steps"]], lambda _e: msgs, prompt.validate_factory(text, dtype), llm_cfg, log,
                           client=client, request_id=file, max_out=max_out)
    out = {"file": file, "dtype": dtype, "tier": res.tiers[-1] if res.tiers else None, "attempts": res.attempts}
    if not res.ok:
        return {**out, "status": "review", "reason": "provenance_or_schema_failed", "detail": (res.error or "")[:300], "doc": None}
    doc, bad = checks.check_document(prompt.canon(res.parsed), dtype, docs_cfg)
    if bad:
        return {**out, "status": "review", "reason": bad[0], "detail": bad[1], "doc": None}
    return {**out, "status": "parsed", "reason": None, "detail": None, "doc": doc}
