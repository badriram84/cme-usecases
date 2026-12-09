"""One call function (prompt in, parsed JSON out) with a retry policy, token and latency capture, and the llm_calls log."""
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from core.llm import base
from core.llm.tiers import est_cost, est_dbu, get_tier

LLM_CALLS_DDL = ("ts TIMESTAMP, feature STRING, tier STRING, model STRING, attempt INT, tokens_in INT, tokens_out INT, "
                 "latency_ms INT, outcome STRING, est_cost DOUBLE, request_id STRING, est_dbu DOUBLE, run_id STRING")
LLM_CALLS_COLS = [c.split()[0] for c in LLM_CALLS_DDL.split(", ")]


def parse_json(text: str):
    """JSON from a reply: plain, in a code fence, or the first balanced array/object inside prose. Raises ValueError."""
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(t)
    except ValueError:
        pass
    for open_, close in (("[", "]"), ("{", "}")):
        i, j = t.find(open_), t.rfind(close)
        if 0 <= i < j:
            try:
                return json.loads(t[i:j + 1])
            except ValueError:
                continue
    raise ValueError("the reply is not valid JSON")


class CallLog:
    """Rows for the per-use-case Delta table llm_calls; flush() appends them."""

    def __init__(self, cfg: dict, run_id: str | None = None):
        self.cfg, self.rows, self.max_out, self.run_id = cfg, [], None, run_id      # max_out = the output budget of the call being logged (run_policy sets it)

    def add(self, feature, tier, model, attempt, tokens_in, tokens_out, latency_ms, outcome, request_id=None):
        self.rows.append({"ts": datetime.now(timezone.utc).replace(tzinfo=None), "feature": feature, "tier": tier, "model": model,
                          "attempt": int(attempt), "tokens_in": int(tokens_in), "tokens_out": int(tokens_out), "latency_ms": int(latency_ms),
                          "outcome": outcome, "est_cost": est_cost(self.cfg, model, tokens_in, tokens_out), "request_id": request_id,
                          "est_dbu": est_dbu(self.cfg, model, tokens_in, tokens_out), "max_out": self.max_out, "run_id": self.run_id})

    def flush(self, spark, insert_sql: str, values: dict) -> int:
        """Stage the rows as the temp view stg_llm_calls and run the use case's INSERT file. est_dbu and run_id are written only when the table has the
        column: the INSERT file takes ${est_dbu_col} / ${est_dbu_sel} / ${run_id_col} / ${run_id_sel}, empty or filled here."""
        import pandas as pd
        from core.reader import to_spark_df
        from core.sqlrun import load_statements
        if not self.rows:
            return 0
        to_spark_df(spark, pd.DataFrame(self.rows, columns=LLM_CALLS_COLS), LLM_CALLS_DDL).createOrReplaceTempView("stg_llm_calls")
        cols = spark.table(f"{values['catalog']}.{values['schema']}.llm_calls").columns
        has, run = "est_dbu" in cols, "run_id" in cols       # a numbered ALTER not applied yet = column absent: the INSERT file takes empty placeholders
        values = {**values, "est_dbu_col": ", est_dbu" if has else "", "est_dbu_sel": ", CAST(est_dbu AS DECIMAL(18,6))" if has else "",
                  "run_id_col": ", run_id" if run else "", "run_id_sel": ", run_id" if run else ""}
        for stmt in load_statements(insert_sql, values):
            spark.sql(stmt)
        return len(self.rows)


class Escalate(Exception):
    """Raised by validate(): the reply is not accepted and the policy jumps to the next step that uses `tier` (logged as escalated:<reason>)."""

    def __init__(self, tier: str, reason: str):
        super().__init__(reason)
        self.tier, self.reason = tier, reason


@dataclass
class PolicyResult:
    parsed: object = None
    ok: bool = False
    error: str | None = None
    attempts: int = 0
    tiers: list = field(default_factory=list)


def run_policy(feature: str, steps: list, build_messages, validate, cfg: dict, log: CallLog, client=None,
               request_id: str | None = None, max_out: int | None = None, clock=time.perf_counter) -> PolicyResult:
    """Walk `steps` = [(tier, with_error_feedback), ...] until one reply parses as JSON and `validate(parsed)` returns no errors.
    build_messages(error_or_None) -> chat messages; validate(parsed) -> list of error strings (also raise ValueError for bad shape).
    Every attempt is logged (outcome ok / invalid / error:<type>). A failed attempt's errors go into the next prompt when its step asks."""
    res, last, jump = PolicyResult(), None, None
    cap = max_out or ((cfg.get("features") or {}).get(feature) or {}).get("max_tokens_out")      # per-feature output budget (config/llm.yaml `features:`)
    for n, (tier_name, feedback) in enumerate(steps, 1):
        if jump and tier_name != jump:
            continue
        jump = None
        tier = get_tier(cfg, tier_name)
        log.max_out = int(cap or tier.max_tokens_out)
        msgs = build_messages(last if feedback else None)
        t0 = clock()
        try:
            r = base.call_endpoint(tier.endpoint, msgs, max_tokens=log.max_out, client=client,
                                   reasoning_effort=tier.reasoning_effort)
        except Exception as e:  # endpoint failure: logged, next step
            last = f"endpoint error {type(e).__name__}"
            log.add(feature, tier_name, tier.endpoint, n, 0, 0, (clock() - t0) * 1000, f"error:{type(e).__name__}", request_id)
            res.attempts, res.error = n, last
            res.tiers.append(tier_name)
            continue
        ms = (clock() - t0) * 1000
        res.attempts = n
        res.tiers.append(tier_name)
        try:
            parsed = parse_json(r.text)
            errs = validate(parsed)
        except Escalate as e:
            jump, last = e.tier, None
            res.error = f"escalated: {e.reason}"
            log.add(feature, tier_name, tier.endpoint, n, r.tokens_in, r.tokens_out, ms, f"escalated:{e.reason}", request_id)
            continue
        except ValueError as e:
            parsed, errs = None, [str(e)]
        if errs:
            last = "; ".join(errs)
            res.error = last
            log.add(feature, tier_name, tier.endpoint, n, r.tokens_in, r.tokens_out, ms, "invalid", request_id)
            continue
        log.add(feature, tier_name, tier.endpoint, n, r.tokens_in, r.tokens_out, ms, "ok", request_id)
        res.parsed, res.ok, res.error = parsed, True, None
        return res
    return res
