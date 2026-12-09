"""One document as page elements: text blocks and tables (rows of cell strings). Built from an ai_parse_document result or, for the labelled fallback,
from the stdlib reader's rows. No LLM, no Spark."""
import html
import json
import re
from dataclasses import dataclass, field

from uc1_ad_revenue.docs import normalize as N


@dataclass
class Element:
    kind: str                       # 'text' or 'table'
    page: int
    text: str = ""
    rows: list = field(default_factory=list)      # table: [[cell, ...], ...]


def _cells(row_html: str) -> list[str]:
    return [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row_html, re.S | re.I)]


def from_ai_parse(parsed: str) -> list[Element]:
    """Elements of an ai_parse_document JSON string, in order. An error result gives []."""
    doc = json.loads(parsed)
    if doc.get("error_status"):
        return []
    out = []
    for e in (doc.get("document") or {}).get("elements") or []:
        c = e.get("content") or ""
        bbox = e.get("bbox") or [{}]
        page = int((bbox[0] or {}).get("page_id", 0) or 0)
        if re.search(r"<tr[\s>]", c, re.I):
            rows = [r for r in (_cells(m) for m in re.findall(r"<tr[^>]*>(.*?)</tr>", c, re.S | re.I)) if any(r)]
            out.append(Element("table", page, rows=rows))
        elif c.strip():
            out.append(Element("text", page, text=c.strip()))
    return out


def from_fallback(text: str, is_header_row) -> list[Element]:
    """Elements from the stdlib reader's text (pages split by a blank line, cells by two spaces). A table starts at a row `is_header_row` accepts and
    runs over the rows with the same cell count (also on the next pages, where the header may be repeated or not)."""
    out, width = [], None
    for pg, page in enumerate(text.split("\n\n")):
        rows = [[c for c in ln.split("  ") if c.strip()] for ln in page.split("\n") if ln.strip()]
        cur = None
        for r in rows:
            if is_header_row(r):
                width = len(r)
            if width and len(r) == width:
                if cur is None:
                    cur = Element("table", pg)
                    out.append(cur)
                cur.rows.append(r)
            else:
                cur = None
                if r:
                    out.append(Element("text", pg, text="  ".join(r)))
    return out


def page_text(elements: list[Element]) -> str:
    """Everything printed, squashed: the page text a copied value must be found in."""
    parts = [e.text if e.kind == "text" else "\n".join("  ".join(r) for r in e.rows) for e in elements]
    return N.squash("\n".join(parts))
