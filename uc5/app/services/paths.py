"""Where the shared code lives. Deployed: `vendor.py` copies src/ and config/ next to the app (app/src, app/config). Repo checkout: ../../src."""
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
REPO = APP.parents[1]
ROOT = REPO if (REPO / "src" / "core").is_dir() else APP      # repo checkout (tests, jobs) wins; the deployed app only has its vendored copy
for p in (ROOT / "src", APP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
