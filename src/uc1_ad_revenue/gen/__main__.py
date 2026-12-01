"""python -m uc1_ad_revenue.gen [--root data/raw/uc1] [--small]  (run from the repo with src on the path)."""
import argparse

from uc1_ad_revenue.gen.model import build_dataset, load_gen_config
from uc1_ad_revenue.gen.writer import write_all


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--root", default="data/raw/uc1")
    p.add_argument("--small", action="store_true")
    p.add_argument("--config", default=None)
    a = p.parse_args()
    ds = build_dataset(load_gen_config(a.config, small=a.small))
    write_all(ds, a.root)
    print(ds.stats)


if __name__ == "__main__":
    main()
