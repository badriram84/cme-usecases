"""Manifest checks M1-M11, one rule function each. Tolerances and severities come from config/uc5/manifest_checks.yaml.

Each rule takes the event's inputs (and, for M8, the built state) and returns issue dicts:
  check_code, severity, section, row, seat, detail   (section/row/seat are '' / None when the issue is not on a seat)
Rules read the source sheets, so a range problem is reported on the range even when the engine ignored it.
"""
from pathlib import Path

import pandas as pd
import yaml

from uc5_venue_studio.manifest.model import EventInputs, ManifestState, build, waterfall

CONFIG = Path(__file__).resolve().parents[3] / "config" / "uc5" / "manifest_checks.yaml"
CODES = [f"M{i}" for i in range(1, 12)]
SEVERITIES = ("error", "warn", "red")
ISSUE_COLS = ["check_code", "severity", "section", "row", "seat", "detail"]


def load_check_config(path=None) -> dict:
    cfg = yaml.safe_load(Path(path or CONFIG).read_text(encoding="utf-8"))
    if set(cfg["severity"]) != set(CODES):
        raise ValueError("manifest_checks.yaml needs a severity for every check M1..M11")
    if not all(v in SEVERITIES for v in cfg["severity"].values()):
        raise ValueError("severity must be error, warn or red")
    return cfg


def _issue(cfg, code, section="", row="", seat=None, detail=""):
    return {"check_code": code, "severity": cfg["severity"][code], "section": section, "row": row,
            "seat": None if seat is None else int(seat), "detail": detail}


def _ranges(df):
    return [] if df is None or not len(df) else list(df.itertuples(index=False))


def _by_row(df):
    out = {}
    for r in _ranges(df):
        out.setdefault((str(r.section), str(r.row)), []).append(r)
    return out


def _ticket(inp: EventInputs):
    """Ticketer rows joined to the seat map (section, row, seat_number), or None when there is no export."""
    t = inp.ticketer
    if t is None or not len(t):
        return None
    m = inp.seatmap.df[["seat_id", "section", "row", "seat_number"]]
    return t.merge(m, on="seat_id", how="inner")


def m1_kill_overlaps_hold(inp, cfg, st=None):
    holds = _by_row(inp.holds)
    out = []
    for k in _ranges(inp.kills):
        for h in holds.get((str(k.section), str(k.row)), []):
            lo, hi = max(k.seat_from, h.seat_from), min(k.seat_to, h.seat_to)
            if lo <= hi:
                out.append(_issue(cfg, "M1", k.section, k.row, lo, f"{k.status} kill {k.seat_from}-{k.seat_to} overlaps {h.party} hold {h.seat_from}-{h.seat_to}"))
    return out


def m2_seat_in_two_holds(inp, cfg, st=None):
    out = []
    for (sec, row), hs in _by_row(inp.holds).items():
        for a in range(len(hs)):
            for b in range(a + 1, len(hs)):
                lo, hi = max(hs[a].seat_from, hs[b].seat_from), min(hs[a].seat_to, hs[b].seat_to)
                if lo <= hi:
                    out.append(_issue(cfg, "M2", sec, row, lo, f"seats {lo}-{hi} are in a {hs[a].party} hold and a {hs[b].party} hold"))
    return out


def m3_accessible_priced_high(inp, cfg, st=None):
    t = _ticket(inp)
    if t is None:
        return []
    t = t[pd.to_numeric(t["face_price"], errors="coerce").notna()].copy()
    t["face_price"] = pd.to_numeric(t["face_price"])
    cheapest = t.groupby("section")["face_price"].min()
    acc = set(inp.seatmap.seat_id[inp.seatmap.acc])
    bad = t[t["seat_id"].isin(acc) & (t["face_price"] > t["section"].map(cheapest) + 1e-9)]
    return [_issue(cfg, "M3", r.section, r.row, r.seat_number,
                   f"accessible seat priced {r.face_price:.2f}, cheapest in section is {cheapest[r.section]:.2f}")
            for r in bad.itertuples(index=False)]


def m4_companion_not_adjacent(inp, cfg, st=None):
    t = _ticket(inp)
    if t is None:
        return []
    if "is_accessible" not in t.columns:
        return []
    maxd = cfg["tolerances"]["companion_max_distance"]
    flag = lambda s: s.fillna(False).astype(bool)  # noqa: E731
    accs, out = {}, []
    acc_ids = set(t.loc[flag(t["is_accessible"]), "seat_id"])
    pair = inp.seatmap.pair_of
    for r in t[flag(t["is_accessible"])].itertuples(index=False):
        accs.setdefault((r.section, r.row), []).append(int(r.seat_number))
    for r in t[flag(t["is_companion"])].itertuples(index=False):
        near = accs.get((r.section, r.row), [])
        if pair.get(r.seat_id) in acc_ids:      # the configuration pairs this companion with an accessible seat across an aisle
            continue
        if not any(abs(int(r.seat_number) - a) <= maxd for a in near):
            out.append(_issue(cfg, "M4", r.section, r.row, r.seat_number, f"companion seat is more than {maxd} seats from any accessible seat in its row"))
    return out


def m5_range_not_in_configuration(inp, cfg, st=None):
    out = []
    for kind, df in (("kill", inp.kills), ("hold", inp.holds)):
        for r in _ranges(df):
            _, missing = inp.seatmap.expand(r.section, r.row, r.seat_from, r.seat_to)
            if missing:
                out.append(_issue(cfg, "M5", r.section, r.row, missing[0], f"{kind} range {r.seat_from}-{r.seat_to} has {len(missing)} seats that are not in the configuration"))
    return out


