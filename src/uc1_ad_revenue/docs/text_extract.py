"""Page text from a PDF. Path 1 is ai_parse_document (SQL, JSON elements read in docs/elements.py); path 2 is the Free Edition fallback: a small stdlib reader of
text-showing operators (enough for text PDFs written one run per drawString). Rows are rebuilt from the y position, left to right.
Labels: ai_parse_document = 'ai_parse_document'; fallback = 'Free Edition fallback; production uses ai_parse_document'."""
import base64
import re
import zlib

FALLBACK_LABEL = "Free Edition fallback; production uses ai_parse_document"
_STREAM = re.compile(rb"<<(.*?)>>\s*stream\r?\n(.*?)\r?\nendstream", re.S)
_TM = re.compile(rb"1 0 0 1 ([\d.\-]+) ([\d.\-]+) Tm\s*\((.*?)(?<!\\)\)\s*Tj")
_ESC = re.compile(rb"\\([\\()])")


def _decode(dic: bytes, data: bytes) -> bytes:
    if b"ASCII85Decode" in dic:
        data = base64.a85decode(data.strip(), adobe=data.strip().startswith(b"<~"))
    if b"FlateDecode" in dic:
        data = zlib.decompress(data)
    return data


def fallback_text(pdf: bytes) -> str:
    """Rows of text, one per line, columns separated by two spaces. Pages are separated by a blank line."""
    pages = []
    for m in _STREAM.finditer(pdf):
        try:
            body = _decode(m.group(1), m.group(2))
        except Exception:  # noqa: BLE001  (not a content stream, e.g. an image or font file)
            continue
        runs = [(round(float(y)), float(x), _ESC.sub(rb"\1", t).decode("latin-1")) for x, y, t in _TM.findall(body)]
        if not runs:
            continue
        rows: dict = {}
        for y, x, t in runs:
            rows.setdefault(y, []).append((x, t))
        pages.append("\n".join("  ".join(t for _, t in sorted(rows[y])) for y in sorted(rows, reverse=True)))
    return "\n\n".join(pages)


def read_text(pdf: bytes) -> tuple[str, str]:
    """(text, path label): the stdlib reader (rows keep their cell breaks, which the table reader needs; pypdf would flatten them)."""
    return fallback_text(pdf), FALLBACK_LABEL + " (stdlib reader)"


def parse_documents_sql(spark, sql_file, folder: str, glob: str) -> dict:
    """{file: ai_parse_document JSON text} over one Volume folder (one SQL query). Raises when the function is not usable here."""
    from core.sqlrun import load_statements
    rows = spark.sql(load_statements(sql_file, {"folder": folder, "glob": glob})[0]).collect()
    return {r["file"]: r["parsed"] for r in rows}
