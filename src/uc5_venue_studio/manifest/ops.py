"""Typed manifest edits: validate a JSON op list against ops_schema.json, then apply it to a version.

apply_ops(store, version_id, ops) never edits a version. Edits are all-or-nothing: the ops are applied one by one to a copy,
and if ANY op would break a check, nothing is saved; the result lists every failing op with its check code(s). If all ops are
fine, a new draft version (parent = the version edited) is saved and returned together with the seat diff. An op that runs into
a breakage already present in the version being edited (M3, M7, M8, M10, M11 can be seen in a saved version) is allowed and
comes back as a warning with the code. LLM output is only ever JSON for this
schema; the numbers (seat counts, prices) are computed here from the data.

Check codes an op can trigger: M11 kill on an accessible or companion seat, M1 kill/hold over a hold/kill, M2 hold over a held seat, M3 accessible seat priced above
the cheapest in its section, M5 seats not in the configuration, M7 release after the event, M8 sellable moves outside the
deal tolerance, M9 hold over accessible seats without the accessible flag, M10 unknown price level or a level left empty.
"""
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np

from uc5_venue_studio.manifest.checks import load_check_config
from uc5_venue_studio.manifest.model import ManifestState, diff_states

SCHEMA_PATH = Path(__file__).with_name("ops_schema.json")


