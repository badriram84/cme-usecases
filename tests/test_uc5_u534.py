"""U5-3.4 tests: guardrail modules (fixture breach + integrity), variant registry, simulator, module boundaries and size."""
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))

from uc5_venue_studio.pricing import engine, variants  # noqa: E402
from uc5_venue_studio.pricing.guardrails import GUARDRAILS, ada_parity, deal_floor, jurisdiction_cap, step_cap  # noqa: E402
from uc5_venue_studio.pricing.variants import eb_posterior  # noqa: E402
from uc5_venue_studio.scoring import simulator as sim  # noqa: E402
from uc5_venue_studio.scoring.guardrail_suite import guardrail_rows  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
T = yaml.safe_load((ROOT / "config/uc5/pricing_targets.yaml").read_text(encoding="utf-8"))
STEP = 10.0


# --------------------------------------------------------------------------- guardrails: fixture breach + integrity, one per module
def _rec(price, floor=50.0, mx=np.nan, level=1, event="E1"):
    return pd.DataFrame({"event_id": event, "price_level": level, "recommended_face": np.atleast_1d(price), "floor": floor, "max_price": mx})


def test_step_cap_fixture_and_integrity():
    for i in range(9):
        cur = 50.0 + 10 * i
        new, codes = step_cap.clamp_step(cur, cur * 1.25, STEP)
        assert new == pytest.approx(cur * 1.10) and codes == ["GUARDRAIL_CAPPED"]
    good = pd.DataFrame({"raw_change_pct": [25.0] * 9, "change_pct": [10.0] * 9, "reason_codes": ["GUARDRAIL_CAPPED"] * 9})
    assert step_cap.integrity(good, None, STEP)["ok"] == 9
    assert step_cap.integrity(good.assign(change_pct=[10.0] * 8 + [25.0]), None, STEP)["ok"] == 8      # a breach is seen


def test_jurisdiction_cap_fixture_and_integrity():
    change, hit = jurisdiction_cap.apply_markup_cap([25.0, 3.0, -20.0], [5.0, 5.0, 5.0])
    assert list(change) == [5.0, 3.0, -20.0] and list(hit) == [True, False, False]
    assert jurisdiction_cap.max_price(100.0, None, 5.0) == (pytest.approx(105.0), "JURISDICTION_CAP")
    r = jurisdiction_cap.integrity(None, _rec([104.0, 106.0], mx=105.0), STEP)
    assert (r["n"], r["ok"]) == (2, 1)
    assert jurisdiction_cap.integrity(None, _rec([104.0, 105.0], mx=105.0), STEP)["ok"] == 2


def test_deal_floor_fixture_and_integrity():
    assert deal_floor.apply_floor(80.0, 90.0, 95.0) == (95.0, 95.0, True)          # the cut would go under the deal minimum
    assert deal_floor.apply_floor(100.0, 90.0, 95.0) == (100.0, 95.0, False)
    assert deal_floor.integrity(None, _rec([95.0, 94.0], floor=95.0), STEP)["ok"] == 1


def test_ada_parity_fixture_and_integrity():
    prices, lowered = ada_parity.enforce_parity({1: 100.0, 2: 90.0, 3: 95.0})   # level 3 (cheapest) above level 2
    assert prices == {1: 100.0, 2: 90.0, 3: 90.0} and lowered == {3}
    bad = pd.concat([_rec(100.0, level=1), _rec(90.0, level=2), _rec(95.0, level=3)])
    r = ada_parity.integrity(None, bad, STEP)
    assert (r["n"], r["ok"]) == (1, 0)
    assert ada_parity.integrity(None, bad.assign(recommended_face=[100.0, 90.0, 90.0]), STEP)["ok"] == 1


def test_every_guardrail_is_registered_and_has_a_fixture_test_here():
    on_disk = {p.stem for p in (ROOT / "src/uc5_venue_studio/pricing/guardrails").glob("*.py") if p.stem != "__init__"}
    assert on_disk == {m.NAME for m in GUARDRAILS} == {"step_cap", "jurisdiction_cap", "deal_floor", "ada_parity"}
    here = Path(__file__).read_text(encoding="utf-8")
    for m in GUARDRAILS:
        assert f"def test_{m.NAME}_fixture_and_integrity" in here and callable(m.integrity)


def test_guardrail_suite_has_one_integrity_row_per_registered_guardrail():
    sig = pd.DataFrame({"raw_change_pct": [25.0], "change_pct": [10.0], "reason_codes": ["GUARDRAIL_CAPPED"]})
    rec = pd.concat([_rec(95.0, floor=90.0, mx=100.0, level=1), _rec(90.0, floor=85.0, mx=100.0, level=2)])
    truth = pd.DataFrame({"event_id": ["E1"], "guardrail": ["step_cap"], "section": ["S1"], "price_level": [None]})
    rows = {r[1]: r for r in guardrail_rows(sig, rec, truth, STEP)}
    assert set(rows) == {m.NAME for m in GUARDRAILS} and all(r[7] for r in rows.values())
    assert guardrail_rows(sig.assign(change_pct=25.0), rec, truth, STEP)[0][7] is False


