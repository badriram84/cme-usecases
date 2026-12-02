"""Digest of the clean-mode small dataset (every table and the truth frames as CSV text); used to prove generator refactors keep
clean-mode output byte-identical for the same seed."""
import hashlib

from uc1_ad_revenue.gen.model import build_dataset, load_gen_config


def clean_digest() -> dict:
    ds = build_dataset(load_gen_config(small=True, hard_mode=False))
    out = {name: hashlib.sha256(df.to_csv(index=False).encode()).hexdigest()[:16] for name, df in sorted(ds.tables.items())}
    out["truth"] = hashlib.sha256(ds.truth.to_frame().to_csv(index=False).encode()).hexdigest()[:16]
    out["decoys"] = hashlib.sha256(ds.decoys.to_csv(index=False).encode()).hexdigest()[:16]
    return out
