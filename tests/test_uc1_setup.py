import re
import sys
from pathlib import Path

import pytest

from core.rules_config import load_rules
from core.sqlrun import load_statements, render_sql, split_statements
from core.templates import load_template, validate

ROOT = Path(__file__).resolve().parents[1]
TPL_DIR = ROOT / "src" / "uc1_ad_revenue" / "templates"
DDL_DIR = ROOT / "sql" / "uc1" / "ddl"
BANDS = ROOT / "config" / "uc1" / "tolerance_bands.yaml"

EXPECTED = {
    "orders": ["order_id", "order_line_id", "advertiser_id", "advertiser_name", "agency_id",
               "agency_name", "channel", "product", "guarantee_type", "billing_basis",
               "booked_units", "unit_type", "gross_rate", "rate_type", "start_date", "end_date",
               "agency_commission_pct", "cancellation_notice_days", "cancelled_date",
               "ad_server_line_id"],
    "delivery_1p": ["date", "ad_server_line_id", "placement_id", "impressions", "clicks"],
    "verification_3p": ["date", "ad_server_line_id", "measured_impressions", "ivt_impressions",
                        "viewable_impressions"],
    "as_run": ["air_datetime", "station", "order_line_id", "ad_id", "daypart_booked",
               "daypart_aired", "status", "spot_rate"],
    "invoices": ["invoice_id", "invoice_line_id", "order_line_id", "agency_id", "period_start",
                 "period_end", "billed_units", "billed_amount", "billing_basis_used", "rate_used",
                 "commission_pct_used", "credit_memo_flag"],
    "payments": ["payment_id", "payment_date", "payer_id", "amount", "remittance_invoice_id"],
    "makegoods": ["makegood_id", "order_line_id", "units", "scheduled_date", "window_end_date", "shortfall_period", "credit_memo_id"],
    "io_amendment": ["order_line_id", "effective_date", "field", "old_value", "new_value"],
    "fee_waiver": ["order_line_id", "waiver_type", "signed_date"],
    "credit_memo": ["credit_memo_id", "order_line_id", "invoice_period", "credit_date", "amount", "reverses_credit_memo_id"],
    "vendor_outage": ["vendor", "start_date", "end_date"],
}
COMPAT = {"string": ("STRING",), "int": ("BIGINT", "INT"), "decimal": ("DECIMAL",),
          "date": ("DATE",), "timestamp": ("TIMESTAMP",), "bool": ("BOOLEAN",)}
# optional columns added by hard mode (U1-3c): vendor / file_version, contract terms and approvals for the blind decoys
HARD_EXTRA = {'orders': ['billing_cap_pct', 'bonus_units', 'early_pay_discount_pct', 'early_pay_days', 'payment_tolerance_pct', 'cancelled_by'], 'verification_3p': ['vendor', 'file_version'], 'invoices': ['invoice_date'], 'payments': ['deduction_amount', 'deduction_reason'], 'makegoods': ['approved_daypart', 'approval_type', 'approved_date']}
EXPECTED_DEC = {"billed_amount": "DECIMAL(18,2)", "amount": "DECIMAL(18,2)",
                "gross_rate": "DECIMAL(18,6)", "rate_used": "DECIMAL(18,6)", "spot_rate": "DECIMAL(18,6)",
                "agency_commission_pct": "DECIMAL(9,6)", "commission_pct_used": "DECIMAL(9,6)"}


def parse_ddl(text: str) -> dict[str, dict[str, str]]:
    """{table: {column: type}} from CREATE TABLE statements (handles DECIMAL(p,s))."""
    tables = {}
    for stmt in split_statements(render_sql(text, {"catalog": "c", "schema": "s"})):
        m = re.match(r"CREATE TABLE IF NOT EXISTS c\.s\.(\w+) \(", stmt)
        assert m, stmt[:80]
        start, depth, i = m.end(), 1, m.end()
        while depth:
            depth += {"(": 1, ")": -1}.get(stmt[i], 0)
            i += 1
        body = stmt[start:i - 1]
        parts, buf, depth, quote = [], "", 0, False
        for ch in body:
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
            if p.upper().startswith("CONSTRAINT"):
                continue
            name, rest = p.split(None, 1)
            cols[name] = re.match(r"(\w+(?:\(\d+,\d+\))?)", rest).group(1).upper()
        tables[m.group(1)] = cols
    return tables


