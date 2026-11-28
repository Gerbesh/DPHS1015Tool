# Builds the portable app: dist\DPHS1015Tool\ and a zip of it for release.
# Needs 64-bit Python 3.12 from python.org (with the "py" launcher).
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

if (-not (Test-Path '.venv')) {
    py -3.12 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create .venv. Install 64-bit Python 3.12 from python.org.' }
}
$python = '.\.venv\Scripts\python.exe'

& $python -m pip install --disable-pip-version-check --quiet -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed ($LASTEXITCODE)." }

& $python -m unittest discover
if ($LASTEXITCODE -ne 0) { throw 'Tests failed; nothing was built.' }

if (Get-Process DPHS1015Tool -ErrorAction SilentlyContinue) {
    throw 'DPHS1015Tool is running. Exit it from the tray icon, then build again.'
}

& $python -m PyInstaller --noconfirm --clean DPHS1015Tool.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)." }

# Python and Qt ship different patch levels of the VC runtime. Windows looks in
# the bundle root first, so put Qt's (newer) copy there.
$bundle = Join-Path $PSScriptRoot 'dist\DPHS1015Tool\_internal'
Get-ChildItem -LiteralPath '.venv\Lib\site-packages\PySide6' -File |
    Where-Object { $_.Name -match '^(concrt140|msvcp140.*|vcruntime140.*)\.dll$' } |
    Copy-Item -Destination $bundle -Force

$version = (Select-String -LiteralPath 'dphs1015tool.py' -Pattern '^APP_VERSION = "(.+)"').Matches[0].Groups[1].Value
$zip = Join-Path $PSScriptRoot "dist\DPHS1015Tool-$version-win64.zip"
# The zip is made from a copy without assets\headset.png: that product photo is an
# optional local extra, and the window draws its own headset when it is missing.
$stage = Join-Path $PSScriptRoot 'build\zip'
Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
Copy-Item -LiteralPath 'dist\DPHS1015Tool' -Destination (Join-Path $stage 'DPHS1015Tool') -Recurse
Remove-Item -LiteralPath (Join-Path $stage 'DPHS1015Tool\_internal\assets') -Recurse -Force -ErrorAction SilentlyContinue
Compress-Archive -Path (Join-Path $stage 'DPHS1015Tool') -DestinationPath $zip -Force
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash.ToLowerInvariant()
"$hash  $(Split-Path -Leaf $zip)" | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'dist\SHA256SUMS.txt') -Encoding ascii

Write-Host ''
Write-Host "App: $PSScriptRoot\dist\DPHS1015Tool\DPHS1015Tool.exe"
Write-Host "Zip: $zip ($([math]::Round((Get-Item -LiteralPath $zip).Length / 1MB)) MB)"
