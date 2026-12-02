-- A makegood names the delivery month it makes good, so one makegood never covers a different month's shortfall. ALTER only.
ALTER TABLE ${catalog}.${schema}.silver_makegoods ADD COLUMNS (
  shortfall_period DATE COMMENT 'First day of the delivery month this makegood makes good');
