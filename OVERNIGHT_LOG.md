# OVERNIGHT LOG (branch overnight-02dec)

## Summary
(filled at the end)

## Task 1 - UC1 green constraint: DONE
- Added sql/uc1/ddl/50_findings_band_no_green.sql (DROP CONSTRAINT IF EXISTS + ADD CHECK band IN amber/red/overpaid, plus column comment ALTER). No table drops.
- 20_gold.sql band comment already read "amber | red | overpaid (green is never a finding)"; the live column comment is updated by the ALTER in file 50.
- Setup job now prints delta.constraints.* of gold_gap_findings. Tests: 64 passed.
- uc1_setup run 2x (both SUCCESS). Live: findings_band_ck = band IN ('amber', 'red', 'overpaid').
- Note: 30/40 re-add wider versions on each setup run, then 50 narrows again (file order); end state is correct.
