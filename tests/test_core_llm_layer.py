"""core.llm: tiers, number_check tolerance, parse_json, run_policy retry policy with a mocked client, call log and est_cost."""
from types import SimpleNamespace

import pytest

from core import llm
from core.llm import calls


def _client(replies):
    """Mock chat client: each create() returns the next reply text (or raises the next Exception)."""
    it = iter(replies)
    seen = []

    def create(**kw):
        seen.append(kw)
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
                               choices=[SimpleNamespace(message=SimpleNamespace(content=r))])
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))), seen


def test_tiers_from_config_and_endpoint_override():
    cfg = llm.load_llm_config(endpoints={"small": "ep-x"})
    assert llm.get_tier(cfg, "small").endpoint == "ep-x"
    t = llm.get_tier(cfg, "mid")
    assert t.endpoint == "databricks-gpt-oss-120b" and t.reasoning_effort == "low" and t.max_tokens_in > 0


def test_est_cost_is_null_without_rates_and_computed_with_them():
    cfg = llm.load_llm_config()
    cfg["llm_rates"]["databricks-gpt-oss-20b"] = {"in": None, "out": None}
    assert llm.est_cost(cfg, "databricks-gpt-oss-20b", 1000, 100) is None
    cfg["llm_rates"]["databricks-gpt-oss-20b"] = {"in": 0.5, "out": 2.0}
    cfg["dbu_usd"] = 0.1
    assert llm.est_dbu(cfg, "databricks-gpt-oss-20b", 1_000_000, 500_000) == 1.5
    assert llm.est_cost(cfg, "databricks-gpt-oss-20b", 1_000_000, 500_000) == 0.15
    del cfg["dbu_usd"]
    assert llm.est_cost(cfg, "databricks-gpt-oss-20b", 1_000_000, 500_000) is None


CARD = {"current": 118.0, "recommended": 112.1, "change_pct": -5.0, "days_out": 14, "pace": 0.62}


@pytest.mark.parametrize("text,ok", [
    ("Cut from $118.00 to $112.10, down 5% with 14 days out.", True),
    ("Pace is 0.62 of comparables; drop of 5.0%.", True),
    ("Price goes to $112 (about 5%).", True),                  # rounding to the card's precision
    ("Go to $1,180 for the night.", False),
    ("Drop it by 8%.", False),
    ("Sell 3 more seats.", False),
])
def test_number_check_tolerance(text, ok):
    assert llm.number_check(text, CARD)[0] is ok


def test_parse_json_accepts_fences_and_prose():
    assert llm.parse_json('```json\n[{"a": 1}]\n```') == [{"a": 1}]
    assert llm.parse_json('Sure: [{"a": 1}] done') == [{"a": 1}]
    with pytest.raises(ValueError):
        llm.parse_json("no json here")


def _run(replies, steps, validate=lambda p: [] if isinstance(p, list) else ["not a list"]):
    cfg = llm.load_llm_config()
    log = llm.CallLog(cfg)
    prompts = []

    def build(err):
        prompts.append(err)
        return [{"role": "user", "content": "x" + (f" fix: {err}" if err else "")}]
    client, seen = _client(replies)
    res = llm.run_policy("edits", steps, build, validate, cfg, log, client=client, request_id="r1")
    return res, log, prompts, seen


def test_policy_first_attempt_ok():
    res, log, _, _ = _run(['[{"op": 1}]'], [("small", False), ("small", True), ("mid", True)])
    assert res.ok and res.attempts == 1 and res.tiers == ["small"]
    r = log.rows[0]
    assert (r["feature"], r["tier"], r["attempt"], r["tokens_in"], r["tokens_out"], r["outcome"], r["request_id"]) == ("edits", "small", 1, 100, 20, "ok", "r1")
    assert r["est_cost"] is not None and r["est_cost"] > 0 and r["latency_ms"] >= 0


def test_policy_escalates_small_then_small_with_error_then_mid():
    res, log, prompts, seen = _run(["garbage", '{"x": 1}', "[]"], [("small", False), ("small", True), ("mid", True)])
    assert res.ok and res.attempts == 3 and res.tiers == ["small", "small", "mid"]
    assert [r["outcome"] for r in log.rows] == ["invalid", "invalid", "ok"]
    assert prompts[0] is None and "not valid JSON" in prompts[1] and "not a list" in prompts[2]   # the error goes into the retry prompt
    assert seen[2]["model"] == "databricks-gpt-oss-120b"
    assert "extra_body" in seen[0] and seen[0]["extra_body"]["reasoning_effort"] == "low"


def test_policy_gives_up_after_all_steps_and_logs_endpoint_errors():
    res, log, _, _ = _run([RuntimeError("503"), "nope", "nope"], [("small", False), ("small", True), ("mid", True)])
    assert not res.ok and res.attempts == 3 and res.error
    assert log.rows[0]["outcome"] == "error:RuntimeError" and log.rows[0]["tokens_in"] == 0
    assert [r["attempt"] for r in log.rows] == [1, 2, 3]


def test_call_log_flush_writes_est_dbu_only_when_the_column_exists(monkeypatch, tmp_path):
    import core.reader as reader
    got = {"sql": []}

    class _DF:
        def createOrReplaceTempView(self, name):
            got["view"] = name

    monkeypatch.setattr(reader, "to_spark_df", lambda spark, df, ddl: got.update(cols=list(df.columns), ddl=ddl) or _DF())
    f = tmp_path / "w.sql"
    f.write_text("INSERT INTO ${catalog}.${schema}.llm_calls (a${est_dbu_col}) SELECT a${est_dbu_sel} FROM stg_llm_calls;", encoding="utf-8")
    for cols, want in ((["ts", "est_dbu"], "INSERT INTO c.s.llm_calls (a, est_dbu) SELECT a, CAST(est_dbu AS DECIMAL(18,6)) FROM stg_llm_calls"),
                       (["ts"], "INSERT INTO c.s.llm_calls (a) SELECT a FROM stg_llm_calls")):
        got["sql"].clear()
        spark = SimpleNamespace(sql=lambda q: got["sql"].append(q), table=lambda name: SimpleNamespace(columns=cols))
        log = llm.CallLog(llm.load_llm_config())
        log.add("explain", "small", "m", 1, 10, 5, 12, "ok")
        assert log.flush(spark, f, {"catalog": "c", "schema": "s"}) == 1
        assert got["view"] == "stg_llm_calls" and got["sql"] == [want]
    assert got["cols"][-3:] == ["request_id", "est_dbu", "run_id"]
    assert calls.LLM_CALLS_DDL.startswith("ts TIMESTAMP, feature STRING")
