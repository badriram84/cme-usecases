"""One LLM question with the docs escalation chain from config: small -> small again with the higher output cap -> mid -> give up (review queue).
Every attempt is logged by core.llm.calls.run_policy (the log carries the run id)."""
from core.llm import calls


def ask(feature: str, msgs: list, validate, docs_cfg: dict, llm_cfg: dict, log, client=None, request_id=None):
    """(parsed, tier or None, attempts, error). Each chain step is one call; the first reply that parses and validates wins."""
    err, n = None, 0
    for step in docs_cfg["chain"]:
        res = calls.run_policy(feature, [(step["tier"], False)], lambda _e: msgs, validate, llm_cfg, log, client=client, request_id=request_id, max_out=step["max_out"])
        n += res.attempts
        if res.ok:
            return res.parsed, step["tier"], n, None
        err = res.error
    return None, None, n, err
