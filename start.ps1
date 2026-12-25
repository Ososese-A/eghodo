# Opens Eghodo in the browser. Keep this window open while you use it.
$ErrorActionPreference = "Stop"
$python = "$PSScriptRoot\eghodo_back\venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Run setup.ps1 first." }

Set-Location "$PSScriptRoot\eghodo_back"
Start-Job { Start-Sleep 8; Start-Process "http://localhost:5070" } | Out-Null
& $python main.py
