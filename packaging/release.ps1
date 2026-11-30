# Publishes the built installer as a GitHub release, which the in-app updater then offers to everyone.
#   1. Raise __version__ in bandcontrol\__init__.py
#   2. build.bat
#   3. powershell -ExecutionPolicy Bypass -File packaging\release.ps1 -Notes "Was ist neu ..."
# Needs the GitHub CLI (gh) and a repository with this code (owner/name goes into the app under
# Updates & Info -> GitHub-Repository, or into DEFAULT_REPO in bandcontrol\updater.py).
param([string]$Notes = '')

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root '.venv\Scripts\python.exe'
$version = (& $py -c "import bandcontrol; print(bandcontrol.__version__)").Trim()
$setup = "dist\BandControl-Setup-$version.exe"
if (-not (Test-Path $setup)) { throw "$setup fehlt - zuerst build.bat ausführen" }
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { throw 'GitHub CLI (gh) fehlt: winget install GitHub.cli' }
if (-not $Notes) { $Notes = "BandControl $version" }

gh release create "v$version" $setup "$setup.sha256" --title "BandControl $version" --notes $Notes
if ($LASTEXITCODE) { throw 'Release fehlgeschlagen' }
Write-Host "Release v$version veröffentlicht. Installierte Versionen finden das Update beim nächsten Start."
