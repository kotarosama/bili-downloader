[CmdletBinding()]
param([string]$Python = '', [string]$ToolsDir = '', [string]$DistDir = '', [string]$BuildDir = '')

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (!$Python) { $Python = Join-Path $root '.venv\Scripts\python.exe' }
if (!$ToolsDir) { $ToolsDir = Join-Path $root 'tools' }
if (!$DistDir) { $DistDir = Join-Path $root 'dist' }
if (!$BuildDir) { $BuildDir = Join-Path $root 'build' }
if (Test-Path -LiteralPath (Join-Path $DistDir 'Bili Downloader')) {
    throw 'Choose an empty output location. An existing portable folder may contain user data.'
}
& $Python -c 'import struct,sys; assert sys.version_info[:2] == (3,12) and struct.calcsize("P") == 8'
if ($LASTEXITCODE -ne 0) { throw 'The build requires 64-bit Python 3.12.' }
foreach ($file in 'yt-dlp.exe','ffmpeg.exe','ffprobe.exe') {
    if (!(Test-Path -LiteralPath (Join-Path $ToolsDir $file))) { throw 'Run scripts/setup-tools.ps1 first.' }
}
$translation = & $Python -c "from pathlib import Path; from PySide6.QtCore import QLibraryInfo as Q; print(Path(Q.path(Q.LibraryPath.TranslationsPath)) / 'qtbase_ja.qm')"
Push-Location -LiteralPath $root
try {
    New-Item -ItemType Directory -Path $BuildDir -Force | Out-Null
    $arguments = @('--noconfirm','--windowed','--onedir','--noupx','--name','Bili Downloader',
                   '--icon',(Join-Path $root 'resources\app.ico'),
                   '--add-data',((Join-Path $root 'resources') + ';resources'),
                   '--distpath',$DistDir,'--workpath',$BuildDir,'--specpath',$BuildDir)
    if (Test-Path -LiteralPath $translation) { $arguments += @('--add-data', ($translation + ';resources')) }
    & $Python -m PyInstaller @arguments (Join-Path $root 'main.py')
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
    $bundle = Join-Path $DistDir 'Bili Downloader'
    $media = Join-Path $bundle 'tools'
    New-Item -ItemType Directory -Path $media | Out-Null
    foreach ($file in 'yt-dlp.exe','ffmpeg.exe','ffprobe.exe') {
        Copy-Item -LiteralPath (Join-Path $ToolsDir $file) -Destination $media
    }
    Copy-Item -LiteralPath 'LICENSE.txt','THIRD-PARTY-NOTICES.md','licenses' -Destination $bundle -Recurse
    if (Test-Path -LiteralPath 'README.md') { Copy-Item -LiteralPath 'README.md' -Destination $bundle }
    New-Item -ItemType File -Path (Join-Path $bundle 'portable.flag') | Out-Null
    Write-Output (Join-Path $bundle 'Bili Downloader.exe')
} finally {
    Pop-Location
}
