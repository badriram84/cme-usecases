"""U5-3.2 tests: event context as a real input, no look-ahead, scoring scope and size bands, step_cap eligibility, invented
jurisdictions, no email in the repo, ai_forecast on demand, allotment mix."""
import copy
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))

from test_uc5_u53 import pace, season  # noqa: E402,F401  (module-scoped fixtures: a small hard-mode season)
from uc5_helpers import pace_from_dataset, section_inputs  # noqa: E402
from uc5_venue_studio.allotment import engine as allot  # noqa: E402
from uc5_venue_studio.configs import load_guardrails, load_jurisdictions  # noqa: E402
from uc5_venue_studio.forecast import comparables as cmp_mod  # noqa: E402
from uc5_venue_studio.gen.writer import SMALL_TABLES, STANDARD_ONLY, folders, ingest_table  # noqa: E402
from uc5_venue_studio.jobs import score as score_job  # noqa: E402
from uc5_venue_studio.pricing import engine as price  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
G = load_guardrails()
PLANTED_COLUMNS = {"planted", "magnitude_pct", "demand_adj", "gap", "shock", "guardrail", "kind", "truth", "scenario", "decoy_type"}


# --------------------------------------------------------------------------- 1. event context is a real input
def test_event_context_is_a_source_file_with_no_planted_gap_columns(season):
    ds, out, _ = season
    std, _, truth = folders(out)
    assert (std / "event_context.csv").exists() and not (truth / "event_context.csv").exists()
    assert "event_context" in STANDARD_ONLY and "event_context" not in SMALL_TABLES
    cols = set(pd.read_csv(std / "event_context.csv").columns)
    assert cols == {"event_id", "dow", "month", "team_form", "competing", "weather", "artist_tier"}
    assert not cols & PLANTED_COLUMNS
    clean, rejects = ingest_table(out, "standard", "event_context")        # through the intake template, like every other source
    assert len(rejects) == 0 and len(clean) == len(ds.tables["events"]) == ds.stats["rows"]["event_context"]
    assert set(clean.columns) == cols
    assert not set(truth.glob("*.csv")) & {truth / "event_context.csv"}


def test_pricing_and_forecast_code_never_reads_truth():
    files = [ROOT / "src/uc5_venue_studio/pricing/engine.py", ROOT / "src/uc5_venue_studio/jobs/price.py",
             ROOT / "src/uc5_venue_studio/jobs/allot.py", ROOT / "src/uc5_venue_studio/allotment/engine.py",
             ROOT / "src/uc5_venue_studio/jobs/forecast.py", ROOT / "src/uc5_venue_studio/forecast/comparables.py",
             ROOT / "src/uc5_venue_studio/forecast/ai.py"]
    files += list((ROOT / "sql/uc5/pricing").glob("*.sql")) + list((ROOT / "sql/uc5/forecast").glob("*.sql"))
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"truth_\w+|truth/|/truth|pricing_planted|guardrail_planted|decoys|\.pricing_truth|\.guardrails", text),             f"{f.name} reads the truth"


def test_context_features_and_the_context_prior_barely_moves_a_well_measured_event(season, pace):
    ds = season[0]
    ctx = ds.context
    cat = ds.tables["events"].set_index("event_id")["category"]
    f = price.context_features(ctx, cat)
    assert len(f) == len(ctx) and f["competing"].isin([0.0, 1.0]).all() and f.notna().all().all()
    assert f.loc[ctx.loc[ctx["artist_tier"] == "A", "event_id"], "tier_A"].eq(1.0).all()
    sec = section_inputs(ds, pace, 14)
    cfg = copy.deepcopy(price.load_pricing_config())
    cfg["model"]["min_pool_events"] = 5
    resid, per_event = price.pace_residuals(sec, cfg, 14, ctx)
    assert len(resid) == len(sec) and np.isfinite(resid).all()
    later = per_event.dropna(subset=["context_prior"])
    # dozens of sections pin an event's level down, so the context prior has little say (full season: median weight 0.99, min 0.88;
    # this small season has only a few dozen earlier events to learn the prior from)
    assert len(later) > 5 and (later["own_weight"] > 0.5).all() and later["own_weight"].mean() > 0.8
    with_ctx = price.section_signals(sec, cfg, G, 3, days_out=14, context=ctx)
    assert {"score", "direction"} <= set(with_ctx.columns) and len(with_ctx) == len(sec)


