"""Scoring of the invoice-PDF path against generator truth (never engine output). Gates set before the run (U1-4a.5):
  header fields exact >= 98%, line amounts exact >= 95%, planted PDF discrepancies found = planted, 0 findings from document errors,
  decoys flagged 0, 0 values used without passing provenance (every trusted line came from a doc that passed the checks)."""
import pandas as pd

GATES = {"header_exact": 0.98, "line_amount_exact": 0.95}
HEADER_FIELDS = ["invoice_id", "order_ref", "period_start", "period_end", "total"]


def key(df) -> pd.Series:
    return df["order_line_id"].astype(str) + "|" + df["invoice_period"].astype(str).str[:10]


def l13_rows(findings: pd.DataFrame, planted: pd.DataFrame) -> list[dict]:
    """eval_results rows for suite docs_l13: planted found, precision, decoys flagged, findings on document-error PDFs."""
    f = findings[findings["gap_code"] == "L13"]
    fk = set(key(f))
    want = planted[planted["expect"] == "finding"]
    tp = int(key(want).isin(fk).sum())
    row = lambda seg, pl, fd, tpos, amt_p=None, amt_f=None: {"suite": "docs_l13", "segment": seg, "code": "L13", "truth_source": "pdf_planted", "planted": int(pl), "found": int(fd),  # noqa: E731
                                                              "true_positives": int(tpos), "recall": (tpos / pl if pl else None), "precision": (tpos / fd if fd else None),
                                                              "amount_planted": amt_p, "amount_found": amt_f}
    out = [row("planted", len(want), len(f), tp, float(want["expected_gap_amt"].sum()), float(f["gap_amt"].sum()))]
    for seg, kind in (("decoys", "decoy"), ("document_errors", "total_mismatch")):
        ks = set(key(planted[planted["kind"] == kind]))
        out.append(row(seg, len(ks), int(len(fk & ks)), 0))
    return out


def l13_gates(rows: list[dict]) -> dict:
    by = {r["segment"]: r for r in rows}
    return {"planted_found_equals_planted": by["planted"]["true_positives"] == by["planted"]["planted"],
            "decoys_flagged_0": by["decoys"]["found"] == 0, "document_error_findings_0": by["document_errors"]["found"] == 0}


def accuracy(docs_truth, lines_truth, docs, lines, queue, planted) -> dict:
    """Header and line accuracy against the generator's printed values. Denominator: every PDF whose truth is a normal document (document-error PDFs
    are expected in the review queue and are scored separately: queued_ok). A normal PDF the reader refused counts as wrong (no credit for refusing a good document)."""
    err = set(planted.loc[planted["expect"] == "review_queue", "doc_file"])
    normal = docs_truth[~docs_truth["file"].isin(err)]
    got = docs.set_index("doc_file")
    ok = n = 0
    for r in normal.itertuples():
        for fld in HEADER_FIELDS:
            n += 1
            if r.file in got.index:
                g = got.loc[r.file]
                v = {"invoice_id": g["invoice_id"], "order_ref": g["order_ref"], "period_start": str(g["period_start"]), "period_end": str(g["period_end"]), "total": g["total_amount"]}[fld]
                t = getattr(r, fld)
                ok += (abs(float(v) - float(t)) < 0.005) if fld == "total" else (str(v) == str(t))
    lt = lines_truth[~lines_truth["file"].isin(err)].merge(lines, left_on=["file", "line_no"], right_on=["doc_file", "line_no"], how="left", suffixes=("", "_got"))
    la = int(((lt["amount_got"].astype(float) - lt["amount"].astype(float)).abs() < 0.005).sum())
    q = set(queue["doc_file"])
    return {"header_ok": ok, "header_n": n, "header_exact": ok / n if n else None, "line_ok": la, "line_n": len(lt), "line_amount_exact": la / len(lt) if len(lt) else None,
            "queued_ok": len(err & q), "queued_expected": len(err), "queued_unexpected": sorted(q - err)}
