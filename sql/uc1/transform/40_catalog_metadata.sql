-- U1-D1: comments and tags on the two gold views. CREATE OR REPLACE VIEW (30_priority.sql) drops them, so they are re-applied after every build.
-- The tables carry theirs from sql/uc1/ddl (comments in the CREATE, tags in 112_tags.sql). Placeholders ${catalog}, ${schema}.
COMMENT ON TABLE ${catalog}.${schema}.gold_findings_priority IS 'Gold: every finding with its age in days, recoverability by age, recoverable amount (0 for overpaid), priority score and plain-English reason. Synthetic data.';
COMMENT ON TABLE ${catalog}.${schema}.gold_review_cases IS 'Gold: the review queue, one case per order line and rule code, months listed, amounts summed, top priority. Synthetic data.';
ALTER VIEW ${catalog}.${schema}.gold_findings_priority SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'gold', 'data' = 'synthetic');
ALTER VIEW ${catalog}.${schema}.gold_review_cases SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'gold', 'data' = 'synthetic');
