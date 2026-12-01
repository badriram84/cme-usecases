from pathlib import Path

import pandas as pd
import pytest

from core import reader

FIX = Path(__file__).parent / "fixtures"
SRC = FIX / "src_mixed"


def test_read_source_concat_csv_json_jsonl():
    df = reader.read_source(SRC)
    assert len(df) == 7
    assert set(df["_source_file"]) == {"a.csv", "b.json", "c.jsonl"}
    assert reader.read_source(SRC, "*.csv")["_source_file"].nunique() == 1


def test_read_source_none(tmp_path):
    with pytest.raises(FileNotFoundError):
        reader.read_source(tmp_path)


def test_apply_mapping_features():
    m = reader.load_mapping(FIX / "mapping.yaml")
    out = reader.apply_mapping(reader.read_source(SRC, "a.csv"), m)
    assert "Junk" not in out.columns and "_source_file" in out.columns
    r = out.set_index("line_id")
    assert r.loc["L1", "revenue"] == "1234.5" and r.loc["L1", "impressions"] == "12000"
    assert r.loc["L2", "revenue"] == "-20.0"              # parentheses negative
    assert r.loc["L2", "status"] == "undelivered"         # value map
    assert r.loc["L2", "region"] == "unknown"             # default
    assert r.loc["L1", "event_date"] == "2026-01-05"
    assert r.loc["L3", "event_date"] == "2026-01-07"      # second date format
    assert r.loc["L4", "event_date"] == "not-a-date"      # left for validation


def test_ingest_end_to_end():
    clean, rej = reader.ingest(SRC, FIX / "mapping.yaml", FIX / "template.yaml")
    assert sorted(clean["line_id"]) == ["L1", "L2", "L3", "L5", "L7"]
    assert len(rej) == 2  # bad date; blank line_id + fractional impressions
    assert round(clean["revenue"].sum(), 2) == round(1234.5 - 20 + 10 + 99.99 + 0.5, 2)
    assert "reject_reason" in rej.columns


def test_ingest_template_mismatch(tmp_path):
    bad = tmp_path / "m.yaml"
    bad.write_text("target_template: other\ncolumns: {a: b}\n")
    with pytest.raises(ValueError):
        reader.ingest(SRC, bad, FIX / "template.yaml")


class _FakeWriter:
    def __init__(self, log):
        self.log = log

    def format(self, f):
        self.log["fmt"] = f
        return self

    def mode(self, m):
        self.log["mode"] = m
        return self

    def option(self, k, v):
        self.log["opt"] = (k, v)
        return self

    def saveAsTable(self, t):
        self.log["table"] = t


class _FakeSDF:
    def __init__(self, log):
        self.write = _FakeWriter(log)


class _FakeSpark:
    def __init__(self):
        self.log = {}

    def createDataFrame(self, rows, schema=None):
        self.log["rows"], self.log["schema"] = rows, schema
        return _FakeSDF(self.log)


def test_write_delta_thin():
    sp = _FakeSpark()
    df = pd.DataFrame({"a": [1, None], "b": ["x", None]})
    n = reader.write_delta(sp, df, "workspace.cme_uc1.t")
    assert n == 2 and sp.log["table"] == "workspace.cme_uc1.t" and sp.log["mode"] == "overwrite"
    assert sp.log["rows"][1] == (None, None) and sp.log["schema"] == ["a", "b"]
