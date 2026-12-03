"""Shared reservation registry: every planted gap, decoy (holdout included) and noise plant reserves its
(order_line_id, invoice_period). A later module asks `key in registry`; a conflict makes it pick another eligible
line-month from its own random stream, so plants never mask each other.

Invoices are (order, month) groups and payment truth is keyed on an invoice's first line, so a synced reservation also blocks
the sibling line-months of its invoice: a holdout decoy's payment edit would otherwise move the cash of an invoice that
carries truth. Line-level edits (an amendment changes the terms of every later month of the line) reach other months of a line, so
a line that carries truth in any month is blocked as a whole."""
from __future__ import annotations



def invoice_of(order_line_id: str, period) -> tuple:
    """Invoice group of a line-month: the order (line id minus its '-NN' suffix) and the period."""
    return (str(order_line_id).rsplit("-", 1)[0], str(period))


def invoice_id_of(order_line_id: str, period) -> str:
    order, p = invoice_of(order_line_id, period)
    return f"INV-{p[:4]}{p[5:7]}-{order[4:]}"


class Reservations:
    """The one registry of the generator. Every plant module (planted, planted_hard, planted_edge, planted_day, noise, noise types,
    decoys, blind decoys, holdout, payments) claims through it; no module keeps its own used flag. Line-month claims are exact
    keys; `invoice=True` also blocks the line-month's invoice (decoys: payment plants skip those invoices)."""

    def __init__(self):
        self.keys: dict = {}          # (order_line_id, period) -> owner
        self.invoices: dict = {}      # invoice_id -> owner
        self.truth_lines: set = set()

    def reserve(self, order_line_id, period, owner: str, invoice: bool = False) -> bool:
        k = (str(order_line_id), str(period))
        if invoice:
            self.invoices.setdefault(invoice_id_of(*k), owner)
        if k in self.keys:
            return False
        self.keys[k] = owner
        return True

    def claim(self, lm, owner: str, invoice: bool = False) -> bool:
        return self.reserve(lm["line"]["order_line_id"], lm["ms"], owner, invoice)

    def free(self, lm) -> bool:
        """True while the exact line-month is unclaimed (invoice and line blocks only matter to later modules that ask `in`)."""
        return (lm["line"]["order_line_id"], str(lm["ms"])) not in self.keys

    def reserve_invoice(self, invoice_id: str, owner: str) -> None:
        self.invoices.setdefault(invoice_id, owner)

    def invoice_taken(self, invoice_id: str) -> bool:
        return invoice_id in self.invoices

    def __contains__(self, k) -> bool:
        k = (str(k[0]), str(k[1]))
        return k in self.keys or invoice_id_of(*k) in self.invoices or k[0] in self.truth_lines

    def sync(self, frame, owner: str) -> None:
        """Reserve (invoice-wide) every (order_line_id, invoice_period) row of a truth or decoy frame."""
        for a, b in zip(frame["order_line_id"], frame["invoice_period"]):
            self.reserve(a, b, owner, invoice=True)
            if owner == "truth":
                self.truth_lines.add(str(a))


def invoice_ids(frame) -> set:
    """Invoice ids (INV-YYYYMM-<order number>, see gen/invoices.py) that carry a line-month of a decoy frame."""
    out = set()
    for a, b in zip(frame["order_line_id"], frame["invoice_period"]):
        order, period = invoice_of(a, b)
        out.add(f"INV-{period[:4]}{period[5:7]}-{order[4:]}")
    return out


def attach(lms) -> "Reservations":
    """One registry for a line-month list: every line-month dict carries it as lm['reg'], so modules claim with claim(lm, owner)."""
    reg = Reservations()
    for lm in lms:
        lm["reg"] = reg
    return reg


def claim(lm, owner: str, invoice: bool = False) -> bool:
    return lm["reg"].claim(lm, owner, invoice)


def free(lm) -> bool:
    return lm["reg"].free(lm)
