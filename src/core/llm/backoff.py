"""Backoff for rate-limit errors on endpoint calls (parallel eval threads share one endpoint quota)."""
import random
import time

_MARKS = ("429", "rate limit", "rate_limit", "ratelimit", "request_limit_exceeded", "too many requests", "temporarily unavailable")


def is_rate_limit(e: Exception) -> bool:
    if getattr(e, "status_code", None) == 429 or type(e).__name__ == "RateLimitError":
        return True
    return any(m in str(e).lower() for m in _MARKS)


def with_backoff(fn, tries: int = 5, base: float = 2.0, sleep=time.sleep, jitter=random.random):
    """fn() with up to `tries` attempts; only rate-limit errors are retried, after base * 2^k seconds plus jitter. Others raise at once."""
    for k in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            if k == tries - 1 or not is_rate_limit(e):
                raise
            sleep(base * 2 ** k + jitter())