def apply_alters(tables, only=("silver_",)):
    """Apply ADD COLUMN / RENAME COLUMN from the numbered ALTER files (in order) to a parsed schema."""
    for f in sorted(DDL_DIR.glob("*.sql")):
        for stmt in split_statements(render_sql(f.read_text(encoding="utf-8"), {"catalog": "c", "schema": "s"})):
            m = re.match(r"ALTER TABLE c\.s\.(\w+) ADD COLUMN (\w+) (\w+(?:\(\d+,\d+\))?)", stmt)
            if m and m.group(1).startswith(only):
                tables[m.group(1)][m.group(2)] = m.group(3).upper()
            m = re.match(r"ALTER TABLE c\.s\.(\w+) ADD COLUMNS \((.*)\)$", stmt, re.S)       # ADD COLUMNS (a T COMMENT '..', b T ..)
            if m and m.group(1).startswith(only) and m.group(1) in tables:      # tables created outside 10_silver.sql (the PDF tables) are not in this schema map
                for col, typ in re.findall(r"(\w+) (\w+(?:\(\d+,\d+\))?) COMMENT", m.group(2)):
                    tables[m.group(1)][col] = typ.upper()
            m = re.match(r"ALTER TABLE c\.s\.(\w+) RENAME COLUMN (\w+) TO (\w+)", stmt)
            if m and m.group(1).startswith(only):
                t = tables[m.group(1)]
                tables[m.group(1)] = {(m.group(3) if k == m.group(2) else k): v for k, v in t.items()}
    return tables


@pytest.fixture(scope="module")
def silver():
    t = parse_ddl((DDL_DIR / "10_silver.sql").read_text(encoding="utf-8"))
    t.update(parse_ddl(re.sub(r"ALTER TABLE.*?;", "", (DDL_DIR / "98_contract_sources.sql").read_text(encoding="utf-8"), flags=re.S)))   # new tables; its ALTER is applied below
    return apply_alters(t)


@pytest.fixture(scope="module")
def gold():
    return parse_ddl((DDL_DIR / "20_gold.sql").read_text(encoding="utf-8"))


def test_all_templates_present_and_columns_match_spec():
    found = {p.stem for p in TPL_DIR.glob("*.yaml")}
    assert found == set(EXPECTED)
    for name, cols in EXPECTED.items():
        t = load_template(TPL_DIR / f"{name}.yaml")
        assert t.name == name and [c for c in t.names if c not in HARD_EXTRA.get(name, [])] == cols and set(t.names) - set(cols) == set(HARD_EXTRA.get(name, []))
        assert all(c.description for c in t.columns)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_template_has_matching_silver_columns(name, silver):
    t = load_template(TPL_DIR / f"{name}.yaml")
    table = silver[f"silver_{name}"]
    for c in t.columns:
        assert c.name in table, f"{name}.{c.name} missing from silver_{name}"
        assert table[c.name].startswith(COMPAT[c.type]), (name, c.name, c.type, table[c.name])
        if c.type == "decimal":
            assert table[c.name] == f"DECIMAL({c.precision},{c.scale})", c.name
        if c.name in EXPECTED_DEC:
            assert table[c.name] == EXPECTED_DEC[c.name], c.name


def test_no_floating_point_in_silver_or_gold(silver, gold):
    for tables in (silver, gold):
        for t, cols in tables.items():
            for c, ty in cols.items():
                if c in ("confidence", "priority_score"):
                    continue
                assert ty not in ("DOUBLE", "FLOAT"), (t, c)


