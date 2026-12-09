"""Plain-English edits and "why this price", through the existing pipelines (propose_edits, explain). The tier selector (small or mid) is passed to the pipelines by name; every call is logged to llm_calls with the tier that was chosen. No engine logic here."""
import datetime as dt

from services import settings, warehouse
from services.cache import card_hash, ttl_cache

LABELS = {"kill_range": "Kill seats", "hold_range": "Hold seats", "release_holds": "Release holds", "set_price_level": "Move to a price level",
          "unkill_range": "Bring killed seats back", "release_hold": "Release holds"}
CODE_WORDS = {"M1": "a kill overlaps a hold", "M2": "a seat is in two holds", "M3": "an accessible seat would be priced above the cheapest level in its section",
              "M4": "a companion seat would no longer be next to its accessible seat", "M5": "those seats are not in this venue configuration",
              "M6": "a pending kill would still count as sellable", "M7": "a hold would be released after the event date",
              "M8": "sellable seats would drift away from the deal capacity", "M9": "an accessible seat would sit in a hold without the accessible flag",
              "M10": "a price level would end up with no seats", "M11": "a kill or second hold would land on an accessible or companion seat"}


TIERS = ("small", "mid")


def llm_config() -> dict:
    """The shared tier config with this app's endpoints. The selected tier is passed to the pipelines by name; no slot is swapped, so every
    llm_calls row carries the tier whose endpoint was called."""
    from core import llm
    return llm.load_llm_config(endpoints=settings.endpoints())


def _check_tier(tier: str) -> str:
    if tier not in TIERS:
        raise ValueError(f"tier must be one of {TIERS}")
    return tier


def describe_edits(sourced: list) -> list[dict]:
    """Readable form of the verified ops: every field with the words of the request it came from (a date shows the computed value)."""
    out = []
    for e in sourced:
        fields = [{"field": k, "value": v["value"], "from your words": v["source"]} for k, v in e.items() if k != "op"]
        out.append({"title": LABELS.get(e["op"], e["op"]), "op": e["op"], "fields": fields})
    return out


def block_words(codes: list) -> list[str]:
    return [f"{c}: {CODE_WORDS.get(c, 'a manifest check failed')}" for c in codes]


def wait_s() -> float:
    return float(settings.app_cfg()["llm_wait_s"])


def preview_edit_timed(store, version_id: int, text: str, tier: str, user: str, request_id: str, today: dt.date | None = None):
    """preview_edit, but the screen stops waiting after llm_wait_s seconds: then (a proposal that says so in plain words, no rows). Nothing is changed."""
    from services.timeouts import run_with_timeout
    from uc5_venue_studio.llm.edits import EditProposal
    done, got = run_with_timeout(lambda: preview_edit(store, version_id, text, tier, user, request_id, today), wait_s())
    if done:
        return got
    return EditProposal("rephrase", reason=settings.app_cfg()["timeout_texts"]["edit"].format(seconds=int(wait_s())), block="timeout", text=text), []


def preview_edit(store, version_id: int, text: str, tier: str, user: str, request_id: str, today: dt.date | None = None):
    """(EditProposal, call rows). Nothing is saved. Rows are already appended to llm_calls."""
    from core import llm
    from uc5_venue_studio.llm.edits import propose_edits
    cfg = llm_config()
    log = llm.CallLog(cfg)
    p = propose_edits(store, version_id, text, today=today or dt.date.today(), llm_cfg=cfg, log=log, request_id=request_id, created_by=user, tier=_check_tier(tier))
    rows = log.rows
    warehouse.insert_llm_calls(rows)
    return p, rows


def apply_edit(store, version_id: int, proposal, user: str, today: dt.date | None = None):
    """Save the previewed edits as a new draft version (the engine re-checks them; all-or-nothing). Returns the new version meta.
    Only a clean preview is applied, and every field is traced to the request words again here: an edit whose provenance fails is never applied."""
    from core import llm
    from uc5_venue_studio.llm.resolvers import provenance_resolvers
    if proposal.status != "preview" or not proposal.edits:
        raise ValueError(f"only a clean preview can be applied (this one is '{proposal.status}')")
    bad = llm.check_provenance(proposal.edits, proposal.text, provenance_resolvers(today or dt.date.today(), store.get(version_id).state.event_date))
    if bad:
        raise ValueError("not applied: these fields cannot be traced to the request words: " + ", ".join(dict.fromkeys(b.field for b in bad)))
    from uc5_venue_studio.manifest.checks import load_check_config
    from uc5_venue_studio.manifest.ops import apply_ops
    res = apply_ops(store, version_id, proposal.edits, created_by=user, note=f"plain-English edit: {proposal.text[:200]}", cfg=load_check_config())
    if res.rejected or res.version is None:
        raise ValueError("the edit no longer passes the checks: " + ", ".join(sorted({c for r in res.rejected for c in r["codes"]})))
    return res.version.meta()


_WHY: dict = {}


def why_this_price_timed(card: dict, tier: str, request_id: str):
    """why_this_price with the same wait limit: on a timeout the template explanation is returned (source fallback, kind timeout), not cached."""
    from services.timeouts import run_with_timeout
    from uc5_venue_studio.llm.explain import timeout_fallback
    done, got = run_with_timeout(lambda: why_this_price(card, tier, request_id), wait_s())
    return got if done else (timeout_fallback(card, int(wait_s())), [], False)


def why_this_price(card: dict, tier: str, request_id: str):
    """(explanation dict, call rows, cached). Cached by card hash and tier: the same card is never sent twice."""
    from core import llm
    from uc5_venue_studio.llm.explain import explain
    key = card_hash(card, tier)
    if key in _WHY:
        return _WHY[key], [], True
    cfg = llm_config()
    log = llm.CallLog(cfg)
    out = explain(card, cfg, log, request_id=request_id, tier_name=_check_tier(tier))
    rows = log.rows
    warehouse.insert_llm_calls(rows)
    _WHY[key] = out
    return out, rows, False
