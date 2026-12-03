"""Tiny helpers for running .sql files: placeholder substitution and statement splitting."""
import re
from pathlib import Path

_PLACEHOLDER = re.compile(r"\$\{(\w+)\}")


def render_sql(text: str, values: dict) -> str:
    """Replace ${name} with values[name]; an unknown placeholder is an error."""
    def sub(m):
        if m.group(1) not in values:
            raise KeyError(f"no value for placeholder ${{{m.group(1)}}}")
        return str(values[m.group(1)])
    return _PLACEHOLDER.sub(sub, text)


def split_statements(text: str) -> list[str]:
    """Split on ';' outside string literals and comments. Handles '...' "..." `...` (with doubled-quote escapes and backslash escapes
    in strings), '--' line comments and /* */ block comments (apostrophes and semicolons inside comments are harmless).
    Comments are dropped from the statements; blank statements are dropped."""
    out, buf, n, i = [], [], len(text), 0
    while i < n:
        ch = text[i]
        if ch in ("'", '"', "`"):                      # literal / quoted identifier: copy to the closing quote
            j = i + 1
            while j < n:
                if text[j] == "\\" and ch != "`" and j + 1 < n:
                    j += 2
                    continue
                if text[j] == ch:
                    if j + 1 < n and text[j + 1] == ch:   # doubled quote = escaped quote
                        j += 2
                        continue
                    break
                j += 1
            buf.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("--", i):                  # line comment: skip to end of line (keep the newline)
            j = text.find(chr(10), i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):                  # block comment
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            buf.append(" ")
        elif ch == ";":
            out.append("".join(buf).strip())
            buf = []
            i += 1
        else:
            buf.append(ch)
            i += 1
    out.append("".join(buf).strip())
    return [s for s in out if s]


def load_statements(path, values: dict) -> list[str]:
    return split_statements(render_sql(Path(path).read_text(encoding="utf-8"), values))
