-- U1-3d (105): optional source fields that carry the evidence for legitimate look-alikes (billing cap, bonus units, payment terms,
-- seller cancellation, invoice date, payer deductions, pre-approved spots). ALTER only; blank = nothing.
ALTER TABLE ${catalog}.${schema}.silver_orders ADD COLUMNS (
  billing_cap_pct DECIMAL(9,6) COMMENT 'Contract cap on billable units as a percent of booked_units (blank = no cap)',
  bonus_units DECIMAL(18,4) COMMENT 'Free bonus units promised on top of booked_units, delivered but not billed',
  early_pay_discount_pct DECIMAL(9,6) COMMENT 'Payment terms: discount percent if paid within early_pay_days of the invoice date',
  early_pay_days INT COMMENT 'Payment terms: days after the invoice date in which the early-payment discount applies',
  payment_tolerance_pct DECIMAL(9,6) COMMENT 'Payment terms: short pays up to this percent of the invoice total are accepted as paid in full',
  cancelled_by STRING COMMENT 'Who cancelled the line (seller or advertiser); a seller cancellation carries no cancellation fee');
ALTER TABLE ${catalog}.${schema}.silver_invoices ADD COLUMNS (
  invoice_date DATE COMMENT 'Date the invoice was issued');
ALTER TABLE ${catalog}.${schema}.silver_payments ADD COLUMNS (
  deduction_amount DECIMAL(18,2) COMMENT 'Amount the payer deducted from the remittance',
  deduction_reason STRING COMMENT 'Reason the payer gave for the deduction (bank_fee)');
ALTER TABLE ${catalog}.${schema}.silver_makegoods ADD COLUMNS (
  approved_daypart STRING COMMENT 'Daypart the agency pre-approved for the makegood or bonus spots',
  approval_type STRING COMMENT 'makegood or bonus: spots pre-approved outside the booked daypart',
  approved_date DATE COMMENT 'Date the agency approved the spots');
