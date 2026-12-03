"""Copy the shared code next to the app before a deploy (an app deploys only its own folder): src/core, src/uc5_venue_studio and config/ go to
app/src and app/config. Both are git-ignored; run from anywhere:  python uc5/app/vendor.py"""
import shutil
from pathlib import Path

APP = Path(__file__).resolve().parent
REPO = APP.parents[1]
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "jobs", "samples")


def main():
    for d in ("src", "config"):
        shutil.rmtree(APP / d, ignore_errors=True)
    for pkg in ("core", "uc5_venue_studio"):
        shutil.copytree(REPO / "src" / pkg, APP / "src" / pkg, ignore=IGNORE)
    shutil.copytree(REPO / "src" / "uc5_venue_studio" / "jobs", APP / "src" / "uc5_venue_studio" / "jobs", ignore=IGNORE)   # llm_eval card builder is reused
    shutil.copytree(REPO / "config", APP / "config", ignore=IGNORE)
    print("vendored src/ and config/ into", APP)


if __name__ == "__main__":
    main()
