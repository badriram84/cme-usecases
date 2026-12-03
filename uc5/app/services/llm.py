"""Plain-English edits and "why this price", through the existing pipelines (propose_edits, explain). The tier selector swaps which endpoint the
'small' slot calls; every call is logged to llm_calls with the tier that was chosen. No engine logic here."""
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


def llm_config(tier: str = "small") -> dict:
    from core import llm
    cfg = llm.load_llm_config(endpoints=settings.endpoints())
    if tier == "mid":      # the pipelines call the 'small' slot first; the selector points that slot at the mid endpoint
        cfg["tiers"]["small"] = dict(cfg["tiers"]["mid"])
    return cfg


def _tagged(log, tier: str, cfg: dict, start: int) -> list[dict]:
    """The rows this call added, with the selected tier written in the tier column when the endpoint is that tier's."""
    ep = settings.endpoints()[tier]
    rows = log.rows[start:]
    for r in rows:
        if r["model"] == ep:
            r["tier"] = tier
    return rows


def describe_edits(edits: list, text: str) -> list[dict]:
    """Readable form of typed edits with provenance per field: a value found in the request by a Python resolver is 'your words',
    anything else is a default the engine fills in."""
    from uc5_venue_studio.llm.resolvers import provenance_resolvers
    res = provenance_resolvers()
    out = []
    for e in edits:
        fields = []
        for k, v in e.items():
            if k == "op":
                continue
            traced = k in res and str(v) in {str(x) for x in res[k](text)}
            src = "your words" if traced and not (k == "status" and v == "confirmed") else "default"      # a kill is confirmed unless you say tentative
            fields.append({"field": k, "value": v, "source": src})
        out.append({"title": LABELS.get(e["op"], e["op"]), "op": e["op"], "fields": fields})
    return out


def block_words(codes: list) -> list[str]:
    return [f"{c}: {CODE_WORDS.get(c, 'a manifest check failed')}" for c in codes]


def preview_edit(store, version_id: int, text: str, tier: str, user: str, request_id: str, today: dt.date | None = None):
    """(EditProposal, call rows). Nothing is saved. Rows are already appended to llm_calls."""
    from core import llm
    from uc5_venue_studio.llm.edits import propose_edits
    cfg = llm_config(tier)
    log = llm.CallLog(cfg)
    p = propose_edits(store, version_id, text, today=today or dt.date.today(), llm_cfg=cfg, log=log, request_id=request_id, created_by=user)
    rows = _tagged(log, tier, cfg, 0)
    warehouse.insert_llm_calls(rows)
    return p, rows


def apply_edit(store, version_id: int, proposal, user: str):
    """Save the previewed edits as a new draft version (the engine re-checks them; all-or-nothing). Returns the new version meta."""
    from uc5_venue_studio.manifest.checks import load_check_config
    from uc5_venue_studio.manifest.ops import apply_ops
    res = apply_ops(store, version_id, proposal.edits, created_by=user, note=f"plain-English edit: {proposal.text[:200]}", cfg=load_check_config())
    if res.rejected or res.version is None:
        raise ValueError("the edit no longer passes the checks: " + ", ".join(sorted({c for r in res.rejected for c in r["codes"]})))
    return res.version.meta()


_WHY: dict = {}


def why_this_price(card: dict, tier: str, request_id: str):
    """(explanation dict, call rows, cached). Cached by card hash and tier: the same card is never sent twice."""
    from core import llm
    from uc5_venue_studio.llm.explain import explain
    key = card_hash(card, tier)
    if key in _WHY:
        return _WHY[key], [], True
    cfg = llm_config(tier)
    log = llm.CallLog(cfg)
    out = explain(card, cfg, log, request_id=request_id)
    rows = _tagged(log, tier, cfg, 0)
    warehouse.insert_llm_calls(rows)
    _WHY[key] = out
    return out, rows, False
