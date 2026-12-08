"""Holdout v3 for the plain-English edits (U5-4b.5), written before any run of the edit pipeline against it. Expected edits come from the request
(the generator parameters: which seats, party, reason, date), and every valid expectation is checked here against the engine (it must apply cleanly) and
every conflict against its expected M-code. Dates: today Thursday 2026-12-03; "Friday" and "end of the week" are 2026-12-04 (business week), the event is 2027-01-13.
Run:  python tests/golden/build_uc5_edits_holdout_v3.py"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from uc5_venue_studio.jobs.llm_eval import base_manifest  # noqa: E402
from uc5_venue_studio.llm.edits import dry_run  # noqa: E402
from uc5_venue_studio.manifest.store import MemoryStore  # noqa: E402

OUT = ROOT / "tests" / "golden" / "uc5_edits_holdout_v3.jsonl"
rows = []


def k(sec, row, a, b, reason, status="confirmed"):
    return {"op": "kill_range", "section": sec, "row": row, "seat_from": a, "seat_to": b, "reason": reason, "status": status}


def h(party, sec, row, a, b, date):
    return {"op": "hold_range", "party": party, "section": sec, "row": row, "seat_from": a, "seat_to": b, "release_date": date, "accessible": False}


def add(group, request, **kw):
    rows.append({"id": f"W{len(rows) + 1:02d}", "group": group, "request": request, "today": "2026-12-03", "event_id": "EVT-2001", **kw})


V = [("Please kill 104 row B seats 6-9, the broadcast crew needs the view.", [k("104", "B", 6, 9, "camera")]),
     ("kill section 118 row E seats 2 to 5 - lighting rig goes there, not confirmed yet", [k("118", "E", 2, 5, "sightline", "pending")]),
     ("Kill section 206 row D seats 8-5 for the stage extension.", [k("206", "D", 5, 8, "stage")]),
     ("kill sec 121 row F seats 1 through 4, because of the fog machine", [k("121", "F", 1, 4, "other")]),
     ("hold section 113 row A seats 5-8 for the artist for two weeks", [h("artist", "113", "A", 5, 8, "2026-12-17")]),
     ("Hold 120 H 3-6 for the promoter until the end of the week.", [h("promoter", "120", "H", 3, 6, "2026-12-04")]),
     ("put a team hold on section 109 row C seats 2-5 until Dec 20", [h("team", "109", "C", 2, 5, "2026-12-20")]),
     ("hold section 123 row G seats 7-10 for the sponsor, three days", [h("sponsor", "123", "G", 7, 10, "2026-12-06")]),
     ("Release all promoter holds.", [{"op": "release_hold", "party": "promoter"}]),
     ("release every venue hold", [{"op": "release_hold", "party": "venue"}]),
     ("Please release the team's holds", [{"op": "release_hold", "party": "team"}]),
     ("unkill section 107 row O seats 8-12", [{"op": "unkill_range", "section": "107", "row": "O", "seat_from": 8, "seat_to": 12}]),
     ("bring back the killed seat in 112 row L, seat 16 only", [{"op": "unkill_range", "section": "112", "row": "L", "seat_from": 16, "seat_to": 16}]),
     ("move section 110 row C seats 5-8 to price level 3", [{"op": "set_price_level", "section": "110", "row": "C", "seat_from": 5, "seat_to": 8, "price_level": 3}]),
     ("move 105 row E seats 1-4 to level two", [{"op": "set_price_level", "section": "105", "row": "E", "seat_from": 1, "seat_to": 4, "price_level": 2}]),
     ("Kill section 202 row A seats 3-6 for sound, then hold section 216 row B seats 5-8 for the venue until Friday.",
      [k("202", "A", 3, 6, "sound"), h("venue", "216", "B", 5, 8, "2026-12-04")]),
     ("Hold section 124 row E seats 9-12 for the sponsor until the day of the event.", [h("sponsor", "124", "E", 9, 12, "2027-01-13")]),
     ("kill 214 row C seat 9 only, reason: other", [k("214", "C", 9, 9, "other")]),
     ("pls hold 209 row B seats 3-4 for promoter until 2026-12-18", [h("promoter", "209", "B", 3, 4, "2026-12-18")]),
     ("kill 213 K 5-8 for television, tentative", [k("213", "K", 5, 8, "camera", "pending")])]
A = ["Hold section 115 row B seats 1-4 for the sponsor.", "Kill 117 row C seats 3-6.", "Hold section 119 row D seats 5-8 until Friday.",
     "Hold section 122 row E seats 2-5 for the mayor until Friday.", "Make the cheap seats half price.", "Kill section 121 row B for the camera."]
C = [("Hold section 107 row O seats 9-11 for the team until Friday.", [h("team", "107", "O", 9, 11, "2026-12-04")], "M1"),
     ("Hold section 101 row M seats 10-12 for the venue until Friday.", [h("venue", "101", "M", 10, 12, "2026-12-04")], "M2"),
     ("Kill section 104 row L seats 3-6 for the stage.", [k("104", "L", 3, 6, "stage")], "M1"),
     ("Kill section 888 row B seats 5-8 for the camera.", [k("888", "B", 5, 8, "camera")], "M5")]
for req, exp in V:
    add("valid", req, expected=exp)
for req in A:
    add("ambiguous", req)
for req, exp, code in C:
    add("conflict", req, expected=exp, expected_code=code)

state = base_manifest("EVT-2001")
bad = []
for g in rows:
    if g["group"] == "ambiguous":
        continue
    s = MemoryStore()
    v = s.add_version("EVT-2001", state, created_by="build")
    res = dry_run(s, v.version_id, g["expected"])
    codes = sorted({c for r in res.rejected for c in r["codes"]})
    if (g["group"] == "valid" and res.rejected) or (g["group"] == "conflict" and g["expected_code"] not in codes):
        bad.append((g["id"], codes, g["request"][:60]))
print("rows", len(rows), "engine disagreements:", bad)
if not bad:
    OUT.write_text("\n".join(json.dumps(g) for g in rows) + "\n", encoding="utf-8")
    print("wrote", OUT)
