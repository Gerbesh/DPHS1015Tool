$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) {
    throw 'The 64-bit .NET Framework compiler is required.'
}

$output = Join-Path $PSScriptRoot 'dist\release'
$null = New-Item -ItemType Directory -Path $output -Force
$app = Join-Path $output 'DPHS1015Tool.exe'
$probe = Join-Path $output 'DPHS1015Probe.exe'

$common = @('/nologo', '/optimize+', '/platform:x64', '/reference:System.Windows.Forms.dll',
            '/resource:runtime-requirements.txt,runtime-requirements.txt')
& $compiler @common '/target:winexe' "/out:$app" '/resource:dphs1015tool.py,dphs1015tool.py' '/resource:Main.qml,Main.qml' Launcher.cs
if ($LASTEXITCODE -ne 0) { throw "Monitor launcher compilation failed ($LASTEXITCODE)." }

& $compiler @common '/target:exe' '/define:PROBE' "/out:$probe" '/resource:probe_dongle.py,probe_dongle.py' Launcher.cs
if ($LASTEXITCODE -ne 0) { throw "Probe launcher compilation failed ($LASTEXITCODE)." }

$hashes = foreach ($file in @($app, $probe)) {
    $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash.ToLowerInvariant()
    "$hash  $([System.IO.Path]::GetFileName($file))"
}
$hashes | Set-Content -LiteralPath (Join-Path $output 'SHA256SUMS.txt') -Encoding ascii
Get-Item -LiteralPath $app, $probe | Select-Object Name, Length
