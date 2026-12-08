"""Page text from a PDF. Path 1 is ai_parse_document (SQL); path 2 is the Free Edition fallback: pypdf when importable, else a small stdlib reader of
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
    """(text, path label). pypdf first when installed, else the stdlib fallback."""
    try:
        import io

        from pypdf import PdfReader
        return "\n\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages), FALLBACK_LABEL + " (pypdf)"
    except ImportError:
        return fallback_text(pdf), FALLBACK_LABEL + " (stdlib reader)"


def parse_document_sql(spark, path: str) -> str | None:
    """Text from ai_parse_document on the given Volume file, or None when the function is not usable here (the reason is printed by the caller)."""
    q = (f"SELECT ai_parse_document(content) AS d FROM read_files('{path}', format => 'binaryFile')")
    d = spark.sql(q).collect()[0]["d"]
    if d is None:
        return None
    parts = d["document"]["elements"] if isinstance(d, dict) or hasattr(d, "__getitem__") else []
    return "\n".join(str(e["content"]) for e in parts if e["content"])
