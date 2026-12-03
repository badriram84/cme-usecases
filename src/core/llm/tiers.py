"""Tier registry from config/llm.yaml: endpoint, token limits and reasoning effort per tier; est_cost from llm_rates."""
from dataclasses import dataclass
from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[3] / "config" / "llm.yaml"


@dataclass(frozen=True)
class Tier:
    name: str
    endpoint: str
    max_tokens_in: int
    max_tokens_out: int
    reasoning_effort: str | None


def load_llm_config(path=None, endpoints: dict | None = None) -> dict:
    """The parsed config; `endpoints` ({'small': ..., 'mid': ...}) overrides the endpoint names (bundle variables)."""
    cfg = yaml.safe_load(Path(path or CONFIG).read_text(encoding="utf-8"))
    for name, ep in (endpoints or {}).items():
        if ep:
            cfg["tiers"][name]["endpoint"] = ep
    return cfg


def get_tier(cfg: dict, name: str) -> Tier:
    t = cfg["tiers"][name]
    return Tier(name, t["endpoint"], int(t["max_tokens_in"]), int(t["max_tokens_out"]), t.get("reasoning_effort"))


def est_cost(cfg: dict, endpoint: str, tokens_in: int, tokens_out: int):
    """USD from llm_rates (per 1M tokens), or None when the endpoint's rates are not filled in."""
    r = (cfg.get("llm_rates") or {}).get(endpoint) or {}
    if r.get("in") is None or r.get("out") is None:
        return None
    return round((tokens_in * float(r["in"]) + tokens_out * float(r["out"])) / 1e6, 6)
