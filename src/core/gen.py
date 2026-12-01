"""Synthetic data helpers: seeded RNG, invented names, dates, and a ground-truth writer."""
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

# Obviously fictional names only.
COMPANIES = [
    "Zorblax Media", "Plumfield Broadcasting", "Nimbus Nonsense Networks",
    "Fakeville Outdoor Co", "Acme Imaginary Brands", "Wobblecorp Sports Network",
    "Quibble Quarry Advertising", "Pretend Pictures Ltd", "Gadzooks Gizmo Group",
    "Mythical Mattress Makers",
]
FIRST_NAMES = ["Pat", "Sam", "Alex", "Jordan", "Casey", "Riley", "Morgan", "Robin"]
LAST_NAMES = ["Testerson", "Fakename", "Examplewood", "Notreal", "Mockley", "Dummerton"]


def make_rng(seed: int = 42) -> np.random.Generator:
    return np.random.default_rng(seed)


def pick(rng, seq, n: int | None = None):
    """One random element, or a list of n elements (with replacement)."""
    if n is None:
        return seq[int(rng.integers(len(seq)))]
    return [seq[int(i)] for i in rng.integers(len(seq), size=n)]


def company_names(rng, n: int) -> list[str]:
    return pick(rng, COMPANIES, n)


def person_name(rng) -> str:
    return f"{pick(rng, FIRST_NAMES)} {pick(rng, LAST_NAMES)}"


def date_range(start, end) -> list[date]:
    """Inclusive list of dates."""
    start, end = pd.Timestamp(start).date(), pd.Timestamp(end).date()
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def random_dates(rng, n: int, start, end) -> list[date]:
    days = date_range(start, end)
    return [days[int(i)] for i in rng.integers(len(days), size=n)]


class TruthWriter:
    """Collects planted issues so detectors can be scored (see core.eval)."""

    def __init__(self):
        self.rows: list[dict] = []

    def add(self, issue_type: str, keys: dict, expected_amount: float, description: str = ""):
        self.rows.append({"issue_type": issue_type, **keys,
                          "expected_amount": expected_amount, "description": description})

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.rows)

    def save(self, path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        self.to_frame().to_csv(p, index=False)
        return p