# --------------------------------------------------------------------------- 2. no look-ahead
def test_lookahead_check_flags_a_row_dated_after_the_decision_day():
    sec = pd.DataFrame({"event_id": ["E1", "E1"], "section": ["101", "102"], "event_date": [date(2027, 6, 30)] * 2,
                        "last_resale_date": [date(2027, 6, 16), date(2027, 6, 17)]})
    assert len(price.lookahead_violations(sec, 14)) == 1                # decision day is 16 June; 17 June is later
    with pytest.raises(ValueError):
        price.assert_no_lookahead(sec, 14)
    price.assert_no_lookahead(sec.iloc[:1], 14)


def _decided_by(ds, eid, d):
    ev = ds.tables["events"].assign(dt=lambda x: pd.to_datetime(x["event_date"]))
    cut = ev.loc[ev["event_id"] == eid, "dt"].iloc[0]
    return set(ev.loc[ev["dt"] <= cut, "event_id"])


def test_signals_for_an_event_do_not_change_when_later_events_are_removed(season, pace):
    ds = season[0]
    d = 14
    sec = section_inputs(ds, pace, d)
    cfg = copy.deepcopy(price.load_pricing_config())
    cfg["model"]["min_pool_events"] = 5
    ev = ds.tables["events"].assign(dt=lambda x: pd.to_datetime(x["event_date"])).sort_values("dt")
    target = ev["event_id"].iloc[len(ev) * 2 // 3]
    keep = _decided_by(ds, target, d)
    assert len(keep) < len(ev)
    full = price.section_signals(sec, cfg, G, 3, days_out=d, context=ds.context)
    early = price.section_signals(sec[sec["event_id"].isin(keep)], cfg, G, 3, days_out=d, context=ds.context)
    a = full[full["event_id"] == target].sort_values("section").reset_index(drop=True)
    b = early[early["event_id"] == target].sort_values("section").reset_index(drop=True)
    pd.testing.assert_frame_equal(a[["section", "score", "direction", "change_pct"]], b[["section", "score", "direction", "change_pct"]])


def test_inputs_for_an_event_ignore_sales_and_resale_after_the_decision_day(season):
    ds = season[0]
    d = 14
    eid = ds.tables["events"]["event_id"].iloc[5]
    ev_date = pd.Timestamp(ds.tables["events"].set_index("event_id").loc[eid, "event_date"])
    cut = ev_date - pd.Timedelta(days=d)
    t = ds.ticketer[eid].copy()
    later = pd.to_datetime(t["sold_at"]).dt.normalize() > cut
    assert later.any()
    t2 = t.copy()
    t2.loc[later, ["status", "sold_at", "sold_price", "channel"]] = ["available", None, np.nan, None]      # the later sales never happened
    rs = ds.tables["resale_snapshots"]
    rs2 = rs[~((rs["event_id"] == eid) & (pd.to_datetime(rs["snapshot_at"]).dt.normalize() > cut))]
    assert len(rs2) < len(rs)
    ds2 = SimpleNamespace(ticketer={**ds.ticketer, eid: t2}, tables={**ds.tables, "resale_snapshots": rs2})
    one = lambda x: x.ticketer.keys() and {eid: x.ticketer[eid]}  # noqa: E731
    a = section_inputs(SimpleNamespace(ticketer=one(ds), tables=ds.tables), pace_from_dataset(SimpleNamespace(ticketer=one(ds), tables=ds.tables)), d)
    b = section_inputs(SimpleNamespace(ticketer=one(ds2), tables=ds2.tables), pace_from_dataset(SimpleNamespace(ticketer=one(ds2), tables=ds2.tables)), d)
    cols = ["section", "seats", "sold", "avg_face", "resale_ratio"]
    pd.testing.assert_frame_equal(a[a["event_id"] == eid].sort_values("section")[cols].reset_index(drop=True),
                                  b[b["event_id"] == eid].sort_values("section")[cols].reset_index(drop=True))
    assert price.lookahead_violations(a.assign(last_resale_date=cut + pd.Timedelta(days=3)), d).shape[0] == len(a)


def test_forecast_for_an_event_does_not_change_when_later_events_are_removed(season, pace):
    ds = season[0]
    d = 14
    fcfg = cmp_mod.load_forecast_config()
    events = ds.tables["events"]
    ev = events.assign(dt=pd.to_datetime(events["event_date"])).sort_values("dt")
    target = ev["event_id"].iloc[len(ev) * 2 // 3]
    keep = _decided_by(ds, target, d)
    at_d = pace[pace["days_out"] == d]
    full = cmp_mod.forecast_cells(at_d, cmp_mod.Comparables(pace, events, fcfg), d)
    p2, e2 = pace[pace["event_id"].isin(keep)], events[events["event_id"].isin(keep)]
    early = cmp_mod.forecast_cells(at_d[at_d["event_id"].isin(keep)], cmp_mod.Comparables(p2, e2, fcfg), d)
    k = ["section", "price_level"]
    a = full[full["event_id"] == target].sort_values(k)[k + ["forecast_p50", "forecast_p80"]].reset_index(drop=True)
    b = early[early["event_id"] == target].sort_values(k)[k + ["forecast_p50", "forecast_p80"]].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)


# --------------------------------------------------------------------------- 3. scoring scope, size bands, $-weighted recall
def _signals(rows):
    return pd.DataFrame(rows, columns=["event_id", "section", "direction"])


def test_guardrail_scope_keeps_scenario_sections_and_levels_out_of_the_pricing_suite():
    gt = pd.DataFrame({"event_id": ["E1", "E2", "E3", "E4"], "guardrail": ["step_cap", "deal_floor", "ada_parity", "jurisdiction_cap"],
                       "section": ["101", "102", "", "104"], "price_level": [None, 5.0, 4.0, None]})
    cells = pd.DataFrame({"event_id": ["E3", "E3", "E3", "E1"], "section": ["201", "202", "203", "101"], "price_level": [3, 4, 1, 1]})
    scope = score_job.guardrail_scope(gt, cells)
    assert scope == {("E2", "102"), ("E4", "104"), ("E3", "201"), ("E3", "202")}      # levels 3 and 4 of E3, not level 1; step_cap (E1) is scored in the pricing suite
    truth = pd.DataFrame({"event_id": ["E1", "E5", "E5"], "section": ["101", "110", "111"], "planted": ["under", "under", "over"],
                          "magnitude_pct": [80.0, 30.0, 12.0]})
    sig = _signals([("E1", "101", "increase"), ("E5", "110", "increase"), ("E5", "111", "increase"), ("E5", "112", "decrease")])
    rows = {r[1]: r for r in score_job.pricing_rows(sig, truth, {"recall": 0.7, "precision": 0.7}, excluded=scope)}
    assert rows["ALL"][2] == 3 and rows["ALL"][3] == 4 and rows["ALL"][4] == 2          # E1 (step_cap) is in the pricing suite
    assert rows["SCOPE_EXCLUDED"][2] == 0 and rows["SCOPE_EXCLUDED"][3] == 0
    assert rows["GAP_GE25"][2] == 2 and rows["GAP_GE25"][5] == 1.0 and rows["GAP_LT15"][2] == 1 and rows["GAP_LT15"][5] == 0.0
    assert rows["GAP_15_25"][2] == 0 and rows["GAP_15_25"][5] is None


def test_dollar_weighted_recall_weights_a_miss_by_its_stake():
    truth = pd.DataFrame({"event_id": ["E1", "E1"], "section": ["101", "102"], "planted": ["under", "under"], "magnitude_pct": [30.0, 10.0]})
    stakes = pd.DataFrame({"event_id": ["E1", "E1"], "section": ["101", "102"], "avg_face": [100.0, 100.0], "unsold": [100, 50]})
    sig = _signals([("E1", "101", "increase")])
    rows = {r[1]: r for r in score_job.pricing_rows(sig, truth, {"recall": 0.7, "precision": 0.7}, stakes=stakes)}
    # value 0.30 x 100 x 100 = 3000 caught, 0.10 x 100 x 50 = 500 missed
    assert rows["RECALL_USD"][8] == pytest.approx(3000 / 3500) and rows["ALL"][5] == 0.5


# --------------------------------------------------------------------------- 4. step_cap only where seats are left unsold
def test_step_cap_is_planted_only_on_sections_with_seats_left_unsold(season):
    ds = season[0]
    g = ds.guardrails[ds.guardrails["guardrail"] == "step_cap"]
    gc = yaml.safe_load((ROOT / "config/uc5/gen.yaml").read_text(encoding="utf-8"))["guardrail_scenarios"]["step_cap"]
    assert gc["eligibility"]["min_unsold_seats"] > 0
    seats = ds.tables["seats"][["seat_id", "section"]].drop_duplicates("seat_id")
    for r in g.itertuples():
        t = ds.ticketer[r.event_id].merge(seats, on="seat_id")
        sold_out = t[(t["section"] == r.section) & t["status"].isin(["available"]) & ~t["is_accessible"] & ~t["is_companion"]]
        assert len(sold_out) >= 0.3 * gc["eligibility"]["min_unsold_seats"], (r.event_id, r.section, len(sold_out))
    assert g["event_id"].nunique() <= gc["sections"] * 20 and (g.groupby("event_id").size() <= gc["sections"]).all()


# --------------------------------------------------------------------------- 5. invented jurisdictions only
def test_jurisdictions_are_invented_codes_and_no_real_places_appear():
    rows = load_jurisdictions()
    assert {r["state"] for r in rows} == {f"JUR-{c}" for c in "ABCDEF"}
    caps = {r["state"]: r["resale_markup_cap_pct"] for r in rows}
    assert caps["JUR-A"] == 5 and caps["JUR-B"] == 20
    gen = yaml.safe_load((ROOT / "config/uc5/gen.yaml").read_text(encoding="utf-8"))
    assert gen["venue"]["state"] == "JUR-B" and gen["guardrail_scenarios"]["jurisdiction_cap"]["state"] == "JUR-A"
    names = r"New Hampshire|North Carolina|Maine|Vermont|Texas|Florida|California|New York"
    codes = r"\b(NH|NC|ME|VT|TX|FL)\b"
    for folder in ("config/uc5", "src/uc5_venue_studio", "sql/uc5", "tests", "uc5/resources", "uc5/databricks.yml"):
        base = ROOT / folder
        for f in ([base] if base.is_file() else base.rglob("*")):
            if f.is_file() and f.suffix in (".py", ".yaml", ".yml", ".sql", ".md") and f.name != Path(__file__).name:
                text = f.read_text(encoding="utf-8", errors="ignore")
                assert not re.search(names, text) and not re.search(codes, text), f


# --------------------------------------------------------------------------- 6. no email in the repo, ai_forecast on demand, allotment mix
def _repo_files(*folders):
    try:
        out = subprocess.run(["git", "ls-files", *folders], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
        files = [ROOT / p for p in out]
        if files:
            return files
    except Exception:
        pass
    return [f for d in folders for f in (ROOT / d).rglob("*") if f.is_file() and ".databricks" not in f.parts and "__pycache__" not in f.parts]


def test_no_at_sign_in_config_uc5_or_resources():
    files = [f for f in _repo_files("config", "uc5") if f.suffix in (".yaml", ".yml", ".json", ".md", ".txt", ".sql", ".py")]
    assert files
    for f in files:
        assert "@" not in f.read_text(encoding="utf-8", errors="ignore"), f"{f.relative_to(ROOT)} has an @"
    assert "@" not in (ROOT / "config/dev.yaml").read_text(encoding="utf-8")


def test_mlflow_experiment_path_is_built_from_the_current_user_at_runtime():
    from uc5_venue_studio.jobs import forecast as fj
    cfg = cmp_mod.load_forecast_config()
    assert "/" not in cfg["mlflow"]["experiment"] and "@" not in cfg["mlflow"]["experiment"]
    text = Path(fj.__file__).read_text(encoding="utf-8")
    assert "current_user.me().user_name" in text and "/Users/{" in text


def test_ai_forecast_runs_only_on_request_and_the_job_parameter_defaults_to_false():
    from uc5_venue_studio.jobs.forecast import choose_method
    cfg = cmp_mod.load_forecast_config()
    days = cfg["backtest_days_out"]
    method, why = choose_method(cfg, None, {d: {"mape": 0.02} for d in days}, ai_requested=False)
    assert method == "comparables_pace_curve" and "run_ai_forecast=false" in why
    spec = yaml.safe_load((ROOT / "uc5/resources/uc5_jobs.yml").read_text(encoding="utf-8").replace("\r\n", "\n"))["resources"]["jobs"]["uc5_forecast"]
    assert {p["name"]: p["default"] for p in spec["parameters"]}["run_ai_forecast"] == "${var.run_ai_forecast}"
    args = spec["tasks"][0]["spark_python_task"]["parameters"]
    assert args[args.index("--run-ai-forecast") + 1] == "{{job.parameters.run_ai_forecast}}"
    bundle = yaml.safe_load((ROOT / "uc5/databricks.yml").read_text(encoding="utf-8").replace("\r\n", "\n"))["variables"]
    assert bundle["run_ai_forecast"]["default"] == "false"
    src = (ROOT / "src/uc5_venue_studio/jobs/forecast.py").read_text(encoding="utf-8")
    assert 'default="false"' in src and "if run_ai_forecast and" in src


def test_allotment_mix_keeps_scheduled_releases_apart_from_decisions():
    cols = allot.BOARD_COLS
    rows = [dict.fromkeys(cols) | {"action": a, "qty": q, "by_date": d} for a, q, d in
            [("hold", 0, None), ("hold", 0, None), ("rescale", 40, None), ("allot_partner", 30, date(2027, 6, 1)),
             ("release_holds", 12, date(2027, 5, 20)), ("release_holds", 8, date(2027, 6, 2))]]
    m = allot.mix(pd.DataFrame(rows, columns=cols))
    assert m["decisions"] == {"rescale": 1, "allot_partner": 1, "hold": 2}
    assert m["scheduled_releases"] == {"sections": 2, "seats": 20, "first": date(2027, 5, 20), "last": date(2027, 6, 2)}
    assert "release_holds" not in m["decisions"]


def test_new_sql_and_ddl_render_and_never_drop():
    vals = {"catalog": "c", "schema": "s", "source_dir": "/v", "days_out": 14, "w_view": 0.6, "w_dist": 0.4}
    from core.sqlrun import load_statements
    for f in ("load/20_load_silver.sql", "load/40_sellthrough_report.sql", "pricing/10_section_inputs.sql", "ddl/90_event_context.sql", "ddl/91_jurisdiction_codes.sql"):
        stmts = load_statements(ROOT / "sql" / "uc5" / f, vals)
        assert stmts and not any("${" in s for s in stmts), f
    ddl = (ROOT / "sql/uc5/ddl/90_event_context.sql").read_text(encoding="utf-8").upper()
    assert "DROP " not in ddl and "CREATE TABLE IF NOT EXISTS ${CATALOG}.${SCHEMA}.SILVER_EVENT_CONTEXT" in ddl
    assert "DECIMAL(9,6)" in ddl and "DOUBLE" not in ddl
    assert "DROP " not in (ROOT / "sql/uc5/ddl/91_jurisdiction_codes.sql").read_text(encoding="utf-8").upper()


def test_signals_survive_sections_with_no_face_price_or_no_seats():
    rng = np.random.default_rng(3)
    n = 30
    val = np.linspace(0.2, 0.9, n)
    rows = []
    for k in range(14):                      # enough earlier events for the shared fit to be used
        sold = (400 / (1 + np.exp(-(0.4 + 2.0 * (val - 0.5) + rng.normal(0, 0.15, n))))).astype(int)
        rows.append(pd.DataFrame({"event_id": f"E{k:02d}", "section": [str(100 + i) for i in range(n)], "category": "concert",
                                  "event_date": pd.Timestamp("2027-03-01") + pd.Timedelta(days=k), "seats": 400, "sold": sold,
                                  "seat_value": val, "resale_ratio": 1.0, "avg_face": 80.0, "markup_cap_pct": 20.0}))
    sec = pd.concat(rows, ignore_index=True)
    sec.loc[3, "avg_face"] = np.nan                                  # a section whose seats carry no price
    sec.loc[5, ["seats", "sold", "avg_face"]] = [0, 0, np.nan]       # a section with nothing to sell
    sec.loc[sec["event_id"] == "E13", ["avg_face", "seat_value"]] = np.nan      # a whole event without prices
    ctx = pd.DataFrame({"event_id": sorted(sec["event_id"].unique()), "dow": "sat", "month": 3, "team_form": np.nan,
                        "competing": False, "weather": False, "artist_tier": "B"})
    out = price.section_signals(sec, price.load_pricing_config(), G, 3, days_out=14, context=ctx)
    assert len(out) == len(sec) and np.isfinite(out["score"]).all()
    assert out.loc[[3, 5], "direction"].eq("none").all()
