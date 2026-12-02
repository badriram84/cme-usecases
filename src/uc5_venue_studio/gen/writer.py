"""Write the UC5 dataset: standard files, a messy client_x copy, and the planted truth; ingest them back with core.reader.

Layout: <out>/ is the standard folder (events.csv, seats.csv, ..., ticketer_export_<event>.csv, one file per event);
its siblings are client_x/ (messy copy + recipe) and truth/ (pricing_planted.csv, manifest_errors.csv).
"""
import shutil
from pathlib import Path

import yaml

from core import messy, reader
from uc5_venue_studio.gen.model import TABLES, build_dataset

PKG = Path(__file__).resolve().parents[1]
TEMPLATES = PKG / "templates"
MAPPINGS = PKG / "mappings"
RECIPE = PKG / "gen" / "recipes" / "client_x.yaml"
SMALL_TABLES = [t for t in TABLES if t not in ("ticketer_export", "resale_snapshots")]   # read with core.reader in the job
BIG_TABLES = ["resale_snapshots", "ticketer_export"]                                     # loaded with Spark SQL in the job


def folders(out) -> tuple[Path, Path, Path]:
    std = Path(out)
    return std, std.parent / "client_x", std.parent / "truth"


def clean(out) -> None:
    """Remove files of an earlier run (a smaller run must not leave the bigger run's per-event files behind)."""
    std, cx, truth = folders(out)
    for d in (std, cx, truth):
        if d.exists():
            for f in d.iterdir():
                if f.is_file() and f.suffix in (".csv", ".json", ".yaml"):
                    f.unlink()


class TicketerSink:
    """Called once per event: writes the standard ticketer file, and the messy one for the first `messy_events` events."""

    def __init__(self, out, recipes: dict, messy_events: int):
        self.std, self.cx, _ = folders(out)
        self.std.mkdir(parents=True, exist_ok=True)
        self.recipe, self.limit, self.n = recipes["ticketer_export"], messy_events, 0
        self.bytes = 0

    def __call__(self, event_id: str, df) -> None:
        p = self.std / f"ticketer_export_{event_id}.csv"
        df.to_csv(p, index=False)
        self.bytes += p.stat().st_size
        if self.n < self.limit:
            messy.write_files(messy.make_messy(df, {**self.recipe, "file_prefix": f"ticketer_export_{event_id}"}), self.cx)
            self.n += 1


def generate(cfg: dict, out, keep_ticketer: bool = False, limit_events: int | None = None):
    """Build the dataset and write everything under `out` (standard folder) and its siblings. Returns the Dataset."""
    std, cx, truth = folders(out)
    clean(out)
    recipes = yaml.safe_load(RECIPE.read_text(encoding="utf-8"))["tables"]
    sink = TicketerSink(out, recipes, cfg["messy_ticketer_events"])
    ds = build_dataset(cfg, ticketer_sink=sink, keep_ticketer=keep_ticketer, limit_events=limit_events)
    for name, df in ds.tables.items():
        df.to_csv(std / f"{name}.csv", index=False)
        messy.write_files(messy.make_messy(df, recipes[name]), cx)
    shutil.copyfile(RECIPE, cx / "client_x_recipe.yaml")
    truth.mkdir(parents=True, exist_ok=True)
    ds.pricing_truth.to_csv(truth / "pricing_planted.csv", index=False)
    ds.manifest_errors.to_csv(truth / "manifest_errors.csv", index=False)
    ds.stats["ticketer_bytes"] = sink.bytes
    ds.stats["messy_ticketer_files"] = sink.n
    return ds


def ingest_table(out, variant: str, table: str, pattern: str | None = None):
    """core.reader.ingest one table of one variant ('standard' or 'client_x'). Returns (clean, rejects)."""
    std, cx, _ = folders(out)
    folder = std if variant == "standard" else cx
    return reader.ingest(folder, MAPPINGS / variant / f"{table}.yaml", TEMPLATES / f"{table}.yaml", pattern=pattern)
