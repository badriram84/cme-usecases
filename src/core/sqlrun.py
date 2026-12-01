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
    """Split on ';' outside quotes, dropping '--' comment lines and blank statements."""
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))
    out, buf, quote = [], [], None
    for ch in text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"', "`"):
            quote = ch
            buf.append(ch)
        elif ch == ";":
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    out.append("".join(buf).strip())
    return [s for s in out if s]


def load_statements(path, values: dict) -> list[str]:
    return split_statements(render_sql(Path(path).read_text(encoding="utf-8"), values))
