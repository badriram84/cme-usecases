"""Digest of the clean-mode UC5 dataset (6 events, small scale: every table, the ticketer export and the truth frames as CSV text); used to
prove generator refactors keep clean-mode output byte-identical for the same seed."""
import hashlib

from uc5_venue_studio.gen.model import build_dataset, load_gen_config


def _h(df) -> str:
    return hashlib.sha256(df.to_csv(index=False).encode()).hexdigest()[:16]


def clean_digest() -> dict:
    ds = build_dataset(load_gen_config(small=True, hard_mode=False), keep_ticketer=True, limit_events=6)
    out = {name: _h(df) for name, df in sorted(ds.tables.items())}
    out["ticketer"] = {k: _h(v) for k, v in sorted(ds.ticketer.items())}
    for name in ("pricing_truth", "manifest_errors", "decoys", "guardrails", "context", "pricing_oracle"):
        out[name] = _h(getattr(ds, name))
    return out
