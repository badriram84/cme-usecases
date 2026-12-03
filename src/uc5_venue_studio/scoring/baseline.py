"""Baseline-regression rule for uc5_score: the job fails only when a row that passed in the stored baseline now misses."""
from pathlib import Path

import yaml

BASELINE = Path(__file__).resolve().parents[3] / "config" / "uc5" / "eval_baseline.yaml"


def load_baseline(path=None) -> set:
    return set(yaml.safe_load(Path(path or BASELINE).read_text(encoding="utf-8")).get("passing") or [])


def row_key(r) -> str:
    return f"{r[0]}:{r[1]}"


def passing_keys(rows) -> list:
    return sorted(row_key(r) for r in rows if r[7])


def regressions(rows, baseline: set) -> list:
    """Rows listed in the baseline that miss now, or are missing from this run."""
    now = {row_key(r): bool(r[7]) for r in rows}
    return sorted(k for k in baseline if not now.get(k, False))
