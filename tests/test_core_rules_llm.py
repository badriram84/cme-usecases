import json
from pathlib import Path
from types import SimpleNamespace

from core import llm
from core.rules_config import load_rules

FIX = Path(__file__).parent / "fixtures"
CARD = json.loads((FIX / "case_card.json").read_text())


def test_rules():
    r = load_rules(FIX / "rules.yaml")
    band = r.bands["RATE_MISMATCH"]
    assert band.within(100, 100.005) and band.within(100, 100.4) and not band.within(100, 101)
    short = r.bands["SHORT_DELIVERY"]
    assert short.within(1000, 985) and not short.within(1000, 900)
    g = r.guardrails
    assert g["max_price_change_pct"].check(10) and not g["max_price_change_pct"].check(16)
    assert not g["floor_price"].check(0.5) and g["max_price_change_pct"].action == "block"


def test_build_prompt():
    tpl = 'Explain {advertiser}. Billed {billed}. JSON: {"a": 1} {unknown}\n{case_card}'
    p = llm.build_prompt(tpl, CARD)
    assert "Explain Zorblax Media. Billed 1234.5." in p
    assert '{"a": 1} {unknown}' in p and '"variance": -65.5' in p


def test_estimate_tokens():
    assert llm.estimate_tokens("") == 0
    assert llm.estimate_tokens("abcd") == 1
    assert llm.estimate_tokens("abcde") == 2


def test_number_check_format_tolerant():
    ok, unk = llm.number_check("Billed $1,234.50 vs expected 1300 (variance -65.5) in 2026-01.", CARD)
    assert ok, unk


def test_number_check_flags_invented():
    ok, unk = llm.number_check("Billed 1,234.50 but loss of 4,999 and 12.5%.", CARD)
    assert not ok and unk == [4999.0, 12.5]
    assert llm.number_check("Loss of 7", CARD, allow=[7])[0]


def _fake_client(content, pt=11, ct=3):
    msg = SimpleNamespace(content=content)
    resp = SimpleNamespace(choices=[SimpleNamespace(message=msg)],
                           usage=SimpleNamespace(prompt_tokens=pt, completion_tokens=ct))
    calls = []

    def create(**kw):
        calls.append(kw)
        return resp

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))), calls


def test_call_endpoint_mocked_client():
    c, calls = _fake_client("  OK ")
    r = llm.call_endpoint("ep", [{"role": "user", "content": "hi"}], max_tokens=20, client=c)
    assert r == ("OK", 11, 3) and calls[0]["model"] == "ep" and calls[0]["temperature"] == 0


def test_call_endpoint_block_content():
    c, _ = _fake_client([{"type": "reasoning", "text": "thinking"}, {"type": "text", "text": "OK"}])
    assert llm.call_endpoint("ep", [], client=c).text == "OK"


def test_usage_row_and_log(monkeypatch):
    row = llm.usage_row("t", "m", llm.LLMResult("OK", 5, 2))
    assert set(row) == {"task", "model", "tokens_in", "tokens_out", "ts"}
    captured = {}
    import core.reader as rd

    def fake_write(sp, df, table, mode, schema):
        captured.update(n=len(df), table=table, mode=mode, schema=schema)
        return len(df)

    monkeypatch.setattr(rd, "write_delta", fake_write)
    assert llm.log_usage(None, [row], "workspace.cme_uc1.llm_usage") == 1
    assert captured["mode"] == "append" and captured["schema"] == llm.USAGE_DDL
