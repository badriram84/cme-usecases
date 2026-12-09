"""Layout A: classic table, ISO dates, '$1,234.50' money. Station and digital."""
from uc1_ad_revenue.gen.pdf_layouts.base import Page, fmt_date, fmt_time, money, number, rate

FORMATS = {"normal": {"date": "iso", "money": "usd", "num": "comma"}, "decoy": {"date": "long", "money": "code", "num": "comma"}}
TOTAL_AT = "bottom of the last page"


def render(doc: dict, f: dict) -> bytes:
    p = Page(f"Invoice {doc['invoice_id']}")
    p.text(54, "STATION INVOICE" if doc["kind"] == "station" else "DIGITAL ADVERTISING INVOICE", 14, True); p.skip(22)
    p.text(54, f"Invoice: {doc['invoice_id']}"); p.skip(13)
    p.text(54, f"Order ref: {doc['order_ref']}"); p.skip(13)
    p.text(54, f"Period: {fmt_date(doc['period_start'], f['date'])} to {fmt_date(doc['period_end'], f['date'])}"); p.skip(13)
    p.text(54, f"Seller: {doc['seller']} (synthetic)"); p.skip(13)
    p.text(54, f"Advertiser: {doc['advertiser']}"); p.skip(13)
    p.skip(9)
    if doc["kind"] == "station":
        xs = [54, 150, 230, 290, 380]
        p.row(["Air date", "Time", "Len", "Spot ID", "Rate"], xs, bold=True)
        p.repeat = (["Air date", "Time", "Len", "Spot ID", "Rate"], xs)
        for i, ln in enumerate(doc["lines"], 1):
            if i == doc.get("break_at"):
                p.new_page()
            p.row([fmt_date(ln["air"], f["date"]), fmt_time(ln["air"]), ":30", ln["spot_id"], rate(ln["rate"], f["money"])], xs)
    else:
        xs = [54, 230, 330, 410, 480]
        p.row(["Line item", "Order line", "Units", "Rate", "Amount"], xs, bold=True)
        p.repeat = (["Line item", "Order line", "Units", "Rate", "Amount"], xs)
        for ln in doc["lines"]:
            p.row([ln["desc"], ln["order_line_id"], number(ln["units"], f["num"]), rate(ln["rate"], f["money"]) + (" CPM" if ln["basis"] == "cpm" else ""),
                   money(ln["amount"], f["money"])], xs)
    p.skip(8)
    if doc["kind"] == "digital":
        p.text(54, f"Subtotal: {money(doc['subtotal'], f['money'])}"); p.skip(13)
        p.text(54, f"Agency commission ({doc['commission_pct']:g}%): -{money(doc['commission'], f['money'])}"); p.skip(13)
    p.text(54, f"Total due: {money(doc['total'], f['money'])}", 10, True); p.skip(13)
    return p.done()
