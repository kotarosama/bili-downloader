[CmdletBinding()]
param([string]$Python = '', [string]$ToolsDir = '', [switch]$Test)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (!$ToolsDir) { $ToolsDir = Join-Path $root 'tools' }
$ToolsDir = [System.IO.Path]::GetFullPath($ToolsDir)
if (!$Python) {
    $Python = Join-Path $root '.venv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $Python)) {
        & py -3.12 -m venv (Join-Path $root '.venv')
        if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 is required.' }
    }
}
& $Python -m pip install -r (Join-Path $root 'requirements-dev.txt')
if ($LASTEXITCODE -ne 0) { throw 'Could not install the build requirements.' }
foreach ($file in 'yt-dlp.exe','ffmpeg.exe','ffprobe.exe') {
    if (!(Test-Path -LiteralPath (Join-Path $ToolsDir $file))) {
        & (Join-Path $PSScriptRoot 'setup-tools.ps1') -ToolsDir $ToolsDir
        break
    }
}
$env:BILI_DEV_TOOLS = $ToolsDir
Push-Location -LiteralPath $root
try {
    if ($Test) { & $Python -B -m pytest -q -ra -p no:cacheprovider }
    else { & $Python -B main.py }
    if ($LASTEXITCODE -ne 0) { throw ('Process returned exit code ' + $LASTEXITCODE) }
} finally {
    Pop-Location
}