def load_schema(path=None) -> dict:
    return json.loads(Path(path or SCHEMA_PATH).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- tiny JSON-schema checker (the subset the schema uses)
def _type_ok(v, t):
    return {"string": isinstance(v, str), "integer": isinstance(v, int) and not isinstance(v, bool),
            "boolean": isinstance(v, bool), "object": isinstance(v, dict), "array": isinstance(v, list)}[t]


def _check(v, schema: dict, path: str) -> list[str]:
    errs = []
    if "const" in schema and v != schema["const"]:
        return [f"{path}: must be {schema['const']!r}"]
    if "enum" in schema and v not in schema["enum"]:
        return [f"{path}: {v!r} is not one of {schema['enum']}"]
    if "type" in schema and not _type_ok(v, schema["type"]):
        return [f"{path}: expected {schema['type']}, got {type(v).__name__}"]
    if isinstance(v, str):
        if len(v) < schema.get("minLength", 0):
            errs.append(f"{path}: must not be empty")
        if "pattern" in schema and not re.search(schema["pattern"], v):
            errs.append(f"{path}: {v!r} does not match {schema['pattern']}")
    if isinstance(v, int) and not isinstance(v, bool) and v < schema.get("minimum", v):
        errs.append(f"{path}: {v} is below {schema['minimum']}")
    if isinstance(v, dict):
        errs += [f"{path}: missing '{k}'" for k in schema.get("required", []) if k not in v]
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            errs += [f"{path}: unexpected field '{k}'" for k in v if k not in props]
        for k, sub in props.items():
            if k in v:
                errs += _check(v[k], sub, f"{path}.{k}")
    if isinstance(v, list):
        if len(v) < schema.get("minItems", 0):
            errs.append(f"{path}: needs at least {schema['minItems']} item(s)")
        if len(v) > schema.get("maxItems", len(v)):
            errs.append(f"{path}: at most {schema['maxItems']} items")
        for i, item in enumerate(v):
            errs += _check(item, schema["items"], f"{path}[{i}]") if "oneOf" not in schema["items"] else _one_of(item, schema["items"]["oneOf"], f"{path}[{i}]")
    return errs


def _one_of(item, options: list, path: str) -> list[str]:
    ops = [o["properties"]["op"]["const"] for o in options]
    if not isinstance(item, dict) or "op" not in item:
        return [f"{path}: missing 'op' (one of {ops})"]
    for o in options:
        if o["properties"]["op"]["const"] == item["op"]:
            return _check(item, o, path)
    return [f"{path}: unknown op {item['op']!r} (one of {ops})"]


def validate_ops(ops, schema: dict | None = None) -> list[str]:
    """Schema errors for an op list ([] = valid). Also checks seat_from <= seat_to and release_hold has a target."""
    errs = _check(ops, schema or load_schema(), "ops")
    if errs:
        return errs
    for i, o in enumerate(ops):
        if "seat_from" in o and "seat_to" in o and o["seat_from"] > o["seat_to"]:
            errs.append(f"ops[{i}]: seat_from is after seat_to")
        if o["op"] == "release_hold":
            rng = [k in o for k in ("section", "row", "seat_from", "seat_to")]
            if not ("party" in o or all(rng)) or (any(rng) and not all(rng)):
                errs.append(f"ops[{i}]: release_hold needs a party, a full seat range, or both")
        if o["op"] == "hold_range":
            try:
                date.fromisoformat(o["release_date"])
            except ValueError:
                errs.append(f"ops[{i}].release_date: not a real date")
    return errs


# --------------------------------------------------------------------------- applying
@dataclass
class ApplyResult:
    version: object | None                  # the new draft ManifestVersion, or None when nothing was saved
    diff: list = field(default_factory=list)       # seat_id, old_status, new_status (+ price levels)
    rejected: list = field(default_factory=list)   # {index, op, codes, reasons}: every failing op (then nothing is saved)
    applied: int = 0                               # ops applied (0 when any op failed)
    warnings: list = field(default_factory=list)   # {index, op, codes, reasons}: ops that ran into an existing breakage


class _Reject(Exception):
    def __init__(self, code, reason):
        self.codes = [code] if isinstance(code, str) else list(code)
        self.reasons = [reason] if isinstance(reason, str) else list(reason)

    @property
    def code(self):
        return self.codes[0]


def _cheapest_by_section(st: ManifestState) -> dict:
    f, sec = st.face(), st.seatmap.section
    ok = ~np.isnan(f)
    out = {}
    for s in np.unique(sec[ok]):
        out[s] = f[ok & (sec == s)].min()
    return out


def _m3_seats(st: ManifestState) -> set:
    cheapest = _cheapest_by_section(st)
    f, m = st.face(), st.seatmap
    return {int(i) for i in np.flatnonzero(m.acc & ~np.isnan(f)) if f[i] > cheapest[m.section[i]] + 1e-9}


def _empty_levels(st: ManifestState) -> set:
    present = {int(x) for x in st.price_level[~np.isnan(st.price_level)]}
    return {k for k in range(1, st.scale_levels + 1) if k not in present}


def _base_status(st, i):
    return "ada" if st.seatmap.protected[i] else "sellable"


def _range(st, op):
    idxs, missing = st.seatmap.expand(op["section"], op["row"], op["seat_from"], op["seat_to"])
    if missing:
        raise _Reject("M5", f"{len(missing)} seat(s) in {op['section']} row {op['row']} {op['seat_from']}-{op['seat_to']} are not in the configuration")
    return idxs


def _apply_one(st: ManifestState, op: dict, cfg: dict) -> list[int]:
    """Apply one op to `st` in place; returns the positions of the seats it touched. Raises _Reject (all codes the op breaks)."""
    kind = op["op"]
    m = st.seatmap
    if kind == "kill_range":
        idxs = _range(st, op)
        codes, why = [], []
        if any(st.status[i] == "hold" for i in idxs):
            codes.append("M1"), why.append("the range overlaps a hold")
        if any(m.protected[i] for i in idxs):
            codes.append("M11"), why.append("the range covers accessible or companion seats (a kill there is not allowed, even inside an accessible hold)")
        if codes:
            raise _Reject(codes, why)
        touched = []
        for i in idxs:
            new = ("kill", op["reason"], op.get("status", "confirmed"))
            if (st.status[i], st.kill_reason[i], st.kill_status[i]) != new:
                st.status[i], st.kill_reason[i], st.kill_status[i] = new
                st.hold_party[i] = st.hold_release[i] = None
                touched.append(i)
        return touched
    if kind == "unkill_range":
        idxs = _range(st, op)
        touched = []
        for i in idxs:
            if st.status[i] == "kill":
                st.status[i], st.kill_reason[i], st.kill_status[i] = _base_status(st, i), None, None
                touched.append(i)
        return touched
    if kind == "hold_range":
        idxs = _range(st, op)
        codes, why = [], []
        if date.fromisoformat(op["release_date"]) > st.event_date:
            codes.append("M7"), why.append(f"release date {op['release_date']} is after the event on {st.event_date}")
        if any(st.status[i] == "kill" for i in idxs):
            codes.append("M1"), why.append("the range overlaps a kill")
        if any(st.status[i] == "hold" for i in idxs):
            codes.append("M2"), why.append("some seats are already in a hold")
        if any(m.protected[i] for i in idxs) and not op.get("accessible", False):
            codes.append("M9"), why.append("the range covers accessible seats; set accessible=true to carry the flag through")
        if codes:
            raise _Reject(codes, why)
        touched = []
        for i in idxs:
            if st.status[i] in ("sellable",):     # accessible and operational seats stay ada/ops, as in build()
                st.status[i], st.hold_party[i], st.hold_release[i] = "hold", op["party"], date.fromisoformat(op["release_date"])
                touched.append(i)
        return touched
    if kind == "release_hold":
        cand = _range(st, op) if "section" in op else np.flatnonzero(st.status == "hold")
        touched = []
        for i in cand:
            if st.status[i] == "hold" and (op.get("party") is None or st.hold_party[i] == op["party"]):
                st.status[i], st.hold_party[i], st.hold_release[i] = "sellable", None, None
                touched.append(int(i))
        return touched
    if kind == "set_price_level":
        idxs = _range(st, op)
        lvl = op["price_level"]
        if lvl not in st.level_prices:
            raise _Reject("M10", f"price level {lvl} does not exist (levels: {sorted(st.level_prices)})")
        before_m3, before_empty = _m3_seats(st), _empty_levels(st)
        touched = []
        for i in idxs:
            if st.price_level[i] != lvl:
                st.price_level[i] = lvl
                touched.append(i)
        codes, why = [], []
        if _m3_seats(st) - before_m3:
            codes.append("M3"), why.append("an accessible seat would be priced above the cheapest level in its section")
        if _empty_levels(st) - before_empty:
            codes.append("M10"), why.append("a price level would be left with no seats")
        if codes:
            raise _Reject(codes, why)
        return touched
    raise _Reject("M5", f"unknown op {kind!r}")


def _off_tolerance(st: ManifestState, cfg: dict) -> bool:
    dc = st.deal_capacity
    if not dc:
        return False
    return abs(int((st.status == "sellable").sum()) - dc) * 100.0 / dc > cfg["tolerances"]["deal_capacity_pct"]


def _m8_new(before: ManifestState, after: ManifestState, cfg: dict) -> bool:
    return _off_tolerance(after, cfg) and not _off_tolerance(before, cfg)


def base_breakage(st: ManifestState, cfg: dict) -> dict:
    """Breakages a saved version can show: {code: set of seat positions}, plus 'M8' / 'M10_levels' markers."""
    m = st.seatmap
    kill_on_protected = {int(i) for i in np.flatnonzero((st.status == "kill") & m.protected)}
    late_hold = {int(i) for i in np.flatnonzero(st.status == "hold")
                 if st.hold_release[i] is not None and st.hold_release[i] > st.event_date}
    no_level = {int(i) for i in np.flatnonzero(np.isnan(st.price_level))}
    return {"M3": _m3_seats(st), "M11": kill_on_protected, "M7": late_hold, "M10": no_level,
            "M8": _off_tolerance(st, cfg), "M10_levels": _empty_levels(st)}


def _warnings(base: dict, after: ManifestState, op: dict, touched: list, index: int, cfg: dict) -> list[dict]:
    codes, why = [], []
    t = set(touched)
    names = {"M3": "an accessible seat it touches was already priced above the cheapest level in its section",
             "M11": "a seat it touches already had a kill on an accessible or companion seat",
             "M7": "a hold it touches already releases after the event",
             "M10": "a seat it touches already had no price level"}
    for code, text in names.items():
        if base[code] & t:
            codes.append(code), why.append(f"already in the starting version: {text}")
    if base["M8"] and _off_tolerance(after, cfg) and t:
        codes.append("M8"), why.append("already in the starting version: sellable was outside the deal capacity tolerance and still is")
    if base["M10_levels"] and op["op"] == "set_price_level" and (base["M10_levels"] & _empty_levels(after)):
        codes.append("M10"), why.append("already in the starting version: a price level had no seats and still has none")
    return [{"index": index, "op": op, "codes": codes, "reasons": why}] if codes else []


def apply_ops(store, version_id, ops: list, created_by: str = "user", note: str | None = None,
              cfg: dict | None = None) -> ApplyResult:
    """Apply typed ops to a version; see the module doc. Raises ValueError when the op list does not match the schema."""
    errs = validate_ops(ops)
    if errs:
        raise ValueError("ops do not match the schema: " + "; ".join(errs))
    cfg = cfg or load_check_config()
    base = store.get(version_id)
    breakage = base_breakage(base.state, cfg)
    work = base.state.copy()
    rejected, warnings = [], []
    for i, op in enumerate(ops):
        trial = work.copy()
        try:
            touched = _apply_one(trial, op, cfg)
            if _m8_new(work, trial, cfg):
                raise _Reject("M8", "sellable would move outside the deal capacity tolerance")
        except _Reject as r:
            rejected.append({"index": i, "op": op, "codes": r.codes, "reasons": r.reasons})
            continue
        warnings += _warnings(breakage, trial, op, touched, i, cfg)
        work = trial
    if rejected:    # all-or-nothing: one failing op and nothing in this edit is saved
        return ApplyResult(None, [], rejected, 0, [])
    diff = diff_states(base.state, work)
    if not diff:     # no op changed a seat: no new version
        return ApplyResult(None, [], [], len(ops), warnings)
    new = store.add_version(base.state.event_id, work, parent_version_id=base.version_id, created_by=created_by,
                            note=note or f"{len(ops)} op(s) applied")
    return ApplyResult(new, diff, [], len(ops), warnings)
