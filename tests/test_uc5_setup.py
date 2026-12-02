import re
import sys
from pathlib import Path

import pytest

from core.sqlrun import render_sql, split_statements
from core.templates import load_template, validate
from uc5_venue_studio.configs import load_guardrails, load_jurisdictions

ROOT = Path(__file__).resolve().parents[1]
TPL_DIR = ROOT / "src" / "uc5_venue_studio" / "templates"
DDL_DIR = ROOT / "sql" / "uc5" / "ddl"

EXPECTED = {
    "seats": ["venue_id", "configuration_id", "section", "row", "seat_number", "seat_id", "x", "y",
              "is_accessible", "is_companion", "view_score", "distance_score", "aisle_pair_seat_id"],
    "ticketer_export": ["event_id", "seat_id", "status", "price_level", "face_price", "sold_price",
                        "sold_at", "channel", "is_accessible", "is_companion"],
    "kill_sheet": ["event_id", "section", "row", "seat_from", "seat_to", "reason", "status"],
    "holds": ["event_id", "party", "section", "row", "seat_from", "seat_to", "release_date", "accessible_flag"],
    "resale_snapshots": ["event_id", "snapshot_at", "section", "row", "price", "quantity"],
    "deal_sheet": ["event_id", "deal_capacity", "scale_levels", "min_price", "max_price"],
    "events": ["event_id", "venue_id", "configuration_id", "category", "event_date", "on_sale_date", "state"],
    "event_context": ["event_id", "dow", "month", "team_form", "competing", "weather", "artist_tier"],
}
GOLD = {
    "gold_price_recommendation": ["event_id", "price_level", "recommended_face", "all_in_price", "max_price",
                                  "seats_at_price", "floor", "ceiling", "reason_codes", "created_at"],
    "gold_allotment_recommendation": ["event_id", "section", "action", "qty", "floor_price", "by_date",
                                      "expected_unsold_p50", "expected_unsold_p80", "rationale", "created_at"],
    "gold_jurisdiction_rule": ["state", "resale_markup_cap_pct", "fee_cap_pct", "all_in_required", "notes"],
}
COMPAT = {"string": ("STRING",), "int": ("BIGINT",), "decimal": ("DECIMAL",), "date": ("DATE",),
          "timestamp": ("TIMESTAMP",), "bool": ("BOOLEAN",)}
MONEY = {"face_price", "sold_price", "price", "min_price", "max_price"}
SCORES = {"view_score", "distance_score"}


def parse_ddl(text: str) -> dict[str, dict[str, str]]:
    tables = {}
    for stmt in split_statements(render_sql(text, {"catalog": "c", "schema": "s"})):
        m = re.match(r"CREATE TABLE IF NOT EXISTS c\.s\.(\w+) \(", stmt)
        assert m, stmt[:80]
        depth, i = 1, m.end()
        while depth:
            depth += {"(": 1, ")": -1}.get(stmt[i], 0)
            i += 1
        parts, buf, depth, quote = [], "", 0, False
        for ch in stmt[m.end():i - 1]:
            if ch == "'":
                quote = not quote
            if not quote:
                depth += {"(": 1, ")": -1}.get(ch, 0)
                if ch == "," and depth == 0:
                    parts.append(buf.strip())
                    buf = ""
                    continue
            buf += ch
        parts.append(buf.strip())
        cols = {}
        for p in parts:
            name, rest = p.split(None, 1)
            cols[name.strip("`")] = re.match(r"(\w+(?:\(\d+,\d+\))?)", rest).group(1).upper()
        tables[m.group(1)] = cols
    return tables


def add_columns(tables: dict, text: str) -> None:
    """Apply `ALTER TABLE c.s.<t> ADD COLUMNS (...)` statements: new columns land after the existing ones."""
    for stmt in split_statements(render_sql(text, {"catalog": "c", "schema": "s"})):
        m = re.match(r"ALTER TABLE c\.s\.(\w+) ADD COLUMNS \((.*)\)\s*$", stmt, re.S)
        if not m or m.group(1) not in tables:
            continue
        for part in re.split(r",\s*(?=`)", m.group(2)):
            name, rest = part.strip().split(None, 1)
            tables[m.group(1)][name.strip("`")] = re.match(r"(\w+(?:\(\d+,\d+\))?)", rest).group(1).upper()


@pytest.fixture(scope="module")
def silver():
    tables = parse_ddl((DDL_DIR / "10_silver.sql").read_text(encoding="utf-8"))
    add_columns(tables, (DDL_DIR / "40_silver_flags.sql").read_text(encoding="utf-8"))
    add_columns(tables, (DDL_DIR / "70_hard_mode_and_forecast.sql").read_text(encoding="utf-8"))
    tables.update(parse_ddl((DDL_DIR / "90_event_context.sql").read_text(encoding="utf-8")))
    return tables


@pytest.fixture(scope="module")
def gold():
    return parse_ddl((DDL_DIR / "20_gold.sql").read_text(encoding="utf-8"))


def test_templates_load_and_match_spec():
    assert {p.stem for p in TPL_DIR.glob("*.yaml")} == set(EXPECTED)
    for name, cols in EXPECTED.items():
        t = load_template(TPL_DIR / f"{name}.yaml")
        assert t.name == name and t.names == cols
        assert all(c.description for c in t.columns)
    assert (TPL_DIR / "README.md").read_text(encoding="utf-8").count("\n## ") == len(EXPECTED)