def test_gold_tables(gold):
    led = gold["gold_revenue_ledger"]
    assert list(led) == ["order_line_id", "invoice_period", "booked_amt", "served_amt",
                         "verified_amt", "billable_amt", "billed_amt", "paid_amt", "gap_amt",
                         "gap_code", "gap_reason", "confidence", "status", "priority_score",
                         "updated_at"]
    assert led["invoice_period"] == "DATE" and led["gap_amt"] == "DECIMAL(18,2)"
    assert list(gold["gold_gap_findings"]) == ["finding_id", "order_line_id", "invoice_period",
                                                "gap_code", "gap_amt", "evidence", "band",
                                                "confidence", "created_at"]
    assert list(gold["silver_mapping_queue"]) == ["source", "source_key", "reason", "created_at"]


def test_sqlrun():
    assert render_sql("a ${x}.${y}", {"x": "1", "y": "2"}) == "a 1.2"
    with pytest.raises(KeyError):
        render_sql("${nope}", {})
    sql = "-- c;\nCREATE TABLE t (a STRING COMMENT 'x;y');\n\nSELECT 1;\n"
    assert split_statements(sql) == ["CREATE TABLE t (a STRING COMMENT 'x;y')", "SELECT 1"]


def test_setup_job_runs_all_ddl_with_fake_spark():
    sys.path.insert(0, str(ROOT / "src"))
    from uc1_ad_revenue.jobs import setup

    class Fake:
        def __init__(self):
            self.sql_log = []

        def sql(self, s):
            self.sql_log.append(s)
            return self

        def collect(self):
            return [{"tableName": "silver_orders"}] if self.sql_log[-1].startswith("SHOW TABLES") else []

    sp = Fake()
    assert setup.run(sp, "workspace", "cme_uc1") == ["silver_orders"]
    creates = [s for s in sp.sql_log if s.startswith("CREATE TABLE")]
    assert len([s for s in creates if "_ddl_applied" not in s]) == 26 and len([s for s in sp.sql_log if "ADD CONSTRAINT" in s]) == 11
    assert all("workspace.cme_uc1." in s for s in creates) and all("workspace.cme_uc1." in s for s in creates)
    assert not any("${" in s for s in sp.sql_log)


def test_constraints_skip_existing_but_raise_other_errors():
    sys.path.insert(0, str(ROOT / "src"))
    from uc1_ad_revenue.jobs import setup

    class Fake:
        def __init__(self, err):
            self.err = err

        def sql(self, s):
            if "ADD CONSTRAINT" in s and self.err:
                raise RuntimeError(self.err)
            return self

        def collect(self):
            return []

    assert setup.run(Fake("[DELTA_CONSTRAINT_ALREADY_EXISTS] Constraint x already exists"), "c", "s") == []
    with pytest.raises(RuntimeError):
        setup.run(Fake("syntax error near CHECK"), "c", "s")


def test_enum_validation_on_orders():
    import pandas as pd
    t = load_template(TPL_DIR / "orders.yaml")
    row = {"order_id": "O1", "order_line_id": "O1-1", "advertiser_id": "A", "channel": "radio",
           "guarantee_type": "guaranteed", "billing_basis": "3p", "booked_units": "10",
           "unit_type": "impressions", "gross_rate": "5", "rate_type": "cpm",
           "start_date": "2026-01-01", "end_date": "2026-02-01"}
    clean, rej = validate(pd.DataFrame([row, {**row, "channel": "ctv"}]), t)
    assert len(clean) == 1 and "not in linear|ctv|digital_video" in rej.loc[0, "reject_reason"]


def test_tolerance_bands_load_and_complete():
    r = load_rules(BANDS)
    assert set(r.tiered) == {"p1_vs_p3", "delivery_vs_booked", "billed_vs_billable", "paid_vs_billed"}
    for name, b in r.tiered.items():
        assert b.is_complete, name
    assert [t.factor for t in r.recoverability] == [1.0, 0.7, 0.4, 0.1]
    assert r.recoverability[-1].below_days is None


