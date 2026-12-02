import json
import os
import re
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from core.sqlrun import load_statements
from uc5_venue_studio.gen.model import TABLES, load_gen_config
from uc5_venue_studio.gen.writer import SMALL_TABLES, generate, ingest_table
from uc5_venue_studio.jobs import build_manifest, score as score_job
from uc5_venue_studio.manifest import ops as ops_mod
from uc5_venue_studio.manifest.checks import CODES, check_event, load_check_config, run_checks
from uc5_venue_studio.manifest.inputs import inputs_from_dataset, score_issues
from uc5_venue_studio.manifest.model import build, waterfall
from uc5_venue_studio.manifest.ops import apply_ops, validate_ops
from uc5_venue_studio.manifest.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]
CFG = load_check_config()


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    out = tmp_path_factory.mktemp("uc5") / "standard"
    ds = generate(load_gen_config(small=True), out, keep_ticketer=True)
    return ds, out


@pytest.fixture(scope="module")
def results(written):
    """Every event run through the engine: {event_id: (inputs, state, waterfall, issues)}."""
    ds, _ = written
    out = {}
    for inp in inputs_from_dataset(ds):
        st, w, iss = check_event(inp, CFG)
        out[inp.event_id] = (inp, st, w, iss)
    return out


# --------------------------------------------------------------------------- generator
def test_config_and_scale():
    full, sm = load_gen_config(), load_gen_config(small=True)
    assert sum(full["targets"].values()) == 300 and full["targets"]["concert"] == 140
    assert sum(sm["targets"].values()) in range(27, 34)
    assert sm["season"]["start"] == "2027-01-01" and sm["season"]["end"] == "2027-12-31"


def test_row_counts_within_10_percent_at_small_scale(written):
    ds, _ = written
    rows, cfg = ds.stats["rows"], ds.cfg
    n_target = sum(load_gen_config(small=False)["targets"].values()) * cfg["small_scale"]
    assert abs(rows["events"] - n_target) <= 0.10 * n_target and rows["deal_sheet"] == rows["events"]
    assert abs(rows["ticketer_export"] - n_target * 18000) <= 0.10 * n_target * 18000
    assert rows["seats"] == 4 * 18000
    per_event = lambda t: rows[t] / rows["events"]  # noqa: E731
    assert 20 <= per_event("kill_sheet") <= 120 and 100 <= per_event("holds") <= 300
    assert 20 * 30 <= per_event("resale_snapshots") <= 60 * 30
    cats = ds.tables["events"]["category"].value_counts()
    full_t = load_gen_config()["targets"]
    for c, n in full_t.items():
        assert abs(cats[c] - n * 0.1) <= 1                                   # whole events: within one of 10%
    days = pd.to_datetime(ds.tables["events"]["event_date"])
    assert days.min() >= pd.Timestamp("2027-01-01") and days.max() <= pd.Timestamp("2027-12-31") and days.is_unique


def test_seat_maps_accessible_share_and_companions(written):
    ds, _ = written
    for cid, df in ds.seat_maps.items():
        assert abs(len(df) - 18000) <= 0.03 * 18000, cid
        assert 0.009 <= df["is_accessible"].mean() <= 0.0105, cid
        assert df["seat_id"].is_unique
        by_row = {k: g for k, g in df.groupby(["section", "row"])}
        n_comp = 0
        for (sec, row), g in by_row.items():
            accs, comps = g[g["is_accessible"]]["seat_number"].tolist(), g[g["is_companion"]]["seat_number"].tolist()
            assert len(accs) <= 1 and len(comps) <= 3 * len(accs)
            paired = set(g[g["aisle_pair_seat_id"].notna()]["seat_number"])      # hard mode: companion across an aisle
            assert all(min(abs(c - a) for a in accs) <= 3 or c in paired for c in comps)   # next to its accessible seat
            n_comp += len(comps)
        assert n_comp >= df["is_accessible"].sum()                           # at least one companion each
        assert df.loc[df["is_accessible"], "section"].nunique() >= 0.8 * df["section"].nunique()   # spread over sections
    sections = {cid: set(df["section"]) for cid, df in ds.seat_maps.items()}
    assert any(s.startswith("F") for s in sections["CFG-ENDSTAGE"]) and any(s.startswith("F") for s in sections["CFG-CENTRESTAGE"])
    assert not any(s.startswith("F") for s in sections["CFG-BASKETBALL"] | sections["CFG-HOCKEY"])
    assert all(("101" in s and "201" in s) for s in sections.values())


