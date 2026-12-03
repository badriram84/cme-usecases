"""Case cards. A card is built from the base rows of one review case (sql/uc1/cards/10_case_base.sql, one row per finding) and the evidence rows
(20_evidence_rows.sql): every figure is formatted here as text, so the model can only point at it through a placeholder. Money maths: gap and
unit differences are sums and differences of values the rules computed; nothing is estimated."""
import json
from datetime import date

import pandas as pd

LABELS = {"L1": "a line delivered fewer units than booked, with no makegood scheduled", "L2": "over-delivery that was not billed", "L3": "first-party and third-party counts disagree",
          "L4": "invoice used the wrong count", "L6": "spots aired outside the booked daypart", "L10": "cancellation fee not billed",
          "L11": "wrong rate or commission on the invoice", "L12": "invoice line with a missing or wrong order reference",
          "underpaid": "customer paid less than was billed", "overpaid": "customer paid more than was billed"}
SYSTEMS = {"L1": ["order (booked units)", "ad server and verification (delivered units)"],
           "L2": ["delivery reports", "invoice (billed units)"],
           "L3": ["ad server (first party count)", "verification vendor (third party count)"],
           "L4": ["order (billing basis)", "invoice (count used)"],
           "L6": ["order (booked daypart)", "station as-run log (air times)"],
           "L10": ["order (cancellation terms)", "invoice (no fee line)"],
           "L11": ["order (rate and commission)", "invoice (rate and commission used)"],
           "L12": ["invoice (order reference)", "order system (known references)"],
           "underpaid": ["invoice (total billed)", "payments (cash received)"],
           "overpaid": ["invoice (total billed)", "payments (cash received)"]}
# which evidence keys give booked / delivered / other units per code; "short" is the signed difference named in `direction`
UNITS = {"L1": ("booked_units", "delivered_units", ("booked_units", "delivered_units")),
         "L2": ("booked_units", "delivered_units", ("billable_units", "billed_units")),
         "L3": (None, "controlling_units", ("other_units", "controlling_units")),
         "L4": ("billed_units", "third_party_units", ("third_party_units", "billed_units")),
         "L6": (None, "served_spots", ("off_daypart_spots", None))}
DIRECTION = {"L1": {"delivery": "short", "billing": "none"}, "L2": {"delivery": "excess", "billing": "under"},
             "L3": {"counts": "apart", "billing": "under"}, "L4": {"billing": "under"}, "L6": {"placement": "off daypart"},
             "L10": {"billing": "under"}, "L11": {"billing": "under"}, "L12": {"billing": "unmatched"},
             "underpaid": {"payment": "under"}, "overpaid": {"payment": "over"}}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
DESC = {"gap_amount": "the money at stake for this case", "booked_units": "count of units booked", "delivered_units": "count of units delivered",
        "short_units": "the difference in units (a count, not dollars)", "pct_delivered": "delivered as a share of booked", "billed": "dollar amount invoiced",
        "billable": "dollar amount the contract says is billable", "paid": "dollar amount of cash applied", "invoice_period": "invoice month",
        "days_since_period_end": "days since the invoice month ended", "advertiser": "advertiser name", "line_id": "order line reference",
        "invoice_id": "invoice reference", "clause_id": "clause id", "section_ref": "section of the terms", "evidence_1": "first evidence row",
        "evidence_2": "second evidence row", "evidence_amount_1": "amount of the first evidence row", "evidence_amount_2": "amount of the second evidence row"}


def money(x) -> str:
    return f"${abs(float(x)):,.2f}"


def units(x) -> str:
    return f"{float(x):,.0f}"


def month_label(iso: str) -> str:
    d = date.fromisoformat(str(iso)[:10])
    return f"{MONTHS[d.month - 1]} {d.year}"


def _ev(row) -> dict:
    e = row["evidence"]
    return json.loads(e) if isinstance(e, str) and e else {}


