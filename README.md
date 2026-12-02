# cme-usecases

Databricks Asset Bundle for two use cases sharing a core library:
UC1 seller-side ad revenue ledger and UC5 venue manifest + pricing studio.
Serverless only (Databricks Free Edition). See [CLAUDE.md](CLAUDE.md) for rules.

## Commands (PowerShell, from repo root)

```powershell
# Local tests
pytest -q

# Validate the bundle
cd uc1   # or uc5; each use case is its own bundle
databricks bundle validate -t dev --profile cme-free

# Deploy
databricks bundle deploy -t dev --profile cme-free

# Run the smoke job
databricks bundle run -t dev --profile cme-free uc1_smoke

# Destroy everything the bundle deployed
databricks bundle destroy -t dev --profile cme-free
```

The smoke job writes `workspace.cme_uc1.smoke_check` (10 rows) and
`/Volumes/workspace/cme_uc1/raw/smoke/smoke.csv`, then prints both row counts.
`bundle destroy` does not drop that table or the CSV; remove them manually if wanted.
