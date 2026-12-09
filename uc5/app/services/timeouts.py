"""Wait for a slow call without freezing the screen. The call keeps running in its thread (a finished model call still logs itself and fills the cache);
the page just stops waiting. No Streamlit."""
import concurrent.futures as cf


def run_with_timeout(fn, seconds: float):
    """(True, result) when fn finishes within `seconds`, else (False, None). An exception in fn is raised here."""
    ex = cf.ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(fn)
    try:
        return True, fut.result(timeout=seconds)
    except cf.TimeoutError:
        return False, None
    finally:
        ex.shutdown(wait=False)