# --------------------------------------------------------------------------- variants
def test_registry_selects_variants_and_a_fourth_needs_no_engine_edit(monkeypatch):
    assert set(variants.VARIANTS) == {"per_event", "pooled", "eb_posterior"}
    assert engine.load_pricing_config()["variant"] in variants.VARIANTS
    fake = type("V", (), {"NAME": "fourth", "residuals": staticmethod(lambda *a: None),
                          "decide": staticmethod(lambda sig, cfg: sig.assign(direction="none"))})
    monkeypatch.setitem(variants.VARIANTS, "fourth", fake)
    assert variants.get("fourth") is fake
    with pytest.raises(KeyError):
        variants.get("nope")


def test_eb_posterior_flags_the_planted_tail_of_a_mixture():
    rng = np.random.default_rng(1)
    z = np.concatenate([rng.normal(0, 1, 930), rng.choice([-1, 1], 70) * rng.normal(3.5, 0.6, 70)])
    post, fit = eb_posterior.fit_posterior(z)
    assert 0.03 < fit["pi"] < 0.12 and post[np.abs(z) > 4].min() > 0.5 and post[np.abs(z) < 1].max() < 0.2
    assert 40 <= (post >= 0.5).sum() <= 95


# --------------------------------------------------------------------------- simulator and module boundaries
def _frame(engine_mult, oracle_mult):
    f = pd.DataFrame({"event_id": ["E1", "E1", "E2"], "section": ["a", "b", "a"], "avg_face": 100.0, "seats": 200, "sold": 100,
                      "final_sold": [190, 120, 110], "markup_cap_pct": np.nan, "deal_min_price": np.nan, "deal_max_price": np.nan})
    return f.assign(engine_price=100.0 * np.array(engine_mult), true_value_price=100.0 * np.array(oracle_mult))


def test_simulator_capture_is_zero_for_current_prices_and_one_for_oracle_prices():
    m0 = sim.metrics(sim.simulate(_frame([1, 1, 1], [1.08, 0.95, 1.0]), STEP, 4.0))
    assert m0["uplift_capture"] == pytest.approx(0.0, abs=1e-9) and m0["events_losing"] == 0.0 and m0["oracle"] > m0["current"]
    m1 = sim.metrics(sim.simulate(_frame([1.08, 0.95, 1.0], [1.08, 0.95, 1.0]), STEP, 4.0))
    assert m1["uplift_capture"] == pytest.approx(1.0)
    # a rise on the section that was selling slowly loses revenue against current
    bad = sim.metrics(sim.simulate(_frame([1.0, 1.0, 1.1], [1.08, 1.0, 1.0]), STEP, 4.0))
    assert bad["events_losing"] == 0.5


def test_clip_price_applies_step_cap_markup_cap_and_deal_limits():
    out = sim.clip_price([100, 100, 100, 100], [150, 150, 150, 50], 10, [np.nan, 5, np.nan, np.nan], [np.nan] * 4, [np.nan, np.nan, 104, np.nan])
    assert list(np.round(out, 2)) == [110.0, 105.0, 104.0, 90.0]


def test_demo_ready_gate_is_set_in_config_and_reports_met_or_missed():
    assert (T["uplift_capture_min"], T["revenue_vs_current_min"], T["events_losing_max"]) == (0.40, 0.0, 0.15)
    rows = {r[1]: r for r in sim.simulator_rows(sim.simulate(_frame([1.08, 0.95, 1.0], [1.08, 0.95, 1.0]), STEP, 4.0), T)}
    assert rows["DEMO_READY"][7] is True
    rows = {r[1]: r for r in sim.simulator_rows(sim.simulate(_frame([1, 1, 1], [1.08, 0.95, 1.0]), STEP, 4.0), T)}
    assert rows["DEMO_READY"][7] is False


def test_engine_never_imports_the_simulator_scorer_or_truth():
    for f in (ROOT / "src/uc5_venue_studio/pricing").rglob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert "scoring" not in text and "simulator" not in text and "pricing_oracle" not in text and "truth_" not in text, f.name


def test_modularity_rule_is_in_claude_md_and_new_modules_stay_small():
    assert "## Modularity" in (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    big = {str(f.relative_to(ROOT)): n for f in (ROOT / "src").rglob("*.py")
           if (n := len(f.read_text(encoding="utf-8").splitlines())) > 400}
    if big:
        warnings.warn(f"modules over 400 lines: {big}")
    new = [p for d in ("pricing/guardrails", "pricing/variants", "scoring") for p in (ROOT / "src/uc5_venue_studio" / d).glob("*.py")]
    assert all(len(p.read_text(encoding="utf-8").splitlines()) <= 400 for p in new)