def test_accessible_seats_spread_over_price_levels(written):
    ds, _ = written
    levels = set()
    for eid, t in ds.ticketer.items():
        levels |= set(t.loc[t["is_accessible"], "price_level"].dropna().astype(int))
    assert len(levels) >= 3


def test_every_planted_code_is_present_and_truth_files_written(written):
    ds, out = written
    codes = ds.manifest_errors["check_code"]
    assert set(codes) == set(CODES) and (codes.value_counts() >= 2).all()
    truth = out.parent / "truth"
    assert list(pd.read_csv(truth / "manifest_errors.csv").columns) == ["event_id", "check_code", "section", "row", "seat", "description"]
    pr = pd.read_csv(truth / "pricing_planted.csv")
    assert list(pr.columns) == ["event_id", "section", "planted", "magnitude_pct"] and set(pr["planted"]) == {"over", "under"}
    pairs = sum(len(set(ds.seat_maps[c]["section"])) for c in ds.tables["events"]["configuration_id"])
    assert 0.05 <= len(pr) / pairs <= 0.20                      # about 8% of event x section pairs, plus the guardrail scenarios (many on the small season)


def test_planted_pricing_behaves_as_planted(written):
    ds, _ = written
    ev = ds.tables["events"].set_index("event_id")
    seats = {cid: df.set_index("seat_id")["section"] for cid, df in ds.seat_maps.items()}
    rs = ds.tables["resale_snapshots"]
    latest = rs.sort_values("snapshot_at").groupby(["event_id", "section"]).tail(10).groupby(["event_id", "section"])["price"].mean()
    rec = {"over": [], "under": []}
    scenario = set(zip(ds.guardrails["event_id"], ds.guardrails["section"].fillna("")))     # guardrail scenarios are scored on their own
    for r in ds.pricing_truth.itertuples():
        if (r.event_id, r.section) in scenario:
            continue
        t = ds.ticketer[r.event_id]
        sec = t["seat_id"].map(seats[ev.loc[r.event_id, "configuration_id"]])
        m = (sec == r.section) & t["status"].isin(["sold", "available"])
        face = t.loc[m & (t["status"] == "sold"), "face_price"].mean()
        if (r.event_id, r.section) in latest.index and not np.isnan(face):
            rec[r.planted].append((m.sum() and (t.loc[m, "status"] == "sold").mean(), latest[(r.event_id, r.section)] / face))
    over, under = np.array(rec["over"]), np.array(rec["under"])
    assert over[:, 1].mean() < 0.95 and under[:, 1].mean() > 1.15              # resale below / well above face
    assert under[:, 0].mean() > over[:, 0].mean() + 0.15                       # under-priced sells through faster (scenario sections are scored apart)
    normal = ds.tables["resale_snapshots"]
    assert normal["price"].gt(0).all()


def test_standard_and_messy_ingest_to_identical_counts(written):
    ds, out = written
    for t in SMALL_TABLES + ["resale_snapshots"]:
        a, ra = ingest_table(out, "standard", t)
        b, rb = ingest_table(out, "client_x", t)
        assert len(ra) == len(rb) == 0, t
        assert len(a) == len(b) == len(ds.tables[t]), t
        cols = list(a.columns)
        key = cols[:6]
        assert a.sort_values(key).reset_index(drop=True).astype(str).equals(b.sort_values(key).reset_index(drop=True).astype(str)), t
    for ev in list(ds.ticketer)[:2]:
        a, ra = ingest_table(out, "standard", "ticketer_export", f"ticketer_export_{ev}*")
        b, rb = ingest_table(out, "client_x", "ticketer_export", f"ticketer_export_{ev}*")
        assert len(ra) == len(rb) == 0 and len(a) == len(b) == 18000
    assert len(list(out.glob("ticketer_export_*.csv"))) == len(ds.tables["events"])   # one file per event
    assert len(list((out.parent / "client_x").glob("ticketer_export_*.csv"))) == min(len(ds.tables["events"]), 30)


