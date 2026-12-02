"""Write the UC5 dataset: standard files, a messy client_x copy, and the planted truth; ingest them back with core.reader.

Layout: <out>/ is the standard folder (events.csv, seats.csv, ..., ticketer_export_<event>.csv, one file per event);
its siblings are client_x/ (messy copy + recipe) and truth/ (planted gaps and scenarios only: pricing_planted.csv,
manifest_errors.csv, decoys.csv, guardrail_planted.csv). event_context.csv is a standard input file, not truth.
"""
import re
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from core import messy, reader
from core.templates import load_template, validate
from uc5_venue_studio.gen.model import TABLES, build_dataset

PKG = Path(__file__).resolve().parents[1]
TEMPLATES = PKG / "templates"
MAPPINGS = PKG / "mappings"
RECIPE = PKG / "gen" / "recipes" / "client_x.yaml"
SMALL_TABLES = [t for t in TABLES if t not in ("ticketer_export", "resale_snapshots")]   # read with core.reader in the job
STANDARD_ONLY = ["event_context"]                                                               # an input the pricing team has; no messy copy
BIG_TABLES = ["resale_snapshots", "ticketer_export"]                                     # loaded with Spark SQL in the job


def hard_messy(name: str, files: list, cfg: dict) -> list:
    """Hard mode: the messy kill sheet writes the seat range as one text column ("1-12" or "1 to 12"), and a few hold and
    kill rows have a trailing space or a lower-case section code. `files` is make_messy output [(filename, frame)]."""
    h = cfg["hard"]
    rng = np.random.default_rng([cfg["seed"], 12, len(name)])
    out = []
    for fname, df in files:
        df = df.copy()
        if name == "kill_sheet" and {"From Seat", "To Seat"} <= set(df.columns):
            fmt = [h["range_text"][int(k)] for k in rng.integers(len(h["range_text"]), size=len(df))]
            df["Seats"] = [f.format(a=int(a), b=int(b)) for f, a, b in zip(fmt, df["From Seat"], df["To Seat"])]
            df = df.drop(columns=["From Seat", "To Seat"])
        if name in ("kill_sheet", "holds") and "Sec" in df.columns:
            pick = rng.random(len(df)) < h["messy_row_share"]
            sec = df["Sec"].astype(str)
            df["Sec"] = np.where(pick & (rng.random(len(df)) < 0.5), sec.str.lower(), np.where(pick, sec + " ", sec))
        out.append((fname, df))
    return out


_RANGE = re.compile(r"^\s*(\d+)\s*(?:-|to)\s*(\d+)\s*$", re.I)


def tidy_raw(raw: pd.DataFrame) -> pd.DataFrame:
    """Before mapping: strip every text cell, upper-case section codes, and split a text seat range ("1-12", "1 to 12")
    into From Seat / To Seat."""
    out = raw.copy()
    for c in out.columns:
        if out[c].dtype == object:
            out[c] = out[c].map(lambda v: v.strip() if isinstance(v, str) else v)
    for c in ("Sec", "section"):
        if c in out.columns:
            out[c] = out[c].map(lambda v: v.upper() if isinstance(v, str) else v)
    if "Seats" in out.columns:
        m = out["Seats"].map(lambda v: _RANGE.match(v) if isinstance(v, str) else None)
        out["From Seat"] = m.map(lambda x: x.group(1) if x else None)
        out["To Seat"] = m.map(lambda x: x.group(2) if x else None)
        out = out.drop(columns=["Seats"])
    return out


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
        files = messy.make_messy(df, recipes[name])
        messy.write_files(hard_messy(name, files, cfg) if cfg.get("hard_mode") else files, cx)
    shutil.copyfile(RECIPE, cx / "client_x_recipe.yaml")
    truth.mkdir(parents=True, exist_ok=True)
    ds.pricing_truth.to_csv(truth / "pricing_planted.csv", index=False)
    ds.pricing_oracle.to_csv(truth / "pricing_oracle.csv", index=False)
    ds.manifest_errors.to_csv(truth / "manifest_errors.csv", index=False)
    ds.decoys.to_csv(truth / "decoys.csv", index=False)
    ds.guardrails.to_csv(truth / "guardrail_planted.csv", index=False)
    ds.context.to_csv(std / "event_context.csv", index=False)       # a real input (what is known in advance), not truth
    ds.stats["ticketer_bytes"] = sink.bytes
    ds.stats["messy_ticketer_files"] = sink.n
    return ds


def ingest_table(out, variant: str, table: str, pattern: str | None = None):
    """core.reader.ingest one table of one variant ('standard' or 'client_x'). Returns (clean, rejects)."""
    std, cx, _ = folders(out)
    folder = std if variant == "standard" else cx
    mapping = reader.load_mapping(MAPPINGS / variant / f"{table}.yaml")
    template = load_template(TEMPLATES / f"{table}.yaml")
    raw = tidy_raw(reader.read_source(folder, pattern or mapping.get("pattern", "*")))
    return validate(reader.apply_mapping(raw, mapping), template)