def m6_pending_kill_sellable(inp, cfg, st=None):
    t = inp.ticketer
    if t is None or not len(t):
        return []
    status = dict(zip(t["seat_id"], t["status"]))
    out, m = [], inp.seatmap
    confirmed = set()
    for k in _ranges(inp.kills):
        if k.status == "confirmed":
            confirmed.update(m.expand(k.section, k.row, k.seat_from, k.seat_to)[0])
    for k in _ranges(inp.kills):
        if k.status != "pending":
            continue
        for i in m.expand(k.section, k.row, k.seat_from, k.seat_to)[0]:
            if i in confirmed:      # a newer kill sheet confirmed this seat: the pending row is history, the seat is killed
                continue
            if status.get(m.seat_id[i]) in ("available", "sold"):
                out.append(_issue(cfg, "M6", k.section, k.row, m.seatno[i], "seat under a pending kill is open for sale"))
                break
    return out


def m7_hold_release_after_event(inp, cfg, st=None):
    out = []
    for h in _ranges(inp.holds):
        rd = None if pd.isna(h.release_date) else pd.Timestamp(h.release_date).date()
        if rd is not None and rd > inp.event_date:
            out.append(_issue(cfg, "M7", h.section, h.row, h.seat_from, f"{h.party} hold releases {rd}, after the event on {inp.event_date}"))
    return out


def m8_sellable_vs_deal(inp, cfg, st=None):
    dc = inp.deal.get("deal_capacity")
    if not dc:
        return []
    st = st or build(inp)
    sellable = int((st.status == "sellable").sum())
    pct = abs(sellable - dc) * 100.0 / dc
    if pct > cfg["tolerances"]["deal_capacity_pct"]:
        return [_issue(cfg, "M8", detail=f"sellable {sellable} vs deal capacity {dc}: {sellable - dc:+d} seats ({pct:.1f}%)")]
    return []


def m9_accessible_in_hold_without_flag(inp, cfg, st=None):
    out, m = [], inp.seatmap
    for h in _ranges(inp.holds):
        flag = getattr(h, "accessible_flag", None)
        if flag is not None and not pd.isna(flag) and bool(flag):
            continue
        idxs, _ = m.expand(h.section, h.row, h.seat_from, h.seat_to)
        hit = [i for i in idxs if m.protected[i]]
        if hit:
            out.append(_issue(cfg, "M9", h.section, h.row, m.seatno[hit[0]], f"{h.party} hold covers {len(hit)} accessible or companion seats but its accessible flag is off"))
    return out


def m10_price_levels(inp, cfg, st=None):
    t = inp.ticketer
    if t is None or not len(t):
        return []
    out = []
    lv = pd.to_numeric(t["price_level"], errors="coerce")
    levels = int(inp.deal.get("scale_levels") or 0)
    present = set(lv.dropna().astype(int))
    for k in range(1, levels + 1):
        if k not in present:
            out.append(_issue(cfg, "M10", detail=f"price level {k} has no seats"))
    nolevel = _ticket(inp)
    nolevel = nolevel[pd.to_numeric(nolevel["price_level"], errors="coerce").isna()]
    for (sec, row), g in nolevel.groupby(["section", "row"]):
        out.append(_issue(cfg, "M10", sec, row, g["seat_number"].min(), f"{len(g)} seats have no price level"))
    return out


def m11_kill_or_hold_on_accessible(inp, cfg, st=None):
    """A kill, or a second hold, on an accessible or companion seat. Reported even when the seat sits inside an accessible
    hold (that kill overlaps the hold too, so M1 fires as well)."""
    out, m = [], inp.seatmap
    for k in _ranges(inp.kills):
        hit = [i for i in m.expand(k.section, k.row, k.seat_from, k.seat_to)[0] if m.protected[i]]
        if hit:
            out.append(_issue(cfg, "M11", k.section, k.row, m.seatno[hit[0]],
                              f"{k.status} kill covers {len(hit)} accessible or companion seat(s)"))
    holds = _by_row(inp.holds)
    for (sec, row), hs in holds.items():
        for a in range(len(hs)):
            for b in range(len(hs)):
                if a == b or bool(getattr(hs[a], "accessible_flag", False) or False):
                    continue
                lo, hi = max(hs[a].seat_from, hs[b].seat_from), min(hs[a].seat_to, hs[b].seat_to)
                hit = [i for i in m.expand(sec, row, lo, hi)[0] if m.protected[i]] if lo <= hi else []
                if hit:
                    out.append(_issue(cfg, "M11", sec, row, m.seatno[hit[0]],
                                      f"{hs[a].party} hold sits on {len(hit)} accessible or companion seat(s) already in another hold"))
    return out


RULES = {"M1": m1_kill_overlaps_hold, "M2": m2_seat_in_two_holds, "M3": m3_accessible_priced_high,
         "M4": m4_companion_not_adjacent, "M5": m5_range_not_in_configuration, "M6": m6_pending_kill_sellable,
         "M7": m7_hold_release_after_event, "M8": m8_sellable_vs_deal, "M9": m9_accessible_in_hold_without_flag,
         "M10": m10_price_levels, "M11": m11_kill_or_hold_on_accessible}


def run_checks(inp: EventInputs, cfg: dict | None = None, st: ManifestState | None = None) -> pd.DataFrame:
    """All checks for one event: a frame of issues (columns ISSUE_COLS), in code order."""
    cfg = cfg or load_check_config()
    st = st or build(inp)
    rows = []
    for code in CODES:
        rows += RULES[code](inp, cfg, st)
    return pd.DataFrame(rows, columns=ISSUE_COLS)


def check_event(inp: EventInputs, cfg: dict | None = None, version_no: int = 1):
    """(state, waterfall dict, issues frame) for one event."""
    cfg = cfg or load_check_config()
    st = build(inp)
    return st, waterfall(st, version_no), run_checks(inp, cfg, st)
