"""Line items from the parsed table, by code: column mapping by header names (synonyms in config/uc1/docs.yaml), rows merged across page breaks,
repeated header rows skipped. Values stay as printed (normalised later by docs/checks). A table the code cannot map is reported, not guessed."""
from dataclasses import dataclass, field

from uc1_ad_revenue.docs.elements import Element
from uc1_ad_revenue.docs.prompt import LINE_COLS


@dataclass
class TableRead:
    dtype: str | None = None
    lines: list = field(default_factory=list)       # raw cell lists in LINE_COLS[dtype] order
    leftovers: list = field(default_factory=list)   # table rows that are not lines (totals inside a table element): header text for the LLM
    reason: str | None = None                       # set when the code could not read the table


def _norm(cell: str) -> str:
    return " ".join(cell.lower().replace(".", " ").replace(":", " ").split())


def map_header(cells: list[str], cfg: dict):
    """(dtype, {column index: canonical column}) when every column of one document type is found among the header cells by exact synonym, else None."""
    cells = [_norm(c) for c in cells]
    for dtype, syn in cfg["columns"].items():
        idx = {}
        for col in LINE_COLS[dtype]:
            hit = [i for i, c in enumerate(cells) if c in syn.get(col, [])]
            if len(hit) != 1:
                break
            idx[hit[0]] = col
        else:
            if all(c in idx or cells[c] in syn.get("ignore", []) for c in range(len(cells))):
                return dtype, idx
    return None


def read_table(elements: list[Element], cfg: dict) -> TableRead:
    out, mapping, width = TableRead(), None, 0
    for e in (x for x in elements if x.kind == "table"):
        for row in e.rows:
            m = map_header(row, cfg)
            if m:
                if out.dtype not in (None, m[0]):
                    out.reason = "two different tables"
                    return out
                out.dtype, (mapping, width) = m[0], (m[1], len(row))
            elif mapping and len(row) == width and all(row[i].strip() for i in mapping):      # a row with an empty mapped cell is a subtotal/total row, not a line
                by = {mapping[i]: row[i] for i in mapping}
                out.lines.append([by[c] for c in LINE_COLS[out.dtype]])
            else:
                out.leftovers.append([c for c in row if c.strip()])
    if not mapping:
        out.reason = "no table with mappable columns"
    elif not out.lines:
        out.reason = "table has no rows"
    return out
