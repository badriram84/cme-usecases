"""Create the 'Ad Revenue Recovery' Genie space over the UC1 gold tables (run once; skips when a space with that title exists).
Run from the repo root:  python scripts/create_uc1_genie.py   (needs the Databricks CLI profile cme-free). Catalog, schema and warehouse come from config/dev.yaml."""
import json
import subprocess
import sys
import uuid
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TITLE = "Ad Revenue Recovery"
PROFILE = "cme-free"
TABLES = ["gold_findings_priority", "gold_gap_findings", "gold_revenue_ledger", "gold_review_cases", "silver_orders"]      # silver_orders only for the advertiser name
QUESTIONS = ["Which advertisers have the most recoverable dollars this quarter, and which rule drives it?",
             "How many review cases are there by rule code, and what is the recoverable total for each?",
             "For ORD-1103-04, show booked, served, verified, billable, billed and paid by month.",
             "Which findings are older than 90 days and still have recoverable dollars above 1,000?",
             "How much did we find in underpaid and overpaid cases, and how much of it is recoverable?"]
NOTES = ["All data is synthetic. Amounts are US dollars. The quarter is the 2027 first quarter (invoice_period 2027-01-01 to 2027-03-01).",
         "gold_findings_priority has one row per finding: gap_code is the rule (L1 to L13, underpaid, overpaid), gap_amt is the amount at stake, recoverable_amt is what can still be recovered given the age_days of the invoice month. Overpaid is never recoverable (0).",
         "gold_revenue_ledger has one row per order line per month: booked, served, verified, billable, billed and paid amounts. gold_review_cases is the review queue, one case per order line and rule code.",
         "silver_orders has the advertiser_name for each order_line_id. A person reviews every case; nothing is sent automatically."]


def cli(*args):
    r = subprocess.run(["databricks", *args, "--profile", PROFILE, "-o", "json"], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        sys.exit(r.stderr.strip()[:600])
    return json.loads(r.stdout) if r.stdout.strip() else {}


def main():
    cfg = yaml.safe_load((ROOT / "config" / "dev.yaml").read_text(encoding="utf-8"))
    fq = f"{cfg['catalog']}.{cfg['uc1']['schema']}"
    for s in cli("genie", "list-spaces").get("spaces", []):
        if s.get("title") == TITLE:
            print("exists:", s["space_id"])
            return
    ids = sorted(uuid.uuid4().hex for _ in QUESTIONS)
    space = {"version": 2, "config": {"sample_questions": [{"id": i, "question": [q]} for i, q in zip(ids, QUESTIONS)]},
             "data_sources": {"tables": [{"identifier": f"{fq}.{t}"} for t in sorted(TABLES)]},
             "instructions": {"text_instructions": [{"id": uuid.uuid4().hex, "content": NOTES}]}}
    out = cli("genie", "create-space", cfg["workspace"]["warehouse_id"], json.dumps(space), "--title", TITLE,
              "--description", "Ask about recoverable dollars, rule codes, advertisers and review cases. Synthetic data.")
    print("created:", out.get("space_id"))


main()
