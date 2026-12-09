"""uc1_build: map keys, build the revenue ledger, run the gap rules, then score priority.

Runs, in one Spark session (later files read temp views made by earlier ones):
  sql/uc1/transform/10_match.sql, 12_day_sources.sql, 15_day_terms.sql, 20_ledger.sql, every sql/uc1/rules/*.sql (name order), 30_priority.sql, 40_catalog_metadata.sql.
Job parameter as_of_date sets the recoverability ageing date. Band thresholds and recoverability tiers are read from config/uc1/tolerance_bands.yaml and passed to the SQL as ${...} parameters.
"""
import argparse
import sys
from datetime import date
from pathlib import Path

import yaml

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core.rules_config import load_rules  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402

ROOT = SRC.parent
SQL_DIR = ROOT / "sql" / "uc1"
BANDS_YAML = ROOT / "config" / "uc1" / "tolerance_bands.yaml"
BASIS_3P_VALUES = ("measured", "measured_net_ivt")


def sql_files(sql_dir: Path = SQL_DIR) -> list[Path]:
    """Files in run order: match, ledger, the rules, priority, then comments and tags on the views."""
    t = sql_dir / "transform"
    return [t / "10_match.sql", t / "12_day_sources.sql", t / "15_day_terms.sql", t / "20_ledger.sql", *sorted((sql_dir / "rules").glob("*.sql")), t / "30_priority.sql", t / "40_catalog_metadata.sql"]


def load_docs_cfg() -> dict:
    return yaml.safe_load((ROOT / "config" / "uc1" / "docs.yaml").read_text(encoding="utf-8"))


def band_params(path: Path = BANDS_YAML) -> dict:
    """Threshold parameters for the SQL, taken from the tolerance bands file (nothing is hard-coded in the SQL)."""
    cfg = load_rules(path)
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    t = cfg.tiered
    tiers = cfg.recoverability
    if len(tiers) != 4 or tiers[-1].below_days is not None:
        raise ValueError("expected 3 recoverability tiers with days plus an open-ended last tier")
    p = {
        "p1p3_green_max": t["p1_vs_p3"].green.max,
        "p1p3_amber_max": t["p1_vs_p3"].amber.max,
        "delivery_green_min": t["delivery_vs_booked"].green.min,
        "delivery_amber_min": t["delivery_vs_booked"].amber.min,
        "billed_green_max_pct": t["billed_vs_billable"].green.max,
        "billed_green_abs_max": t["billed_vs_billable"].green.abs_max,
        "billed_amber_max_pct": t["billed_vs_billable"].amber.max,
        "doc_rate_tol": load_docs_cfg()["extract"]["rate_match_tol"],
        "paid_overpaid_below": t["paid_vs_billed"].overpaid_if_below,
        "paid_amber_max_pct": t["paid_vs_billed"].amber.max,
        "paid_red_days": t["paid_vs_billed"].red_if_days_at_least,
        "rounding_tolerance_units": raw["rounding_tolerance_units"],
        "billable_basis_3p": raw.get("billable_basis_3p", "measured"),
        "flight_whole_months": "true" if raw.get("flight_whole_months", False) else "false",
        "daypart_windows_values": ", ".join(f"('{k}', {int(v[0])}, {int(v[1])})" for k, v in raw["daypart_windows"].items()),
        "rec_d1": tiers[0].below_days, "rec_f1": tiers[0].factor,
        "rec_d2": tiers[1].below_days, "rec_f2": tiers[1].factor,
        "rec_d3": tiers[2].below_days, "rec_f3": tiers[2].factor,
        "rec_f4": tiers[3].factor,
    }
    if p["billable_basis_3p"] not in BASIS_3P_VALUES:
        raise ValueError(f"billable_basis_3p must be one of {BASIS_3P_VALUES}, got {p['billable_basis_3p']!r}")
    missing = [k for k, v in p.items() if v is None]
    if missing:
        raise ValueError(f"tolerance_bands.yaml has no value for: {missing}")
    return p


def normalize_as_of(value) -> str:
    """'latest' (default: the latest payment date in the data) or an ISO date YYYY-MM-DD for recoverability ageing."""
    v = (value or "").strip()
    if v == "" or v.lower() == "latest":
        return "latest"
    try:
        return date.fromisoformat(v).isoformat()
    except ValueError:
        raise ValueError(f"as_of_date must be 'latest' or YYYY-MM-DD, got {value!r}") from None


def run(spark, catalog: str, schema: str, files=None, params=None, as_of_date="latest") -> None:
    values = {"catalog": catalog, "schema": schema, "as_of_date": normalize_as_of(as_of_date),
              **(params if params is not None else band_params())}
    for f in (files or sql_files()):
        stmts = load_statements(f, values)
        print(f"{f.name}: {len(stmts)} statements")
        for s in stmts:
            spark.sql(s)
    for title, q in (
        ("findings by code and band",
         f"SELECT gap_code, band, COUNT(*) AS n, SUM(gap_amt) AS amt FROM {catalog}.{schema}.gold_gap_findings "
         "GROUP BY gap_code, band ORDER BY gap_code, band"),
        ("ledger rows", f"SELECT COUNT(*) AS n, SUM(billed_amt) AS billed, SUM(paid_amt) AS paid "
                        f"FROM {catalog}.{schema}.gold_revenue_ledger"),
        ("mapping queue", f"SELECT source, reason, COUNT(*) AS n FROM {catalog}.{schema}.silver_mapping_queue "
                          "GROUP BY source, reason ORDER BY source"),
    ):
        print(f"-- {title}")
        for r in spark.sql(q).collect():
            print("  ", r.asDict())


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--as-of-date", default="latest",
                   help="recoverability ageing date YYYY-MM-DD (default 'latest': the latest payment date in the data)")
    a = p.parse_args()
    from pyspark.sql import SparkSession
    run(SparkSession.builder.getOrCreate(), a.catalog, a.schema, as_of_date=a.as_of_date)


if __name__ == "__main__":
    main()
