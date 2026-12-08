"""U1-4a.5: invoice PDFs. Generator truth, the text fallback, the Python checks and the parse policy (mock client that copies from the text), no network."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml

from core import llm
from uc1_ad_revenue.docs import checks, parse, prompt, text_extract
from uc1_ad_revenue.gen.model import build_dataset, load_gen_config
from uc1_ad_revenue.gen.writer import write_all

CFG = yaml.safe_load(Path("config/uc1/docs.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def gen(tmp_path_factory):
    root = tmp_path_factory.mktemp("g")
    ds = build_dataset(load_gen_config(None, small=False, hard_mode=True, holdout=False))
    write_all(ds, root)
    return root


def test_generated_pdfs_match_truth_counts(gen):
    docs = pd.read_csv(gen / "truth" / "pdf_docs.csv")
    plant = pd.read_csv(gen / "truth" / "pdf_planted.csv")
    assert len(docs) == 60 and set(docs["layout"]) == {"A", "B", "C"}
    assert plant["kind"].value_counts().to_dict() == {"rate_diff": 4, "extra_spots": 3, "total_mismatch": 3, "decoy": 6}
    assert len(list((gen / "pdf").glob("*.pdf"))) == 60


def test_fallback_text_has_rows_and_every_header_value(gen):
    docs = pd.read_csv(gen / "truth" / "pdf_docs.csv")
    for r in docs.head(12).itertuples():
        text, label = text_extract.read_text((gen / "pdf" / r.file).read_bytes())
        assert "Free Edition fallback" in label and r.invoice_id in text and r.order_ref in text


def test_number_date_normalisation_and_checks():
    from uc1_ad_revenue.docs import normalize as N
    assert N.number("USD 1,234.50") == N.number("$1,234.50") == N.number("1234.50")
    assert str(N.day("2/3/27")) == str(N.day("03 Feb 2027")) == "2027-02-03"
    h = {"invoice_id": "INV-1", "order_ref": "ORD-1", "period_start": "2027-01-01", "period_end": "2027-01-31", "total": "$8,500.00", "commission": "15%"}
    ok = {"header": h, "lines": [["ORD-1-01", "1,000,000", "$10.00", "$10,000.00"]]}
    assert checks.check_document(ok, "digital", CFG["extract"])[1] is None
    assert checks.check_document({**ok, "lines": [["ORD-1-01", "1,000,000", "$10.00", "$9,000.00"]]}, "digital", CFG["extract"])[1][0] == "line_amount_mismatch"
    assert checks.check_document({"header": {**h, "total": "$9,900.00"}, "lines": ok["lines"]}, "digital", CFG["extract"])[1][0] == "total_mismatch"
    assert checks.check_document({"header": {**h, "total": "n/a"}, "lines": ok["lines"]}, "digital", CFG["extract"])[1][0] == "unparseable_value"


def test_provenance_rejects_values_not_on_the_page():
    text = "Invoice: INV-1\nOrder ref: ORD-1\nPeriod 2027-01-01 2027-01-31\nTotal due: $5.00"
    v = prompt.validate_factory(text, "station")
    good = {"header": {"invoice_id": "INV-1", "order_ref": "ORD-1", "period_start": "2027-01-01", "period_end": "2027-01-31", "total": "$5.00", "commission": None}, "lines": [["a", "b", "c", "d"]]}
    errs = v(good)
    assert any("line 1" in e and "provenance" in e for e in errs)
    assert not any("header" in e for e in errs)
    bad = {**good, "header": {**good["header"], "total": "$5.01"}}
    assert any("header.total" in e for e in v(bad))


def _client(replies):
    it = iter(replies)
    def create(**kw):
        r = next(it)
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=500, completion_tokens=200), choices=[SimpleNamespace(message=SimpleNamespace(content=r))])
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def test_small_failure_escalates_once_to_mid_and_bad_documents_go_to_the_queue():
    text = "Invoice: INV-1\nOrder ref: ORD-1\nPeriod: 2027-01-01 to 2027-01-31\nSeller: x\nOrder line  Units  Rate  Amount\nORD-1-01  1,000  $10.00 CPM  $10.00\nTotal due: $10.00"
    good = {"header": {"invoice_id": "INV-1", "order_ref": "ORD-1", "period_start": "2027-01-01", "period_end": "2027-01-31", "total": "$10.00", "commission": None},
            "lines": [["ORD-1-01", "1,000", "$10.00", "$10.00"]]}
    cfg = llm.load_llm_config()
    log = llm.CallLog(cfg)
    r = parse.parse_document("a.pdf", text, cfg, log, CFG["extract"], client=_client(["not json", json.dumps(good)]))
    assert r["status"] == "parsed" and [x["tier"] for x in log.rows] == ["small", "mid"]
    wrong_total = {**good, "header": {**good["header"], "total": "$99.00"}}
    log = llm.CallLog(cfg)
    r = parse.parse_document("a.pdf", text.replace("Total due: $10.00", "Total due: $99.00"), cfg, log, CFG["extract"], client=_client([json.dumps(wrong_total)]))
    assert r["status"] == "review" and r["reason"] == "total_mismatch" and len(log.rows) == 1      # a document error does not escalate
    log = llm.CallLog(cfg)
    r = parse.parse_document("a.pdf", text, cfg, log, CFG["extract"], client=_client(["x", "y"]))
    assert r["status"] == "review" and r["reason"] == "provenance_or_schema_failed" and r["doc"] is None
