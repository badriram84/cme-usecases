"""U5-D1 demo prep: pipeline job shape, reviewer labels, no '$$', timeouts, probes, provenance can never be applied, per-feature output budget, key v4 file."""
import json
import re
import sys
import time
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "uc5" / "app"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(Path(__file__).parent))

from core import llm  # noqa: E402
from core import identity  # noqa: E402
from services import llm as svc, probes, timeouts  # noqa: E402
from uc5_venue_studio.gen.model import build_dataset, load_gen_config  # noqa: E402
from uc5_venue_studio.llm.edits import propose_edits  # noqa: E402
from uc5_venue_studio.manifest.inputs import inputs_from_dataset  # noqa: E402
from uc5_venue_studio.manifest.model import build  # noqa: E402
from uc5_venue_studio.manifest.store import MemoryStore  # noqa: E402

TODAY = date(2026, 12, 3)
CFG = llm.load_llm_config()
PAGES = sorted((APP / "pages").glob("*.py"))


def test_pipeline_job_chains_the_existing_task_code_in_order():
    j = yaml.safe_load((ROOT / "uc5/resources/uc5_pipeline.yml").read_text(encoding="utf-8"))["resources"]["jobs"]["uc5_pipeline"]
    tasks = j["tasks"]
    assert [t["description"] for t in tasks] == ["Generate season data", "Build seat manifests", "Forecast sales", "Recommend prices", "Plan allotments", "Score against truth"]
    assert [t.get("depends_on", [{}])[0].get("task_key") for t in tasks][1:] == [t["task_key"] for t in tasks][:-1]
    assert [Path(t["spark_python_task"]["python_file"]).name for t in tasks] == ["generate.py", "build_manifest.py", "forecast.py", "price.py", "allot.py", "score.py"]
    assert all(re.fullmatch(r"[A-Za-z0-9_]+", t["task_key"]) for t in tasks)
    single = yaml.safe_load((ROOT / "uc5/resources/uc5_jobs.yml").read_text(encoding="utf-8"))["resources"]["jobs"]
    for name in ("uc5_generate", "uc5_build_manifest", "uc5_forecast", "uc5_price", "uc5_allot", "uc5_score"):
        assert name in single                                   # the single development jobs stay


def test_dashboard_has_eight_datasets_and_every_query_names_a_real_table():
    d = json.loads((ROOT / "uc5/dashboards/season_view.lvdash.json").read_text(encoding="utf-8"))
    assert len(d["datasets"]) == 8 and len(d["pages"][0]["layout"]) >= 6
    res = yaml.safe_load((ROOT / "uc5/resources/uc5_dashboard.yml").read_text(encoding="utf-8"))["resources"]["dashboards"]["uc5_season_view"]
    assert res["dataset_catalog"] == "${var.catalog}" and res["dataset_schema"] == "${var.schema}"      # no catalog or schema in the queries
    assert not re.search(r"\bworkspace\.|cme_uc5", json.dumps(d))


def test_ddl_comments_every_silver_and_gold_table():
    made = set()
    for f in (ROOT / "sql/uc5/ddl").glob("*.sql"):
        made |= set(re.findall(r"CREATE TABLE IF NOT EXISTS \$\{catalog\}\.\$\{schema\}\.((?:silver|gold)_\w+)", f.read_text(encoding="utf-8")))
    text = (ROOT / "sql/uc5/ddl/97_table_comments_tags.sql").read_text(encoding="utf-8")
    assert len(made) >= 18
    for t in made:
        assert f"COMMENT ON TABLE ${{catalog}}.${{schema}}.{t} IS" in text and re.search(rf"{t} SET TAGS \('use_case' = 'venue_pricing_studio', 'layer' = '(silver|gold)', 'data' = 'synthetic'\)", text), t