def build_card(rows: pd.DataFrame, evidence: pd.DataFrame | None = None, max_evidence: int = 2) -> dict:
    """One card from the finding rows of one review case. The top-priority finding gives the facts; the case total gives gap_amount."""
    rows = rows.sort_values(["priority_score", "gap_amt"], ascending=False)
    top = rows.iloc[0]
    code = top["gap_code"]
    ev = _ev(top)
    vals = {"gap_amount": money(rows["gap_amt"].sum()), "invoice_period": month_label(top["invoice_period"]),
            "days_since_period_end": f"{int(top['age_days'])}", "line_id": str(top["order_line_id"] or "no order line")}
    if isinstance(top.get("advertiser_name"), str):
        vals["advertiser"] = top["advertiser_name"]
    if len(rows) > 1:
        vals["months"] = ", ".join(month_label(m) for m in sorted(rows["invoice_period"]))
    for k, col in (("billed", "billed"), ("billable", "billable"), ("paid", "paid")):
        if pd.notna(top.get(col)):
            vals[k] = money(top[col])
    if code in ("underpaid", "overpaid") and "billed" in ev:          # payment findings carry their own invoice-level amounts
        vals["billed"], vals["paid"] = money(ev["billed"]), money(ev["paid"])
    if isinstance(top.get("invoice_id"), str):
        vals["invoice_id"] = top["invoice_id"]
    if code in UNITS and len(rows) == 1:
        b, d, (hi, lo) = UNITS[code]
        if b and b in ev:
            vals["booked_units"] = units(ev[b])
        if d in ev:
            vals["delivered_units"] = units(ev[d])
        if hi in ev:
            vals["short_units"] = units(abs(float(ev[hi]) - (float(ev[lo]) if lo else 0.0)))
        if code == "L1" and "delivery_pct" in ev:
            vals["pct_delivered"] = f"{float(ev['delivery_pct']):.1f}%"
    cl = {k: top.get(k) for k in ("clause_id", "section_ref", "clause_title", "clause_summary")}
    vals["clause_id"], vals["section_ref"] = cl["clause_id"], cl["section_ref"]
    rows_ev = []
    if evidence is not None and len(evidence):
        if code in ("underpaid", "overpaid") and isinstance(top.get("invoice_id"), str):
            sel = evidence[(evidence["kind"] == "payment") & (evidence["invoice_id"] == top["invoice_id"])]
        elif code == "L12" and ev.get("invoice_line_id"):
            sel = evidence[(evidence["kind"] == "invoice_line") & (evidence["row_id"] == ev["invoice_line_id"])]
        else:
            sel = evidence[(evidence["kind"] == "invoice_line") & (evidence["order_line_id"] == top["order_line_id"])
                           & (evidence["invoice_period"].astype(str).str[:10] == str(top["invoice_period"])[:10])]
        rows_ev = [{"id": r.row_id, "amount": float(r.amount)} for r in sel.sort_values("row_id").head(max_evidence).itertuples()]
    for i, r in enumerate(rows_ev, 1):
        vals[f"evidence_{i}"], vals[f"evidence_amount_{i}"] = str(r["id"]), money(r["amount"])
    vals = {k: v for k, v in vals.items() if v is not None}
    figures = [k for k in vals if k in ("gap_amount", "booked_units", "delivered_units", "short_units", "pct_delivered", "billed", "billable", "paid",
                                        "days_since_period_end", "evidence_amount_1", "evidence_amount_2")]
    return {"case_key": str(top["case_key"]), "rule_code": code, "rule_label": LABELS.get(code, code), "band": top["band"],
            "values": vals, "figures": figures, "descriptions": {k: DESC[k] for k in vals if k in DESC},
            "direction": DIRECTION.get(code, {}), "systems_disagree": SYSTEMS.get(code, []),
            "evidence": rows_ev, "n_findings": int(len(rows)), "priority": float(rows["priority_score"].max()),
            "recoverable": bool(top["band"] != "overpaid"),
            "clause": {"clause_id": cl["clause_id"], "section_ref": cl["section_ref"], "title": cl["clause_title"], "summary": cl["clause_summary"],
                       "makegood_first": bool(top.get("offers_makegood"))}}


def build_cards(base: pd.DataFrame, evidence: pd.DataFrame | None = None) -> list[dict]:
    """Cards for every review case (case_key + gap_code), highest priority first."""
    cards = [build_card(g, evidence) for _, g in base.groupby(["case_key", "gap_code"], sort=False)]
    return sorted(cards, key=lambda c: (-c["priority"], c["case_key"], c["rule_code"]))


def model_view(card: dict) -> dict:
    """What the model sees: meanings, direction words, systems, clause, and the NAMES of the placeholders it may use. No figure and no id."""
    return {"rule": card["rule_label"], "direction": card["direction"], "systems_disagree": card["systems_disagree"],
            "clause": {"title": card["clause"]["title"], "summary": card["clause"]["summary"]},
            "makegood_first": card["clause"]["makegood_first"], "recoverable": card["recoverable"],
            "placeholders": card["descriptions"]}


def example_text(card: dict, notes: bool = False) -> str:
    """A model-style sentence built only from the placeholders THIS card has, so the example never points at a placeholder the card lacks."""
    v = card["values"]
    first = "The two systems disagree for {line_id} in {invoice_period}." if "line_id" in v else "The two systems disagree in {invoice_period}."
    mid = (" The two differ by {short_units} units, which puts {gap_amount} at stake." if "short_units" in v else " That puts {gap_amount} at stake.")
    return first + mid + (" Could you confirm these figures or send your own records?" if notes else " See {clause_id}.")
