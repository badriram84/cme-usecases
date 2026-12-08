"""uc1_doc_parse: read the invoice PDFs in the Volume (text via ai_parse_document, else the labelled Free Edition fallback), extract typed fields with the
small tier (mid only as the one escalation), check them in Python, and write silver_invoice_docs / silver_invoice_doc_lines / silver_doc_review_queue.
Every call is logged to llm_calls (feature doc_parse). Anything that fails a check goes to the review queue, never to findings."""
import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import yaml

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import llm, reader  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402
from uc1_ad_revenue.docs import parse as P, text_extract as X  # noqa: E402

ROOT = SRC.parent
SQL = ROOT / "sql" / "uc1"
DOCS_YAML = ROOT / "config" / "uc1" / "docs.yaml"
DDL = {"stg_docs": "doc_file STRING, doc_kind STRING, invoice_id STRING, order_ref STRING, period_start STRING, period_end STRING, total_amount DOUBLE, commission_pct DOUBLE, header_source STRING, read_path STRING, tier STRING",
       "stg_doc_lines": "doc_file STRING, line_no INT, invoice_id STRING, order_line_id STRING, spot_id STRING, air_ts TIMESTAMP, units DOUBLE, rate DOUBLE, amount DOUBLE, source_text STRING, checks_passed BOOLEAN",
       "stg_doc_queue": "doc_file STRING, reason STRING, detail STRING, read_path STRING"}
AI_PARSE = "ai_parse_document"


def read_texts(spark, root, files, glob) -> tuple[list, str]:
    """[(text, path label)] per file: ai_parse_document when it returns text for every file, else the labelled fallback; and why."""
    try:
        by = X.parse_documents_sql(spark, SQL / "docs" / "05_parse_text.sql", f"{str(root).rstrip('/')}/pdf/", glob)
        if files and all(by.get(f.name) for f in files):
            return [(by[f.name], AI_PARSE) for f in files], "ai_parse_document usable"
        why = f"ai_parse_document returned no text for {[f.name for f in files if not by.get(f.name)][:3]}"
    except Exception as e:  # noqa: BLE001
        why = f"ai_parse_document not usable: {type(e).__name__}: {str(e)[:200]}"
    return [X.read_text(f.read_bytes()) for f in files], why


def run(spark, catalog, schema, root, endpoints=None, client=None, workers=3, limit=None) -> dict:
    t0 = time.time()
    docs_cfg = yaml.safe_load(DOCS_YAML.read_text(encoding="utf-8"))["extract"]
    llm_cfg = llm.load_llm_config(endpoints=endpoints)
    files = sorted(Path(root, "pdf").glob(docs_cfg["pdf_glob"]))[:limit]
    texts, why = read_texts(spark, root, files, docs_cfg["pdf_glob"]) if limit is None else ([X.read_text(f.read_bytes()) for f in files], "limit run: fallback")
    print(f"READ PATH: {why}")
    paths = sorted({p for _, p in texts})
    print(f"READ PATH used: {paths}")
    log = llm.CallLog(llm_cfg)
    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(lambda ft: P.parse_document(ft[0].name, ft[1][0], llm_cfg, log, docs_cfg, client=client), zip(files, texts)))
    docs, lines, queue = [], [], []
    for (f, (_, path)), r in zip(zip(files, texts), res):
        if r["status"] == "review":
            queue.append((f.name, r["reason"], r["detail"], path))
            continue
        h = r["doc"]["head"]
        docs.append((f.name, r["dtype"], h["invoice_id"], h["order_ref"], str(h["period_start"]), str(h["period_end"]), h["total"], h["commission_pct"], json.dumps({k: str(v) for k, v in h.items()}), path, r["tier"]))
        lines += [(f.name, x["line_no"], h["invoice_id"], x["order_line_id"], x["spot_id"], x["air_ts"], x["units"], x["rate"], x["amount"], x["source_text"], True) for x in r["doc"]["rows"]]
    for name, rows in (("stg_docs", docs), ("stg_doc_lines", lines), ("stg_doc_queue", queue)):
        cols = [c.split()[0] for c in DDL[name].split(", ")]
        reader.to_spark_df(spark, pd.DataFrame(rows, columns=cols), DDL[name]).createOrReplaceTempView(name)
    for stmt in load_statements(SQL / "docs" / "10_write_docs.sql", {"catalog": catalog, "schema": schema}):
        spark.sql(stmt)
    log.flush(spark, SQL / "llm" / "10_write_llm_calls.sql", {"catalog": catalog, "schema": schema})
    print(f"docs read {len(files)}: parsed {len(docs)}, review queue {len(queue)} {pd.Series([q[1] for q in queue]).value_counts().to_dict() if queue else {}}; "
          f"calls {len(log.rows)}; escalations {sum(1 for r in log.rows if r['tier'] == 'mid')}; {time.time() - t0:.0f}s")
    return {"parsed": len(docs), "queue": len(queue), "paths": paths}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--volume", required=True)
    p.add_argument("--llm-small", default=None)
    p.add_argument("--llm-mid", default=None)
    p.add_argument("--limit", type=int, default=None)
    a = p.parse_args()
    from pyspark.sql import SparkSession
    run(SparkSession.builder.getOrCreate(), a.catalog, a.schema, f"/Volumes/{a.catalog}/{a.schema}/{a.volume}/", endpoints={"small": a.llm_small, "mid": a.llm_mid}, limit=a.limit)


if __name__ == "__main__":
    main()