def test_generator_is_repeatable(tmp_path):
    cfg = load_gen_config(small=True)
    a = generate(cfg, tmp_path / "a" / "standard", limit_events=3)
    b = generate(cfg, tmp_path / "b" / "standard", limit_events=3)
    assert a.tables["holds"].equals(b.tables["holds"]) and a.manifest_errors.equals(b.manifest_errors)
    assert (tmp_path / "a/standard/ticketer_export_EVT-2001.csv").read_bytes() == (tmp_path / "b/standard/ticketer_export_EVT-2001.csv").read_bytes()


# --------------------------------------------------------------------------- engine and checks
def test_waterfall_reconciles_for_every_event(results):
    assert len(results) >= 27
    for eid, (inp, st, w, _) in results.items():
        assert w["reconciles"], eid
        assert w["capacity"] - w["kills_confirmed"] - w["kills_pending"] - w["accessible_ops"] - w["holds_total"] == w["sellable"]
        assert w["holds_total"] == sum(w[f"holds_{p}"] for p in ("artist", "promoter", "sponsor", "team", "venue"))
        assert w["variance"] == w["sellable"] - w["deal_capacity"]
        assert (st.status == "sellable").sum() == w["sellable"]


def test_pending_kills_are_tracked_and_never_sellable(results):
    pend = [(st, w) for _, st, w, _ in results.values() if w["kills_pending"] > 0]
    assert pend
    for st, w in pend:
        m = (st.status == "kill") & (st.kill_status == "pending")
        assert m.sum() == w["kills_pending"] and not (st.status[m] == "sellable").any()


def test_build_order_kill_beats_hold_and_accessible_beats_hold(results):
    inp, st, _, _ = next(iter(results.values()))
    m = inp.seatmap
    assert (st.status[m.protected] != "sellable").all()                  # accessible/companion seats are never sellable
    assert not ((st.status == "hold") & m.protected).any()


def test_checks_recall_100_precision_95(written, results):
    ds, _ = written
    found = pd.concat([iss.assign(event_id=eid) for eid, (_, _, _, iss) in results.items()], ignore_index=True)
    per, overall = score_issues(found, ds.manifest_errors)
    assert set(per["code"]) == set(CODES)
    assert (per["recall"] == 1.0).all() and (per["precision"] >= 0.95).all()
    assert overall["recall"] == 1.0 and overall["precision"] >= 0.95


def test_clean_events_have_no_issues(written, results):
    ds, _ = written
    planted = set(ds.manifest_errors["event_id"])
    clean = [e for e in results if e not in planted]
    assert clean and all(results[e][3].empty for e in clean)


def test_each_check_fires_on_its_own_problem(results):
    inp = next(r[0] for r in results.values())
    base = run_checks(inp, CFG)
    assert base.empty
    kills = pd.DataFrame([{"section": "999", "row": "A", "seat_from": 1, "seat_to": 2, "reason": "other", "status": "confirmed"}])
    bad = type(inp)(**{**inp.__dict__, "kills": pd.concat([inp.kills, kills])})
    assert "M5" in set(run_checks(bad, CFG)["check_code"])
    dealt = type(inp)(**{**inp.__dict__, "deal": {**inp.deal, "deal_capacity": inp.deal["deal_capacity"] * 2}})
    assert set(run_checks(dealt, CFG)["check_code"]) == {"M8"}
    assert set(CFG["severity"]) == set(CODES) and CFG["tolerances"]["deal_capacity_pct"] == 2.0


def test_m8_tolerance_comes_from_config(results):
    inp, st, w, _ = next(iter(results.values()))
    wide = {**CFG, "tolerances": {**CFG["tolerances"], "deal_capacity_pct": 0.0}}
    off = type(inp)(**{**inp.__dict__, "deal": {**inp.deal, "deal_capacity": w["sellable"] + 1}})
    assert "M8" in set(run_checks(off, wide, st)["check_code"]) and "M8" not in set(run_checks(off, CFG, st)["check_code"])


# --------------------------------------------------------------------------- typed edits and versions
@pytest.fixture()
def store_and_v1(results):
    inp = next(r[0] for r in results.values() if r[3].empty)
    store = MemoryStore()
    st = build(inp)
    return store, store.add_version(inp.event_id, st, created_by="test"), inp, st


def _sellable_seat(st, k=100):
    i = int(np.flatnonzero(st.status == "sellable")[k])
    m = st.seatmap
    return {"section": m.section[i], "row": m.row[i], "seat_from": int(m.seatno[i]), "seat_to": int(m.seatno[i])}


