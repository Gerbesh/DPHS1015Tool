$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

if (-not (Test-Path '.venv')) {
    python -m venv .venv
}

& .\.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed with exit code $LASTEXITCODE" }

& .\.venv\Scripts\pyinstaller.exe --noconfirm --clean --onedir --windowed --name DPHS1015Tool --add-data "Main.qml;." dphs1015tool.py
if ($LASTEXITCODE -ne 0) { throw "DPHS1015Tool PyInstaller failed with exit code $LASTEXITCODE" }

# Python and Qt wheels can contain different VC runtime patch levels. Windows
# searches the bundle root first, so place Qt's matching (newer) runtime there.
$qtRuntime = Join-Path $PSScriptRoot '.venv\Lib\site-packages\PySide6'
$appRuntime = Join-Path $PSScriptRoot 'dist\DPHS1015Tool\_internal'
Get-ChildItem -LiteralPath $qtRuntime -File | Where-Object { $_.Name -match '^(concrt140|msvcp140.*|vcruntime140.*)\.dll$' } |
    Copy-Item -Destination $appRuntime -Force
# Do not ship the unrelated ICU copied from Poppler on the developer PATH.
# Qt 6 on Windows intentionally resolves the system ICU API instead.
Remove-Item -LiteralPath (Join-Path $appRuntime 'icuuc.dll'), (Join-Path $appRuntime 'icudt78.dll') -Force -ErrorAction SilentlyContinue

& .\.venv\Scripts\pyinstaller.exe --noconfirm --clean --onefile --console --name DPHS1015Probe probe_dongle.py
if ($LASTEXITCODE -ne 0) { throw "DPHS1015Probe PyInstaller failed with exit code $LASTEXITCODE" }

Write-Host ''
Write-Host 'Built:'
Write-Host "  $PSScriptRoot\dist\DPHS1015Tool\DPHS1015Tool.exe"
Write-Host "  $PSScriptRoot\dist\DPHS1015Probe.exe"
