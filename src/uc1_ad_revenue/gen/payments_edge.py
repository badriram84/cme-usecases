"""Hard-mode underpaid plants just over the dollar tolerance. Own stream (seed + 19), so no payment draw of clean mode moves."""
from __future__ import annotations

from core import gen as coregen


def plant_edge_underpaid(cfg, pays, inv_meta, truth, taken: set, reg) -> int:
    e = cfg["hard"]["edge"]
    n = max(1, int(round(e["underpaid_count"] * cfg["scale"])))
    rng = coregen.make_rng(int(cfg["seed"]) + 19)
    pool = [i for i in range(len(inv_meta)) if i not in taken and inv_meta[i]["total"] >= e["underpaid_min_invoice_total"]]
    done = 0
    for i in [int(x) for x in rng.permutation(pool) if not reg.invoice_taken(inv_meta[int(x)]["invoice_id"])][:n]:
        meta = inv_meta[i]
        short = round(float(rng.uniform(*e["underpaid_usd"])), 2)
        last = max((p for p in pays if p["remittance_invoice_id"] == meta["invoice_id"]), key=lambda p: p["payment_date"])
        last["amount"] = round(last["amount"] - short, 2)
        truth.add("underpaid", {"order_line_id": meta["first_line"], "invoice_period": meta["ms"].isoformat(), "invoice_id": meta["invoice_id"]}, short,
                  f"Edge: paid {short:.2f} less than billed on {meta['invoice_id']}, just over the dollar tolerance")
        done += 1
    return done