def test_band_classification():
    b = load_rules(BANDS).tiered
    p = b["p1_vs_p3"]
    assert [p.classify(x) for x in (0, 5, 5.1, 10, 10.1)] == ["green", "green", "amber", "amber", "red"]
    d = b["delivery_vs_booked"]
    assert [d.classify(x) for x in (100, 120, 99.95, 95, 94.9)] == ["green", "green", "amber", "amber", "red"]
    v = b["billed_vs_billable"]
    assert v.classify(0.4) == "green" and v.classify(3.0, abs_value=0.8) == "green"
    assert v.classify(1.0, abs_value=5) == "amber" and v.classify(2.5, abs_value=50) == "red"
    pb = b["paid_vs_billed"]
    assert pb.classify(0) == "green" and pb.classify(0.8) == "amber" and pb.classify(1.5) == "red"
    assert pb.classify(0.5, days=60) == "red" and pb.classify(0.5, days=59) == "amber"
    assert pb.classify(-2) == "overpaid" and pb.classify(-0.01, days=90) == "overpaid"


def test_recoverability_factor():
    r = load_rules(BANDS)
    assert [r.recoverability_factor(a) for a in (0, 29, 30, 59, 60, 89, 90, 400)] == \
        [1.0, 1.0, 0.7, 0.7, 0.4, 0.4, 0.1, 0.1]


def test_overpaid_not_recoverable():
    r = load_rules(BANDS)
    assert r.recoverable_amount(100.0, "overpaid", 10) == 0.0
    assert r.recoverable_amount(100.0, "red", 10) == 100.0
    assert r.recoverable_amount(100.0, "amber", 45) == 70.0


def test_default_reasoning_effort():
    from types import SimpleNamespace
    from core import llm

    seen = []

    def create(**kw):
        seen.append(kw)
        msg = SimpleNamespace(content="OK")
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)],
                               usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1))

    c = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    llm.call_endpoint("databricks-gpt-oss-120b", [], max_tokens=300, client=c)
    llm.call_endpoint("databricks-gpt-oss-120b", [], max_tokens=300, client=c, reasoning_effort="high")
    llm.call_endpoint("databricks-gpt-oss-120b", [], max_tokens=800, client=c)
    llm.call_endpoint("databricks-llama-4-maverick", [], max_tokens=100, client=c)
    assert seen[0]["extra_body"] == {"reasoning_effort": "low"}
    assert seen[1]["extra_body"] == {"reasoning_effort": "high"}
    assert "extra_body" not in seen[2] and "extra_body" not in seen[3]


def test_band_constraint_widened_with_alter_not_drop_table():
    text = (DDL_DIR / "40_widen_findings_band.sql").read_text(encoding="utf-8")
    stmts = split_statements(render_sql(text, {"catalog": "c", "schema": "s"}))
    assert stmts[0].startswith("ALTER TABLE c.s.gold_gap_findings DROP CONSTRAINT IF EXISTS findings_band_ck")
    assert "'overpaid'" in stmts[1] and "DROP TABLE" not in text.upper()
    for f in DDL_DIR.glob("*.sql"):
        assert "DROP TABLE" not in f.read_text(encoding="utf-8").upper(), f.name


def test_green_constraint_file_and_no_drop_table():
    f = DDL_DIR / "50_findings_band_no_green.sql"
    assert f.exists()
    stmts = split_statements(render_sql(f.read_text(encoding="utf-8"), {"catalog": "c", "schema": "s"}))
    assert "DROP CONSTRAINT IF EXISTS findings_band_ck" in stmts[0]
    assert "band IN ('amber', 'red', 'overpaid')" in stmts[1] and "green" not in stmts[1]
    later = [p for p in sorted(DDL_DIR.glob("*.sql")) if p.name > f.name]  # nothing later may touch the band
    assert not any("findings_band_ck" in p.read_text(encoding="utf-8") for p in later)
    for p in DDL_DIR.glob("*.sql"):
        assert "DROP TABLE" not in p.read_text(encoding="utf-8").upper(), p.name


