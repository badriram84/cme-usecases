"""UC1 hard mode: generator switch, edge bands, noise self-check, scoring suites, and the repo hygiene guards."""
import re
from pathlib import Path

import pandas as pd
import pytest

from uc1_ad_revenue import scoring
from uc1_ad_revenue.gen.model import build_dataset, load_gen_config

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def clean():
    return build_dataset(load_gen_config(small=True))


@pytest.fixture(scope="module")
def hard():
    return build_dataset(load_gen_config(small=True, hard_mode=True))


def test_default_is_clean_and_has_no_noise_truth(clean):
    assert load_gen_config()["hard_mode"] is False
    tf = clean.truth.to_frame()
    assert set(tf["source"]) == {"planted"} and clean.stats["noise_truth_rows"] == 0
    assert "edge_l3_planted" not in clean.stats


def test_hard_adds_edge_band_gaps_only_on_top_of_clean(clean, hard):
    c, h = clean.truth.to_frame(), hard.truth.to_frame()
    assert hard.stats["edge_l3_planted"] > 0 and hard.stats["edge_noise_lines"] > 0
    assert len(h) == len(c) + hard.stats["edge_l3_planted"] + hard.stats["noise_truth_rows"]
    edge = h[h["description"].str.contains("edge band")]
    assert len(edge) == hard.stats["edge_l3_planted"] and set(edge["gap_code"]) == {"L3"}


def test_edge_bands_are_where_the_config_says(hard):
    """Digital line-months: 1P/3P gap lands in 9.0-9.9% (noise) or 10.1-11% (planted L3) for the edge lines."""
    d1 = hard.tables["delivery_1p"].groupby("ad_server_line_id")["impressions"].sum()
    gaps = []
    ords = hard.tables["orders"].set_index("ad_server_line_id")
    d3 = hard.tables["verification_3p"].groupby("ad_server_line_id")["measured_impressions"].sum()
    for a in d1.index:
        if a in ords.index:
            gaps.append(float((d1[a] - d3[a]) / d1[a] * 100))
    assert any(9.0 <= g <= 9.9 for g in gaps) or any(10.1 <= g <= 11.1 for g in gaps)


def _frames():
    truth = pd.DataFrame({"order_line_id": ["A", "B", "C", "N"], "invoice_period": ["2027-01-01"] * 4,
                          "gap_code": ["L3", "L3", "L1", "L3"], "expected_gap_amt": [100.0, 50.0, 10.0, 5.0],
                          "source": ["planted", "planted", "planted", "noise"]})
    findings = pd.DataFrame({"order_line_id": ["A", "C", "D", "N", "X"], "invoice_period": ["2027-01-01"] * 5,
                             "gap_code": ["L3", "L1", "L3", "L3", "L3"], "gap_amt": [100.0, 10.0, 7.0, 5.0, 3.0],
                             "confidence": [0.9, 0.9, 0.6, 0.6, 0.5]})
    decoys = pd.DataFrame({"order_line_id": ["X", "Y"], "invoice_period": ["2027-01-01"] * 2,
                           "looks_like_code": ["L3", "L3"]})
    ledger = pd.DataFrame({"order_line_id": ["A", "B", "C"], "invoice_period": ["2027-01-01"] * 3,
                           "billable_amt": [1000.0, 1000.0, 20.0]})
    return findings, truth, decoys, ledger


def test_suites_keep_decoys_and_noise_truth_out_of_gap_precision():
    rows = scoring.score_all(*_frames())
    by = {(r["suite"], r["segment"], r["code"], r["truth_source"]): r for r in rows}
    g = by[("gaps", None, "ALL", "planted")]
    assert (g["planted"], g["found"], g["true_positives"]) == (3, 3, 2)      # X (decoy) and N (noise truth) not counted
    assert by[("gaps", None, "ALL", "noise")]["found"] == 1
    dec = by[("decoys", "L3", "L3", None)]
    assert (dec["planted"], dec["found"]) == (2, 1)                           # X flagged, Y ignored
    assert by[("noise", None, "ALL", None)]["found"] == 1                     # D: no truth, no decoy
    assert by[("size_band", "5-20%", "ALL", "planted")]["planted"] == 2       # A 10%, B 5%
    assert by[("size_band", "over 20%", "ALL", "planted")]["true_positives"] == 1   # C: 10/20 found
    assert by[("confidence", "high", "ALL", None)]["precision"] == 1.0


def test_floors():
    rows = scoring.score_all(*_frames())
    assert not scoring.floors_met(rows, "clean") and not scoring.floors_met(rows, "hard")


def test_rules_and_transforms_never_read_truth():
    pat = re.compile(r"truth_|decoy|[\\/]truth[\\/]|planted", re.I)
    for folder in ("transform", "rules"):
        for f in (ROOT / "sql" / "uc1" / folder).glob("*.sql"):
            assert not pat.search(f.read_text(encoding="utf-8")), f"{f.name} references truth or decoy data"


def test_no_email_in_config_uc1_or_resources():
    for base in ("config", "uc1", "uc5/resources", "resources"):
        for f in (ROOT / base).rglob("*"):
            if f.is_file() and f.suffix in {".yml", ".yaml", ".sql", ".py", ".md", ".json"} and ".databricks" not in f.parts:
                assert "@" not in f.read_text(encoding="utf-8", errors="ignore"), f"@ found in {f.relative_to(ROOT)}"
