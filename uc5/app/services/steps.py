"""The nine smoke steps, shared by the Diagnostics page (runs as the app's own identity) and the uc5_app_smoke job (runs as the user): the same
service calls the pages make, end to end. Each step returns an info string or raises; core/app_diag.py runs them. Synthetic data only."""
import datetime as dt
import time
import uuid

from services import cache, events, lakebase, llm, pricing, warehouse


def build(who: str, run: str | None = None):
    """(steps, ctx, run). The run id prefixes every llm_calls request_id so its rows can be counted."""
    run = run or f"smoke:{uuid.uuid4().hex[:8]}"
    ctx: dict = {"rows": []}

    def s_event():
        ev = next(e for e in events.event_rows() if e["versions"] >= 1)
        ctx["ev"] = ev
        return f"{ev['event_id']} {ev['event_date']} {ev['configuration']} v{ev['latest_version_no']} open checks {ev['open_codes'] or 'none'}"

    def s_preview():
        from uc5_venue_studio.jobs.llm_demo import free_rows
        store = lakebase.store()
        base = lakebase.latest_version(ctx["ev"]["event_id"])
        sec, row = free_rows(store.get(base["version_id"]).state, 1)[0]
        text = f"Kill section {sec} row {row} seats 5 to 8, the camera goes there."
        p, rows = llm.preview_edit(store, base["version_id"], text, "small", who, f"{run}:edit", today=dt.date(2026, 12, 3))
        ctx.update(base=base, proposal=p)
        ctx["rows"] += rows
        if p.status != "preview":
            raise RuntimeError(f"status {p.status}: {p.question or p.reason}")
        return f"{text!r} -> {p.diff_summary}"

    def s_apply():
        new = llm.apply_edit(lakebase.store(), ctx["base"]["version_id"], ctx["proposal"], who)
        ctx["new"] = new
        return f"new version v{new['version_no']} (id {new['version_id']}), parent {new['parent_version_id']}"

    def s_rollback():
        rb = lakebase.rollback(ctx["ev"]["event_id"], ctx["base"]["version_id"], who)
        n = len(lakebase.store().diff(ctx["base"]["version_id"], rb["version_id"]))
        if n:
            raise RuntimeError(f"rollback differs from the version it copied by {n} seats")
        return f"v{rb['version_no']} copies v{ctx['base']['version_no']}; 0 seats differ; v{ctx['new']['version_no']} still there"

    def s_ranked():
        r = pricing.ranked(14, ctx["ev"]["event_id"]) or pricing.ranked(14)
        ctx["ranked"] = r
        return f"{len(r)} ranked sections, top {r[0]['event_id']} {r[0]['section']} {r[0]['card']['direction']} {r[0]['card']['change_pct']}%"

    def s_why():
        from uc5_venue_studio.llm.explain import check_shown
        r = ctx["ranked"][0]
        out, rows, _ = llm.why_this_price(r["card"], "small", f"{run}:why")
        ctx["rows"] += rows
        if not check_shown(out["text"], r["card"]):
            raise RuntimeError("shown text failed the render check")
        return f"[{out['source']}] {out['text'][:160]}..."

    def s_decision():
        r = ctx["ranked"][0]
        did = lakebase.record_decision(r["event_id"], r["section"], 14, "note", who, f"{run} smoke check", r["card"]["recommended_price"], r["hash"])
        return f"price_decisions id {did}; no price changed"

    def s_allotment():
        df = warehouse.allotment(14)
        rel = int((df.action == "release_holds").sum())
        return f"{len(df)} rows, {len(df) - rel} decisions, {rel} scheduled releases"

    def s_calls():
        n = warehouse.count_calls(run)
        if n < len(ctx["rows"]) or not n:
            raise RuntimeError(f"llm_calls has {n} rows for this run, expected {len(ctx['rows'])}")
        return f"{n} llm_calls rows for {run}"

    steps = [("load an event", s_event), ("preview an edit", s_preview), ("apply it as a version", s_apply), ("roll back as a new version", s_rollback),
             ("load the ranked list", s_ranked), ("render one why-this-price", s_why), ("record a price decision", s_decision), ("load allotment", s_allotment),
             ("confirm llm_calls rows", s_calls)]
    return steps, ctx, run


def page_timings(ctx: dict) -> list[tuple[str, float, float]]:
    """Service calls behind each page: first load (cache cleared) and cached seconds."""
    eid = ctx["ev"]["event_id"]
    pages = {"Events": lambda: events.event_rows(),
             "Manifest": lambda: (lakebase.versions(eid), lakebase.version_summary(ctx["new"]["version_id"])),
             "Pricing": lambda: (pricing.ranked(14, eid), pricing.levels(14, eid), lakebase.decisions(eid, 14)),
             "Allotment": lambda: warehouse.allotment(14), "Usage": lambda: warehouse.usage_totals()}
    out = []
    for name, fn in pages.items():
        if name != "Events":
            cache.clear()
        t0 = time.perf_counter(); fn(); first = time.perf_counter() - t0
        t0 = time.perf_counter(); fn(); again = time.perf_counter() - t0
        out.append((name, first, again))
    return out
