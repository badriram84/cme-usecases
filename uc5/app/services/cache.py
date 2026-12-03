"""Small TTL cache (no Streamlit needed, so jobs and tests use it too) and a timing log: every cached call records 'first' or 'cached' seconds."""
import functools
import hashlib
import json
import time

TIMINGS: list[dict] = []
_STORE: dict = {}


def clear():
    _STORE.clear()


def ttl_cache(name: str, ttl_s: float, clock=time.monotonic):
    def deco(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            key = (name, repr(a), repr(sorted(k.items())))
            t0 = time.perf_counter()
            hit = _STORE.get(key)
            if hit and clock() - hit[0] < ttl_s:
                TIMINGS.append({"call": name, "kind": "cached", "s": time.perf_counter() - t0})
                return hit[1]
            val = fn(*a, **k)
            _STORE[key] = (clock(), val)
            TIMINGS.append({"call": name, "kind": "first", "s": time.perf_counter() - t0})
            return val
        return inner
    return deco


def card_hash(card: dict, extra: str = "") -> str:
    return hashlib.sha256((json.dumps(card, sort_keys=True, default=str) + extra).encode("utf-8")).hexdigest()[:16]
