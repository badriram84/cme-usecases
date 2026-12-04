"""U5-4b.3: Manifest Studio app. Services with fakes (no network), pages import services only, grants are least-privilege, no secrets."""
import ast
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "uc5" / "app"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(Path(__file__).parent))

from services import cache, lakebase, llm, pricing, session, warehouse  # noqa: E402


def test_ttl_cache_first_then_cached_and_expires():
    cache.clear(); cache.TIMINGS.clear()
    t = [0.0]
    calls = []

    @cache.ttl_cache("x", 10, clock=lambda: t[0])
    def f(a):
        calls.append(a)
        return a * 2
    assert f(2) == 4 and f(2) == 4 and calls == [2]
    t[0] = 11
    assert f(2) == 4 and calls == [2, 2]
    assert [x["kind"] for x in cache.TIMINGS] == ["first", "cached", "first"]


def test_card_hash_is_stable_and_tier_aware():
    c = {"a": 1, "b": [2]}
    assert cache.card_hash(c) == cache.card_hash({"b": [2], "a": 1}) != cache.card_hash(c, "mid")


def test_describe_edits_shows_the_words_behind_every_field():
    sourced = [{"op": "kill_range", "section": {"value": "105", "source": "section 105"}, "reason": {"value": "camera", "source": "the camera"}}]
    d = llm.describe_edits(sourced)[0]
    assert d["title"] == "Kill seats" and {f["field"]: f["from your words"] for f in d["fields"]} == {"section": "section 105", "reason": "the camera"}


def test_block_words_name_the_check_in_plain_words():
    w = llm.block_words(["M1", "M99"])
    assert "overlaps a hold" in w[0] and w[1].startswith("M99")


def test_session_summary_adds_up():
    rows = [dict(tokens_in=10, tokens_out=5, est_dbu=0.1, est_cost=0.007, latency_ms=100), dict(tokens_in=1, tokens_out=2, est_dbu=None, est_cost=None, latency_ms=300)]
    s = session.summarize(rows)
    assert (s["calls"], s["tokens_in"], s["tokens_out"], s["avg_latency_ms"]) == (2, 11, 7, 200) and s["est_dbu"] == pytest.approx(0.1)
    assert session.summarize([])["calls"] == 0


def test_badges_from_card():
    g = lambda fired, capped: {"guardrails": {"fired": fired, "capped": capped}}  # noqa: E731
    assert pricing.badges(g([], False)) == ["within limits"]
    assert pricing.badges(g([], True)) == ["GUARDRAIL_CAPPED"]
    assert pricing.badges(g(["JURISDICTION_CAP"], False)) == ["JURISDICTION_CAP"]


def test_insert_llm_calls_builds_one_escaped_statement(monkeypatch):
    import datetime as dt
    seen = []
    monkeypatch.setattr(warehouse, "run_sql", lambda s, w=None: seen.append(s))
    row = dict(ts=dt.datetime(2026, 12, 3, 1, 2, 3), feature="edits", tier="small", model="m", attempt=1, tokens_in=5, tokens_out=6, latency_ms=7,
               outcome="ok", est_cost=0.001, request_id="o'brien", est_dbu=None)
    assert warehouse.insert_llm_calls([row, row]) == 2 and warehouse.insert_llm_calls([]) == 0
    assert len(seen) == 1 and "'o''brien'" in seen[0] and seen[0].count("TIMESTAMP '2026-12-03 01:02:03'") == 2 and "CAST(NULL AS DECIMAL" in seen[0]


def test_run_sql_types(monkeypatch):
    col = lambda n, t: SimpleNamespace(name=n, type_name=SimpleNamespace(value=t))  # noqa: E731
    resp = SimpleNamespace(status=SimpleNamespace(state=SimpleNamespace(value="SUCCEEDED")), manifest=SimpleNamespace(schema=SimpleNamespace(columns=[col("a", "LONG"), col("b", "DECIMAL"), col("c", "STRING")])),
                           result=SimpleNamespace(data_array=[["1", "2.50", "x"]]))
    w = SimpleNamespace(statement_execution=SimpleNamespace(execute_statement=lambda **k: resp))
    df = warehouse.run_sql("select 1", w=w)
    assert df.a[0] == 1 and df.b[0] == 2.5 and df.c[0] == "x"


def test_record_decision_rejects_other_values():
    with pytest.raises(ValueError):
        lakebase.record_decision("E1", "105", 14, "publish", "u")


