"""Copy the shared code next to the app before a deploy (an app deploys only its own folder): src/core, src/uc1_ad_revenue, config/ and sql/uc1 go to
app/src, app/config and app/sql/uc1. All are git-ignored; run from anywhere:  python uc1/app/vendor.py"""
import shutil
from pathlib import Path

APP = Path(__file__).resolve().parent
REPO = APP.parents[1]
IGNORE = {"core": shutil.ignore_patterns("__pycache__", "*.pyc", "jobs", "samples"),
          "uc1_ad_revenue": shutil.ignore_patterns("__pycache__", "*.pyc", "jobs", "gen", "mappings", "templates")}   # no generator, no truth


def main():
    for d in ("src", "config", "sql"):
        shutil.rmtree(APP / d, ignore_errors=True)
    for pkg in ("core", "uc1_ad_revenue"):
        shutil.copytree(REPO / "src" / pkg, APP / "src" / pkg, ignore=IGNORE[pkg])
    shutil.copytree(REPO / "config", APP / "config", ignore=shutil.ignore_patterns("__pycache__", "uc5"))
    shutil.copytree(REPO / "sql" / "uc1", APP / "sql" / "uc1", ignore=shutil.ignore_patterns("ddl", "rules", "transform", "load", "score"))
    print("vendored src/, config/ and sql/ into", APP)


if __name__ == "__main__":
    main()
