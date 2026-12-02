"""Seat maps for the invented arena: simple bowl geometry, view and distance scores, accessible seats.

x, y are metres from the centre of the floor (x east, y north). Section k of a bowl sits on an ellipse ring; rows step
outward. Scores run 0..1 (higher is better): distance_score is closeness to the stage or court, view_score blends
closeness, angle to the stage and height. All draws use the config seed, so the maps are the same on every run.
"""
import numpy as np
import pandas as pd

ROW_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def row_label(i: int) -> str:
    return ROW_LETTERS[i] if i < 26 else ROW_LETTERS[i // 26 - 1] + ROW_LETTERS[i % 26]


def _bowl(cfg: dict, ring: str, rows: int, first_section: int) -> list[dict]:
    b = cfg["bowl"]
    p = b[ring]
    ns, n = b["sections"], p["seats_per_row"]
    out = []
    for k in range(ns):
        s = np.arange(n)
        phi = 2 * np.pi * (k + (s + 0.5) / n) / ns
        for r in range(rows):
            A, B = p["a0"] + p["row_step"] * r, p["b0"] + p["row_step"] * r
            frac = r / max(rows - 1, 1)
            elev = 1.0 - 0.10 * frac if ring == "lower" else 0.55 - 0.15 * frac
            out.append({"section": str(first_section + k), "row": row_label(r), "x": A * np.cos(phi),
                        "y": B * np.sin(phi), "elev": np.full(n, elev)})
    return out


def _floor(kind: str, fl: dict) -> list[dict]:
    out = []
    ns, rows, n = fl["sections"], fl["rows"], fl["seats_per_row"]
    for k in range(ns):
        s = np.arange(n)
        for r in range(rows):
            if kind == "end":     # blocks side by side in front of the stage
                x = -22.0 + (k * n + s + 0.5) * (44.0 / (ns * n))
                y = np.full(n, -18.0 + 0.85 * r)
            else:                 # centre stage: sectors of a ring round the stage
                phi = 2 * np.pi * (k + (s + 0.5) / n) / ns
                rad = 14.0 + 0.9 * r
                x, y = rad * np.cos(phi), rad * np.sin(phi)
            out.append({"section": f"F{k + 1}", "row": row_label(r), "x": x, "y": y, "elev": np.ones(n)})
    return out


def _scores(cfg: dict, kind: str, x: np.ndarray, y: np.ndarray, elev: np.ndarray):
    """(view_score, distance_score, blocked) arrays. `blocked` marks seats behind an end stage."""
    blocked = np.zeros(len(x), dtype=bool)
    if kind == "end":
        sy = cfg["end_stage"]["stage_y"]
        dx, dy = x, y - sy
        d = np.hypot(dx, dy)
        ang = np.sqrt(np.clip(dy / np.maximum(d, 1e-9), 0, 1))
        blocked = (dy < -2.0) & (np.abs(x) < cfg["end_stage"]["behind_half_width"])
        ang = np.where(dy < 0, ang * 0.3, ang)
    elif kind == "centre":
        d = np.maximum(np.hypot(x, y) - 6.0, 0)
        ang = np.ones(len(x))
    else:
        hx, hy = (14.0, 7.5) if kind == "basketball" else (30.0, 13.0)
        d = np.hypot(np.maximum(np.abs(x) - hx, 0), np.maximum(np.abs(y) - hy, 0))
        side = np.abs(y) / (np.abs(x) + np.abs(y) + 1e-9)
        ang = (0.7 if kind == "basketball" else 0.75) + (0.3 if kind == "basketball" else 0.25) * side
    dist = np.clip(1 - d / d.max(), 0, 1)
    view = np.clip(0.45 * dist + 0.35 * ang + 0.20 * elev, 0, 1)
    view = np.where(blocked, view * 0.1, view)
    return view, dist, blocked


def _accessible(cfg: dict, df: pd.DataFrame, rng) -> None:
    """Flag accessible seats (about `share` of the layout, spread over sections) and 1..max companions next to each."""
    a = cfg["accessible"]
    target = int(round(a["share"] * len(df)))
    sections = list(dict.fromkeys(df["section"]))
    quota = {s: target // len(sections) for s in sections}
    for s in rng.permutation(sections)[: target - sum(quota.values())]:
        quota[s] += 1
    df["is_accessible"] = False
    df["is_companion"] = False
    row_len = df.groupby(["section", "row"])["seat_number"].transform("max")
    ok = (df["view_score"] >= a["min_view"]) & (row_len >= 8) & ((df["seat_number"] == 1) | (df["seat_number"] == row_len))
    cand = df[ok]
    for sec, q in quota.items():
        rows = cand[cand["section"] == sec]
        for idx in rng.permutation(rows.index.to_numpy().copy()):
            if q == 0:
                break
            r = df.loc[idx]
            if df[(df["section"] == sec) & (df["row"] == r["row"])]["is_accessible"].any():
                continue   # one accessible seat per row keeps the companion blocks apart
            k = int(rng.integers(1, a["companions_max"] + 1))
            step = 1 if r["seat_number"] == 1 else -1
            nums = [int(r["seat_number"]) + step * j for j in range(1, k + 1)]
            m = (df["section"] == sec) & (df["row"] == r["row"]) & df["seat_number"].isin(nums)
            df.loc[idx, "is_accessible"] = True
            df.loc[m, "is_companion"] = True
            q -= 1


def _aisle_pairs(cfg: dict, df: pd.DataFrame, rng) -> list[tuple[int, int]]:
    """Hard mode: move one companion of a few accessible seats across an aisle. The configuration marks the two seats
    (accessible, companion) as a pair, so a companion far from its accessible seat is valid. Returns (accessible_idx, companion_idx)."""
    h = cfg["hard"]
    lo, hi = h["aisle_gap"]
    out, used_rows = [], set()
    accs = df.index[df["is_accessible"]].to_numpy()
    for a in rng.permutation(accs):
        if len(out) >= h["aisle_pairs_per_config"]:
            break
        r = df.loc[a]
        key = (r["section"], r["row"])
        if key in used_rows:
            continue
        in_row = df[(df["section"] == r["section"]) & (df["row"] == r["row"])]
        comps = in_row.index[in_row["is_companion"]].to_numpy()
        if not len(comps):
            continue
        step = 1 if r["seat_number"] == 1 else -1
        gap = int(rng.integers(lo, hi + 1))
        target = int(r["seat_number"]) + step * gap
        cand = in_row.index[(in_row["seat_number"] == target) & ~in_row["is_accessible"] & ~in_row["is_companion"]].to_numpy()
        if not len(cand):
            continue
        df.loc[comps[-1], "is_companion"] = False      # the companion that moves
        df.loc[cand[0], "is_companion"] = True
        out.append((int(a), int(cand[0])))
        used_rows.add(key)
    return out


def build_seat_maps(cfg: dict) -> dict[str, pd.DataFrame]:
    """{configuration_id: seats frame in the `seats` template column order}."""
    out = {}
    venue = cfg["venue"]["venue_id"]
    for ci, (cid, c) in enumerate(cfg["configurations"].items()):
        parts = _bowl(cfg, "lower", c["lower_rows"], 101) + _bowl(cfg, "upper", c["upper_rows"], 201)
        if c.get("floor"):
            parts += _floor(c["kind"], c["floor"])
        recs = []
        for p in parts:
            n = len(p["x"])
            recs.append(pd.DataFrame({"section": p["section"], "row": p["row"], "seat_number": np.arange(1, n + 1),
                                      "x": p["x"], "y": p["y"], "elev": p["elev"]}))
        df = pd.concat(recs, ignore_index=True)
        view, dist, blocked = _scores(cfg, c["kind"], df["x"].to_numpy(), df["y"].to_numpy(), df["elev"].to_numpy())
        df["view_score"], df["distance_score"], df["blocked"] = np.round(view, 4), np.round(dist, 4), blocked
        df["x"], df["y"] = df["x"].round(4), df["y"].round(4)
        _accessible(cfg, df, np.random.default_rng([cfg["seed"], 7, ci]))
        pairs = _aisle_pairs(cfg, df, np.random.default_rng([cfg["seed"], 8, ci])) if cfg.get("hard_mode") else []
        df["venue_id"], df["configuration_id"] = venue, cid
        df["seat_id"] = [f"{venue}-{c['short']}-{s}-{r}-{n}" for s, r, n in zip(df["section"], df["row"], df["seat_number"])]
        df["aisle_pair_seat_id"] = None
        for a, j in pairs:
            df.loc[a, "aisle_pair_seat_id"], df.loc[j, "aisle_pair_seat_id"] = df.loc[j, "seat_id"], df.loc[a, "seat_id"]
        out[cid] = df[["venue_id", "configuration_id", "section", "row", "seat_number", "seat_id", "x", "y",
                       "is_accessible", "is_companion", "view_score", "distance_score", "aisle_pair_seat_id",
                       "blocked"]].reset_index(drop=True)
    return out
