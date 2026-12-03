"""Feature A: plain English -> typed manifest edits.

Flow: guard words -> LLM (small, small with the error, mid) -> JSON parse -> schema validation -> dry run through the typed-edit
engine on a scratch copy (all-or-nothing, M1-M11) -> preview diff. Nothing is saved unless confirm=True AND the dry run was clean.
Guards in code, not in the prompt: every value of an edit must trace to the request text or a Python resolver (provenance; a value that
does not trace becomes a question, never an edit, never retried); a deterministic detector knows which fields a request lacks, so a
question from the small model about a complete request escalates once to mid. Section existence is decided by the engine (M5).
A check rejection (M-code) is final: the request conflicts with the manifest, so the reply is a block with the codes, not a retry.
The LLM never sees the full manifest and never computes anything; the seat counts in the preview come from the engine."""
import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass, field

from core import llm
from uc5_venue_studio.llm import edit_prompt
from uc5_venue_studio.llm.ambiguity import analyse
from uc5_venue_studio.llm.resolvers import provenance_resolvers
from uc5_venue_studio.llm.dates import resolve_dates
from uc5_venue_studio.llm.inventory import inventory_text
from uc5_venue_studio.manifest.checks import load_check_config
from uc5_venue_studio.manifest.ops import apply_ops, validate_ops
from uc5_venue_studio.manifest.store import MemoryStore

STEPS = [("small", False), ("small", True), ("mid", True)]
# money words: a price change is never an edit here (set_price_level, a level number, is the only price-related edit)
_PRICE_WORDS = re.compile(r"(%|\bpercent\b|\bhalf price\b|\bdiscount|\bcheaper\b|\bpricier\b|\braise (the )?price|\blower (the )?price|\bmark ?up\b|\bmark ?down\b|\$\s*\d)", re.I)
STATUS = ("preview", "applied", "clarify", "blocked", "rephrase")


@dataclass
class EditProposal:
    status: str                       # preview | applied | clarify | blocked | rephrase
    edits: list = field(default_factory=list)
    question: str | None = None       # clarify
    reason: str | None = None         # rephrase / blocked reason
    codes: list = field(default_factory=list)       # M-codes of the rejection (blocked) or warnings
    diff_summary: dict = field(default_factory=dict)
    diff: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    version: object = None            # new draft ManifestVersion when applied
    attempts: int = 0
    block: str | None = None          # "provenance" when edits were stopped because a value does not trace to the request
    untraced: list = field(default_factory=list)
    escalated: bool = False           # the small model asked a question the detector found unnecessary; mid decided
    tiers: list = field(default_factory=list)
    tokens_in_prompt: int = 0
    text: str = ""


def summarize_diff(diff: list) -> dict:
    """{'seats_changed': n, 'transitions': {'sellable -> kill': n, ...}} from the engine's seat diff."""
    c = Counter(f"{d.get('old_status')} -> {d.get('new_status')}" if d.get("old_status") != d.get("new_status")
                else f"price level {d.get('old_price_level')} -> {d.get('new_price_level')}" for d in diff)
    return {"seats_changed": len(diff), "transitions": dict(c)}


def _scratch(store, version_id):
    base = store.get(version_id)
    sc = MemoryStore()
    v = sc.add_version(base.event_id, base.state, created_by="dry_run")
    return sc, v.version_id


def dry_run(store, version_id, edits, cfg=None):
    sc, vid = _scratch(store, version_id)
    return apply_ops(sc, vid, edits, created_by="dry_run", cfg=cfg or load_check_config())


def propose_edits(store, version_id, text: str, *, today: dt.date, llm_cfg: dict, log, client=None, confirm: bool = False,
                  created_by: str = "studio", request_id: str | None = None, check_cfg: dict | None = None) -> EditProposal:
    """See the module doc. `store` holds the manifest version; `log` is a core.llm.CallLog."""
    if _PRICE_WORDS.search(text) and not re.search(r"price level", text, re.I):
        return EditProposal("clarify", question="Prices cannot be changed here. Which seats should be killed, held or moved to which price level?")
    st = store.get(version_id).state
    text = resolve_dates(text, today, st.event_date)      # relative dates become ISO dates in Python, before the model sees them
    inv = inventory_text(st, text)
    prompt_tokens = llm.estimate_tokens("".join(m["content"] for m in edit_prompt.build_messages(text, inv, today, None, st.event_date)))
    gap = analyse(text)
    state: dict = {"final": None, "calls": 0, "escalated": False}

    def validate(parsed):
        state["calls"] += 1
        if isinstance(parsed, dict):
            q = parsed.get("clarify")
            if isinstance(q, str) and q.strip():
                if state["calls"] == 1 and gap.complete:      # nothing is missing or unknown: the question was not needed
                    state["escalated"] = True
                    raise llm.Escalate("mid", "clarify_but_complete")
                state["final"] = EditProposal("clarify", question=q.strip(), escalated=state["escalated"])
                return []
            return ["an object reply must be {\"clarify\": \"question\"}"]
        errs = validate_ops(parsed)
        if errs:
            return errs
        bad = llm.check_provenance(parsed, text, provenance_resolvers())
        if bad:       # final: a value the request never gave. Ask for it instead of editing.
            q = gap.question() if gap.missing or gap.unknown else "I could not find " + ", ".join(sorted({b.field for b in bad})) + " in your request. Please state it."
            state["final"] = EditProposal("clarify", question=q, block="provenance", untraced=[str(b) for b in bad], escalated=state["escalated"])
            return []
        res = dry_run(store, version_id, parsed, check_cfg)
        if res.rejected:   # a real conflict with the manifest: final, never retried into something else
            codes = sorted({c for r in res.rejected for c in r["codes"]})
            state["final"] = EditProposal("blocked", edits=parsed, codes=codes, escalated=state["escalated"], reason="; ".join(f"op {r['index'] + 1}: " + ", ".join(r["reasons"]) for r in res.rejected))
            return []
        state["final"] = EditProposal("preview", edits=parsed, escalated=state["escalated"], diff=res.diff, diff_summary=summarize_diff(res.diff), warnings=res.warnings, codes=sorted({c for w in res.warnings for c in w["codes"]}))
        return []

    pol = llm.run_policy("edits", STEPS, lambda err: edit_prompt.build_messages(text, inv, today, err, st.event_date), validate, llm_cfg, log,
                         client=client, request_id=request_id)
    out = state["final"] if pol.ok and state["final"] else EditProposal("rephrase", reason=f"could not turn that into a valid edit ({pol.error or 'no reply'}); please rephrase")
    out.attempts, out.tiers, out.tokens_in_prompt = pol.attempts, pol.tiers, prompt_tokens
    out.escalated = out.escalated or state["escalated"]
    out.text = text      # the request after date resolution: what provenance was checked against
    if out.status == "preview" and not out.edits:
        out.status, out.reason = "rephrase", "no edits found in the reply; please rephrase"
    if confirm and out.status == "preview":
        res = apply_ops(store, version_id, out.edits, created_by=created_by, note=f"plain-English edit: {text[:200]}", cfg=check_cfg or load_check_config())
        if res.rejected or res.version is None:     # cannot happen after a clean dry run on the same state; refuse rather than guess
            return EditProposal("blocked", edits=out.edits, reason="the edit no longer passes the checks", codes=sorted({c for r in res.rejected for c in r["codes"]}),
                                attempts=out.attempts, tiers=out.tiers)
        out.status, out.version = "applied", res.version
    return out
