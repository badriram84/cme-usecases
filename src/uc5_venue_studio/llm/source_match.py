"""Does a quoted source appear in the request? Lower case, punctuation and extra spaces removed, plural and possessive endings folded
("holds" = "hold", "venue's" = "venue"); the source's words must appear in the request in the same order (not necessarily next to each other).
One concern: matching words. What a source means is edit_verify's job."""
import re

_TOKEN = re.compile(r"[a-z0-9]+(?:'s)?")


def _stem(w: str) -> str:
    w = w.removesuffix("'s")
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def words(text: str) -> list[str]:
    return [_stem(w) for w in _TOKEN.findall(str(text).lower().replace("’", "'"))]


def source_in_request(source: str, request: str) -> bool:
    src = words(source)
    if not src:
        return False
    it = iter(words(request))
    return all(any(w == r for r in it) for w in src)
