-- U1-3c: the verification vendor that measured a 3P row, so a vendor outage only clears that vendor's lines. ALTER only.
ALTER TABLE ${catalog}.${schema}.silver_verification_3p ADD COLUMNS (
  vendor STRING COMMENT 'Verification vendor that measured this row; an outage clears only rows of its own vendor',
  file_version INT COMMENT 'Version of the vendor file; a re-sent file with a higher version replaces the lower one (blank = 1)');
