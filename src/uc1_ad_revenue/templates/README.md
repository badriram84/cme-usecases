# UC1 intake templates

Each YAML file here describes one kind of file we load for the seller-side ad revenue ledger.
A template says which columns we expect, their types, which are required, and (for coded
fields) the allowed values. Real feeds are mapped onto these with a mapping file
(see `src/core/reader.py`); rows that fail are rejected with a reason. Each template has a
matching `silver_<name>` table in `sql/uc1/ddl/10_silver.sql`.

## orders
Source: order management / sales system. One row per order line - the contract.
- `order_id` - the order (insertion order) this line belongs to.
- `order_line_id` - the line; the key that ties delivery, invoices and makegoods together.
- `advertiser_id`, `advertiser_name` - who is advertising.
- `agency_id`, `agency_name` - the buying agency; blank for direct deals.
- `channel` - `linear`, `ctv` or `digital_video`.
- `product` - the package or product sold.
- `guarantee_type` - `guaranteed` (we owe delivery) or `non_guaranteed`.
- `billing_basis` - what the invoice should be based on: `1p` (our ad server count), `3p` (verification vendor count) or `currency` (fixed amount).
- `booked_units` - quantity sold.
- `unit_type` - what the quantity counts: `impressions`, `spots` or `grps`.
- `gross_rate` - price before agency commission, read through `rate_type`. The invoice should be units x gross_rate x (1 - commission%).
- `rate_type` - `cpm` (per thousand impressions), `unit` (per spot or impression) or `cpp` (per rating point).
- `start_date`, `end_date` - the flight dates.
- `agency_commission_pct` - agency commission as a percent of gross.
- `cancellation_notice_days` - notice needed to cancel without penalty.
- `cancelled_date` - when the line was cancelled; blank if still live.
- `ad_server_line_id` - the same line in the ad server; blank for linear.

## delivery_1p
Source: ad server (first-party delivery). One row per day per placement of an ad server line.
- `date` - delivery day.
- `ad_server_line_id` - ad server line.
- `placement_id` - the placement within the line; (`date`, `ad_server_line_id`, `placement_id`) is unique.
- `impressions` - impressions the ad server counted.
- `clicks` - clicks counted.

## verification_3p
Source: third-party verification vendor. One row per day per ad server line.
- `date` - measurement day.
- `ad_server_line_id` - the ad server line the vendor tagged.
- `measured_impressions` - impressions the vendor measured.
- `ivt_impressions` - impressions flagged as invalid traffic.
- `viewable_impressions` - impressions measured as viewable.

## as_run
Source: linear traffic / automation system. One row per spot airing.
- `air_datetime` - when the spot aired.
- `station` - station or network.
- `order_line_id` - the order line it belongs to.
- `ad_id` - creative (copy) id.
- `daypart_booked` - daypart the order bought.
- `daypart_aired` - daypart it actually ran in.
- `status` - `aired`, `preempted` or `makegood`.
- `spot_rate` - rate for this spot.

## invoices
Source: billing system. One row per invoice line.
- `invoice_id`, `invoice_line_id` - the invoice and the line on it.
- `order_line_id` - the order line billed; blank if billing could not be matched.
- `agency_id` - who was billed.
- `period_start`, `period_end` - the billing period.
- `billed_units` - units billed.
- `billed_amount` - amount billed.
- `billing_basis_used` - the basis billing actually used (`1p`, `3p`, `currency`); compare with the order.
- `rate_used` - the rate billing applied.
- `commission_pct_used` - the agency commission billing applied.
- `credit_memo_flag` - true if the line is a credit memo.

## payments
Source: cash application / accounts receivable. One row per payment received.
- `payment_id` - payment identifier.
- `payment_date` - when cash arrived.
- `payer_id` - who paid.
- `amount` - amount received.
- `remittance_invoice_id` - the invoice the remittance names; blank if unapplied.

## makegoods
Source: traffic system. One row per makegood owed for a shortfall or preemption.
- `makegood_id` - makegood identifier.
- `order_line_id` - the line being made good.
- `units` - units owed.
- `scheduled_date` - when the makegood is scheduled to run.
