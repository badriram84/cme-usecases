"""Stop a browser scene if the page text shows an email address, or a dev prefix."""
import re

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}")
BAD = [re.compile(r"\[dev "), re.compile(r"\$\$")]


def find_email(text):
    m = EMAIL.search(text or "")
    return m.group(0) if m else None


def problems(text):
    out = []
    if find_email(text):
        out.append("email address on page")
    out += [f"found {b.pattern}" for b in BAD if b.search(text or "")]
    return out