def test_reviewer_labels_hide_every_email():
    r = identity.Reviewers("someone@example.org")
    assert r.label("someone@example.org") == "Reviewer 1" and r.label("other@example.org") == "Reviewer 2"
    assert r.mask("v3 (draft, someone@example.org) and other@example.org and x") == "v3 (draft, Reviewer 1) and Reviewer 2 and x"
    import pandas as pd
    df = r.mask_frame(pd.DataFrame({"by": ["someone@example.org", "llm_demo"], "n": [1, 2], "note": ["from third@example.org", None]}))
    assert df["by"].tolist() == ["Reviewer 1", "llm_demo"] and df["note"][0] == "from Reviewer 3" and df["n"].tolist() == [1, 2]


def test_pages_never_print_an_identity_or_an_unmasked_table():
    for p in PAGES:
        src = p.read_text(encoding="utf-8")
        assert "st.dataframe(" not in src and "st.table(" not in src, p.name      # every table goes through ui.table (masked)
        for line in src.splitlines():
            if re.search(r"\bst\.\w+\(", line) and "ui.user()" in line:
                raise AssertionError(f"{p.name} shows ui.user(): {line}")
    assert "st.dataframe(st.dataframe" not in (APP / "ui.py").read_text(encoding="utf-8")


def test_no_double_dollar_in_any_app_text():
    files = list(APP.glob("*.py")) + list((APP / "services").glob("*.py")) + PAGES + list((ROOT / "config/uc5").glob("*.yaml")) + [ROOT / "config/llm.yaml"]
    files += list((ROOT / "src/uc5_venue_studio/llm").glob("*.py")) + list((ROOT / "src/uc5_venue_studio/templates").rglob("*.*"))
    for f in files:
        assert "$$" not in f.read_text(encoding="utf-8", errors="ignore"), f


def test_dollars_helper_escapes_pairs():
    assert identity.dollars("from $10 to $12") == "from \\$10 to \\$12"


def test_timeout_helper_returns_without_waiting():
    t0 = time.perf_counter()
    done, got = timeouts.run_with_timeout(lambda: time.sleep(1.5) or 1, 0.1)
    assert (done, got) == (False, None) and time.perf_counter() - t0 < 1.0
    assert timeouts.run_with_timeout(lambda: 7, 2) == (True, 7)
    with pytest.raises(ZeroDivisionError):
        timeouts.run_with_timeout(lambda: 1 / 0, 2)


@pytest.fixture(scope="module")
def state():
    ds = build_dataset(load_gen_config(small=True, hard_mode=False), keep_ticketer=True, limit_events=1)
    return build(next(inputs_from_dataset(ds)))


def _free(state):
    m = state.seatmap
    return next((sec, row) for sec in sorted(m.sections) for row in "BCDGHK" if (sec, row, 8) in m.by_seat and all(state.status[m.by_seat[(sec, row, n)]] == "sellable" for n in range(5, 9)))


def _client(reply):
    def create(**kw):
        create.seen.append(kw)
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=300, completion_tokens=40), choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])
    create.seen = []
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))), create.seen


def _kill_reply(sec, row, source_for_reason="the camera"):
    f = lambda v, s: {"value": v, "source": s}      # noqa: E731
    return json.dumps([{"op": "kill_range", "section": f(sec, f"section {sec}"), "row": f(row, f"row {row}"), "seat_from": f(5, "seats 5 to 8"),
                        "seat_to": f(8, "seats 5 to 8"), "reason": f("camera", source_for_reason)}])


