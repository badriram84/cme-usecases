# Shared by the deploy_<uc>_app.ps1 scripts: vendor the shared code next to the app, bundle deploy from the use case folder, then deploy the app code
# from the synced workspace folder (bundle deploy does not deploy app code). Profile and target match CLAUDE.md.
function Deploy-CmeApp {
    param([Parameter(Mandatory)][string]$Repo, [Parameter(Mandatory)][string]$UseCase, [Parameter(Mandatory)][string]$BundleName, [Parameter(Mandatory)][string]$AppName)
    $ErrorActionPreference = "Stop"
    python "$Repo\$UseCase\app\vendor.py"; if ($LASTEXITCODE) { throw "vendor step failed" }
    Push-Location "$Repo\$UseCase"
    try {
        databricks bundle deploy -t dev --profile cme-free; if ($LASTEXITCODE) { throw "bundle deploy failed" }
        $me = (databricks current-user me --profile cme-free -o json | ConvertFrom-Json).userName
        $src = "/Workspace/Users/$me/.bundle/$BundleName/dev/files/$UseCase/app"
        $env:MSYS_NO_PATHCONV = "1"
        $state = (databricks apps get $AppName --profile cme-free -o json | ConvertFrom-Json).compute_status.state
        if ($state -ne "ACTIVE") { databricks apps start $AppName --profile cme-free; if ($LASTEXITCODE) { throw "apps start failed" } }   # a new or stopped app must be started before it can be deployed
        databricks apps deploy $AppName --source-code-path $src --profile cme-free; if ($LASTEXITCODE) { throw "apps deploy failed" }
    } finally { Pop-Location }
}
