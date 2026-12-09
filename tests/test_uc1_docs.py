"""U1-4a.5: invoice PDFs. Generator truth, the text fallback, the Python checks and the parse policy (mock client that copies from the text), no network."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml

from core import llm
from uc1_ad_revenue.docs import checks, elements as EL, llm_chain, parse, prompt, table_read, text_extract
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
    assert plant["kind"].value_counts().to_dict() == {"rate_diff": 4, "extra_spots": 3, "total_mismatch": 3, "decoy": 7}
    assert plant["note"].str.contains("page break mid-table").sum() == 1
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



def _els(gen, name):
    text, _ = text_extract.read_text((gen / "pdf" / name).read_bytes())
    return text, EL.from_fallback(text, lambda r: table_read.map_header(r, CFG["extract"]) is not None)


def test_station_pdfs_are_full_months_over_pages_with_total_in_two_layouts_at_the_bottom(gen):
    from uc1_ad_revenue.gen import pdf_layouts, pdf_writer
    docs = pd.read_csv(gen / "truth" / "pdf_docs.csv")
    st = docs[docs["kind"] == "station"]
    assert st["n_lines"].median() > 60 and st["n_lines"].max() <= 170 + 3
    pages = {r.file: pdf_writer.count_pages((gen / "pdf" / r.file).read_bytes()) for r in st.itertuples()}
    assert max(pages.values()) <= 5 and sum(p > 1 for p in pages.values()) > len(pages) // 2
    assert sum(not m.TOTAL_AT.startswith("top") for m in pdf_layouts.LAYOUTS.values()) >= 2
    r = st[st["layout"] == "A"].iloc[0]                       # layout A prints the total on the last page, after the table
    text, _ = _els(gen, r.file)
    assert f"Total due: ${r.total:,.2f}" in text.split("\n\n")[-1]


def test_table_code_reads_every_line_and_header_text_has_the_total(gen):
    docs = pd.read_csv(gen / "truth" / "pdf_docs.csv")
    lines = pd.read_csv(gen / "truth" / "pdf_lines.csv")
    seen = set()
    for r in docs.itertuples():
        if r.layout in seen and r.kind != "station":
            continue
        text, els = _els(gen, r.file)
        tr = table_read.read_table(els, CFG["extract"])
        assert tr.reason is None and tr.dtype == r.kind and len(tr.lines) == r.n_lines, (r.file, tr.reason, len(tr.lines), r.n_lines)
        want = lines[lines["file"] == r.file]["amount"].tolist()
        got = [N_amount(tr.dtype, x) for x in tr.lines]
        assert all(abs(g - w) < 1e-6 for g, w in zip(got, want)) and len(got) == len(want)
        assert f"{r.total:,.2f}" in parse.header_text(els, tr.leftovers)
        seen.add(r.layout)


def N_amount(dtype, row):
    from uc1_ad_revenue.docs import normalize as N
    return N.number(row[3])


def test_page_break_decoy_table_is_one_table_across_pages(gen):
    plant = pd.read_csv(gen / "truth" / "pdf_planted.csv")
    f = plant[plant["note"].fillna("").str.contains("page break mid-table")].iloc[0]["file"]
    text, els = _els(gen, f)
    assert len(text.split("\n\n")) >= 2 and len(table_read.read_table(els, CFG["extract"]).lines) == pd.read_csv(gen / "truth" / "pdf_docs.csv").set_index("file").loc[f, "n_lines"]


def test_total_rows_inside_the_table_are_not_lines():
    rows = [["Line item", "Order line", "Units", "Rate", "Amount"], ["Display", "ORD-1-01", "1,000", "$10.00 CPM", "$10.00"], ["Subtotal:", "$10.00", "", "", ""], ["Total due:", "$10.00", "", "", ""]]
    tr = table_read.read_table([EL.Element("table", 0, rows=rows)], CFG["extract"])
    assert len(tr.lines) == 1 and tr.leftovers == [["Subtotal:", "$10.00"], ["Total due:", "$10.00"]]


def test_unmappable_table_is_reported_not_guessed():
    e = [EL.Element("table", 0, rows=[["Foo", "Bar", "Baz", "Qux"], ["1", "2", "3", "4"]])]
    assert table_read.read_table(e, CFG["extract"]).reason


def test_generator_deletes_only_inv_pdfs(tmp_path):
    from uc1_ad_revenue.gen import pdf_writer
    for n in ("STN-0001.pdf", "STN-INV-77-01.pdf", "DIG-INV-5-02.pdf", "notes.txt", "STN-0002.PDF"):
        (tmp_path / n).write_bytes(b"x")
    assert [p.name for p in pdf_writer.old_invoice_pdfs(tmp_path)] == ["DIG-INV-5-02.pdf", "STN-INV-77-01.pdf"]
    assert pdf_writer.DELETE_GLOB == CFG["extract"]["pdf_glob"]


def test_header_provenance_rejects_values_not_on_the_page():
    text = "Invoice: INV-1\nOrder ref: ORD-1\nPeriod 2027-01-01 2027-01-31\nTotal due: $5.00"
    v = prompt.header_validator(text)
    good = {"h": ["INV-1", "ORD-1", "2027-01-01", "2027-01-31", "$5.00", None]}
    assert v(good) == []
    assert any("header total" in e for e in v({"h": ["INV-1", "ORD-1", "2027-01-01", "2027-01-31", "$5.01", None]}))
    assert any("reply must" in e for e in v({"header": {}}))
    t = prompt.table_validator("a b c d", "station")
    assert any("provenance" in e for e in t({"l": ["a|b|c|zzz"]})) and t({"l": ["a|b|c|d"]}) == []


def _client(replies):
    it = iter(replies)
    seen = []
    def create(**kw):
        seen.append(kw["max_tokens"])
        r = next(it)
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=300, completion_tokens=100), choices=[SimpleNamespace(message=SimpleNamespace(content=r))])
    c = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    c.seen = seen
    return c


def _doc(total="$10.00"):
    return [EL.Element("text", 0, text="Invoice: INV-1\nOrder ref: ORD-1\nPeriod: 2027-01-01 to 2027-01-31"),
            EL.Element("table", 0, rows=[["Line item", "Order line", "Units", "Rate", "Amount"], ["Display", "ORD-1-01", "1,000", "$10.00 CPM", "$10.00"]]),
            EL.Element("text", 0, text=f"Total due: {total}")]


GOOD_H = json.dumps({"h": ["INV-1", "ORD-1", "2027-01-01", "2027-01-31", "$10.00", None]})


def test_chain_small_then_small_higher_cap_then_mid_then_queue():
    cfg = llm.load_llm_config()
    log = llm.CallLog(cfg, run_id="r1")
    c = _client(["not json", "not json", GOOD_H])
    r = parse.parse_document("a.pdf", _doc(), cfg, log, CFG["extract"], client=c)
    assert r["status"] == "parsed" and r["line_by"] == "table_code" and r["header_by"] == "llm_mid"
    assert [x["tier"] for x in log.rows] == ["small", "small", "mid"] and c.seen == [800, 1600, 1600] and {x["run_id"] for x in log.rows} == {"r1"}
    log = llm.CallLog(cfg)
    r = parse.parse_document("a.pdf", _doc(), cfg, log, CFG["extract"], client=_client(["x", "y", "z"]))
    assert r["status"] == "review" and r["reason"] == "provenance_or_schema_failed" and len(log.rows) == 3


def test_good_document_uses_one_small_call_and_a_document_error_does_not_escalate():
    cfg = llm.load_llm_config()
    log = llm.CallLog(cfg)
    r = parse.parse_document("a.pdf", _doc(), cfg, log, CFG["extract"], client=_client([GOOD_H]))
    assert r["status"] == "parsed" and r["header_by"] == "llm_small" and len(log.rows) == 1
    bad = json.dumps({"h": ["INV-1", "ORD-1", "2027-01-01", "2027-01-31", "$99.00", None]})
    log = llm.CallLog(cfg)
    r = parse.parse_document("a.pdf", _doc("$99.00"), cfg, log, CFG["extract"], client=_client([bad]))
    assert r["status"] == "review" and r["reason"] == "total_mismatch" and len(log.rows) == 1


def test_llm_reads_a_table_the_code_cannot_map():
    cfg = llm.load_llm_config()
    els = _doc()
    els[1] = EL.Element("table", 0, rows=[["Foo", "Bar", "Baz", "Qux", "Zed"], ["Display", "ORD-1-01", "1,000", "$10.00 CPM", "$10.00"]])
    log = llm.CallLog(cfg)
    r = parse.parse_document("a.pdf", els, cfg, log, CFG["extract"], client=_client([json.dumps({"l": ["ORD-1-01|1,000|$10.00 CPM|$10.00"]}), GOOD_H]))
    assert r["status"] == "parsed" and r["line_by"] == "llm_small"
