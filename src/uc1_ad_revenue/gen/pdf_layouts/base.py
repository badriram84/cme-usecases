"""Shared helpers for the PDF layouts: a canvas that writes one text run per drawString (so the text can be read back row by row), and the
money / date / number styles. Each layout module exports FORMATS and render(doc, fmt) -> bytes."""
from datetime import date, datetime
from io import BytesIO

STYLES = {"iso": lambda d: d.strftime("%Y-%m-%d"), "long": lambda d: d.strftime("%d %b %Y"), "us": lambda d: f"{d.month}/{d.day}/{d.strftime('%y')}"}


def money(v: float, style: str) -> str:
    return {"usd": f"${v:,.2f}", "plain": f"{v:.2f}", "code": f"USD {v:,.2f}", "comma": f"{v:,.2f}"}[style]


def rate(v: float, style: str) -> str:
    """A unit rate: at least 2 and up to 6 decimals (billing rates carry more than cents)."""
    body = f"{abs(v):,.6f}".rstrip("0")
    body = body + "0" * max(0, 2 - len(body.split(".")[1]))
    return {"usd": "$", "plain": "", "code": "USD ", "comma": ""}[style] + body.replace(",", "" if style == "plain" else ",")


def number(v: float, style: str) -> str:
    return f"{v:,.0f}" if style == "comma" else f"{v:.0f}"


def fmt_date(d, style: str) -> str:
    d = d.date() if isinstance(d, datetime) else d
    return STYLES[style](d)


def fmt_time(t: datetime) -> str:
    return t.strftime("%H:%M:%S")


class Page:
    """Plain reportlab canvas, uncompressed-free text runs at fixed positions. Rows are added top down."""

    def __init__(self, title: str):
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas
        self.buf = BytesIO()
        self.c = canvas.Canvas(self.buf, pagesize=letter, pageCompression=0)
        self.c.setTitle(title)
        self.w, self.h = letter
        self.y = self.h - 54

    def text(self, x: float, s: str, size: int = 9, bold: bool = False, dy: float = 0) -> None:
        self.c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        self.c.drawString(x, self.y - dy, s)

    def row(self, cells: list, xs: list, size: int = 9, bold: bool = False, step: float = 14) -> None:
        for x, s in zip(xs, cells):
            if s != "":
                self.text(x, str(s), size, bold)
        self.skip(step)

    def skip(self, dy: float) -> None:
        self.y -= dy
        if self.y < 60:
            self.c.showPage()
            self.y = self.h - 54

    def done(self) -> bytes:
        self.c.save()
        return self.buf.getvalue()
