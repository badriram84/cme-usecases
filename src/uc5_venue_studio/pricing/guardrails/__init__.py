"""Guardrails, one module each, registered here. Every module has NAME and integrity(sig, rec, step_pct) -> {n, ok, what}
(the scorer's check on real data); each has its own fixture test (tests/test_uc5_u534.py) that forces a breach."""
from uc5_venue_studio.pricing.guardrails import ada_parity, deal_floor, jurisdiction_cap, step_cap

GUARDRAILS = [step_cap, jurisdiction_cap, deal_floor, ada_parity]
