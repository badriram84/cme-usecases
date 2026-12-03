"""Compact manifest inventory for the edit prompt: sections and row ranges, totals, and the holds and kills of the sections a request
mentions. The full manifest is never sent."""
import re
from collections import Counter

import numpy as np


def _shapes(m) -> list[str]:
    """'sections 101, 102, ...: rows A-P, seats 1-18' for every group of sections with the same shape. Sections are listed one by one, never as a range."""
    groups: dict = {}
    for sec in sorted(m.sections):
        sel = m.section == sec
        rows = sorted(set(m.row[sel]))
        key = (rows[0], rows[-1], int(m.seatno[sel].min()), int(m.seatno[sel].max()))
        groups.setdefault(key, []).append(sec)
    out = []
    for (r0, r1, s0, s1), secs in groups.items():
        names = f"sections {', '.join(secs)}" if len(secs) > 1 else f"section {secs[0]}"
        out.append(f"{names}: rows {r0}-{r1}, seats {s0}-{s1}")
    return out


def _ranges(st, sections: set, kind: str) -> list[str]:
    """Contiguous hold or kill ranges inside the given sections."""
    m, out = st.seatmap, []
    idx = [i for i in np.flatnonzero(st.status == kind) if m.section[i] in sections]
    idx.sort(key=lambda i: (m.section[i], m.row[i], m.seatno[i]))
    cur = None
    for i in idx:
        info = (m.section[i], m.row[i], st.hold_party[i], str(st.hold_release[i])) if kind == "hold" else (m.section[i], m.row[i], st.kill_reason[i], st.kill_status[i])
        if cur and cur[0] == info and m.seatno[i] == cur[2] + 1:
            cur[2] = int(m.seatno[i])
        else:
            if cur:
                out.append(cur)
            cur = [info, int(m.seatno[i]), int(m.seatno[i])]
    if cur:
        out.append(cur)
    return [(f"hold {a[2]} {a[0]} {a[1]} {lo}-{hi} until {a[3]}" if kind == "hold" else f"kill {a[0]} {a[1]} {lo}-{hi} {a[2]} {a[3]}")
            for a, lo, hi in [(c[0], c[1], c[2]) for c in out]]


def inventory_text(st, request: str, max_lines: int = 40) -> str:
    m = st.seatmap
    mentioned = {s for s in re.findall(r"\b\d{3}\b", request) if s in m.sections}
    held = Counter(st.hold_party[st.status == "hold"])
    lines = [f"Event {st.event_id}, on {st.event_date}. Seat layout: " + "; ".join(_shapes(m)) + ".",
             f"Seats now: {int((st.status == 'sellable').sum())} sellable, {int((st.status == 'hold').sum())} held "
             f"({', '.join(f'{p} {n}' for p, n in sorted(held.items())) or 'none'}), {int((st.status == 'kill').sum())} killed, "
             f"{int((st.status == 'ada').sum())} accessible. Price levels: {sorted(st.level_prices)}."]
    if mentioned:
        extra = (_ranges(st, mentioned, "hold") + _ranges(st, mentioned, "kill"))[:max_lines]
        lines.append(f"Current holds and kills in {', '.join(sorted(mentioned))}: " + ("; ".join(extra) if extra else "none") + ".")
    return "\n".join(lines)
