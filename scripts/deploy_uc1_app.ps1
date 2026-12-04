# Deploy the UC1 Revenue Review app. Run from anywhere:  powershell -File scripts/deploy_uc1_app.ps1
# First time: run uc1_lakebase_setup after this, then uc1_app_grants (the app's service principal exists once the app is created).
. "$PSScriptRoot\lib\deploy_app.ps1"
Deploy-CmeApp -Repo (Split-Path -Parent $PSScriptRoot) -UseCase "uc1" -BundleName "cme_uc1_ad_revenue" -AppName "cme-uc1-review"
