"""Prompt, reply shape and provenance for the small-tier extraction call. The model copies text exactly as printed (no maths, no reformatting);
each copied string is its own source text and must appear in the page text. Python normalises and checks (docs/checks.py).
Reply (compact, to stay inside the output budget): {"h": [invoice_id, order_ref, period_start, period_end, total, commission], "l": ["a|b|c|d", ...]}."""
import json

from uc1_ad_revenue.docs.normalize import squash

HEADER_KEYS = ["invoice_id", "order_ref", "period_start", "period_end", "total", "commission"]
LINE_COLS = {"station": ["air_date", "air_time", "spot_id", "rate"], "digital": ["order_line_id", "units", "rate", "amount"]}


def doc_type(text: str) -> str:
    return "digital" if "CPM" in text else "station"


def canon(parsed) -> dict:
    """The compact reply as {"header": {...}, "lines": [[...], ...]}. Raises ValueError on a wrong shape."""
    if not isinstance(parsed, dict) or not isinstance(parsed.get("h"), list) or len(parsed["h"]) != len(HEADER_KEYS) or not isinstance(parsed.get("l"), list):
        raise ValueError(f"reply must be an object with h (a list of {len(HEADER_KEYS)}) and l (a list of rows)")
    if any(not isinstance(x, str) for x in parsed["l"]):
        raise ValueError("every entry of l must be one string with | between the fields")
    return {"header": dict(zip(HEADER_KEYS, parsed["h"])), "lines": [x.split("|") for x in parsed["l"]]}


def messages(text: str, dtype: str) -> list[dict]:
    cols = LINE_COLS[dtype]
    sys_ = ("Copy fields from an invoice's text. Copy each value EXACTLY as printed (keep $, commas, date style); never calculate, convert or fix anything. "
            "Answer with the JSON only, no explanation.")
    shape = '{"h": [' + ", ".join(HEADER_KEYS) + '], "l": ["' + "|".join(cols) + '", ...]}'
    what = "spot" if dtype == "station" else "line item"
    user = (f"Invoice text:\n{text}\n\nReply as {shape}\n"
            "h: invoice number; order reference; billing period start; billing period end; total amount due; agency commission percent as printed (the number and %), or null.\n"
            f"l: one string per {what} row, in print order, the {len(cols)} values {cols} joined by |.")
    return [{"role": "system", "content": sys_}, {"role": "user", "content": user}]


def validate_factory(text: str, dtype: str):
    """validate(parsed) -> error strings: reply shape, then provenance (every copied string must appear in the page text)."""
    page, n = squash(text), len(LINE_COLS[dtype])

    def validate(parsed) -> list[str]:
        try:
            c = canon(parsed)
        except ValueError as e:
            return [str(e)]
        errs = [f"header {k} missing" for k in ("invoice_id", "order_ref", "period_start", "period_end", "total") if not c["header"].get(k)]
        if not c["lines"]:
            errs.append("no lines")
        for k, v in c["header"].items():
            if v is not None and (not isinstance(v, str) or squash(v) not in page):
                errs.append(f"provenance: header {k}={json.dumps(v)} is not in the text")
        for i, ln in enumerate(c["lines"], 1):
            if len(ln) != n or any(not x.strip() for x in ln):
                errs.append(f"line {i} must have {n} non-empty values")
            errs += [f"provenance: line {i} {json.dumps(v)} is not in the text" for v in ln if squash(v.strip()) not in page]
        return errs[:6]
    return validate