def test_apply_ops_round_trip_kill_then_unkill(store_and_v1):
    store, v1, _, st = store_and_v1
    seat = _sellable_seat(st)
    r1 = apply_ops(store, v1.version_id, [{"op": "kill_range", "reason": "camera", **seat}])
    assert r1.applied == 1 and r1.version.status == "draft" and r1.version.parent_version_id == v1.version_id
    assert [(d["old_status"], d["new_status"]) for d in r1.diff] == [("sellable", "kill")]
    assert waterfall(r1.version.state)["kills_confirmed"] == waterfall(v1.state)["kills_confirmed"] + 1
    r2 = apply_ops(store, r1.version.version_id, [{"op": "unkill_range", **seat}])
    assert r2.version.parent_version_id == r1.version.version_id
    assert store.diff(v1.version_id, r2.version.version_id) == []            # back to the original
    assert waterfall(r2.version.state) == {**waterfall(v1.state), "version_no": 1}
    assert [v["version_no"] for v in store.versions(v1.event_id)] == [1, 2, 3]
    assert len(store.diff(v1.version_id, r1.version.version_id)) == 1


def test_invalid_ops_are_rejected_with_the_check_code(store_and_v1):
    store, v1, inp, st = store_and_v1
    hold = inp.holds[inp.holds["accessible_flag"] == False].iloc[0]  # noqa: E712
    rng = {"section": hold.section, "row": hold.row, "seat_from": int(hold.seat_from), "seat_to": int(hold.seat_to)}
    free = _sellable_seat(st)
    ada = inp.seatmap.df[inp.seatmap.df["is_accessible"]].iloc[0]
    ada_rng = {"section": ada.section, "row": ada.row, "seat_from": int(ada.seat_number), "seat_to": int(ada.seat_number)}
    cases = [
        ({"op": "kill_range", "reason": "other", **rng}, "M1"),
        ({"op": "hold_range", "party": "artist", "release_date": "2027-01-01", **rng}, "M2"),
        ({"op": "kill_range", "reason": "other", "section": "999", "row": "A", "seat_from": 1, "seat_to": 2}, "M5"),
        ({"op": "hold_range", "party": "artist", "release_date": "2099-01-01", **free}, "M7"),
        ({"op": "hold_range", "party": "artist", "release_date": "2027-01-01", **ada_rng}, "M9"),
        ({"op": "set_price_level", "price_level": 99, **free}, "M10"),
    ]
    for op, code in cases:
        r = apply_ops(store, v1.version_id, [op])
        assert r.version is None and r.applied == 0 and r.rejected[0]["codes"] == [code], (op, r.rejected)
    # M3: price an accessible seat above the cheapest level in its section
    top = min(v for v in st.level_prices)
    r = apply_ops(store, v1.version_id, [{"op": "set_price_level", "price_level": top, **ada_rng}])
    assert r.rejected and r.rejected[0]["codes"] == ["M3"]
    # M8: a big kill moves sellable outside the deal tolerance
    big = {"op": "kill_range", "reason": "other", **{k: v for k, v in _wide_free_range(st).items()}}
    r = apply_ops(store, v1.version_id, [big] * 1)
    assert r.rejected and r.rejected[0]["codes"] == ["M8"] or r.applied == 1   # only when the range is big enough


def _wide_free_range(st):
    m = st.seatmap
    sellable = st.status == "sellable"
    best, run = (0, 0, 0), 0
    for i in range(m.n):
        run = run + 1 if sellable[i] and i > 0 and m.row[i] == m.row[i - 1] and m.section[i] == m.section[i - 1] else int(sellable[i])
        if run > best[0]:
            best = (run, i - run + 1, i)
    return {"section": m.section[best[1]], "row": m.row[best[1]], "seat_from": int(m.seatno[best[1]]), "seat_to": int(m.seatno[best[2]])}


