"""Create the 'Venue Pricing Studio' Genie space over the UC5 gold tables (run once; skips when a space with that title exists).
Run from the repo root:  python scripts/create_uc5_genie.py   (needs the Databricks CLI profile cme-free). Catalog, schema and warehouse come from config/dev.yaml."""
import json
import subprocess
import sys
import uuid
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TITLE = "Venue Pricing Studio"
PROFILE = "cme-free"
TABLES = ["gold_allotment_recommendation", "gold_manifest_issues", "gold_manifest_waterfall", "gold_price_recommendation", "gold_price_section_signal",
          "gold_sales_pace", "gold_sellthrough_forecast", "silver_events"]      # silver_events only for the event date and category
QUESTIONS = ["Which events next weekend have the biggest unsold risk and what is the recommended action?",
             "Which sections have the biggest recommended price increase 14 days out, and what are the reason codes?",
             "For EVT-2001, how do capacity, kills, accessible and ops seats, holds and sellable seats add up?",
             "How many sections fall under each allotment action 14 days out, and how many seats is that?",
             "Which price levels are recommended to go down the most, and why?"]
NOTES = ["All data is synthetic. Prices are US dollars. days_out is the number of days before the event the recommendation was made (30, 14 or 7).",
         "change_pct is the recommended change from the current face price, in percent. reason_codes is a comma-separated list.",
         "expected_unsold_p50 and expected_unsold_p80 are the median and the 80th percentile of seats expected to stay unsold. A person approves every recommendation."]


def cli(*args):
    r = subprocess.run(["databricks", *args, "--profile", PROFILE, "-o", "json"], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        sys.exit(r.stderr.strip()[:600])
    return json.loads(r.stdout) if r.stdout.strip() else {}


def main():
    cfg = yaml.safe_load((ROOT / "config" / "dev.yaml").read_text(encoding="utf-8"))
    fq = f"{cfg['catalog']}.{cfg['uc5']['schema']}"
    for s in cli("genie", "list-spaces").get("spaces", []):
        if s.get("title") == TITLE:
            print("exists:", s["space_id"])
            return
    ids = sorted(uuid.uuid4().hex for _ in QUESTIONS)
    space = {"version": 2, "config": {"sample_questions": [{"id": i, "question": [q]} for i, q in zip(ids, QUESTIONS)]},
             "data_sources": {"tables": [{"identifier": f"{fq}.{t}"} for t in sorted(TABLES)]},
             "instructions": {"text_instructions": [{"id": uuid.uuid4().hex, "content": NOTES}]}}
    out = cli("genie", "create-space", cfg["workspace"]["warehouse_id"], json.dumps(space), "--title", TITLE,
              "--description", "Ask about unsold risk, recommended prices and allotment actions. Synthetic data.")
    print("created:", out.get("space_id"))


main()
