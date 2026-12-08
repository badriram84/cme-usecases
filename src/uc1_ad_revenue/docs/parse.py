"""One document: text -> small-tier call (mid only as the one escalation) -> Python checks. Pure functions over page text and an LLM config; no Spark."""
from core import llm
from core.llm import calls
from uc1_ad_revenue.docs import checks, prompt


def parse_document(file: str, text: str, llm_cfg: dict, log, docs_cfg: dict, client=None, max_out: int = 400) -> dict:
    """{'file', 'status': 'parsed'|'review', 'reason', 'detail', 'doc': {'head','rows'}|None, 'tier'}. A failed call or check is a review item, never a finding."""
    dtype = prompt.doc_type(text)
    parts = docs_cfg["parts"][dtype]          # station: header and lines in two calls (a spot list does not fit one 400-token reply); digital: one call
    out = {"file": file, "dtype": dtype, "tier": None, "attempts": 0}
    got = {}
    for part in parts:
        msgs = prompt.messages(text, dtype, part)
        res = calls.run_policy("doc_parse", [(t, False) for t in docs_cfg["tier_steps"]], lambda _e, m=msgs: m, prompt.validate_factory(text, dtype, part), llm_cfg, log,
                               client=client, request_id=file, max_out=max_out)
        out["attempts"] += res.attempts
        out["tier"] = res.tiers[-1] if res.tiers else out["tier"]
        if not res.ok:
            return {**out, "status": "review", "reason": "provenance_or_schema_failed", "detail": f"{part}: {(res.error or '')[:280]}", "doc": None}
        got[part] = prompt.canon(res.parsed, part)
    merged = {"header": next(g["header"] for g in got.values() if g["header"]), "lines": next(g["lines"] for g in got.values() if g["lines"])}
    doc, bad = checks.check_document(merged, dtype, docs_cfg)
    if bad:
        return {**out, "status": "review", "reason": bad[0], "detail": bad[1], "doc": None}
    return {**out, "status": "parsed", "reason": None, "detail": None, "doc": doc}
