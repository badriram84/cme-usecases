-- U1-D1: tags on every silver and gold table (use_case, layer, data). Comments already exist on the tables; the two gold views carry theirs in sql/uc1/transform/30_priority.sql
-- (CREATE OR REPLACE VIEW drops tags, so that file re-applies them after each build). Placeholders ${catalog} and ${schema}.

ALTER TABLE ${catalog}.${schema}.silver_as_run SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_credit_memo SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_delivery_1p SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_doc_review_queue SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_dq_queue SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_fee_waiver SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_invoice_doc_lines SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_invoice_docs SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_invoices SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_io_amendment SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_makegoods SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_mapping_queue SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_orders SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_payments SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_vendor_outage SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.silver_verification_3p SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'silver', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.gold_revenue_ledger SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'gold', 'data' = 'synthetic');
ALTER TABLE ${catalog}.${schema}.gold_gap_findings SET TAGS ('use_case' = 'ad_revenue_recovery', 'layer' = 'gold', 'data' = 'synthetic');
