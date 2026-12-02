"""Build the synthetic UC1 dataset: the orchestrator. The parts live in single-purpose modules (common, orders, planted,
noise, decoys, contract_sources, delivery, invoices, payments); names are re-exported here for the jobs and tests."""
from __future__ import annotations

import pandas as pd  # noqa: F401

from core import gen as coregen
from uc1_ad_revenue.gen.common import (  # noqa: F401
    ADVERTISER_SUFFIX,
    AGENCY_NAMES,
    CONFIG_PATH,
    DAYPARTS,
    DAYPART_RATE,
    DECOY_COLUMNS,
    Dataset,
    PRODUCTS,
    PlantedGaps,
    REPO_ROOT,
    STATIONS,
    TABLES,
    TRUTH_COLUMNS,
    VENDOR,
    _amount,
    _dim,
    _fmt,
    _largest_remainder,
    _month_end,
    _month_starts,
    _net,
    _plain,
    _reprice,
    _select,
    load_gen_config,
    split_int,
)
from uc1_ad_revenue.gen.orders import (  # noqa: F401
    _assign_special,
    _build_line_months,
    _build_lines,
    _orders_frame,
)
from uc1_ad_revenue.gen.planted import (  # noqa: F401
    _plant_all,
)
from uc1_ad_revenue.gen.noise import (  # noqa: F401
    _apply_hard,
    _noise_self_check,
    _set_p1_gap,
)
from uc1_ad_revenue.gen.contract_sources import (  # noqa: F401
    AMEND_COLS,
    CREDIT_COLS,
    OUTAGE_COLS,
    WAIVER_COLS,
    _frame,
    _no_decoys,
)
from uc1_ad_revenue.gen.decoys import (  # noqa: F401
    _plant_decoys,
)
from uc1_ad_revenue.gen.noise_types import plant_noise  # noqa: F401
from uc1_ad_revenue.gen.planted_hard import plant_hard_gaps  # noqa: F401
from uc1_ad_revenue.gen.decoys_blind import (  # noqa: F401
    apply_blind_tables,
    merge_blind,
    plant_blind_decoys,
)
from uc1_ad_revenue.gen.delivery import (  # noqa: F401
    _as_run_frame,
    _delivery_frames,
    _makegoods_frame,
)
from uc1_ad_revenue.gen.payments import (  # noqa: F401
    _payment_frame,
)
from uc1_ad_revenue.gen.invoices import (  # noqa: F401
    _invoice_frame,
    _station_invoices,
)


def build_dataset(cfg: dict) -> Dataset:
    rng = coregen.make_rng(int(cfg["seed"]))
    months, agencies, advertisers, lines = _build_lines(cfg, rng)
    _assign_special(cfg, rng, lines)
    lms = _build_line_months(cfg, rng, months, lines)
    truth = PlantedGaps()
    _plant_all(cfg, rng, lms, truth)
    hard_stats = _apply_hard(cfg, lms, truth) if cfg["hard_mode"] else {}
    if cfg["hard_mode"]:
        hard_stats.update(plant_hard_gaps(cfg, lms, truth))
    dec = _plant_decoys(cfg, lms) if cfg["hard_mode"] else _no_decoys()
    if cfg["hard_mode"]:
        dec = merge_blind(dec, plant_blind_decoys(cfg, lms))
        dec = merge_blind(dec, plant_noise(cfg, lms))
    n_noise_truth = _noise_self_check(lms, truth)

    orders = _orders_frame(lines)
    d1, d3 = _delivery_frames(cfg, rng, lms)
    as_run, linear_mg = _as_run_frame(rng, lms)
    inv, inv_meta = _invoice_frame(cfg, rng, lms)
    pay = _payment_frame(cfg, rng, inv, inv_meta, truth)
    mgs = _makegoods_frame(lms, linear_mg, dec["mg"])
    tables = {"orders": orders, "delivery_1p": d1, "verification_3p": d3, "as_run": as_run,
              "invoices": inv, "payments": pay, "makegoods": mgs,
              "io_amendment": _frame(dec["amend"], AMEND_COLS), "fee_waiver": _frame(dec["waiver"], WAIVER_COLS),
              "credit_memo": _frame(dec["credit"], CREDIT_COLS), "vendor_outage": _frame(dec["outage"], OUTAGE_COLS)}

    if cfg["hard_mode"]:
        apply_blind_tables(cfg, tables, dec, lms)

    tf = truth.to_frame()
    tf_noise = tf[tf["source"] == "noise"]
    tf = tf[tf["source"] == "planted"]
    gaps = tf[~tf["gap_code"].isin(["overpaid", "underpaid"])]
    billed = float(inv["billed_amount"].sum())
    stats = {"rows": {k: len(v) for k, v in tables.items()}, "billed_total": round(billed, 2),
             "planted_total": round(float(gaps["expected_gap_amt"].sum()), 2),
             "planted_pct": round(100 * float(gaps["expected_gap_amt"].sum()) / billed, 3),
             "overpaid_total": round(float(tf.loc[tf["gap_code"] == "overpaid", "expected_gap_amt"].sum()), 2),
             "underpaid_total": round(float(tf.loc[tf["gap_code"] == "underpaid", "expected_gap_amt"].sum()), 2),
             "hard_mode": cfg["hard_mode"], **hard_stats, "noise_truth_rows": n_noise_truth,
             "truth_rows": len(tf), "truth_codes": sorted(tf["gap_code"].unique())}
    decoys = pd.DataFrame(dec["decoys"], columns=DECOY_COLUMNS)
    stats["decoys"] = decoys["decoy_id"].str.rsplit("-", n=1).str[0].value_counts().sort_index().to_dict()
    ds = Dataset(tables=tables, truth=truth, decoys=decoys, cfg=cfg, stats=stats)
    ds.station_invoices = _station_invoices(cfg, as_run, lms, cfg["targets"]["station_pdfs"])
    return ds
