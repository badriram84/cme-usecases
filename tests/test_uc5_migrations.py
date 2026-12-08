import os
import re
from pathlib import Path

import pytest

from uc5_venue_studio.db import migrate

ROOT = Path(__file__).resolve().parents[1]
MIG_DIR = ROOT / "src" / "uc5_venue_studio" / "db" / "migrations"
TABLES = ["venue", "configuration", "section", "seat", "event", "manifest", "manifest_version",
          "manifest_seat", "price_level", "allotment_decision", "price_decisions", "app_diagnostics"]


def _created(sql):
    return re.findall(r"CREATE TABLE (\w+) \(", sql)


def test_migrations_are_numbered_and_in_order():
    migs = migrate.list_migrations()
    assert [m.version for m in migs] == list(range(1, len(migs) + 1)) and len(migs) >= 4
    assert [p.name for p in sorted(MIG_DIR.glob("*.sql"))] == [m.path.name for m in migs]


def test_migrations_parse_into_statements():
    for m in migrate.list_migrations():
        stmts = m.statements
        assert stmts, m.name
        for s in stmts:
            assert re.match(r"(CREATE TABLE|CREATE INDEX|ALTER TABLE)\b", s), (m.name, s[:60])
            assert s.count("(") == s.count(")"), (m.name, s[:60])
        assert "DROP " not in m.sql.upper()


def test_all_tables_created_once_and_dependencies_come_first():
    created, seen = [], set()
    for m in migrate.list_migrations():
        for stmt in m.statements:
            t = re.match(r"CREATE TABLE (\w+) \(", stmt)
            if t:
                for ref in re.findall(r"REFERENCES (\w+) \(", stmt):
                    assert ref in seen or ref == t.group(1), (m.name, t.group(1), ref)
                seen.add(t.group(1))
                created.append(t.group(1))
    assert sorted(created) == sorted(TABLES) and len(created) == len(set(created))


def test_column_lists_match_spec():
    sql = "\n".join(m.sql for m in migrate.list_migrations())

    def cols(table):
        body = re.search(rf"CREATE TABLE {table} \((.*?)\n\);", sql, re.S).group(1)
        return [ln.split()[0] for ln in body.splitlines()
                if ln.strip() and not ln.strip().startswith(("PRIMARY", "UNIQUE", "CHECK"))]
    assert cols("manifest_version") == ["version_id", "manifest_id", "version_no", "parent_version_id",
                                        "status", "created_by", "note", "created_at"]
    assert cols("manifest_seat") == ["version_id", "seat_id", "status", "hold_party", "kill_reason", "price_level"]
    assert cols("price_level") == ["version_id", "level_no", "face_price", "all_in_price", "max_price", "seats_at_price"]
    assert cols("allotment_decision") == ["decision_id", "event_id", "section", "action", "qty", "floor_price",
                                          "by_date", "rationale", "approver", "status", "decided_at"]
    assert "status IN ('draft', 'published')" in sql
    assert "status IN ('sellable', 'kill', 'hold', 'ada', 'ops')" in sql
    assert "status IN ('proposed', 'approved', 'rejected')" in sql
    assert not re.search(r"\b(real|double precision|float)\b", sql, re.I)  # money and scores are NUMERIC


def test_bad_migration_names_and_gaps_rejected(tmp_path):
    (tmp_path / "001_a.sql").write_text("CREATE TABLE a (id int);", encoding="utf-8")
    (tmp_path / "003_c.sql").write_text("CREATE TABLE c (id int);", encoding="utf-8")
    with pytest.raises(ValueError):
        migrate.list_migrations(tmp_path)
    (tmp_path / "003_c.sql").rename(tmp_path / "oops.sql")
    with pytest.raises(ValueError):
        migrate.list_migrations(tmp_path)


