# Sets up Eghodo on Windows. It is safe to run again: it only adds what is missing.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Step($text) { Write-Host "`n$text" -ForegroundColor Green }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what did not work. Read the lines above, then run setup.ps1 again." } }
function Update-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Install($name, $id) {
    Step "Installing $name"
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "winget is missing. Install 'App Installer' from the Microsoft Store, then run setup.ps1 again."
    }
    winget install --exact --id $id --accept-source-agreements --accept-package-agreements
    # winget also reports a failure when the program is already there, so what counts is
    # whether the program can be found afterwards.
    Update-Path
}
function Test-Python($path, $version) {
    # Really runs it. This leaves out the Microsoft Store placeholder, 32-bit Python and removed copies.
    if (-not $path -or -not (Test-Path $path)) { return $false }
    $code = "import sys, venv, ensurepip; print('%d.%d %s' % (sys.version_info[0], sys.version_info[1], sys.maxsize > 2**32))"
    $answer = try { & $path -c $code 2>$null } catch { $null }
    return "$answer".Trim() -eq "$version True"
}
function Find-Python {
    # Newer versions than 3.13 are left out, because the 3D package does not support them yet.
    foreach ($version in "3.13", "3.12") {
        $places = @()
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $places += try { & py "-$version" -c "import sys; print(sys.executable)" 2>$null } catch { $null }
        }
        # The py launcher is not always installed, so also look where Windows notes each Python.
        foreach ($root in "HKCU:\Software\Python", "HKLM:\Software\Python") {
            $key = Get-Item "$root\PythonCore\$version\InstallPath" -ErrorAction SilentlyContinue
            if ($key -and $key.GetValue("")) { $places += Join-Path $key.GetValue("") "python.exe" }
        }
        $short = $version -replace "\.", ""
        $places += "$env:LOCALAPPDATA\Programs\Python\Python$short\python.exe"
        $places += "$env:ProgramFiles\Python$short\python.exe"
        $places += "C:\Python$short\python.exe"
        $places += Get-Command python, "python$version" -All -CommandType Application -ErrorAction SilentlyContinue |
            ForEach-Object { $_.Source }
        foreach ($path in $places) {
            if (Test-Python $path $version) { return $path }
        }
    }
    return $null
}

# NOTE: STEP 1 - Programs
$python = Find-Python
foreach ($version in "3.13", "3.12") {
    if ($python) { break }
    Install "Python $version" "Python.Python.$version"
    $python = Find-Python
}
if (-not $python) { throw "Python 3.13 was not found. Install it from https://www.python.org/downloads/windows/, open a new PowerShell window and run setup.ps1 again." }
Write-Host "Using $python"
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Install "Node.js" "OpenJS.NodeJS.LTS" }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    throw "Node.js was not found. Open a new PowerShell window and run setup.ps1 again."
}

# NOTE: STEP 2 - Settings file with its own secret
if (-not (Test-Path .env)) {
    Step "Making the .env file"
    Copy-Item .env.example .env
}
# Also for a .env that was made by hand. Everything else in it stays as it is.
$text = [IO.File]::ReadAllText("$PSScriptRoot\.env")
if ($text -notmatch "(?m)^JWT_SECRET_KEY=\S{32,}") {
    Step "Adding the login secret to .env"
    $secret = & $python -c "import secrets; print(secrets.token_hex(32))"
    Check "Making the login secret"
    $text = $text -replace "(?m)^[ \t]*JWT_SECRET_KEY[ \t]*=[^\r\n]*(\r?\n)?", ""
    # Written without the invisible mark that Windows PowerShell puts at the start of a file.
    [IO.File]::WriteAllText("$PSScriptRoot\.env", "JWT_SECRET_KEY=$secret`r`n$text")
}

# NOTE: STEP 3 - Backend packages
Step "Installing the backend packages"
if (-not (Test-Path eghodo_back\venv\Scripts\python.exe)) { & $python -m venv eghodo_back\venv; Check "Making the Python folder" }
$venv = "$PSScriptRoot\eghodo_back\venv\Scripts\python.exe"
& $venv -m pip install --quiet --disable-pip-version-check -r eghodo_back\requirements.txt
Check "Installing the backend packages"

# NOTE: STEP 4 - Website
Step "Building the website"
Push-Location eghodo_front
try {
    npm.cmd ci --omit=dev --no-fund --no-audit
    Check "Installing the website packages"
    npm.cmd run build
    Check "Building the website"
} finally { Pop-Location }

# NOTE: STEP 5 - AI engine. The model itself is the one that Iwenna downloaded.
if (-not (Get-Command llama-server -ErrorAction SilentlyContinue)) {
    if (Get-Command winget -ErrorAction SilentlyContinue) { Install "the AI engine" "ggml.llamacpp" }
    if (-not (Get-Command llama-server -ErrorAction SilentlyContinue)) {
        Write-Host "The AI engine was not found in this window. Everything except the offline AI works without it." -ForegroundColor Yellow
    }
}

# NOTE: STEP 6 - What is still to be filled in
$settings = Get-Content .env -Raw
if ($settings -match "(?m)^MONGO_URI=.*<db_password>" -and $settings -match "(?m)^MONGO_PASSWORD=\s*$") {
    Step "One thing left: open .env, fill in MONGO_USERNAME and MONGO_PASSWORD, then run .\start.ps1"
} else {
    Step "Eghodo is ready. Start it with: .\start.ps1"
}
