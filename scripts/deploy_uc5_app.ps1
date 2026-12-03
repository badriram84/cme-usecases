# Deploy the UC5 Studio app: vendor the shared code next to the app, sync the bundle, then deploy the app from the synced folder.
# Run from anywhere:  powershell -File scripts/deploy_uc5_app.ps1   (profile and target below match CLAUDE.md)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
python "$repo\uc5\app\vendor.py"; if ($LASTEXITCODE) { throw "vendor step failed" }
Push-Location "$repo\uc5"
try {
    databricks bundle deploy -t dev --profile cme-free; if ($LASTEXITCODE) { throw "bundle deploy failed" }
    $me = (databricks current-user me --profile cme-free -o json | ConvertFrom-Json).userName
    $src = "/Workspace/Users/$me/.bundle/cme_uc5_venue_studio/dev/files/uc5/app"
    databricks apps deploy cme-uc5-studio --source-code-path $src --profile cme-free; if ($LASTEXITCODE) { throw "apps deploy failed" }
} finally { Pop-Location }
