"""Write the invoice PDFs and their truth CSVs (truth/pdf_planted.csv, pdf_docs.csv, pdf_lines.csv) under the output root."""
import re
from pathlib import Path

import pandas as pd
import yaml

from uc1_ad_revenue.gen.pdf_docs import build_docs
from uc1_ad_revenue.gen.pdf_layouts import LAYOUTS, render

DOCS_YAML = Path(__file__).resolve().parents[3] / "config" / "uc1" / "docs.yaml"


DELETE_GLOB = "*-INV-*.pdf"      # the only files the generator may delete in its pdf/ folder (older STN-nnnn.pdf samples stay)


def old_invoice_pdfs(folder) -> list:
    return sorted(Path(folder).glob(DELETE_GLOB))


def count_pages(pdf: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf))


def write_doc_pdfs(tables: dict, seed: int, root, cfg_path=DOCS_YAML, small: bool = False) -> dict:
    cfg = yaml.safe_load(Path(cfg_path).read_text(encoding="utf-8"))["gen"]
    if small:     # small scale: a tenth of the documents, one planted of each kind where counts allow
        cfg = {**cfg, "station": max(4, cfg["station"] // 5), "digital": max(4, cfg["digital"] // 5),
               "planted": {t: {k: min(v, 1) for k, v in d.items()} for t, d in cfg["planted"].items()}, "decoys": {t: min(v, 1) for t, v in cfg["decoys"].items()}}
    docs, plants, doc_rows, line_rows = build_docs(tables, cfg, seed)
    root = Path(root)
    (root / "pdf").mkdir(parents=True, exist_ok=True)
    for old in old_invoice_pdfs(root / "pdf"):      # documents of an earlier run (other scale or mode) must not be read as this run's
        old.unlink()
    (root / "truth").mkdir(parents=True, exist_ok=True)
    pages = {}
    for d in docs:
        b = render(d)
        (root / "pdf" / d["file"]).write_bytes(b)
        pages[d["file"]] = count_pages(b)
    for name, rows in (("pdf_planted", plants), ("pdf_docs", doc_rows), ("pdf_lines", line_rows)):
        pd.DataFrame(rows).to_csv(root / "truth" / f"{name}.csv", index=False)
    return {"docs": len(docs), "planted": len(plants), "pages": {d["file"]: (d["layout"], d["kind"], pages[d["file"]], LAYOUTS[d["layout"]].TOTAL_AT) for d in docs}}