class FakeConn:
    """Records statements; pretends the versions in `applied` are already recorded."""

    def __init__(self, applied=None):
        self.applied = dict(applied or {})
        self.log, self.commits, self.rollbacks = [], 0, 0
        self._rows = []

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        self.log.append(sql)
        if sql.startswith("SELECT version"):
            self._rows = list(self.applied.items())
        if sql.startswith("INSERT INTO schema_migrations"):
            self.applied[params[0]] = params[2]

    def fetchall(self):
        return self._rows

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def test_apply_runs_pending_in_order_without_a_database():
    migs = migrate.list_migrations()
    conn = FakeConn()
    assert migrate.apply_migrations(conn, migs, log=lambda *_: None) == [m.version for m in migs]
    creates = [s for s in conn.log if s.startswith("CREATE TABLE") and "schema_migrations" not in s]
    assert [re.match(r"CREATE TABLE (\w+)", s).group(1) for s in creates] == [
        "venue", "configuration", "section", "seat", "event", "manifest", "manifest_version",
        "manifest_seat", "price_level", "allotment_decision", "price_decisions", "app_diagnostics"]
    again = FakeConn({m.version: m.checksum for m in migs})
    assert migrate.apply_migrations(again, migs, log=lambda *_: None) == []
    assert not any(s.startswith("CREATE TABLE venue") for s in again.log)
    partial = FakeConn({1: migs[0].checksum})
    assert migrate.apply_migrations(partial, migs, log=lambda *_: None) == [2, 3, 4, 5, 6, 7, 8]
    with pytest.raises(RuntimeError):
        migrate.apply_migrations(FakeConn({1: "stale"}), migs, log=lambda *_: None)


def test_cli_list_needs_no_connection(capsys):
    assert migrate.main(["--list"]) == 0
    out = capsys.readouterr().out
    assert "001  venue_seats" in out and "004  allotment_decision" in out and "005  manifest_seat_kill_status_hold_release" in out


def test_lakebase_config_has_no_secret():
    lb = migrate.lakebase_config()
    assert lb["project"] == "cme-studio" and lb["branch"] == "production" and lb["endpoint"] == "primary"
    assert lb["endpoint_path"] == "projects/cme-studio/branches/production/endpoints/primary"
    assert lb["host"].startswith("ep-blue-frost-d8oz12fw.database.us-east-2") and lb["database"] == "databricks_postgres"
    assert lb["sslmode"] == "require" and lb["postgres_version"] == 18
    assert not any(k in lb for k in ("password", "token", "secret"))
    assert "password" not in (ROOT / "config" / "dev.yaml").read_text(encoding="utf-8").lower()


def test_token_comes_from_the_postgres_credential_api_and_is_the_password():
    from types import SimpleNamespace
    calls = []

    def gen(endpoint, **kw):
        calls.append(endpoint)
        return SimpleNamespace(token="tok-123", expire_time=None)

    w = SimpleNamespace(postgres=SimpleNamespace(generate_database_credential=gen))
    lb = migrate.lakebase_config()
    tok = migrate.get_token(lb, workspace_client=w)
    assert tok == "tok-123" and calls == [lb["endpoint_path"]]
    assert "user" not in lb and "@" not in (ROOT / "config" / "dev.yaml").read_text(encoding="utf-8")
    p = migrate.connection_params({**lb, "user": "someone"}, tok)
    assert p["password"] == "tok-123" and p["sslmode"] == "require" and p["user"] == "someone"
    assert p["host"] == lb["host"] and p["dbname"] == "databricks_postgres"
    empty = SimpleNamespace(postgres=SimpleNamespace(generate_database_credential=lambda endpoint, **kw: SimpleNamespace(token=None)))
    with pytest.raises(RuntimeError):
        migrate.get_token(lb, workspace_client=empty)


def test_connect_retries_then_gives_up(monkeypatch):
    attempts = []

    def boom(**params):
        attempts.append(params)
        raise OSError("compute waking up")

    monkeypatch.setattr(migrate, "connect", boom)
    monkeypatch.setattr(migrate.time, "sleep", lambda s: None)
    with pytest.raises(OSError):
        migrate.connect_lakebase(migrate.lakebase_config(), token="t", user="u", tries=3, log=lambda *_: None)
    assert len(attempts) == 3 and all(a["password"] == "t" for a in attempts)


