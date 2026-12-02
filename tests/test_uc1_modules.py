"""U1-3c: the uc1 generator is split into single-purpose modules; clean-mode output for the same seed is unchanged."""
import json
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import uc1_digest  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "src/uc1_ad_revenue/gen"


def test_clean_mode_small_output_matches_the_pinned_digest():
    # pinned at the module split (byte-identical to the pre-split output, commit "split uc1 gen/model.py"); re-pinned once, when L3
    # planting moved to lines where the controlling count is the lower one
    pinned = json.loads((ROOT / "tests/fixtures/uc1_clean_digest.json").read_text(encoding="utf-8"))
    assert uc1_digest.clean_digest() == pinned


def test_generator_parts_are_separate_modules_and_stay_small():
    names = {p.stem for p in GEN.glob("*.py")}
    assert {"orders", "delivery", "invoices", "payments", "contract_sources", "noise", "decoys", "planted", "common"} <= names
    for p in GEN.glob("*.py"):
        assert len(p.read_text(encoding="utf-8").splitlines()) <= 400, p.name


def test_modules_over_400_lines_are_listed_as_warnings():
    big = {str(f.relative_to(ROOT)): n for f in (ROOT / "src").rglob("*.py") if (n := len(f.read_text(encoding="utf-8").splitlines())) > 400}
    if big:
        warnings.warn(f"modules over 400 lines: {big}")


def test_mlflow_second_log_with_the_same_job_run_tag_is_skipped(monkeypatch):
    """Mocked mlflow client: the first log starts a run; a second log with the same job_run_id finds it and does not log again."""
    import contextlib
    import types
    from unittest.mock import MagicMock

    runs = []
    fake = MagicMock()
    fake.search_runs.side_effect = lambda filter_string, output_format: [r for r in runs if r.tag in filter_string]

    def start_run(run_name=None, tags=None):
        runs.append(types.SimpleNamespace(tag=tags["job_run_id"], info=types.SimpleNamespace(run_id=f"run-{len(runs) + 1}")))
        fake.active_run.return_value = runs[-1]
        return contextlib.nullcontext()

    fake.start_run.side_effect = start_run
    monkeypatch.setitem(sys.modules, "mlflow", fake)
    spark = MagicMock()
    spark.sql.return_value.collect.return_value = [("someone",)]
    from uc1_ad_revenue.jobs import score as job
    monkeypatch.setattr(job, "EXPERIMENT_NAME", "test_experiment", raising=False)
    monkeypatch.setattr("uc1_ad_revenue.scoring.headline", lambda rows: {})
    monkeypatch.setattr(job, "scoring", __import__("uc1_ad_revenue.scoring", fromlist=["x"]), raising=False)
    first = job.log_mlflow(spark, "hard", [], {}, job_run_id="555")
    second = job.log_mlflow(spark, "hard", [], {}, job_run_id="555")
    assert first == "run-1" and second.startswith("skipped") and "555" in second
    assert fake.start_run.call_count == 1
