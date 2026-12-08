"""Write a Dataset to a root folder and ingest it back with core.reader."""
import shutil
from pathlib import Path

import yaml

from core import messy, reader
from uc1_ad_revenue.gen.model import TABLES
from uc1_ad_revenue.gen.pdfs import write_station_pdfs
from uc1_ad_revenue.gen.pdf_writer import write_doc_pdfs

PKG = Path(__file__).resolve().parents[1]
TEMPLATES = PKG / "templates"
MAPPINGS = PKG / "mappings"
RECIPE = PKG / "gen" / "recipes" / "client_x.yaml"


def write_all(ds, root) -> dict:
    """Layout under root: standard/<table>.csv, client_x/<messy files + recipe>, truth/planted_gaps.csv, pdf/."""
    root = Path(root)
    std = root / "standard"
    std.mkdir(parents=True, exist_ok=True)
    for name, df in ds.tables.items():
        df.to_csv(std / f"{name}.csv", index=False)
    recipes = yaml.safe_load(RECIPE.read_text(encoding="utf-8"))["tables"]
    cx = root / "client_x"
    for name, df in ds.tables.items():
        messy.write_files(messy.make_messy(df, recipes[name]), cx)
    shutil.copyfile(RECIPE, cx / "client_x_recipe.yaml")
    truth_path = ds.truth.save(root / "truth" / "planted_gaps.csv")
    (root / "truth").mkdir(parents=True, exist_ok=True)
    ds.decoys.to_csv(root / "truth" / "decoys_planted.csv", index=False)
    pdfs = write_station_pdfs(ds.station_invoices, root / "pdf_legacy")      # legacy STN-nnnn.pdf (kept for the older test)
    docs = write_doc_pdfs(ds.tables, int(ds.cfg["seed"]), root, small=bool(ds.cfg.get("small")))
    return {"standard": std, "client_x": cx, "truth": truth_path, "pdfs": pdfs, "docs": docs}


def ingest_set(root, variant: str = "standard", tables=TABLES) -> dict:
    """core.reader.ingest every table of one variant. Returns {table: (clean, rejects)}."""
    folder = Path(root) / variant
    return {t: reader.ingest(folder, MAPPINGS / variant / f"{t}.yaml", TEMPLATES / f"{t}.yaml")
            for t in tables}
