"""Simple synthetic station invoice PDFs (reportlab). Returns bytes so callers can write anywhere."""
from io import BytesIO
from pathlib import Path


def station_invoice_pdf(inv: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    st = getSampleStyleSheet()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, title=f"Station invoice {inv['invoice_no']}")
    gross = inv["billed_units"] * inv["rate"]
    comm = round(gross * inv["commission"] / 100, 2)
    flow = [
        Paragraph(f"STATION INVOICE {inv['invoice_no']}", st["Title"]),
        Paragraph(f"Station: <b>{inv['station']}</b> (synthetic data - not a real station)", st["Normal"]),
        Paragraph(f"Advertiser: {inv['advertiser']}", st["Normal"]),
        Paragraph(f"Order line: {inv['order_line_id']}", st["Normal"]),
        Paragraph(f"Period: {inv['period_start']} to {inv['period_end']}", st["Normal"]),
        Spacer(1, 12),
    ]
    spots = inv["spots"][inv["spots"]["status"] != "preempted"].head(15)
    rows = [["Air date/time", "Ad id", "Daypart", "Status", "Rate"]]
    for r in spots.itertuples():
        rows.append([str(r.air_datetime)[:16], r.ad_id, r.daypart_aired, r.status, f"${r.spot_rate:,.2f}"])
    if inv["billed_units"] > len(spots):
        rows.append([f"... {int(inv['billed_units']) - len(spots)} more spots", "", "", "", ""])
    t = Table(rows, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                           ("FONTSIZE", (0, 0), (-1, -1), 8)]))
    flow += [t, Spacer(1, 12),
             Paragraph(f"Spots billed: {int(inv['billed_units'])} at ${inv['rate']:,.2f}", st["Normal"]),
             Paragraph(f"Gross: ${gross:,.2f}", st["Normal"]),
             Paragraph(f"Agency commission ({inv['commission']:g}%): -${comm:,.2f}", st["Normal"]),
             Paragraph(f"<b>Net due: ${inv['net_amount']:,.2f}</b>", st["Normal"])]
    doc.build(flow)
    return buf.getvalue()


def write_station_pdfs(invoices: list, folder) -> list[Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for inv in invoices:
        p = folder / f"{inv['invoice_no']}.pdf"
        p.write_bytes(station_invoice_pdf(inv))
        out.append(p)
    return out
