"""Load and validate a video spec (tools/video/specs/*.yaml)."""
from pathlib import Path
import yaml

SPEC_DIR = Path(__file__).parent / "specs"
TYPES = {"card", "flash", "options", "flow", "browser", "end"}


def load(name):
    p = Path(name)
    if not p.is_file():
        p = SPEC_DIR / f"{name}.yaml"
    spec = yaml.safe_load(p.read_text(encoding="utf-8"))
    for sc in spec.get("scenes", []):
        sc["lines"] = lines_of(sc)
    problems = validate(spec)
    if problems:
        raise ValueError("; ".join(problems))
    return spec


def lines_of(s):
    if s.get("lines"):
        return [str(x).strip() for x in s["lines"]]
    return [str(s["narration"]).strip()] if str(s.get("narration", "")).strip() else []


def validate(spec):
    bad = []
    ids = set()
    for i, s in enumerate(spec.get("scenes", [])):
        sid = s.get("id", f"#{i}")
        if sid in ids:
            bad.append(f"duplicate id {sid}")
        ids.add(sid)
        if s.get("type") not in TYPES:
            bad.append(f"{sid}: bad type")
        if not lines_of(s):
            bad.append(f"{sid}: no narration")
        if s.get("type") == "browser" and not s.get("steps"):
            bad.append(f"{sid}: browser scene without steps")
        if s.get("type") == "flash" and not s.get("flashes"):
            bad.append(f"{sid}: flash scene without flashes")
    if not spec.get("scenes"):
        bad.append("no scenes")
    return bad
