
## C6: removed retired cme_usecases jobs (2026-12-02)

Rule: delete only if metadata_file_path contains .bundle/cme_usecases/dev and neither new bundle name.

| job id | outcome | job |
|---|---|---|
| 234973536972406 | deleted | core_llm_smoke |
| 718200171437936 | deleted | core_reader_smoke |
| 674405208012412 | deleted | uc1_build |
| 915240996315824 | deleted | uc1_generate |
| 1120795949613577 | deleted | uc1_score |
| 200815711501423 | deleted | uc1_setup |
| 686692508994253 | deleted | uc1_smoke |
| 55655231097717 | deleted | uc5_allot |
| 107629711650040 | deleted | uc5_build_manifest |
| 566136615381204 | deleted | uc5_forecast |
| 862156558988421 | deleted | uc5_generate |
| 536903981238393 | deleted | uc5_lakebase_check |
| 924786835297174 | deleted | uc5_price |
| 537934499622097 | deleted | uc5_score |
| 539154786395246 | deleted | uc5_setup |

After: old bundle 0 jobs; cme_uc1_ad_revenue 7 jobs; cme_uc5_venue_studio 10 jobs. Nothing else deleted.
