"""Score detector findings against planted ground truth."""
import pandas as pd


def _norm(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    out = df.copy()
    for c in cols:
        out[c] = out[c].astype(str).str.strip()
    return out


def score(findings_df: pd.DataFrame, truth_df: pd.DataFrame, keys: list[str], code_col: str,
          truth_code_col: str = "issue_type", amount_col: str = "amount",
          truth_amount_col: str = "expected_amount"):
    """Match findings to truth on keys + code. Returns (per_code_df, overall_dict).

    recall = matched / planted; precision = matched / found (findings de-duplicated).
    planted_amount = sum of truth amounts; found_amount = sum of finding amounts on matches.
    If findings has no `amount_col`, found_amount is 0.
    """
    f = findings_df.rename(columns={code_col: "_code"})
    t = truth_df.rename(columns={truth_code_col: "_code"})
    f_has_amt = amount_col in f.columns
    f = _norm(f, keys + ["_code"]).drop_duplicates(keys + ["_code"])
    t = _norm(t, keys + ["_code"]).drop_duplicates(keys + ["_code"])
    f["_amt"] = pd.to_numeric(f[amount_col], errors="coerce").fillna(0.0) if f_has_amt else 0.0
    t["_amt"] = pd.to_numeric(t[truth_amount_col], errors="coerce").fillna(0.0)

    m = t[keys + ["_code", "_amt"]].merge(
        f[keys + ["_code", "_amt"]], on=keys + ["_code"], how="inner", suffixes=("_t", "_f"))

    rows = []
    for code in sorted(set(f["_code"]) | set(t["_code"])):
        planted = t[t["_code"] == code]
        found = f[f["_code"] == code]
        hit = m[m["_code"] == code]
        rows.append(_row(code, len(planted), len(found), len(hit),
                         planted["_amt"].sum(), hit["_amt_f"].sum()))
    per_code = pd.DataFrame(rows, columns=_COLS)
    overall = _row("ALL", len(t), len(f), len(m), t["_amt"].sum(), m["_amt_f"].sum())
    return per_code, overall


_COLS = ["code", "planted", "found", "matched", "recall", "precision",
         "planted_amount", "found_amount"]


def _row(code, planted, found, matched, planted_amt, found_amt) -> dict:
    return {
        "code": code, "planted": planted, "found": found, "matched": matched,
        "recall": matched / planted if planted else None,
        "precision": matched / found if found else None,
        "planted_amount": round(float(planted_amt), 2),
        "found_amount": round(float(found_amt), 2),
    }
