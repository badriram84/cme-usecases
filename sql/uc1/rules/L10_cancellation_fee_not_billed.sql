-- L10: cancellation inside the notice period and no fee billed. The last service day (from delivery) minus the cancel date is the notice given;
-- fee owed = daily contract value x (notice required - notice given), in the line's last service month. Fee not billed is a full miss, so band red.
-- A signed cancellation fee waiver on the line means no fee is owed (not a finding).
-- Placeholders: ${catalog}, ${schema}.

DELETE FROM ${catalog}.${schema}.gold_gap_findings WHERE gap_code = 'L10';

INSERT INTO ${catalog}.${schema}.gold_gap_findings
  (finding_id, order_line_id, invoice_period, gap_code, gap_amt, evidence, band, confidence, created_at)
SELECT concat('L10-', order_line_id, '-', date_format(ms, 'yyyyMM')), order_line_id, ms, 'L10', fee_owed,
       to_json(named_struct('cancelled_date', cancelled_date, 'last_service_date', last_service_date,
                            'notice_required_days', notice_days, 'notice_given_days', given_days,
                            'fee_owed', fee_owed, 'fee_billed', fee_billed_amt)),
       'red', 0.75, current_timestamp()
FROM l_parts
WHERE fee_owed > 0 AND fee_billed_amt <= 0 AND NOT has_fee_waiver;
