"""LLM helpers. The LLM only explains/classifies; every number it writes is checked here."""
import json
import math
import re
import threading
from datetime import datetime, timezone
from typing import NamedTuple

_NUM = re.compile(r"(?<!\w)-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<!\w)-?\d+(?:\.\d+)?")
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
USAGE_DDL = "task STRING, model STRING, tokens_in INT, tokens_out INT, ts TIMESTAMP"


class LLMResult(NamedTuple):
    text: str
    tokens_in: int
    tokens_out: int


def build_prompt(template_str: str, case_card: dict) -> str:
    """Fill {key} placeholders from top-level case_card keys; {case_card} is the full JSON.
    Unknown placeholders (and any other braces) are left untouched."""
    def render(v):
        return v if isinstance(v, str) else json.dumps(v, default=str, sort_keys=True)
    values = {k: render(v) for k, v in case_card.items()}
    values["case_card"] = json.dumps(case_card, indent=2, default=str, sort_keys=True)
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template_str)


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def extract_numbers(text: str) -> list[float]:
    return [float(t.replace(",", "")) for t in _NUM.findall(text)]


def _card_numbers(obj) -> list[float]:
    if isinstance(obj, bool) or obj is None:
        return []
    if isinstance(obj, (int, float)):
        return [] if (isinstance(obj, float) and math.isnan(obj)) else [float(obj)]
    if isinstance(obj, str):
        return extract_numbers(obj)
    if isinstance(obj, dict):
        return [n for v in obj.values() for n in _card_numbers(v)]
    if isinstance(obj, (list, tuple, set)):
        return [n for v in obj for n in _card_numbers(v)]
    return extract_numbers(str(obj))


def _content_text(content) -> str:
    """Chat content may be a string or a list of blocks (reasoning models)."""
    if isinstance(content, str):
        return content
    parts = []
    for b in content or []:
        if isinstance(b, dict):
            if b.get("type") in (None, "text"):
                parts.append(b.get("text", ""))
        elif getattr(b, "type", None) in (None, "text"):
            parts.append(getattr(b, "text", "") or "")
    return "".join(parts)


_local = threading.local()
_client_opts: dict = {}


def configure_client(timeout_s=None, max_retries=None) -> None:
    """Per-attempt timeout and SDK retries for clients built by worker_client (config/llm.yaml `client:`). A call that hangs is cut at
    timeout_s and retried instead of holding a worker for the SDK default (60 s and more per attempt)."""
    _client_opts.clear()
    if timeout_s is not None:
        _client_opts["timeout"] = float(timeout_s)
    if max_retries is not None:
        _client_opts["max_retries"] = int(max_retries)


def worker_client():
    """One serving client per thread: built once, reused by every call that thread makes, never shared between threads
    (a shared client can serialize calls, and building one per call repeats the sign-in)."""
    if getattr(_local, "client", None) is None:
        from databricks.sdk import WorkspaceClient
        c = WorkspaceClient().serving_endpoints.get_open_ai_client()
        _local.client = c.with_options(**_client_opts) if _client_opts and hasattr(c, "with_options") else c
    return _local.client


def default_reasoning_effort(endpoint: str, max_tokens: int) -> str | None:
    """gpt-oss reasons before answering; on small budgets that eats every token."""
    return "low" if "gpt-oss" in endpoint and max_tokens <= 500 else None


def call_endpoint(endpoint: str, messages: list[dict], max_tokens: int = 300,
                  temperature: float = 0, client=None, extra_body: dict | None = None,
                  reasoning_effort: str | None = None) -> LLMResult:
    """One chat completion against a Databricks serving endpoint.

    For gpt-oss endpoints with max_tokens <= 500, reasoning_effort defaults to "low".
    Pass reasoning_effort="medium"/"high" (or put it in extra_body) to override."""
    effort = reasoning_effort or default_reasoning_effort(endpoint, max_tokens)
    if effort:
        extra_body = {"reasoning_effort": effort, **(extra_body or {})}
    if client is None:
        client = worker_client()
    from core.llm.backoff import with_backoff
    from core.llm import flight
    with flight.track():
        resp = with_backoff(lambda: client.chat.completions.create(
            model=endpoint, messages=messages, max_tokens=max_tokens, temperature=temperature,
            **({"extra_body": extra_body} if extra_body else {})))
    usage = resp.usage
    return LLMResult(
        text=_content_text(resp.choices[0].message.content).strip(),
        tokens_in=int(getattr(usage, "prompt_tokens", 0) or 0),
        tokens_out=int(getattr(usage, "completion_tokens", 0) or 0))


def usage_row(task: str, model: str, result: LLMResult) -> dict:
    return {"task": task, "model": model, "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out,
            "ts": datetime.now(timezone.utc).replace(tzinfo=None)}


def log_usage(spark, rows: list[dict], table: str) -> int:
    """Append usage rows (task, model, tokens_in, tokens_out, ts) to a Delta table."""
    import pandas as pd
    from core.reader import write_delta
    return write_delta(spark, pd.DataFrame(rows, columns=["task", "model", "tokens_in",
                                                          "tokens_out", "ts"]),
                       table, mode="append", schema=USAGE_DDL)
