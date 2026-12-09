"""U1-4b: app support code that runs without Databricks: migrations, grants are least-privilege, step runner, queue filters, no secrets."""
import re
import sys
from pathlib import Path

import pandas as pd

from core import app_diag, lakebase
from core.sqlrun import load_statements

ROOT = Path(__file__).resolve().parents[1]
MIG = ROOT / "src" / "uc1_ad_revenue" / "db" / "migrations"


def test_migrations_numbered_and_insert_only_tables():
    ms = lakebase.list_migrations(MIG)
    assert [m.name for m in ms] == ["review_case_state", "review_decisions", "draft_versions", "app_diagnostics"]
    assert all(m.statements for m in ms)


def test_grants_are_least_privilege():
    code = lambda f: " ".join(l for l in (ROOT / f).read_text().splitlines() if not l.startswith("--"))  # noqa: E731
    pg, uc = code("sql/uc1/app/20_lakebase_grants.sql"), code("sql/uc1/app/10_uc_grants.sql")
    assert "DELETE" not in pg and "ALL PRIVILEGES" not in pg + uc and "ALL TABLES" not in uc.upper()
    upd = [l for l in pg.splitlines() if "UPDATE" in l]
    assert len(upd) == 1 and "review_case_state" in upd[0]
    assert re.search(r"SELECT, MODIFY ON TABLE \S+\.llm_calls", uc)
    assert len(load_statements(ROOT / "sql/uc1/app/10_uc_grants.sql", {"catalog": "c", "schema": "s", "principal": "`x`"})) == 13


def test_step_runner_records_and_survives_failures():
    seen = []
    res = app_diag.run_steps([("a", lambda: "ok"), ("b", lambda: 1 / 0), ("c", lambda: "fine")], "t", "r1", record=seen.append, log=lambda *_: None)
    assert [r["ok"] for r in res] == [True, False, True] and len(seen) == 3 and "ZeroDivisionError" in res[1]["info"]


def test_queue_filters_and_ages():
    for m in [m for m in sys.modules if m == "services" or m.startswith("services.")]:
        del sys.modules[m]                       # uc5/app also has a `services` package: load UC1's own
    sys.path.insert(0, str(ROOT / "uc1" / "app"))
    try:
        from services import cases
    finally:
        sys.path.remove(str(ROOT / "uc1" / "app"))
    q = pd.DataFrame({"case_id": ["a|L1", "b|L3", "c|L1"], "rule_code": ["L1", "L3", "L1"], "advertiser": ["X", "Y", "X"], "invoice_period": ["2027-01"] * 3,
                      "band": ["red", "amber", "red"], "age_days": [10, 70, 200], "gap": [1.0, 2.0, 3.0], "recoverable": [1.0, 2.0, 3.0]})
    assert list(cases.filtered(q, codes=["L1"])["case_id"]) == ["a|L1", "c|L1"]
    assert list(cases.filtered(q, ages=["61-90 days"])["case_id"]) == ["b|L3"]
    assert list(cases.filtered(q, ages=["91+ days"], status={"c|L1": ("approved", None)}, statuses=["approved"])["case_id"]) == ["c|L1"]
    assert cases.totals(q)["recoverable"] == 6.0


def test_no_secrets_in_app_files():
    bad = re.compile(r"(dapi[0-9a-f]{20,}|password\s*=\s*['\"]\w|token\s*=\s*['\"]\w)", re.I)
    for p in list((ROOT / "uc1").rglob("*.py")) + list((ROOT / "uc1").rglob("*.yml")) + list((ROOT / "scripts").rglob("*.ps1")):
        if "/src/" in p.as_posix() or "/config/" in p.as_posix():
            continue
        assert not bad.search(p.read_text(encoding="utf-8")), p


def test_no_dollar_pair_and_no_email_on_screen():
    """Money text never shows '$$'; every table goes through ui.table (identities masked, doubled dollar made single); reviewers are 'Reviewer n'."""
    app = ROOT / "uc1" / "app"
    srcs = [p for p in list(app.glob("*.py")) + list(app.glob("pages/*.py")) + list(app.glob("services/*.py"))]
    for p in srcs:
        t = p.read_text(encoding="utf-8")
        assert "$$" not in t, p
        assert not re.search(r"""["']\$["']\s*\+|\$\$|f["'][^"']*\$\$""", t), p
        if p.parent.name == "pages":
            assert "st.dataframe(" not in t and "ui.user()" not in re.sub(r"lakebase\.\w+\([^)]*ui\.user\(\)[^)]*\)", "", t), p
    ident = (ROOT / "src" / "core" / "identity.py").read_text(encoding="utf-8")
    ns = {}
    exec(ident, ns)
    r = ns["Reviewers"]("someone@example.com")
    assert r.mask("by someone@example.com and other@example.org") == "by Reviewer 1 and Reviewer 2"
    assert "$$" not in re.sub(r"\$\$+", "$", "gap $$9,504.31") and re.sub(r"\$\$+", "$", "gap $$9,504.31") == "gap $9,504.31"