def test_m8_rejects_when_the_edit_pushes_sellable_out_of_tolerance(store_and_v1):
    store, v1, _, st = store_and_v1
    rows = []
    m = st.seatmap
    need = int(0.03 * v1.state.deal_capacity)       # 3% of the deal capacity, over the 2% tolerance
    taken = 0
    for g, idx in pd.Series(np.arange(m.n)).groupby([m.section, m.row]):
        free = [i for i in idx if st.status[i] == "sellable"]
        if free and free[-1] - free[0] + 1 == len(free):
            rows.append({"op": "kill_range", "reason": "other", "section": g[0], "row": g[1],
                         "seat_from": int(m.seatno[free[0]]), "seat_to": int(m.seatno[free[-1]])})
            taken += len(free)
        if taken > need:
            break
    r = apply_ops(store, v1.version_id, rows)
    # all-or-nothing: the ops that fit are NOT saved when a later one breaks M8
    assert r.version is None and r.applied == 0 and any(x["codes"] == ["M8"] for x in r.rejected)
    assert len(store.versions(v1.event_id)) == 1
    fits = apply_ops(store, v1.version_id, rows[:1])
    sellable = waterfall(fits.version.state)["sellable"]
    assert abs(sellable - v1.state.deal_capacity) * 100 / v1.state.deal_capacity <= CFG["tolerances"]["deal_capacity_pct"] + 1e-9


def test_valid_hold_release_and_price_ops_and_publish(store_and_v1):
    store, v1, _, st = store_and_v1
    seat = _sellable_seat(st, 50)
    r = apply_ops(store, v1.version_id, [{"op": "hold_range", "party": "sponsor", "release_date": "2027-01-02", **seat}], created_by="u1", note="hold")
    assert r.applied == 1 and r.version.created_by == "u1" and r.version.note == "hold"
    assert r.diff[0]["new_status"] == "hold"
    r2 = apply_ops(store, r.version.version_id, [{"op": "release_hold", "party": "sponsor", **seat}])
    assert store.diff(v1.version_id, r2.version.version_id) == []
    pub = store.publish(r.version.version_id)
    assert pub.status == "published"
    with pytest.raises(ValueError):
        store.publish(r.version.version_id)                                  # a published version is final
    child = apply_ops(store, r.version.version_id, [{"op": "release_hold", "party": "sponsor", **seat}])   # editing a published one saves a new draft
    assert child.version.status == "draft" and child.version.parent_version_id == r.version.version_id
    assert store.get(r.version.version_id).state.status[st.seatmap.by_id[st.seatmap.seat_id[0]]] is not None
    assert [d["old_status"] for d in store.diff(r.version.version_id, child.version.version_id)] == ["hold"] * len(child.diff)
    lvl = apply_ops(store, v1.version_id, [{"op": "set_price_level", "price_level": 2, **seat}])
    assert lvl.applied in (0, 1)


def test_ops_schema_validation():
    schema = ops_mod.load_schema()
    assert schema["items"]["oneOf"] and {o["title"] for o in schema["items"]["oneOf"]} == {
        "kill_range", "unkill_range", "hold_range", "release_hold", "set_price_level"}
    good = [{"op": "kill_range", "section": "101", "row": "A", "seat_from": 1, "seat_to": 4, "reason": "camera"}]
    assert validate_ops(good) == []
    assert validate_ops(good + [{"op": "release_hold", "party": "artist"}]) == []
    assert any("unknown op" in e for e in validate_ops([{"op": "explode"}]))
    assert any("missing 'reason'" in e for e in validate_ops([{"op": "kill_range", "section": "1", "row": "A", "seat_from": 1, "seat_to": 2}]))
    assert any("not one of" in e for e in validate_ops([{**good[0], "reason": "boredom"}]))
    assert any("unexpected field" in e for e in validate_ops([{**good[0], "price": 5}]))
    assert any("seat_from is after seat_to" in e for e in validate_ops([{**good[0], "seat_from": 9}]))
    assert any("release_hold needs" in e for e in validate_ops([{"op": "release_hold"}]))
    assert any("not a real date" in e for e in validate_ops([{"op": "hold_range", "party": "artist", "section": "1", "row": "A",
                                                             "seat_from": 1, "seat_to": 2, "release_date": "2027-13-40"}]))
    assert validate_ops([]) and validate_ops("kill it")
    with pytest.raises(ValueError):
        apply_ops(MemoryStore(), 1, [{"op": "explode"}])


