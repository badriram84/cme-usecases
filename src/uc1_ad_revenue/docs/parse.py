"""One document: elements -> lines read from the table by code (LLM only when the columns cannot be mapped) -> header fields by the LLM
(they are not in a table) -> Python checks. Pure functions over elements and an LLM config; no Spark.
Every value records how it was read: table_code, llm_small or llm_mid."""
from uc1_ad_revenue.docs import checks, llm_chain, prompt, table_read
from uc1_ad_revenue.docs.elements import Element, page_text
from uc1_ad_revenue.docs.normalize import squash


def _review(out: dict, reason: str, detail: str) -> dict:
    return {**out, "status": "review", "reason": reason, "detail": detail[:300], "doc": None}


def header_text(elements: list[Element], leftovers: list) -> str:
    """Every text block (header block, page footers, the total under the table) and the table rows that were not lines, without the line items."""
    parts = [e.text for e in elements if e.kind == "text"] + ["  ".join(r) for r in leftovers]
    return "\n".join(dict.fromkeys(parts))


def _llm_lines(file, elements, dtype, text, docs_cfg, llm_cfg, log, client):
    """Fallback: the table's rows in chunks, each copied by the LLM and checked against the table text. (lines, [tiers], error)."""
    rows = [r for e in elements if e.kind == "table" for r in e.rows]
    k, lines, tiers = docs_cfg["llm_table_chunk_rows"], [], []
    for i in range(0, len(rows), k):
        chunk = rows[i:i + k]
        got, tier, _, err = llm_chain.ask("doc_parse", prompt.table_messages(chunk, dtype), prompt.table_validator("\n".join(" | ".join(r) for r in chunk) + "\n" + text, dtype),
                                          docs_cfg, llm_cfg, log, client, file)
        if got is None:
            return None, tiers, f"table: {err}"
        tiers.append(tier)
        lines += prompt.canon_lines(got)
    return lines, tiers, None


def parse_document(file: str, elements: list[Element], llm_cfg: dict, log, docs_cfg: dict, client=None) -> dict:
    """{'file','dtype','status': 'parsed'|'review','reason','detail','doc': {'head','rows'}|None,'tier' (header),'line_by','header_by','attempts'}.
    A failed call or check is a review item, never a finding."""
    out = {"file": file, "dtype": None, "tier": None, "line_by": None, "header_by": None, "attempts": 0}
    tr = table_read.read_table(elements, docs_cfg)
    full = page_text(elements)
    if tr.reason is None:
        out.update(dtype=tr.dtype, line_by=docs_cfg["methods"]["table"])
        lines = tr.lines
        bad = [c for ln in lines for c in ln if squash(c) not in full]       # provenance: the cell text must be on the page
        if bad:
            return _review(out, "provenance_or_schema_failed", f"table cell not on the page: {bad[0]!r}")
    else:
        out["dtype"] = prompt.doc_type(full)
        lines, tiers, err = _llm_lines(file, elements, out["dtype"], full, docs_cfg, llm_cfg, log, client)
        if lines is None:
            return _review(out, "provenance_or_schema_failed", f"{tr.reason}; {err}")
        out["line_by"] = docs_cfg["methods"][tiers[-1]] if "mid" not in tiers else docs_cfg["methods"]["mid"]
    htext = header_text(elements, tr.leftovers)
    got, tier, n, err = llm_chain.ask("doc_parse", prompt.header_messages(htext), prompt.header_validator(htext), docs_cfg, llm_cfg, log, client, file)
    out["attempts"] = n
    if got is None:
        return _review(out, "provenance_or_schema_failed", f"header: {err}")
    out.update(tier=tier, header_by=docs_cfg["methods"][tier])
    doc, bad = checks.check_document({"header": prompt.canon_header(got), "lines": lines}, out["dtype"], docs_cfg)
    if bad:
        return _review(out, bad[0], bad[1])
    return {**out, "status": "parsed", "reason": None, "detail": None, "doc": doc}
