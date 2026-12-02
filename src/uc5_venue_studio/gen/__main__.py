"""python -m uc5_venue_studio.gen [--out data/raw/uc5/standard] [--small]  (run from the repo with src on the path)."""
import argparse
import time

from uc5_venue_studio.gen.model import load_gen_config
from uc5_venue_studio.gen.writer import generate


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="data/raw/uc5/standard", help="standard folder; client_x/ and truth/ are written beside it")
    p.add_argument("--small", action="store_true")
    p.add_argument("--config", default=None)
    a = p.parse_args()
    t = time.time()
    ds = generate(load_gen_config(a.config, small=a.small), a.out)
    print(ds.stats, f"{time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