def test_schema_name_is_validated():
    with pytest.raises(ValueError):
        migrate.apply_migrations(FakeConn(), migrate.list_migrations(), schema="x; DROP SCHEMA public")


def test_job_and_resource_wired():
    job = (ROOT / "src/uc5_venue_studio/jobs/lakebase_check.py").read_text(encoding="utf-8")
    res = (ROOT / "uc5/resources/uc5_jobs.yml").read_text(encoding="utf-8")
    assert "run_lakebase(profile=None, user=a.user or None)" in job
    assert "uc5_lakebase_check:" in res and "psycopg[binary]" in res and "databricks-sdk" in res


# The real test talks to Lakebase (token login, own schema `uc5_migration_test`), so it only runs when explicitly
# enabled with CME_TEST_PG=1. Nothing in the default test run opens a connection.
def _pg_available():
    if os.environ.get("CME_TEST_PG") != "1":
        return False
    try:
        import databricks.sdk  # noqa: F401
        import psycopg  # noqa: F401
        return True
    except ImportError:
        return False


@pytest.mark.skipif(not _pg_available(), reason="set CME_TEST_PG=1 (needs databricks-sdk, psycopg and a signed-in cme-free profile)")
def test_apply_against_lakebase():
    from core.config import load_config
    schema = "uc5_migration_test"
    conn = migrate.connect_lakebase(profile=load_config()["workspace"]["profile"])
    try:
        first = migrate.apply_migrations(conn, schema=schema, log=lambda *_: None)
        assert first in ([], [1, 2, 3, 4, 5, 6], [6])                     # [] when an earlier run already applied them
        assert migrate.apply_migrations(conn, schema=schema, log=lambda *_: None) == []   # idempotent
        tables = dict(migrate.table_report(conn, schema))
        assert set(TABLES) | {"schema_migrations"} <= set(tables) and tables["schema_migrations"] == 6
    finally:
        conn.close()


def test_user_resolution_order(monkeypatch):
    from types import SimpleNamespace
    w = SimpleNamespace(current_user=SimpleNamespace(me=lambda: SimpleNamespace(user_name="me@example.test")))
    monkeypatch.delenv("CME_LAKEBASE_USER", raising=False)
    assert migrate.resolve_user({}, workspace_client=w) == "me@example.test"
    monkeypatch.setenv("CME_LAKEBASE_USER", "env@example.test")
    assert migrate.resolve_user({}, workspace_client=w) == "env@example.test"
    assert migrate.resolve_user({}, user="arg@example.test", workspace_client=w) == "arg@example.test"


def test_user_fallback_blank_values_fall_through(monkeypatch):
    """--user (blank from an unset bundle variable) -> CME_LAKEBASE_USER -> current user; the SDK is only asked last."""
    from types import SimpleNamespace
    asked = []
    w = SimpleNamespace(current_user=SimpleNamespace(me=lambda: asked.append(1) or SimpleNamespace(user_name="me@example.test")))
    monkeypatch.setenv("CME_LAKEBASE_USER", "env@example.test")
    assert migrate.resolve_user({}, user="", workspace_client=w) == "env@example.test" and not asked
    assert migrate.resolve_user({}, user="arg@example.test", workspace_client=w) == "arg@example.test" and not asked
    monkeypatch.setenv("CME_LAKEBASE_USER", "")
    assert migrate.resolve_user({}, user=None, workspace_client=w) == "me@example.test" and asked == [1]


def test_connect_uses_resolved_user_and_skips_sdk_when_user_and_token_are_given(monkeypatch):
    seen = {}
    monkeypatch.setattr(migrate, "connect", lambda **p: seen.update(p) or "conn")
    monkeypatch.setattr(migrate, "_client", lambda profile=None: (_ for _ in ()).throw(AssertionError("SDK must not be used")))
    lb = {"host": "h", "database": "d", "endpoint_path": "e"}
    assert migrate.connect_lakebase(lb, token="t", user="arg@example.test") == "conn"
    assert seen["user"] == "arg@example.test" and seen["password"] == "t"
