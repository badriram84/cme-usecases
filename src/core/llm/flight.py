"""Calls in flight: how many endpoint calls run at the same moment (peak), measured around the HTTP call itself."""
import threading
from contextlib import contextmanager

_lock = threading.Lock()
_now = 0
_peak = 0
_calls = 0


@contextmanager
def track():
    global _now, _peak, _calls
    with _lock:
        _now += 1
        _calls += 1
        _peak = max(_peak, _now)
    try:
        yield
    finally:
        with _lock:
            _now -= 1


def reset() -> None:
    global _now, _peak, _calls
    with _lock:
        _now = _peak = _calls = 0


def snapshot() -> dict:
    with _lock:
        return {"max_in_flight": _peak, "calls": _calls}
