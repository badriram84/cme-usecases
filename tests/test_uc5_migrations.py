import os
import re
from pathlib import Path

import pytest

from uc5_venue_studio.db import migrate

ROOT = Path(__file__).resolve().parents[1]
MIG_DIR = ROOT / "src" / "uc5_venue_studio" / "db" / "migrations"
TABLES = ["venue", "configuration", "section", "seat", "event", "manifest", "manifest_version",
          "manifest_seat", "price_level", "allotment_decision"]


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
        "manifest_seat", "price_level", "allotment_decision"]
    again = FakeConn({m.version: m.checksum for m in migs})
    assert migrate.apply_migrations(again, migs, log=lambda *_: None) == []
    assert not any(s.startswith("CREATE TABLE venue") for s in again.log)
    partial = FakeConn({1: migs[0].checksum})
    assert migrate.apply_migrations(partial, migs, log=lambda *_: None) == [2, 3, 4]
    with pytest.raises(RuntimeError):
        migrate.apply_migrations(FakeConn({1: "stale"}), migs, log=lambda *_: None)


def test_cli_list_needs_no_connection(capsys):
    assert migrate.main(["--list"]) == 0
    out = capsys.readouterr().out
    assert "001  venue_seats" in out and "004  allotment_decision" in out


# Real Postgres tests only run when explicitly enabled (CME_TEST_PG=1) and psycopg is installed:
# nothing in the default test run opens a connection.
def _pg_available():
    if os.environ.get("CME_TEST_PG") != "1":
        return False
    try:
        import psycopg  # noqa: F401
        return True
    except ImportError:
        try:
            import psycopg2  # noqa: F401
            return True
        except ImportError:
            return False


@pytest.mark.skipif(not _pg_available(), reason="set CME_TEST_PG=1 with a local Postgres (PG* env vars) and psycopg")
def test_apply_against_local_postgres():
    schema = "uc5_migration_test"
    conn = migrate.connect()
    try:
        cur = conn.cursor()
        cur.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        conn.commit()
        assert migrate.apply_migrations(conn, schema=schema, log=lambda *_: None) == [1, 2, 3, 4]
        assert migrate.apply_migrations(conn, schema=schema, log=lambda *_: None) == []
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s", (schema,))
        assert set(TABLES) <= {r[0] for r in cur.fetchall()}
    finally:
        conn.rollback()
        conn.cursor().execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        conn.commit()
        conn.close()
