"""core.sqlrun.split_statements: apostrophes and semicolons inside comments and string literals."""
from core.sqlrun import split_statements


def test_semicolon_and_apostrophe_in_string_literals():
    got = split_statements("INSERT INTO t VALUES ('a;b', 'it''s'); SELECT \"x;y\"; SELECT `c;d`")
    assert got == ["INSERT INTO t VALUES ('a;b', 'it''s')", 'SELECT "x;y"', "SELECT `c;d`"]


def test_backslash_escaped_quote_in_string():
    assert split_statements(r"SELECT 'it\'s; ok'; SELECT 2") == [r"SELECT 'it\'s; ok'", "SELECT 2"]


def test_comments_with_apostrophes_and_semicolons():
    sql = """-- the vendor's file; sent twice
SELECT 1;  -- trailing note: don't split; here
/* block comment with ' and ;
   over two lines */
SELECT 2 /* inline ; ' */ , 3;
-- last comment's end
"""
    assert split_statements(sql) == ["SELECT 1", "SELECT 2   , 3"]


def test_dashes_inside_a_string_are_not_a_comment():
    assert split_statements("SELECT 'a -- b; c' AS x; SELECT 2") == ["SELECT 'a -- b; c' AS x", "SELECT 2"]


def test_blank_and_trailing_statements_dropped():
    assert split_statements(";; SELECT 1;\n;") == ["SELECT 1"]


def test_every_repo_sql_file_splits_into_balanced_statements():
    from pathlib import Path
    for f in Path(__file__).resolve().parents[1].glob("sql/**/*.sql"):
        for s in split_statements(f.read_text(encoding="utf-8")):
            assert s.count("'") % 2 == 0, f