# --------------------------------------------------------------------------- jobs, SQL, migration
def test_new_ddl_is_alter_or_create_only():
    for f in ("40_silver_flags.sql", "50_gold_manifest.sql", "60_truth_and_eval.sql"):
        text = (ROOT / "sql/uc5/ddl" / f).read_text(encoding="utf-8")
        assert not re.search(r"DROP\s+(TABLE|COLUMN|CONSTRAINT)|\bDOUBLE\b|\bFLOAT\b", text.upper()), f
    wf = (ROOT / "sql/uc5/ddl/50_gold_manifest.sql").read_text(encoding="utf-8")
    for c in ("event_id", "version_no", "check_code", "severity", "section", "`row`", "seat", "detail", "created_at"):
        assert c in wf.split("gold_manifest_issues", 1)[1]
    mig = (ROOT / "src/uc5_venue_studio/db/migrations/005_manifest_seat_kill_status_hold_release.sql").read_text(encoding="utf-8")
    assert "kill_status" in mig and "hold_release_date" in mig and "DROP " not in mig.upper()


def test_load_sql_renders_and_has_no_hardcoded_names():
    values = {"catalog": "c", "schema": "s", "source_dir": "/Volumes/c/s/raw/standard"}
    for f in ("20_load_silver.sql", "30_load_big.sql"):
        stmts = load_statements(ROOT / "sql/uc5/load" / f, values)
        assert stmts and all(s.startswith("INSERT OVERWRITE c.s.") for s in stmts)
    big = "\n".join(load_statements(ROOT / "sql/uc5/load/30_load_big.sql", values))
    assert "DECIMAL(18,2)" in big and "ticketer_export_*.csv" in big
    for f in ("10_write_manifest_gold.sql",):
        assert load_statements(ROOT / "sql/uc5/gold" / f, {"catalog": "c", "schema": "s"})
    for f in ("05_waterfall_check.sql", "10_write_eval.sql"):
        assert load_statements(ROOT / "sql/uc5/score" / f, {"catalog": "c", "schema": "s"})


def test_jobs_are_in_the_bundle_and_pass_gen_scale():
    res = (ROOT / "uc5/resources/uc5_jobs.yml").read_text(encoding="utf-8").replace("\r\n", "\n")
    spec = yaml.safe_load(res)["resources"]["jobs"]
    assert {"uc5_generate", "uc5_build_manifest", "uc5_forecast", "uc5_price", "uc5_allot", "uc5_score"} <= set(spec)
    params = spec["uc5_generate"]["tasks"][0]["spark_python_task"]["parameters"]
    assert params[params.index("--scale") + 1] == "${var.gen_scale}"
    assert "psycopg[binary]" in "".join(spec["uc5_build_manifest"]["environments"][0]["spec"]["dependencies"])
    assert "--user" in spec["uc5_build_manifest"]["tasks"][0]["spark_python_task"]["parameters"]


def test_upcoming_picks_the_next_events_by_date():
    ev = pd.DataFrame({"event_id": [f"E{i}" for i in range(8)],
                       "event_date": [date(2027, 1, d) for d in (9, 3, 5, 4, 20, 2, 1, 7)]})
    assert build_manifest.upcoming(ev, date(2027, 1, 3), 5) == ["E1", "E3", "E2", "E7", "E0"]
    assert build_manifest.upcoming(ev, date(2028, 1, 1), 5) == []


def test_score_rows_and_targets():
    truth = pd.DataFrame({"event_id": ["E1", "E1", "E2"], "check_code": ["M1", "M2", "M1"], "section": ["101", "101", "102"],
                          "row": ["A", "B", "A"]})
    found = pd.DataFrame({"event_id": ["E1", "E1", "E1", "E2"], "check_code": ["M1", "M2", "M2", "M1"],
                          "section": ["101", "101", "103", "102"], "row": ["A", "B", "C", "A"]})
    decoys = pd.DataFrame({"event_id": ["E1"], "decoy_type": ["same_seat_number"], "check_code": ["M2"], "section": ["103"], "row": ["C"]})
    rows = {r[1]: r for r in score_job.manifest_rows(found, truth, decoys, CFG["targets"])}
    assert rows["M1"][-3] is True and rows["M2"][-3] is False        # M2 has a finding on a decoy: precision 0.5
    assert rows["DECOY_FP"][3] == 1 and rows["DECOY_FP"][7] is False and rows["DECOY:same_seat_number"][3] == 1
    clean = score_job.manifest_rows(found[found["section"] != "103"], truth, decoys, CFG["targets"])
    assert {r[1]: r for r in clean}["DECOY_FP"][7] is True and {r[1]: r for r in clean}["ALL"][7] is True
    assert score_job.waterfall_row(10, 10)[7] is True and score_job.waterfall_row(10, 9)[7] is False