def test_dq_check_fails_batch_on_null_placement_id():
    import pytest
    from uc1_ad_revenue.jobs.generate import DQ_SQL, run_dq_checks

    class Res:
        def __init__(self, n): self.n = n
        def collect(self): return [{"check_name": "delivery_1p.placement_id is null", "bad_rows": self.n}]

    class Spark:
        def __init__(self, n): self.n, self.sql_seen = n, []
        def sql(self, s): self.sql_seen.append(s); return Res(self.n)

    ok = Spark(0)
    run_dq_checks(ok, {})
    assert "placement_id IS NULL" in ok.sql_seen[0] and DQ_SQL.exists()
    with pytest.raises(SystemExit, match="placement_id"):
        run_dq_checks(Spark(3), {})


def test_ddl_runner_logs_skipped_existing_column(capsys, tmp_path):
    from core.ddl import run_ddl
    (tmp_path / "10.sql").write_text("ALTER TABLE c.s.t ADD COLUMNS (x INT);", encoding="utf-8")

    class Fake:
        def sql(self, s):
            if s.startswith("ALTER"):
                raise RuntimeError("[FIELDS_ALREADY_EXISTS] Column x already exists")
            return self

        def collect(self):
            return []

    run_ddl(Fake(), "c", "s", tmp_path)
    assert "skipped (column exists)" in capsys.readouterr().out


class LedgerSpark:
    """Tiny in-memory stand-in for the parts of Spark the DDL runner touches."""

    def __init__(self, tables=(), constraints=(), columns=()):
        self.tables = set(tables)
        self.constraints = set(constraints)
        self.columns = set(columns)
        self.ledger = []
        self.executed = []
        self.last = ""

    def sql(self, s):
        self.last = s
        if s.startswith("CREATE TABLE IF NOT EXISTS") and "_ddl_applied" in s:
            self.tables.add("_ddl_applied")
        elif s.startswith("INSERT INTO") and "_ddl_applied" in s:
            name, digest = re.findall(r"'([^']*)'", s)[:2]
            self.ledger.append({"file_name": name, "checksum": digest})
        elif not s.startswith(("SELECT", "SHOW", "DESCRIBE")):
            self.executed.append(s)
            m = re.match(r"CREATE TABLE IF NOT EXISTS \S+\.(\w+)", s)
            if m:
                self.tables.add(m.group(1))
        return self

    def collect(self):
        if self.last.startswith("SELECT file_name"):
            return list(self.ledger)
        if self.last.startswith("SHOW TABLES"):
            return [{"tableName": t} for t in sorted(self.tables)]
        if self.last.startswith("SHOW TBLPROPERTIES"):
            return [{"key": f"delta.constraints.{c}", "value": "x"} for c in self.constraints]
        if self.last.startswith("DESCRIBE"):
            return [{"col_name": c} for c in self.columns]
        return []


def _ddl(tmp_path):
    (tmp_path / "10_t.sql").write_text("CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.t (a INT);", encoding="utf-8")
    (tmp_path / "20_c.sql").write_text(
        "ALTER TABLE ${catalog}.${schema}.t ADD CONSTRAINT a_ck CHECK (a > 0);", encoding="utf-8")


def test_ledger_skips_applied_files_on_second_run(tmp_path):
    from core.ddl import run_ddl
    _ddl(tmp_path)
    sp = LedgerSpark()
    run_ddl(sp, "c", "s", tmp_path)
    assert [r["file_name"] for r in sp.ledger] == ["10_t.sql", "20_c.sql"]
    n = len(sp.executed)
    run_ddl(sp, "c", "s", tmp_path)
    assert len(sp.executed) == n and len(sp.ledger) == 2  # nothing re-run, nothing re-recorded


