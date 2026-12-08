"""Feature A: plain English -> typed manifest edits. Design rule: the model extracts; code normalizes and verifies; the engine decides.

Flow: price-word pre-filter -> LLM (small, small with the shape error, mid: only when the JSON fails the schema twice) -> ops with
{value, source} per field -> edit_verify (source in the request, value follows from source, dates computed by the date grammar, rows and
sections normalized) -> a required field with no verified source becomes a TEMPLATE question from code (the model never writes a question, and a
model question about a verified field does not exist) -> verified ops go through the typed-edit engine on a scratch copy (all-or-nothing,
M1-M11; an unknown section or row is blocked with M5, not asked) -> preview diff. Nothing is saved unless confirm=True AND the dry run was clean.
A check rejection (M-code) is final. The LLM never sees the full manifest and never computes anything; seat counts come from the engine."""
import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass, field

from core import llm
from uc5_venue_studio.configs import load_edit_resolvers
from uc5_venue_studio.llm import edit_prompt
from uc5_venue_studio.llm.edit_schema import parse_reply
from uc5_venue_studio.llm.edit_verify import verify_ops
from uc5_venue_studio.llm.inventory import inventory_text
from uc5_venue_studio.llm.resolvers import provenance_resolvers
from uc5_venue_studio.manifest.checks import load_check_config
from uc5_venue_studio.manifest.ops import apply_ops, validate_ops
from uc5_venue_studio.manifest.store import MemoryStore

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
    block: str | None = None          # "unverified" when a question was asked because a field the model offered did not verify against the request
    untraced: list = field(default_factory=list)       # (op number, field) pairs offered by the model that did not verify
    sourced: list = field(default_factory=list)        # verified ops with the request words behind every field (display and audit)
    escalated: bool = False           # the small model failed the schema twice and mid answered
    tiers: list = field(default_factory=list)
    notes: list = field(default_factory=list)          # audit: a reason not in the synonym table became "other" (its words), kept in the version note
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


def steps_for(tier: str) -> list:
    """Retry with the shape error once, then mid; mid is reached only after the chosen tier's JSON failed the schema twice."""
    return [(tier, False), (tier, True)] + ([("mid", True)] if tier != "mid" else [])


def _has_edit_verb(text: str, rcfg: dict) -> bool:
    words = "|".join(r"\s+".join(re.escape(w) for w in v.split()) for v in rcfg["edit_verbs"])
    return bool(re.search(r"\b(?:" + words + ")", text, re.I))


def _clarify(question: str, **kw) -> EditProposal:
    return EditProposal("clarify", question=question, **kw)


