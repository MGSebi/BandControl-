# Builds dist\BandControl-Setup-<version>.exe (plus a .sha256 file for the updater).
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 [-SkipTests]
param([switch]$SkipTests)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Step($text) { Write-Host "`n== $text ==" -ForegroundColor Cyan }

Step 'Python-Umgebung'
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3 -m venv .venv } else { python -m venv .venv }
}
$py = Join-Path $root '.venv\Scripts\python.exe'
& $py -m pip install -q --upgrade pip
& $py -m pip install -q -r requirements.txt -r requirements-dev.txt pyinstaller
if ($LASTEXITCODE) { throw 'Pakete konnten nicht installiert werden' }

if (-not $SkipTests) {
    Step 'Tests'
    & $py -m pytest -q tests
    if ($LASTEXITCODE) { throw 'Tests fehlgeschlagen - Build abgebrochen' }
}

$version = (& $py -c "import bandcontrol; print(bandcontrol.__version__)").Trim()
Write-Host "Version $version"

Step 'Realtek-Firmware und Icon'
New-Item -ItemType Directory -Force 'build\firmware' | Out-Null
& $py -m bandcontrol firmware 'build\firmware'
if (-not (Get-ChildItem 'build\firmware' -ErrorAction SilentlyContinue)) { throw 'Firmware-Download fehlgeschlagen' }
& $py -c "from bandcontrol.gui.artwork import write_ico; write_ico(r'build\BandControl.ico')"

Step 'Programm bauen (PyInstaller)'
& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath 'build\pyinstaller' 'packaging\BandControl.spec'
if ($LASTEXITCODE) { throw 'PyInstaller fehlgeschlagen' }

Step 'Installer bauen (Inno Setup)'
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    Write-Host 'Inno Setup fehlt - wird per winget installiert ...'
    winget install --id JRSoftware.InnoSetup -e --scope user --silent --accept-package-agreements --accept-source-agreements
    $iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
}
& $iscc "/DAppVersion=$version" 'packaging\installer.iss'
if ($LASTEXITCODE) { throw 'Inno Setup fehlgeschlagen' }

$setup = "dist\BandControl-Setup-$version.exe"
$hash = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
"$hash  BandControl-Setup-$version.exe" | Out-File -Encoding ascii "$setup.sha256"

Step 'Fertig'
Write-Host "Installer: $root\$setup"
Write-Host "SHA-256:   $hash"
