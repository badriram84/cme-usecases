"""Tolerance bands and guardrails from a YAML file.

Example:
  tolerance_bands:
    - {code: RATE_MISMATCH, abs: 0.01, pct: 0.5, severity: medium}
  guardrails:
    - {name: max_price_change_pct, max: 15, action: block, note: "..."}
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
class RulesConfig:
    bands: dict[str, ToleranceBand] = field(default_factory=dict)
    guardrails: dict[str, Guardrail] = field(default_factory=dict)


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
    return RulesConfig(bands=bands, guardrails=guards)