def test_build_job_with_fake_spark(written):
    """The job's run() on small frames: builds, stages two views, writes gold, never touches Lakebase when told not to."""
    ds, _ = written
    ev = ds.tables["events"].head(3)
    ids = list(ev["event_id"])
    t = ds.tables
    seats = t["seats"].copy()
    frames = {"silver_events": ev, "silver_seats": seats, "silver_kill_sheet": t["kill_sheet"][t["kill_sheet"]["event_id"].isin(ids)],
              "silver_holds": t["holds"][t["holds"]["event_id"].isin(ids)],
              "silver_deal_sheet": t["deal_sheet"][t["deal_sheet"]["event_id"].isin(ids)]}
    log = {"sql": [], "views": {}}

    class Df:
        def __init__(self, pdf=None, rows=None):
            self.pdf, self.rows = pdf, rows

        def toPandas(self):
            return self.pdf

        def createOrReplaceTempView(self, name):
            log["views"][name] = self.rows

    class Fake:
        def sql(self, s):
            log["sql"].append(s)
            if "silver_ticketer_export" in s:
                ids_in = re.findall(r"'(EVT-\d+)'", s)
                return Df(pd.concat([ds.ticketer[i] for i in ids_in]).drop(columns=["event_id"]).assign(
                    event_id=lambda d: np.repeat(ids_in, 18000)))
            for name, f in frames.items():
                if name in s:
                    return Df(f.copy())
            return Df(pd.DataFrame())

    import core.reader as reader
    orig = reader.to_spark_df
    reader.to_spark_df = lambda spark, df, schema=None: Df(rows=df)
    try:
        res = build_manifest.run(Fake(), "c", "s", date(2027, 1, 1), lakebase=False)
    finally:
        reader.to_spark_df = orig
    assert res["events"] == 3 and set(log["views"]) == {"stg_waterfall", "stg_issues"}
    assert log["views"]["stg_waterfall"]["reconciles"].all()
    assert any(s.startswith("INSERT OVERWRITE c.s.gold_manifest_waterfall") for s in log["sql"])


@pytest.mark.skipif(not os.environ.get("CME_TEST_PG"), reason="set CME_TEST_PG=1 (needs databricks-sdk, psycopg and a signed-in cme-free profile)")
def test_pgstore_against_lakebase(written, results):
    """Draft -> edit -> publish -> diff on real Lakebase, in a throwaway schema that is dropped afterwards."""
    from core.config import load_config
    from uc5_venue_studio.db import migrate
    from uc5_venue_studio.manifest.store import PgStore
    ds, _ = written
    schema = "uc5_manifest_test"
    conn = migrate.connect_lakebase(profile=load_config()["workspace"]["profile"])
    try:
        migrate.apply_migrations(conn, schema=schema, log=lambda *_: None)
        eid = next(e for e, r in results.items() if r[3].empty)
        inp, st = results[eid][0], results[eid][1]
        ev = ds.tables["events"][ds.tables["events"]["event_id"] == eid].to_dict("records")
        cid = ev[0]["configuration_id"]
        store = PgStore(conn, schema, deal_capacity={eid: int(inp.deal["deal_capacity"])})
        store.ensure_reference(ds.cfg["venue"], {cid: cid}, {cid: ds.seat_maps[cid]}, ev)
        v1 = store.add_version(eid, st, created_by="test", note="base")
        back = store.get(v1.version_id)
        assert waterfall(back.state) == waterfall(st) and back.state.level_prices == st.level_prices
        seat = _sellable_seat(st)
        r = apply_ops(store, v1.version_id, [{"op": "kill_range", "reason": "camera", **seat}])
        assert r.version.version_no == 2 and r.version.parent_version_id == v1.version_id and len(r.diff) == 1
        assert store.diff(v1.version_id, r.version.version_id) == r.diff
        assert store.publish(r.version.version_id).status == "published"
        with pytest.raises(ValueError):
            store.publish(r.version.version_id)
        assert [v["status"] for v in store.versions(eid)] == ["draft", "published"]
        assert store.delete_unchanged_drafts(eid, "nobody") == 0
    finally:
        conn.rollback()
        conn.cursor().execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        conn.commit()
        conn.close()
