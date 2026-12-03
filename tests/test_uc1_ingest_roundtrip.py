"""Every generated table must pass its own ingest template (the generate job rejects the batch otherwise): hard FULL with the holdout on."""
import tempfile

from uc1_ad_revenue.gen.model import build_dataset, load_gen_config
from uc1_ad_revenue.gen.writer import ingest_set, write_all


def test_hard_holdout_dataset_ingests_without_rejects():
    ds = build_dataset(load_gen_config(small=False, hard_mode=True, holdout=True))
    with tempfile.TemporaryDirectory() as d:
        write_all(ds, d)
        for name, (clean, rejects) in ingest_set(d, "standard").items():
            assert len(rejects) == 0, (name, rejects["reject_reason"].head(3).tolist())
