# Gets the newest Eghodo from GitHub and sets it up. Your .env and eghodo_data stay as they are.
$ErrorActionPreference = "Stop"
# The progress bar makes a download in Windows PowerShell very slow.
$ProgressPreference = "SilentlyContinue"
$branch = "first-build"
$work = Join-Path ([IO.Path]::GetTempPath()) "eghodo_update"

if (Test-Path $work) { Remove-Item $work -Recurse -Force }
New-Item $work -ItemType Directory | Out-Null
try {
    Write-Host "Downloading the newest version" -ForegroundColor Green
    Invoke-WebRequest "https://github.com/Ososese-A/eghodo/archive/refs/heads/$branch.zip" -OutFile "$work\new.zip" -UseBasicParsing
    Expand-Archive "$work\new.zip" "$work\new"
    $new = (Get-ChildItem "$work\new" -Directory | Select-Object -First 1).FullName
    Get-ChildItem $new -Force | Copy-Item -Destination $PSScriptRoot -Recurse -Force
} finally { Remove-Item $work -Recurse -Force }

powershell -ExecutionPolicy Bypass -File "$PSScriptRoot\setup.ps1"
exit $LASTEXITCODE
