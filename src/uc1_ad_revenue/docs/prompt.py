"""Prompt, reply shape and provenance for the small-tier extraction call. The model copies text exactly as printed (no maths, no reformatting);
each copied string is its own source text and must appear in the page text. Python normalises and checks (docs/checks.py)."""
import json

from uc1_ad_revenue.docs.normalize import squash

HEADER_KEYS = ["invoice_id", "order_ref", "period_start", "period_end", "total", "commission"]
LINE_COLS = {"station": ["air_date", "air_time", "spot_id", "rate"], "digital": ["order_line_id", "units", "rate", "amount"]}


def doc_type(text: str) -> str:
    return "digital" if "CPM" in text else "station"


def messages(text: str, dtype: str) -> list[dict]:
    cols = LINE_COLS[dtype]
    sys_ = ("You copy fields from an invoice's text into JSON. Copy each value EXACTLY as printed (keep $, commas, date style); never calculate, "
            "convert or fix anything. Use null for a field that is not printed. Reply with JSON only.")
    user = (f"Invoice text:\n{text}\n\nReply: {{\"header\": {{{', '.join(f'\"{k}\": str|null' for k in HEADER_KEYS)}}}, "
            f"\"lines\": [[{', '.join(cols)}], ...]}}\n"
            f"header.period_start / period_end are the billing period dates; header.total is the amount due; header.commission is the agency commission percent text (null if none). "
            f"Each lines entry is one {'spot' if dtype == 'station' else 'line item'} row, in print order, with strings in the column order {cols}.")
    return [{"role": "system", "content": sys_}, {"role": "user", "content": user}]


def validate_factory(text: str, dtype: str):
    """validate(parsed) -> error strings: reply shape, then provenance (every non-null string must appear in the page text)."""
    page, n = squash(text), len(LINE_COLS[dtype])

    def validate(parsed) -> list[str]:
        if not isinstance(parsed, dict) or not isinstance(parsed.get("header"), dict) or not isinstance(parsed.get("lines"), list):
            return ["reply must be an object with header and lines"]
        errs = [f"header.{k} missing" for k in ("invoice_id", "order_ref", "period_start", "period_end", "total") if not parsed["header"].get(k)]
        if not parsed["lines"]:
            errs.append("no lines")
        for i, ln in enumerate(parsed["lines"], 1):
            if not isinstance(ln, list) or len(ln) != n or any(not isinstance(x, str) or not x.strip() for x in ln):
                errs.append(f"line {i} must be {n} non-empty strings")
        for k, v in parsed["header"].items():
            if v is not None and (not isinstance(v, str) or squash(v) not in page):
                errs.append(f"provenance: header.{k}={json.dumps(v)} is not in the text")
        for i, ln in enumerate(parsed["lines"], 1):
            for v in ln if isinstance(ln, list) else []:
                if isinstance(v, str) and squash(v) not in page:
                    errs.append(f"provenance: line {i} {json.dumps(v)} is not in the text")
        return errs[:6]
    return validate