def propose_edits(store, version_id, text: str, *, today: dt.date, llm_cfg: dict, log, client=None, confirm: bool = False,
                  created_by: str = "studio", request_id: str | None = None, check_cfg: dict | None = None, tier: str = "small") -> EditProposal:
    """See the module doc. `store` holds the manifest version; `log` is a core.llm.CallLog; `tier` is the tier the policy starts with."""
    rcfg = load_edit_resolvers()
    if _PRICE_WORDS.search(text) and not re.search(r"price level", text, re.I):
        return _clarify(rcfg["price_template"])
    if re.match(r"\W*(?:please\s+|pls\s+|can you\s+)?(?:" + "|".join(map(re.escape, rcfg["non_edit_lead_verbs"])) + r")\b", text, re.I):
        return _clarify(rcfg["unclear_templates"]["out_of_scope"])      # "email the promoter that the hold is released" is a message, not an edit
    st = store.get(version_id).state
    inv = inventory_text(st, text)
    prompt_tokens = llm.estimate_tokens("".join(m["content"] for m in edit_prompt.build_messages(text, inv, today, None, st.event_date)))
    got: dict = {}

    def validate(parsed):       # schema only: a verification failure is never retried into something else
        ops, unclear, errs = parse_reply(parsed)
        got.update(ops=ops, unclear=unclear)
        return errs

    pol = llm.run_policy("edits", steps_for(tier), lambda err: edit_prompt.build_messages(text, inv, today, err, st.event_date), validate, llm_cfg, log,
                         client=client, request_id=request_id)
    escalated, attempts, tiers = pol.ok and pol.tiers[-1] == "mid" and tier != "mid", pol.attempts, list(pol.tiers)
    verb = _has_edit_verb(text, rcfg)
    if pol.ok and not got["ops"] and verb:      # an edit verb and no ops: mid gets one more try with a short instruction to return the ops
        pol2 = llm.run_policy("edits", [("mid", False)], lambda err: edit_prompt.build_messages(text, inv, today, None, st.event_date, edit_prompt.RETRY_NOTE),
                              validate, llm_cfg, log, client=client, request_id=request_id)
        escalated, attempts, tiers = True, attempts + pol2.attempts, tiers + list(pol2.tiers)
        if not pol2.ok:
            got.update(ops=[], unclear="no_edit")
    if not pol.ok:
        out = EditProposal("rephrase", reason=f"could not turn that into a valid edit ({pol.error or 'no reply'}); please rephrase")
    elif not got["ops"]:      # the refusal template is only for a request with no edit verb; otherwise the question
        out = _clarify(rcfg["unclear_templates"]["no_edit"] if verb else rcfg["unclear_templates"].get(got["unclear"], rcfg["unclear_templates"]["other"]))
    else:
        out = _decide(store, version_id, text, got["ops"], st, today, check_cfg)
    out.attempts, out.tiers, out.tokens_in_prompt, out.escalated, out.text = attempts, tiers, prompt_tokens, escalated, text
    if confirm and out.status == "preview":
        res = apply_ops(store, version_id, out.edits, created_by=created_by, note=f"plain-English edit: {text[:200]}" + "".join(f"; {n}" for n in out.notes), cfg=check_cfg or load_check_config())
        if res.rejected or res.version is None:     # cannot happen after a clean dry run on the same state; refuse rather than guess
            return EditProposal("blocked", edits=out.edits, reason="the edit no longer passes the checks", codes=sorted({c for r in res.rejected for c in r["codes"]}),
                                attempts=out.attempts, tiers=out.tiers)
        out.status, out.version = "applied", res.version
    return out


def _decide(store, version_id, text, ops, st, today, check_cfg) -> EditProposal:
    """Verified ops -> question (a required field has no verified source) | blocked (the engine's checks) | preview."""
    v = verify_ops(ops, text, today, st.event_date)
    offered = [(i + 1, f) for i, f in v.missing if isinstance(ops[i].get(f), dict) or (f == "party_or_range" and any(k in ops[i] for k in ("party", "section", "row", "seat_from", "seat_to")))]
    if v.missing:
        return _clarify(v.question(), block="unverified" if offered else None, untraced=[f"op {i}: {f}" for i, f in offered], edits=[], sourced=v.sourced)
    bad = llm.check_provenance(v.edits, text, provenance_resolvers(today, st.event_date))      # defence in depth: nothing untraceable is ever previewed or applied
    if bad:
        return _clarify(load_edit_resolvers()["provenance_template"].format(fields=", ".join(dict.fromkeys(b.field for b in bad))), block="provenance",
                        untraced=[str(b) for b in bad], sourced=v.sourced)
    errs = validate_ops(v.edits)
    if errs:
        return EditProposal("rephrase", reason="; ".join(errs[:3]), edits=v.edits, sourced=v.sourced)
    res = dry_run(store, version_id, v.edits, check_cfg)
    if res.rejected:      # a real conflict with the manifest (an unknown section or row is M5): final, never retried
        codes = sorted({c for r in res.rejected for c in r["codes"]})
        return EditProposal("blocked", edits=v.edits, codes=codes, sourced=v.sourced, reason="; ".join(f"op {r['index'] + 1}: " + ", ".join(r["reasons"]) for r in res.rejected))
    return EditProposal("preview", edits=v.edits, sourced=v.sourced, notes=v.notes, diff=res.diff, diff_summary=summarize_diff(res.diff), warnings=res.warnings,
                        codes=sorted({c for w in res.warnings for c in w["codes"]}))
