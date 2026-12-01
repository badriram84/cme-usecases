import datetime as dt

import pandas as pd

from core import eval as ev
from core import gen, messy


def test_rng_seeded():
    assert gen.company_names(gen.make_rng(1), 5) == gen.company_names(gen.make_rng(1), 5)
    assert gen.person_name(gen.make_rng(3)).split()[1] in gen.LAST_NAMES


def test_dates():
    assert len(gen.date_range("2026-01-01", "2026-01-10")) == 10
    ds = gen.random_dates(gen.make_rng(1), 20, "2026-01-01", "2026-01-03")
    assert all(str(d) in ("2026-01-01", "2026-01-02", "2026-01-03") for d in ds)


def test_truth_writer(tmp_path):
    tw = gen.TruthWriter()
    tw.add("RATE", {"line_id": "L1"}, 12.5, "wrong rate")
    tw.add("SHORT", {"line_id": "L2", "day": "2026-01-01"}, 3.0)
    p = tw.save(tmp_path / "sub" / "truth.csv")
    df = pd.read_csv(p)
    assert list(df["issue_type"]) == ["RATE", "SHORT"] and df["expected_amount"].sum() == 15.5
    assert {"line_id", "day", "description"} <= set(df.columns)


def _df():
    return pd.DataFrame({"id": [1, 2, 3], "d": [dt.date(2026, 1, 5)] * 3,
                         "amt": [1234.5, 2.0, 3.0], "region": ["n", "s", "n"]})


def test_make_messy_single_and_split():
    recipe = {"rename": {"id": "ID"}, "date_format_out": "%d/%m/%Y",
              "money_as_string": ["amt"], "extra_columns": {"Notes": "legacy"}}
    [(name, out)] = messy.make_messy(_df(), recipe)
    assert name == "export.csv" and list(out.columns)[0] == "ID"
    assert out.loc[0, "d"] == "05/01/2026" and out.loc[0, "amt"] == "$1,234.50"
    assert (out["Notes"] == "legacy").all()
    files = messy.make_messy(_df(), {"split_by": "region", "file_prefix": "x", "format": "json"})
    assert [f for f, _ in files] == ["x_n.json", "x_s.json"] and len(files[0][1]) == 2


def test_messy_write_files(tmp_path):
    files = messy.make_messy(_df(), {"split_by": "region", "format": "json"})
    paths = messy.write_files(files, tmp_path)
    assert all(p.exists() for p in paths)


def test_score():
    truth = pd.DataFrame({"issue_type": ["A", "A", "B"], "k": ["1", "2", "3"],
                          "expected_amount": [10.0, 20.0, 5.0]})
    found = pd.DataFrame({"code": ["A", "A", "B", "B"], "k": [1, 9, 3, 3],
                          "amount": [10.0, 99.0, 4.0, 4.0]})
    per, overall = ev.score(found, truth, ["k"], "code")
    a = per[per.code == "A"].iloc[0]
    assert a.recall == 0.5 and a.precision == 0.5 and a.found_amount == 10.0
    b = per[per.code == "B"].iloc[0]
    assert b.recall == 1.0 and b.precision == 1.0 and b.found == 1  # duplicates collapsed
    assert overall["planted"] == 3 and overall["matched"] == 2
    assert overall["planted_amount"] == 35.0 and overall["found_amount"] == 14.0


def test_score_no_overlap():
    per, overall = ev.score(pd.DataFrame({"code": ["Z"], "k": ["1"]}),
                            pd.DataFrame({"issue_type": ["A"], "k": ["1"], "expected_amount": [1]}),
                            ["k"], "code")
    assert overall["recall"] == 0 and overall["precision"] == 0 and len(per) == 2