def test_edit_with_failed_provenance_is_never_applied(state):
    sec, row = _free(state)
    text = f"Kill section {sec} row {row} seats 5 to 8 for the camera."
    store = MemoryStore()
    vid = store.add_version(state.event_id, state, created_by="t").version_id
    # 1) the model quotes words that are not in the request: no preview, and even confirm=True saves nothing
    client, _ = _client(_kill_reply(sec, row, "because of the moon"))
    p = propose_edits(store, vid, text, today=TODAY, llm_cfg=CFG, log=llm.CallLog(CFG), client=client, confirm=True)
    assert p.status != "applied" and p.version is None and len(store.versions(state.event_id)) == 1
    # 2) a good preview whose source words are then tampered with: the app's apply step re-traces every field and refuses
    client, _ = _client(_kill_reply(sec, row))
    good = propose_edits(store, vid, text, today=TODAY, llm_cfg=CFG, log=llm.CallLog(CFG), client=client)
    assert good.status == "preview"
    forged = replace(good, text="Kill the first rows of the lower bowl")
    with pytest.raises(ValueError, match="cannot be traced"):
        svc.apply_edit(store, vid, forged, "t", today=TODAY)
    # 3) anything that is not a clean preview is refused, whatever it carries
    for status in ("clarify", "blocked", "rephrase", "applied"):
        with pytest.raises(ValueError, match="only a clean preview"):
            svc.apply_edit(store, vid, replace(good, status=status), "t", today=TODAY)
    assert len(store.versions(state.event_id)) == 1
    assert svc.apply_edit(store, vid, good, "t", today=TODAY)["version_no"] == 2       # the untampered preview still applies


def test_edit_budget_is_350_from_config_and_reported_per_call(state):
    assert CFG["features"]["edits"]["max_tokens_out"] == 350
    sec, row = _free(state)
    store = MemoryStore()
    vid = store.add_version(state.event_id, state, created_by="t").version_id
    client, seen = _client(_kill_reply(sec, row))
    log = llm.CallLog(CFG)
    propose_edits(store, vid, f"Kill section {sec} row {row} seats 5 to 8 for the camera.", today=TODAY, llm_cfg=CFG, log=log, client=client)
    assert seen and all(k["max_tokens"] == 350 for k in seen) and all(r["max_out"] == 350 for r in log.rows)
    log2 = llm.CallLog(CFG)                                          # a feature with no entry keeps its tier's cap
    llm.run_policy("other_feature", [("small", False)], lambda e: [{"role": "user", "content": "x"}], lambda p: [], CFG, log2, client=_client("[]")[0])
    assert log2.rows[0]["max_out"] == CFG["tiers"]["small"]["max_tokens_out"]


def test_probes_pass_only_on_a_permission_answer():
    class Denied(Exception):
        sqlstate = "42501"
    def deny(): raise Denied("permission denied for table x")           # noqa: E701
    def allow(): return None                                             # noqa: E704
    def broken(): raise RuntimeError("relation does not exist")         # noqa: E704
    assert probes._blocked(deny, "x").startswith("blocked, as intended")
    with pytest.raises(RuntimeError, match="NOT BLOCKED"):
        probes._blocked(allow, "x")
    with pytest.raises(RuntimeError, match="probe error"):
        probes._blocked(broken, "x")
    assert probes.is_denied(Exception("PERMISSION_DENIED: User does not have MODIFY on Table")) and not probes.is_denied(Exception("table not found"))
    assert len(probes.steps()) == len(probes.LAKEBASE_PROBES) + len(probes.DELTA_PROBES)
    for _, sql in probes.LAKEBASE_PROBES:
        assert re.search(r"WHERE false$", sql)                          # never touches a row, even if it were allowed


def test_key_v4_is_a_separate_file_and_v3_is_untouched():
    k = json.loads((ROOT / "tests/golden/uc5_edits_key_v4.json").read_text(encoding="utf-8"))["amendments"]
    assert k["H19"]["expected_op_0"] == {"party": "team"} and k["W02"]["expected_op_0"] == {"reason": "other"} and k["W02"]["note"] == "lighting rig"
    v3 = {json.loads(line)["id"]: json.loads(line) for line in (ROOT / "tests/golden/uc5_edits_holdout_v3.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()}
    assert v3["W02"]["expected"][0]["reason"] == "sightline"             # the v3 key as scored stays as it was
