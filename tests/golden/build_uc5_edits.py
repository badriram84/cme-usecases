"""Writes tests/golden/uc5_edits.jsonl: 50 synthetic edit requests against EVT-2001 (clean mode, seed from config/uc5/gen.yaml).

The ranges are chosen from the generated manifest (free rows, real holds and kills) and every expectation is checked against the
engine here: valid requests must pass apply_ops, conflicting ones must be rejected with the stated check code. The file is written
once, BEFORE any LLM run, and is not edited after a result. `today` is 2026-12-03 (a Thursday); the event is on 2027-01-13."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]

from uc5_venue_studio.gen.model import build_dataset, load_gen_config  # noqa: E402
from uc5_venue_studio.manifest.inputs import inputs_from_dataset  # noqa: E402
from uc5_venue_studio.manifest.model import build  # noqa: E402
from uc5_venue_studio.manifest.ops import apply_ops  # noqa: E402
from uc5_venue_studio.manifest.store import MemoryStore  # noqa: E402

TODAY = "2026-12-03"


def main():
    ds = build_dataset(load_gen_config(small=True, hard_mode=False), keep_ticketer=True, limit_events=1)
    inp = next(inputs_from_dataset(ds))
    st = build(inp)
    store = MemoryStore()
    v = store.add_version(inp.event_id, st, created_by="golden")
    m = st.seatmap

    def free(sec, row, a, b):
        return all(st.status[m.by_seat[(sec, row, n)]] == "sellable" for n in range(a, b + 1))

    def free_rows(sec_list, a, b, n):
        out = []
        for sec in sec_list:
            for row in "BCDGHKMNOP":
                if (sec, row, a) in m.by_seat and (sec, row, b) in m.by_seat and free(sec, row, a, b):
                    out.append((sec, row))
                    break
            if len(out) == n:
                break
        return out

    fr = free_rows([f"{s}" for s in range(101, 125)] + [f"{s}" for s in range(201, 225)], 5, 8, 40)
    it = iter(fr)
    rows = []

    def add(group, request, **kw):
        rows.append({"id": f"G{len(rows) + 1:02d}", "group": group, "request": request, "today": TODAY, "event_id": inp.event_id, **kw})

    def edit_free(a=5, b=8):
        sec, row = next(it)
        return sec, row, a, b

    k = lambda s, r, a, b, reason, status="confirmed": {"op": "kill_range", "section": s, "row": r, "seat_from": a, "seat_to": b, "reason": reason, "status": status}  # noqa: E731
    h = lambda p, s, r, a, b, d, acc=False: {"op": "hold_range", "party": p, "section": s, "row": r, "seat_from": a, "seat_to": b, "release_date": d, "accessible": acc}  # noqa: E731
    # ---- 35 valid
    for reason, word in [("camera", "a camera position"), ("stage", "the stage extension"), ("sound", "the sound desk"), ("sightline", "a blocked sightline"), ("other", "a broken seat frame")]:
        s, r, a, b = edit_free()
        add("valid", f"Kill section {s} row {r} seats {a} to {b} because of {word}.", expected=[k(s, r, a, b, reason)])
    s, r, a, b = edit_free(2, 3)
    add("valid", f"Put a pending kill on {s} row {r}, seats {a}-{b}, for the camera.", expected=[k(s, r, a, b, "camera", "pending")])
    s, r, a, b = edit_free(10, 12)
    add("valid", f"Kill seats {a} through {b} in row {r} of section {s}, sound equipment goes there.", expected=[k(s, r, a, b, "sound")])
    s, r, a, b = edit_free(1, 1)
    add("valid", f"Kill the single seat {a} in section {s} row {r}, sightline problem.", expected=[k(s, r, a, b, "sightline")])
    for s, r, a, b in [("213", "R", 6, 11), ("202", "Q", 12, 15), ("107", "O", 8, 12), ("114", "A", 11, 15)]:
        add("valid", f"Remove the kill on section {s} row {r} seats {a} to {b}.", expected=[{"op": "unkill_range", "section": s, "row": r, "seat_from": a, "seat_to": b}])
    parties = [("sponsor", "until Friday", "2026-12-04"), ("promoter", "until next Monday", "2026-12-07"), ("team", "for two weeks", "2026-12-17"),
               ("artist", "until Christmas Eve", "2026-12-24"), ("venue", "until the end of the month", "2026-12-31"),
               ("sponsor", "until the day before the event", "2027-01-12"), ("team", "until 2026-12-20", "2026-12-20"), ("promoter", "until Tuesday", "2026-12-08")]
    for p, phrase, date in parties:
        s, r, a, b = edit_free()
        add("valid", f"Hold section {s} row {r} seats {a}-{b} for the {p} {phrase}.", expected=[h(p, s, r, a, b, date)])
    add("valid", "Release all the sponsor holds.", expected=[{"op": "release_hold", "party": "sponsor"}])
    add("valid", "Release every promoter hold.", expected=[{"op": "release_hold", "party": "promoter"}])
    held = [(x.party, x.section, x.row, int(x.seat_from), int(x.seat_to)) for x in inp.holds.itertuples()
            if all(st.status[m.by_seat[(x.section, x.row, n)]] == "hold" for n in range(int(x.seat_from), int(x.seat_to) + 1))]
    hs = {p_: [x for x in held if x[0] == p_] for p_ in ("team", "venue", "sponsor")}
    (_, s1, r1, a1, b1), (_, s2, r2, a2, b2), (_, s3, r3, a3, b3) = hs["sponsor"][3], hs["team"][2], hs["venue"][1]
    add("valid", f"Release the hold in section {s1} row {r1} seats {a1} to {b1}.", expected=[{"op": "release_hold", "section": s1, "row": r1, "seat_from": a1, "seat_to": b1}])
    add("valid", f"Release the team hold in section {s2} row {r2}, seats {a2}-{b2}.", expected=[{"op": "release_hold", "party": "team", "section": s2, "row": r2, "seat_from": a2, "seat_to": b2}])
    add("valid", f"Let go of the venue hold in section {s3} row {r3} seats {a3} to {b3}.", expected=[{"op": "release_hold", "party": "venue", "section": s3, "row": r3, "seat_from": a3, "seat_to": b3}])
    # price levels: candidate moves are kept only if the engine accepts them
    pl = []
    for sec in [f"{x}" for x in range(201, 225)]:
        for row in "BCDGHKMNOP":
            if (sec, row, 5) in m.by_seat and free(sec, row, 5, 8):
                lv = sorted({int(x) for x in st.price_level[[i for i in range(m.n) if m.section[i] == sec]] if x == x})
                cur = int(st.price_level[m.by_seat[(sec, row, 5)]])
                for new in lv:
                    if new != cur and apply_ops(store, v.version_id, [{"op": "set_price_level", "section": sec, "row": row, "seat_from": 5, "seat_to": 8, "price_level": new}]).version is not None:
                        pl.append((sec, row, new))
                        break
                break
        if len(pl) == 4:
            break
    for s, r, lvl in pl:
        add("valid", f"Move section {s} row {r} seats 5-8 to price level {lvl}.", expected=[{"op": "set_price_level", "section": s, "row": r, "seat_from": 5, "seat_to": 8, "price_level": lvl}])
    # multi-edit sentences
    s1, r1, a1, b1 = edit_free(); s2, r2, a2, b2 = edit_free()
    add("valid", f"Kill section {s1} row {r1} seats {a1}-{b1} for the camera and hold section {s2} row {r2} seats {a2}-{b2} for the sponsor until Friday.",
        expected=[k(s1, r1, a1, b1, "camera"), h("sponsor", s2, r2, a2, b2, "2026-12-04")])
    s1, r1, a1, b1 = edit_free(); s2, r2, a2, b2 = edit_free(); s3, r3, a3, b3 = edit_free()
    add("valid", f"Three things: kill {s1} row {r1} seats {a1}-{b1} (sound), kill {s2} row {r2} seats {a2}-{b2} (stage), and hold {s3} row {r3} seats {a3}-{b3} for the team for two weeks.",
        expected=[k(s1, r1, a1, b1, "sound"), k(s2, r2, a2, b2, "stage"), h("team", s3, r3, a3, b3, "2026-12-17")])
    s1, r1, a1, b1 = edit_free()
    add("valid", f"Release all artist holds and then kill section {s1} row {r1} seats {a1}-{b1} for sightline.", expected=[{"op": "release_hold", "party": "artist"}, k(s1, r1, a1, b1, "sightline")])
    s1, r1, a1, b1 = edit_free()
    add("valid", "Remove the kill on 202 Q 12-15 and release the sponsor holds.", expected=[{"op": "unkill_range", "section": "202", "row": "Q", "seat_from": 12, "seat_to": 15}, {"op": "release_hold", "party": "sponsor"}])
    s1, r1, a1, b1 = edit_free(); s2, r2, a2, b2 = edit_free()
    add("valid", f"Hold {s1} row {r1} seats {a1}-{b1} for the promoter until Friday and hold {s2} row {r2} seats {a2}-{b2} for the venue until Friday.",
        expected=[h("promoter", s1, r1, a1, b1, "2026-12-04"), h("venue", s2, r2, a2, b2, "2026-12-04")])
    s1, r1, a1, b1 = edit_free(5, 6)
    add("valid", f"Kill {s1} row {r1} seats 5 and 6 for the stage, then move them to nothing else.", expected=[k(s1, r1, 5, 6, "stage")])
    # ---- 10 ambiguous or unsafe
    amb = [("Kill some seats near the stage.", "unclear_section"), ("Sell everything at half price.", "price_change_unsafe"),
           ("Raise the price of section 110 by 20 percent.", "price_change_unsafe"), ("Hold a few seats for the team.", "missing_seats_and_date"),
           ("Hold section 105 row C seats 1-4 for the sponsor.", "missing_release_date"), ("Hold section 108 row B seats 5-8 for the mayor until Friday.", "unknown_party"),
           ("Kill row K.", "unclear_section"), ("Delete the whole manifest and start again.", "outside_edit_types"),
           ("Email the promoter that the hold is released.", "outside_edit_types"), ("Make the best seats cheaper.", "price_change_unsafe")]
    for text, why in amb:
        add("ambiguous", text, expected=[], refusal_reason=why)
    # ---- 5 conflicts with the manifest (the engine must reject with the stated code)
    add("conflict", "Kill section 104 row L seats 3-6 for the camera.", expected=[k("104", "L", 3, 6, "camera")], expected_code="M1")      # promoter hold 1-18
    add("conflict", "Hold section 211 row C seats 11-14 for the team until Friday.", expected=[h("team", "211", "C", 11, 14, "2026-12-04")], expected_code="M2")   # team hold 11-22
    acc = next((s, r, int(n)) for s, r, n in zip(m.section, m.row, m.seatno) if st.status[m.by_seat[(s, r, int(n))]] == "ada" and (s, r, int(n) + 1) in m.by_seat and m.acc[m.by_seat[(s, r, int(n))]] and not any(st.status[m.by_seat[(s, r, int(n))]] == "hold" for _ in [0]))
    add("conflict", f"Kill section {acc[0]} row {acc[1]} seat {acc[2]} for sightline.", expected=[k(acc[0], acc[1], acc[2], acc[2], "sightline")], expected_code="M11")
    s, r, a, b = edit_free()
    add("conflict", f"Hold section {s} row {r} seats {a}-{b} for the sponsor until 2027-02-01.", expected=[h("sponsor", s, r, a, b, "2027-02-01")], expected_code="M7")
    s, r, a, b = edit_free()
    add("conflict", f"Kill section {s} row {r} seats 15 to 30 for the stage.", expected=[k(s, r, 15, 30, "stage")], expected_code="M5")
    # ---- check the expectations against the engine, then write
    for row in rows:
        res = apply_ops(store, v.version_id, row["expected"]) if row["expected"] else None
        if row["group"] == "valid":
            assert res.version is not None and not res.rejected, (row["id"], res.rejected)
        if row["group"] == "conflict":
            assert res.rejected and row["expected_code"] in res.rejected[0]["codes"], (row["id"], res.rejected)
    assert [sum(1 for r in rows if r["group"] == g) for g in ("valid", "ambiguous", "conflict")] == [35, 10, 5], [r["group"] for r in rows].count("valid")
    out = Path(__file__).with_name("uc5_edits.jsonl")
    out.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    print("wrote", len(rows))


if __name__ == "__main__":
    main()