def test_ledger_changed_checksum_fails_loudly(tmp_path):
    from core.ddl import run_ddl
    _ddl(tmp_path)
    sp = LedgerSpark()
    run_ddl(sp, "c", "s", tmp_path)
    (tmp_path / "20_c.sql").write_text("ALTER TABLE c.s.t ADD CONSTRAINT a_ck CHECK (a > 1);", encoding="utf-8")
    with pytest.raises(RuntimeError, match="20_c.sql changed after it was applied"):
        run_ddl(sp, "c", "s", tmp_path)


def test_ledger_backfills_files_whose_effect_is_present(tmp_path):
    from core.ddl import run_ddl
    _ddl(tmp_path)
    (tmp_path / "30_new.sql").write_text("ALTER TABLE ${catalog}.${schema}.t ADD COLUMNS (b INT);", encoding="utf-8")
    sp = LedgerSpark(tables={"t"}, constraints={"a_ck"}, columns={"a"})  # 10 and 20 already in effect, 30 not
    run_ddl(sp, "c", "s", tmp_path)
    assert [r["file_name"] for r in sp.ledger] == ["10_t.sql", "20_c.sql", "30_new.sql"]
    assert [s for s in sp.executed if "a_ck" in s or s.startswith("CREATE TABLE IF NOT EXISTS c.s.t")] == []
    assert any("ADD COLUMNS (b INT)" in s for s in sp.executed)


def test_ledger_no_backfill_on_empty_schema_and_new_file_runs_later(tmp_path):
    from core.ddl import run_ddl
    _ddl(tmp_path)
    sp = LedgerSpark()
    run_ddl(sp, "c", "s", tmp_path)
    assert any("a_ck" in s for s in sp.executed)
    (tmp_path / "30_new.sql").write_text("ALTER TABLE c.s.t ADD COLUMNS (b INT);", encoding="utf-8")
    run_ddl(sp, "c", "s", tmp_path)
    assert [r["file_name"] for r in sp.ledger][-1] == "30_new.sql" and len(sp.ledger) == 3


def test_ledger_narrow_constraint_file_not_rerun_after_backfill():
    """The real uc1 DDL: with every constraint present, 30 and 90 are recorded, not re-run (the 90 re-add bug)."""
    from core.ddl import run_ddl
    names = ["findings_gap_code_ck", "findings_band_ck", "ledger_gap_code_ck", "ledger_status_ck"]
    cols = ["placement_id", "gross_rate", "inferred_match"]
    sp = LedgerSpark(tables={"silver_orders", "gold_gap_findings", "gold_revenue_ledger", "eval_results",
                             "truth_planted_gaps", "silver_delivery_1p", "silver_invoices", "silver_as_run",
                             "silver_payments", "silver_makegoods", "silver_verification_3p",
                             "silver_mapping_queue"}, constraints=names, columns=cols)
    run_ddl(sp, "c", "s", DDL_DIR)
    assert not any("ADD CONSTRAINT" in s or "DROP CONSTRAINT" in s for s in sp.executed)
    assert {r["file_name"] for r in sp.ledger} >= {"30_constraints.sql", "90_constraint_fixes.sql"}


def test_ledger_missing_constraint_only_latest_version_is_added():
    """A schema left half-fixed by an old failed run: gap-code constraint missing. The narrow 30/90 versions are not
    re-added (later files replace them); only the file that carries the final version runs."""
    from core.ddl import run_ddl
    tables = {"silver_orders", "gold_gap_findings", "gold_revenue_ledger", "eval_results", "truth_planted_gaps",
              "silver_delivery_1p", "silver_invoices", "silver_as_run", "silver_payments", "silver_makegoods",
              "silver_verification_3p", "silver_mapping_queue"}
    sp = LedgerSpark(tables=tables, constraints=["findings_band_ck", "ledger_status_ck"],
                     columns=["placement_id", "gross_rate", "inferred_match"])
    run_ddl(sp, "c", "s", DDL_DIR)
    adds = [s for s in sp.executed if "ADD CONSTRAINT" in s]
    assert adds and all("RLIKE" in s for s in adds)
    assert {r["file_name"] for r in sp.ledger} >= {"30_constraints.sql", "90_constraint_fixes.sql"}
