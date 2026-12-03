"""uc5_app_smoke: runs the service functions the app's pages call, end to end on Lakebase, and times each step.
Nine steps: load event, preview an edit, apply it as a version, roll back as a new version, ranked list, one "why this price", record a price
decision, load allotment, confirm llm_calls rows were written. Then each page's service calls again (cached) for the timing table."""
import argparse
import datetime as dt
import os
import sys
import time
import uuid
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(SRC.parent / "uc5" / "app"))

RUN = f"smoke:{uuid.uuid4().hex[:8]}"
ctx: dict = {}
results: list[tuple] = []


def step(n, name, fn):
    t0 = time.perf_counter()
    try:
        info = fn()
        results.append((n, name, True, time.perf_counter() - t0, info))
    except Exception as e:  # noqa: BLE001
        results.append((n, name, False, time.perf_counter() - t0, f"{type(e).__name__}: {e}"))
    r = results[-1]
    print(f"STEP {r[0]} {'PASS' if r[2] else 'FAIL'} {r[1]} {r[3]:.2f}s | {r[4]}", flush=True)


def s1():
    from services import events
    ev = next(e for e in events.event_rows() if e["versions"] >= 1)
    ctx["ev"] = ev
    return f"{ev['event_id']} {ev['event_date']} {ev['configuration']} v{ev['latest_version_no']} open checks {ev['open_codes'] or 'none'}"


def s2():
    from services import lakebase, llm
    from uc5_venue_studio.jobs.llm_demo import free_rows
    store = lakebase.store()
    base = lakebase.latest_version(ctx["ev"]["event_id"])
    sec, row = free_rows(store.get(base["version_id"]).state, 1)[0]
    text = f"Kill section {sec} row {row} seats 5 to 8, the camera goes there."
    p, rows = llm.preview_edit(store, base["version_id"], text, "small", "smoke", f"{RUN}:edit", today=dt.date(2026, 12, 3))
    ctx.update(base=base, proposal=p, rows=rows)
    if p.status != "preview":
        raise RuntimeError(f"status {p.status}: {p.question or p.reason}")
    return f"{text!r} -> {p.diff_summary}"


def s3():
    from services import lakebase, llm
    new = llm.apply_edit(lakebase.store(), ctx["base"]["version_id"], ctx["proposal"], "smoke")
    ctx["new"] = new
    return f"new version v{new['version_no']} (id {new['version_id']}), parent {new['parent_version_id']}"


def s4():
    from services import lakebase
    rb = lakebase.rollback(ctx["ev"]["event_id"], ctx["base"]["version_id"], "smoke")
    n = len(lakebase.store().diff(ctx["base"]["version_id"], rb["version_id"]))
    if n:
        raise RuntimeError(f"rollback differs from the version it copied by {n} seats")
    return f"v{rb['version_no']} copies v{ctx['base']['version_no']}; 0 seats differ; v{ctx['new']['version_no']} still there"


def s5():
    from services import pricing
    r = pricing.ranked(14, ctx["ev"]["event_id"]) or pricing.ranked(14)
    ctx["ranked"] = r
    return f"{len(r)} ranked sections, top {r[0]['event_id']} {r[0]['section']} {r[0]['card']['direction']} {r[0]['card']['change_pct']}%"


def s6():
    from services import llm
    r = ctx["ranked"][0]
    out, rows, cached = llm.why_this_price(r["card"], "small", f"{RUN}:why")
    ctx["rows"] += rows
    from uc5_venue_studio.llm.explain import check_shown
    if not check_shown(out["text"], r["card"]):
        raise RuntimeError("shown text failed the render check")
    return f"[{out['source']}] {out['text'][:160]}..."


def s7():
    from services import lakebase
    r = ctx["ranked"][0]
    did = lakebase.record_decision(r["event_id"], r["section"], 14, "note", "smoke", f"{RUN} smoke check", r["card"]["recommended_price"], r["hash"])
    return f"price_decisions id {did}; no price changed"


def s8():
    from services import warehouse
    df = warehouse.allotment(14)
    rel = int((df.action == "release_holds").sum())
    return f"{len(df)} rows, {len(df) - rel} decisions, {rel} scheduled releases"


def s9():
    from services import warehouse
    n = warehouse.count_calls(RUN)
    if n < len(ctx["rows"]) or not n:
        raise RuntimeError(f"llm_calls has {n} rows for this run, expected {len(ctx['rows'])}")
    return f"{n} llm_calls rows for {RUN}"


def timings():
    """Service calls behind each page: first (the step above or here) and cached."""
    from services import cache, events, lakebase, pricing, warehouse
    eid = ctx["ev"]["event_id"]
    pages = {"Events": lambda: events.event_rows(),
             "Manifest": lambda: (lakebase.versions(eid), lakebase.version_summary(ctx["new"]["version_id"])),
             "Pricing": lambda: (pricing.ranked(14, eid), pricing.levels(14, eid), lakebase.decisions(eid, 14)),
             "Allotment": lambda: warehouse.allotment(14), "Usage": lambda: warehouse.usage_totals()}
    out = []
    for name, fn in pages.items():
        cache.clear() if name != "Events" else None
        t0 = time.perf_counter(); fn(); first = time.perf_counter() - t0
        t0 = time.perf_counter(); fn(); again = time.perf_counter() - t0
        out.append((name, first, again))
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--user", default="")
    a = p.parse_args()
    if a.user:
        os.environ["CME_LAKEBASE_USER"] = a.user
    for n, name, fn in [(1, "load an event", s1), (2, "preview an edit", s2), (3, "apply it as a version", s3), (4, "roll back as a new version", s4),
                        (5, "load the ranked list", s5), (6, "render one why-this-price", s6), (7, "record a price decision", s7),
                        (8, "load allotment", s8), (9, "confirm llm_calls rows", s9)]:
        step(n, name, fn)
    if "new" in ctx:
        print("PAGE TIMINGS (s): page | first load | cached")
        for name, first, again in timings():
            print(f"  {name:10s} {first:6.2f} {again:8.4f}")
    rows = ctx.get("rows", [])
    print(f"LLM USAGE this run: calls {len(rows)}, tokens_in {sum(r['tokens_in'] for r in rows)}, tokens_out {sum(r['tokens_out'] for r in rows)}, "
          f"est_dbu {sum(r['est_dbu'] or 0 for r in rows):.6f}, est_cost_usd {sum(r['est_cost'] or 0 for r in rows):.6f}")
    bad = [r for r in results if not r[2]]
    print(f"SMOKE {len(results) - len(bad)}/9 steps passed")
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