def test_template_allowed_values():
    allowed = {(n, c.name): c.allowed for n in EXPECTED for c in load_template(TPL_DIR / f"{n}.yaml").columns
               if c.allowed}
    assert allowed[("ticketer_export", "status")] == ["available", "sold", "held", "killed", "ops"]
    assert allowed[("ticketer_export", "channel")] == ["primary", "season", "group"]
    assert allowed[("kill_sheet", "reason")] == ["camera", "stage", "sound", "sightline", "other"]
    assert allowed[("kill_sheet", "status")] == ["confirmed", "pending", "released"]
    assert allowed[("holds", "party")] == ["artist", "promoter", "sponsor", "team", "venue"]
    assert allowed[("events", "category")] == ["concert", "basketball", "hockey", "family"]


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_template_matches_silver_ddl(name, silver):
    t = load_template(TPL_DIR / f"{name}.yaml")
    table = silver[f"silver_{name}"]
    added = [c for c in t.names if c not in list(table)[:len(t.names)]]   # columns added later by ALTER sit after the lineage columns
    assert list(table) == [c for c in t.names if c not in added] + ["_source_file", "_ingested_at"] + added
    assert added == {"ticketer_export": ["is_accessible", "is_companion"], "holds": ["accessible_flag"], "seats": ["aisle_pair_seat_id"]}.get(name, [])
    for c in t.columns:
        assert table[c.name].startswith(COMPAT[c.type]), (name, c.name, table[c.name])
        if c.type == "decimal":
            assert table[c.name] == f"DECIMAL({c.precision},{c.scale})"
            if c.name in MONEY:
                assert table[c.name] == "DECIMAL(18,2)"
            if c.name in SCORES:
                assert table[c.name] == "DECIMAL(9,4)"


def test_template_validation_works():
    import pandas as pd
    t = load_template(TPL_DIR / "ticketer_export.yaml")
    rows = [{"event_id": "E1", "seat_id": "S1", "status": "sold", "face_price": "85.00"},
            {"event_id": "E1", "seat_id": "S2", "status": "broken"}]
    clean, rej = validate(pd.DataFrame(rows), t)
    assert len(clean) == 1 and "not in available|sold|held|killed" in rej.loc[0, "reject_reason"]


def test_gold_tables(gold):
    assert {k: list(v) for k, v in gold.items()} == GOLD
    p = gold["gold_price_recommendation"]
    assert all(p[c] == "DECIMAL(18,2)" for c in ("recommended_face", "all_in_price", "max_price", "floor", "ceiling"))
    assert gold["gold_allotment_recommendation"]["floor_price"] == "DECIMAL(18,2)"
    j = gold["gold_jurisdiction_rule"]
    assert j["resale_markup_cap_pct"] == j["fee_cap_pct"] == "DECIMAL(9,6)"


def test_no_floating_point_and_no_drop_table(silver, gold):
    for tables in (silver, gold):
        for t, cols in tables.items():
            assert not any(ty in ("DOUBLE", "FLOAT") for ty in cols.values()), t
    for f in DDL_DIR.glob("*.sql"):
        assert "DROP TABLE" not in f.read_text(encoding="utf-8").upper()


def test_configs_load():
    g = load_guardrails()
    assert g == {"max_step_pct": 10, "max_daily_pct": 10, "renewal_cap_pct": 5, "accessible_parity": True,
                 "human_approval": True, "allow_decrease": True, "fee_pct": 12, "max_levels": 6}
    j = {r["state"]: r for r in load_jurisdictions()}
    assert j["JUR-B"]["resale_markup_cap_pct"] == 20 and j["JUR-B"]["fee_cap_pct"] == 10
    assert j["JUR-C"]["resale_markup_cap_pct"] == 10
    assert j["JUR-D"]["resale_markup_cap_pct"] == 10 and "110" in j["JUR-D"]["notes"]
    assert sum(1 for r in j.values() if r["resale_markup_cap_pct"] is None and r["fee_cap_pct"] is None) == 2
    assert all("verify before use" in r["notes"].lower() for r in j.values())


def test_config_validation_rejects_bad_input(tmp_path):
    bad = tmp_path / "g.yaml"
    bad.write_text("max_step_pct: 10\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_guardrails(bad)
    badj = tmp_path / "j.yaml"
    badj.write_text("jurisdictions:\n  - {state: JUR-B, resale_markup_cap_pct: 20, fee_cap_pct: 10, "
                    "all_in_required: null, notes: no caveat}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_jurisdictions(badj)


def test_setup_job_with_fake_spark():
    sys.path.insert(0, str(ROOT / "src"))
    from uc5_venue_studio.jobs import setup

    class Df:
        def __init__(self, log, data):
            self.log, self.data = log, data

        def createOrReplaceTempView(self, name):
            self.log.append(("view", name, len(self.data)))

    class Fake:
        def __init__(self):
            self.log = []

        def sql(self, s):
            self.log.append(("sql", s))
            return self

        def collect(self):
            return [{"tableName": "silver_seats"}] if self.log[-1][1].startswith("SHOW TABLES") else []

        def createDataFrame(self, data, schema=None):
            return Df(self.log, data)

    sp = Fake()
    assert setup.run(sp, "workspace", "cme_uc5") == ["silver_seats"]
    sqls = [x[1] for x in sp.log if x[0] == "sql"]
    assert len([s for s in sqls if s.startswith("CREATE TABLE") and "_ddl_applied" not in s]) == 24
    assert any("ADD CONSTRAINT" in s for s in sqls) and any(s.startswith("INSERT OVERWRITE") for s in sqls)
    assert ("view", "stg_jurisdictions", 6) in sp.log
    assert not any("${" in s for s in sqls) and all("workspace.cme_uc5." in s for s in sqls if s.startswith("CREATE"))
