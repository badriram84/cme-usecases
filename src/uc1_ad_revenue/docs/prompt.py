"""Prompts, reply shapes and provenance for the two LLM jobs left in the PDF path (U1-4a.6): the header fields that are not in a table, and a table
whose columns the code could not map. The model copies text exactly as printed (no maths, no reformatting); every copied string must appear in the text
it was given. Python normalises and checks (docs/checks.py).
Header reply: {"h": [invoice_id, order_ref, period_start, period_end, total, commission]}. Table reply: {"l": ["a|b|c|d", ...]}."""
import json

from uc1_ad_revenue.docs.normalize import squash

HEADER_KEYS = ["invoice_id", "order_ref", "period_start", "period_end", "total", "commission"]
LINE_COLS = {"station": ["air_date", "air_time", "spot_id", "rate"], "digital": ["order_line_id", "units", "rate", "amount"]}
_SYS = "Copy fields from an invoice's text. Copy each value EXACTLY as printed (keep $, commas, date style); never calculate, convert or fix anything. Answer with the JSON only."


def doc_type(text: str) -> str:
    return "digital" if "CPM" in text else "station"


def canon_header(parsed) -> dict:
    h = parsed.get("h") if isinstance(parsed, dict) else None
    if not isinstance(h, list) or len(h) != len(HEADER_KEYS):
        raise ValueError(f"reply must be a JSON object with h, a list of {len(HEADER_KEYS)} values")
    return dict(zip(HEADER_KEYS, h))


def canon_lines(parsed) -> list[list[str]]:
    l = parsed.get("l") if isinstance(parsed, dict) else None
    if not isinstance(l, list) or any(not isinstance(x, str) for x in l):
        raise ValueError("reply must be a JSON object with l, a list of strings with | between the fields")
    return [x.split("|") for x in l]


def header_messages(text: str) -> list[dict]:
    user = (f"Invoice text (everything except the line table):\n{text}\n\nReply as {{\"h\": [" + ", ".join(HEADER_KEYS) + "]}\n"
            "h: invoice number; order reference; billing period start; billing period end; total amount due (the final amount payable, not a subtotal); "
            "agency commission percent as printed (number and %), or null.")
    return [{"role": "system", "content": _SYS}, {"role": "user", "content": user}]


def table_messages(rows: list[list[str]], dtype: str) -> list[dict]:
    cols = LINE_COLS[dtype]
    body = "\n".join(" | ".join(r) for r in rows)
    user = (f"Table rows (cells separated by |):\n{body}\n\nReply as {{\"l\": [\"" + "|".join(cols) + "\", ...]}\n"
            f"l: one string per data row (skip header and total rows), in print order, the {len(cols)} values {cols} joined by |.")
    return [{"role": "system", "content": _SYS}, {"role": "user", "content": user}]


def header_validator(text: str):
    page = squash(text)

    def validate(parsed) -> list[str]:
        try:
            h = canon_header(parsed)
        except ValueError as e:
            return [str(e)]
        errs = [f"header {k} missing" for k in HEADER_KEYS[:5] if not h.get(k)]
        errs += [f"provenance: header {k}={json.dumps(v)} is not in the text" for k, v in h.items() if v is not None and (not isinstance(v, str) or squash(v) not in page)]
        return errs[:6]
    return validate


def table_validator(text: str, dtype: str):
    page, n = squash(text), len(LINE_COLS[dtype])

    def validate(parsed) -> list[str]:
        try:
            lines = canon_lines(parsed)
        except ValueError as e:
            return [str(e)]
        errs = [] if lines else ["no lines"]
        for i, ln in enumerate(lines, 1):
            if len(ln) != n or any(not x.strip() for x in ln):
                errs.append(f"line {i} must have {n} non-empty values")
            errs += [f"provenance: line {i} {json.dumps(v)} is not in the text" for v in ln if squash(v.strip()) not in page]
        return errs[:6]
    return validate
