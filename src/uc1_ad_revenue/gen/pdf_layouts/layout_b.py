"""Layout B: two-column header block, long dates ('03 Feb 2027'), money without symbol in the table and with it in the total."""
from uc1_ad_revenue.gen.pdf_layouts.base import Page, fmt_date, fmt_time, money, number, rate

TOTAL_AT = "under the table (end of the last page)"
FORMATS = {"normal": {"date": "long", "money": "comma", "num": "comma"}, "decoy": {"date": "us", "money": "plain", "num": "plain"}}


def render(doc: dict, f: dict) -> bytes:
    p = Page(f"Invoice {doc['invoice_id']}")
    p.text(54, doc["seller"].upper(), 13, True); p.text(380, "INVOICE", 13, True); p.skip(20)
    p.text(54, "Bill to:"); p.text(120, doc["advertiser"]); p.text(380, f"No. {doc['invoice_id']}"); p.skip(13)
    p.text(54, "Order:"); p.text(120, doc["order_ref"]); p.text(380, f"Billing period {fmt_date(doc['period_start'], f['date'])} - {fmt_date(doc['period_end'], f['date'])}"); p.skip(24)
    if doc["kind"] == "station":
        xs = [54, 140, 215, 260, 400]
        p.row(["Date", "Time", "Sec", "Spot", "Charge"], xs, bold=True)
        for i, ln in enumerate(doc["lines"], 1):
            if i == doc.get("break_at"):
                p.new_page()          # layout B does not repeat its header row on the next page
            p.row([fmt_date(ln["air"], f["date"]), fmt_time(ln["air"]), "30", ln["spot_id"], rate(ln["rate"], f["money"])], xs)
    else:
        xs = [54, 250, 340, 410, 490]
        p.row(["Description", "Order line", "Impressions", "CPM rate", "Charge"], xs, bold=True)
        for ln in doc["lines"]:
            p.row([ln["desc"], ln["order_line_id"], number(ln["units"], f["num"]), rate(ln["rate"], f["money"]), money(ln["amount"], f["money"])], xs)
    p.skip(10)
    if doc["kind"] == "digital":
        p.text(340, f"Sub-total {money(doc['subtotal'], f['money'])}"); p.skip(13)
        p.text(340, f"Less {doc['commission_pct']:g}% agency commission {money(doc['commission'], f['money'])}"); p.skip(13)
    p.text(340, f"TOTAL ${doc['total']:,.2f}", 10, True); p.skip(13)
    return p.done()