def test_rollback_is_a_new_version_copied_from_the_old_one(monkeypatch):
    from uc5_venue_studio.gen.model import build_dataset, load_gen_config
    from uc5_venue_studio.manifest.inputs import inputs_from_dataset
    from uc5_venue_studio.manifest.model import build
    from uc5_venue_studio.manifest.store import MemoryStore
    st = build(next(inputs_from_dataset(build_dataset(load_gen_config(small=True, hard_mode=False), keep_ticketer=True, limit_events=1))))
    ms = MemoryStore()
    v1 = ms.add_version(st.event_id, st)
    st2 = st.copy(); st2.status[0] = "kill"
    v2 = ms.add_version(st2.event_id, st2, parent_version_id=v1.version_id)
    monkeypatch.setattr(lakebase, "store", lambda: ms)
    new = lakebase.rollback(st.event_id, v1.version_id, "tester")
    assert new["version_no"] == 3 and new["parent_version_id"] == v1.version_id and "rollback" in new["note"] and new["status"] == "published"      # a normal version, not a draft
    assert ms.diff(v1.version_id, new["version_id"]) == [] and len(ms.diff(v2.version_id, new["version_id"])) == 1
    assert [v["version_no"] for v in ms.versions(st.event_id)] == [1, 2, 3]       # nothing deleted or overwritten


def test_why_this_price_is_cached_by_card_hash(monkeypatch):
    import uc5_venue_studio.llm.explain as ex
    n = []
    monkeypatch.setattr(ex, "explain", lambda card, cfg, log, request_id=None, tier_name="small": (n.append(1), {"text": "t", "source": "fallback", "reason": "x"})[1])
    monkeypatch.setattr(warehouse, "insert_llm_calls", lambda rows: len(rows))
    llm._WHY.clear()
    card = {"section": "105", "k": 1}
    a, _, c1 = llm.why_this_price(card, "small", "r1")
    b, _, c2 = llm.why_this_price(dict(card), "small", "r2")
    _, _, c3 = llm.why_this_price(card, "mid", "r3")
    assert (c1, c2, c3) == (False, True, False) and len(n) == 2 and a is b


def test_tier_selector_maps_small_and_mid_to_their_own_endpoints_with_no_slot_swap():
    cfg = llm.llm_config()
    assert cfg["tiers"]["small"]["endpoint"] != cfg["tiers"]["mid"]["endpoint"]
    assert llm._check_tier("mid") == "mid" and llm._check_tier("small") == "small"
    with pytest.raises(ValueError):
        llm._check_tier("big")


ALLOWED = {"streamlit", "pandas", "uuid", "ui", "services", "core"}      # core: the generic diagnostics runner only


def test_pages_import_services_only_no_engine_internals():
    files = list((APP / "pages").glob("*.py")) + [APP / "app.py", APP / "ui.py"]
    assert len(files) >= 8
    for p in files:
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for m in mods:
                assert m.split(".")[0] in ALLOWED, f"{p.name} imports {m}"
        assert "uc5_venue_studio" not in p.read_text(encoding="utf-8").replace("uc5_venue_studio-free", "")


def test_services_do_not_import_scorer_or_truth():
    for p in (APP / "services").glob("*.py"):
        bad = [l for l in p.read_text(encoding="utf-8").splitlines() if "import" in l and re.search(r"scoring|simulator|truth|\.gen", l)]
        assert not bad, (p.name, bad)


def test_grants_are_least_privilege():
    uc = (ROOT / "sql/uc5/app/10_uc_grants.sql").read_text(encoding="utf-8")
    pg = (ROOT / "sql/uc5/app/20_lakebase_grants.sql").read_text(encoding="utf-8")
    grants = re.findall(r"^GRANT .*$", uc + pg, re.M)
    assert grants and not re.search(r"ALL PRIVILEGES|ALL TABLES|ALL SEQUENCES|CREATE|DELETE|UPDATE|WITH GRANT|OWNERSHIP", " ".join(grants), re.I)
    assert [g for g in re.findall(r"^GRANT (?:SELECT, )?MODIFY .*$", uc, re.M)] == [f"GRANT SELECT, MODIFY ON TABLE ${{catalog}}.${{schema}}.llm_calls TO ${{principal}};"]
    assert all("ON SCHEMA" in g or "ON TABLE" in g or "ON CATALOG" in g for g in re.findall(r"^GRANT .*$", uc, re.M))
    assert not re.search(r"INSERT[^;]*(venue|configuration|section|seat|event)\b(?!_)", pg.split("price_level")[0].replace("manifest_seat", ""), re.I)


def test_no_secrets_or_hardcoded_workspace_values_in_the_app():
    for p in list(APP.rglob("*.py")) + [APP / "app.yaml", APP / "requirements.txt", ROOT / "uc5/resources/uc5_app.yml"]:
        if p.is_relative_to(APP / "src") or p.is_relative_to(APP / "config"):
            continue
        t = p.read_text(encoding="utf-8")
        assert not re.search(r"dapi[0-9a-f]{20}|client_secret|password\s*=\s*['\"]|token\s*=\s*['\"]|workspace\.cme|8cae1375|databricks-gpt-oss", t, re.I), p.name


def test_requirements_are_pinned():
    for l in (APP / "requirements.txt").read_text().split():
        assert "==" in l, l


def test_migration_007_adds_price_decisions_only():
    from uc5_venue_studio.db.migrate import list_migrations
    m = list_migrations()[6]
    assert m.name == "price_decisions" and "CREATE TABLE price_decisions" in m.sql and "DROP" not in m.sql.upper()
