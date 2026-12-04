# Deploy the UC5 Manifest Studio app. Run from anywhere:  powershell -File scripts/deploy_uc5_app.ps1
# First time: run uc5_lakebase_check (migrations) and uc5_app_grants after this (the app's service principal exists once the app is created).
. "$PSScriptRoot\lib\deploy_app.ps1"
Deploy-CmeApp -Repo (Split-Path -Parent $PSScriptRoot) -UseCase "uc5" -BundleName "cme_uc5_venue_studio" -AppName "cme-uc5-studio"
