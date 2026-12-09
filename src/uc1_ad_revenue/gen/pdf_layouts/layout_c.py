"""Layout C: compact label/value lines, US short dates ('2/3/27'), values in a stacked 'label: value' style for the total block."""
from uc1_ad_revenue.gen.pdf_layouts.base import Page, fmt_date, fmt_time, money, number, rate

TOTAL_AT = "top of page 1 (Amount due)"
FORMATS = {"normal": {"date": "us", "money": "usd", "num": "plain"}, "decoy": {"date": "iso", "money": "comma", "num": "comma"}}


def render(doc: dict, f: dict) -> bytes:
    p = Page(f"Invoice {doc['invoice_id']}")
    p.text(54, f"{doc['seller']} | statement of charges", 12, True); p.skip(20)
    for label, val in (("Invoice ID", doc["invoice_id"]), ("Order reference", doc["order_ref"]), ("Customer", doc["advertiser"]),
                       ("From", fmt_date(doc["period_start"], f["date"])), ("To", fmt_date(doc["period_end"], f["date"])),
                       ("Amount due", money(doc["total"], f["money"]))):
        p.text(54, f"{label}:"); p.text(160, val); p.skip(13)
    p.skip(10)
    if doc["kind"] == "station":
        xs = [54, 120, 190, 235, 330]
        p.row(["Aired", "At", "Length", "Spot ID", "Rate"], xs, bold=True)
        p.repeat = (["Aired", "At", "Length", "Spot ID", "Rate"], xs)
        for i, ln in enumerate(doc["lines"], 1):
            if i == doc.get("break_at"):
                p.new_page()
            p.row([fmt_date(ln["air"], f["date"]), fmt_time(ln["air"]), "30s", ln["spot_id"], rate(ln["rate"], f["money"])], xs)
    else:
        xs = [54, 215, 300, 390, 480]
        p.row(["Item", "Line", "Qty", "Unit rate", "Amt"], xs, bold=True)
        p.repeat = (["Item", "Line", "Qty", "Unit rate", "Amt"], xs)
        for ln in doc["lines"]:
            p.row([ln["desc"], ln["order_line_id"], number(ln["units"], f["num"]), rate(ln["rate"], f["money"]) + "/CPM", money(ln["amount"], f["money"])], xs)
    p.skip(10)
    if doc["kind"] == "digital":
        p.text(54, f"Subtotal: {money(doc['subtotal'], f['money'])}"); p.skip(13)
        p.text(54, f"Commission {doc['commission_pct']:g}%: -{money(doc['commission'], f['money'])}"); p.skip(13)
    return p.done()
