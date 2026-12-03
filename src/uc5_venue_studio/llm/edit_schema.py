"""The model's output schema for plain-English edits: a list of ops, each field {"value": ..., "source": "<exact words from the request>"}.
Op types and their fields come from the engine's own schema (manifest/ops_schema.json); this module only checks the SHAPE of the reply.
Whether a value follows from its source is edit_verify's job; whether the edit is allowed is the engine's."""
from uc5_venue_studio.manifest.ops import load_schema


def op_specs() -> dict:
    """{op: (required fields, optional fields)} without 'op', from the engine schema."""
    out = {}
    for s in load_schema()["items"]["oneOf"]:
        req = [f for f in s["required"] if f != "op"]
        out[s["properties"]["op"]["const"]] = (req, [f for f in s["properties"] if f not in req and f != "op"])
    return out


def _check_op(i: int, op) -> list[str]:
    specs = op_specs()
    if not isinstance(op, dict) or op.get("op") not in specs:
        return [f"op {i}: 'op' must be one of {sorted(specs)}"]
    req, opt = specs[op["op"]]
    errs = []
    for k, v in op.items():
        if k == "op":
            continue
        if k not in req + opt:
            errs.append(f"op {i}: unexpected field '{k}' for {op['op']}")
        elif not (isinstance(v, dict) and "value" in v and isinstance(v.get("source"), str)):
            errs.append(f"op {i}: field '{k}' must be {{\"value\": ..., \"source\": \"words from the request\"}}")
    return errs


def parse_reply(parsed) -> tuple[list, str | None, list[str]]:
    """(ops, unclear reason code or None, schema errors). The reply is a list of ops, or {"ops": [...], "unclear": "<code>"}."""
    unclear = None
    if isinstance(parsed, dict):
        unclear = parsed.get("unclear") if isinstance(parsed.get("unclear"), str) else None
        parsed = parsed.get("ops", [])
    if not isinstance(parsed, list):
        return [], None, ["the reply must be a list of ops or {\"ops\": [...], \"unclear\": \"<code>\"}"]
    errs = [e for i, op in enumerate(parsed, 1) for e in _check_op(i, op)]
    if not parsed and not unclear:
        errs.append("no ops and no 'unclear' code")
    return parsed, unclear, errs
