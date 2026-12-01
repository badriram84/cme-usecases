"""Tolerance bands and guardrails from a YAML file.

Example:
  tolerance_bands:
    - {code: RATE_MISMATCH, abs: 0.01, pct: 0.5, severity: medium}
  guardrails:
    - {name: max_price_change_pct, max: 15, action: block, note: "..."}
  bands:                      # tiered green/amber/red bands, see config/uc1/tolerance_bands.yaml
    p1_vs_p3: {metric: ..., description: ..., green: {max: 5}, amber: {min: 5, max: 10}, red: {min: 10}}
  recoverability:             # age tiers, last one open-ended
    - {below_days: 30, factor: 1.0}
    - {factor: 0.1}
"""
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class ToleranceBand:
    code: str
    abs_tol: float = 0.0   # absolute difference allowed
    pct_tol: float = 0.0   # percent of expected allowed
    severity: str = "medium"

    def within(self, expected: float, actual: float) -> bool:
        """True if |actual-expected| is inside either the absolute or percent band."""
        diff = abs(actual - expected)
        if diff <= self.abs_tol + 1e-9:
            return True
        return expected != 0 and diff / abs(expected) * 100 <= self.pct_tol + 1e-9


@dataclass
class Guardrail:
    name: str
    min_value: float | None = None
    max_value: float | None = None
    action: str = "flag"
    note: str = ""

    def check(self, value: float) -> bool:
        if self.min_value is not None and value < self.min_value:
            return False
        if self.max_value is not None and value > self.max_value:
            return False
        return True


@dataclass
class Tier:
    """One colour tier. min/max are inclusive bounds on the band's metric; abs_max is an
    alternative absolute-amount bound (either condition passes)."""
    min: float | None = None
    max: float | None = None
    abs_max: float | None = None

    @property
    def is_complete(self) -> bool:
        return any(v is not None for v in (self.min, self.max, self.abs_max))

    def matches(self, value: float, abs_value: float | None = None) -> bool:
        if self.abs_max is not None and abs_value is not None and abs_value <= self.abs_max + 1e-9:
            return True
        if self.min is None and self.max is None:
            return False
        return ((self.min is None or value >= self.min - 1e-9)
                and (self.max is None or value <= self.max + 1e-9))


@dataclass
class TieredBand:
    """Green/amber/red bands on one metric. Order of evaluation: green, amber, else red.
    red_if_days_at_least forces red when an item has been open/unapplied that long.
    overpaid_if_below makes a value under that threshold its own outcome, "overpaid"."""
    name: str
    metric: str = ""
    description: str = ""
    green: Tier = field(default_factory=Tier)
    amber: Tier = field(default_factory=Tier)
    red: Tier = field(default_factory=Tier)
    red_if_days_at_least: int | None = None
    overpaid_if_below: float | None = None   # value below this -> "overpaid"

    @property
    def is_complete(self) -> bool:
        return bool(self.metric and self.description) and all(
            t.is_complete for t in (self.green, self.amber, self.red))

    def classify(self, value: float, abs_value: float | None = None, days: int | None = None) -> str:
        if self.overpaid_if_below is not None and value < self.overpaid_if_below - 1e-9:
            return "overpaid"
        if (self.red_if_days_at_least is not None and days is not None
                and days >= self.red_if_days_at_least):
            return "red"
        if self.green.matches(value, abs_value):
            return "green"
        if self.amber.matches(value, abs_value):
            return "amber"
        return "red"


@dataclass
class RecoverTier:
    below_days: int | None   # None = open-ended last tier
    factor: float


@dataclass
class RulesConfig:
    bands: dict[str, ToleranceBand] = field(default_factory=dict)
    guardrails: dict[str, Guardrail] = field(default_factory=dict)
    tiered: dict[str, TieredBand] = field(default_factory=dict)
    recoverability: list[RecoverTier] = field(default_factory=list)

    def recoverable_amount(self, gap_amt: float, outcome: str, age_days: float) -> float:
        """Recoverable share of a gap. "overpaid" is never recoverable (we hold the customer's money)."""
        if outcome == "overpaid":
            return 0.0
        return gap_amt * self.recoverability_factor(age_days)

    def recoverability_factor(self, age_days: float) -> float:
        """Share of a gap still realistically recoverable at this age (first tier with age < below_days)."""
        for t in self.recoverability:
            if t.below_days is None or age_days < t.below_days:
                return t.factor
        raise ValueError("recoverability tiers need an open-ended last tier")


def load_rules(path) -> RulesConfig:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    bands = {b["code"]: ToleranceBand(code=b["code"], abs_tol=b.get("abs", 0.0),
                                      pct_tol=b.get("pct", 0.0),
                                      severity=b.get("severity", "medium"))
             for b in raw.get("tolerance_bands", [])}
    guards = {g["name"]: Guardrail(name=g["name"], min_value=g.get("min"),
                                   max_value=g.get("max"), action=g.get("action", "flag"),
                                   note=g.get("note", ""))
              for g in raw.get("guardrails", [])}
    tiered = {}
    for name, b in (raw.get("bands") or {}).items():
        tiers = {k: Tier(min=b.get(k, {}).get("min"), max=b.get(k, {}).get("max"),
                         abs_max=b.get(k, {}).get("abs_max")) for k in ("green", "amber", "red")}
        tiered[name] = TieredBand(name=name, metric=b.get("metric", ""),
                                  description=b.get("description", ""),
                                  red_if_days_at_least=b.get("red_if_days_at_least"),
                                  overpaid_if_below=b.get("overpaid_if_below"), **tiers)
    recov = [RecoverTier(below_days=r.get("below_days"), factor=float(r["factor"]))
             for r in raw.get("recoverability", [])]
    return RulesConfig(bands=bands, guardrails=guards, tiered=tiered, recoverability=recov)
