-- Clause library: invented IO terms with plain-language summaries (config/uc1/clauses.yaml is loaded into it by uc1_llm_eval). CREATE only.
CREATE TABLE IF NOT EXISTS ${catalog}.${schema}.ref_clause_library (
  clause_id STRING NOT NULL COMMENT 'Clause id, for example C-DEL-01',
  section_ref STRING NOT NULL COMMENT 'Section of the (synthetic) insertion order terms',
  applies_code STRING NOT NULL COMMENT 'Rule code the clause is cited for',
  title STRING COMMENT 'Short clause title',
  summary STRING COMMENT 'Plain-language summary of standard practice, no numbers',
  offers_makegood BOOLEAN COMMENT 'true when a makegood is offered before a credit'
) USING DELTA COMMENT 'Synthetic IO clause library used by the case explainer and draft note.';
