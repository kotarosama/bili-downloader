[CmdletBinding()]
param([string]$ToolsDir = (Join-Path $PSScriptRoot '..\tools'))

$ErrorActionPreference = 'Stop'
$ToolsDir = [System.IO.Path]::GetFullPath($ToolsDir)
New-Item -ItemType Directory -Path $ToolsDir -Force | Out-Null
$temp = Join-Path ([System.IO.Path]::GetTempPath()) ("bili-tools-" + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $temp | Out-Null

function Get-VerifiedFile($Url, $FileName, $Sha256) {
    $asset = Join-Path $temp $FileName
    & curl.exe --fail --silent --show-error --location --retry 2 --output $asset $Url
    if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $asset -Algorithm SHA256).Hash -ne $Sha256) {
        throw "Download or SHA-256 verification failed for $FileName"
    }
    return $asset
}

try {
    $yt = Get-VerifiedFile 'https://github.com/yt-dlp/yt-dlp/releases/download/2026.12.12/yt-dlp.exe' 'yt-dlp.exe' '4ecf269cf8d492df9a1e5c8b52658a2b531bb18cb7739045229707fa3d8c76b6'
    $archive = Get-VerifiedFile 'https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.1-essentials_build.zip' 'ffmpeg.zip' 'b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd'
    & tar.exe -xf $archive -C $temp
    if ($LASTEXITCODE -ne 0) { throw "Could not extract FFmpeg." }
    $ff = Get-ChildItem -LiteralPath $temp -Directory | Where-Object { $_.Name -like 'ffmpeg-9.1*' } | Select-Object -First 1
    if (!$ff) { throw "Could not find the FFmpeg executables." }
    Copy-Item -LiteralPath $yt -Destination $ToolsDir
    Copy-Item -LiteralPath (Join-Path $ff.FullName 'bin\ffmpeg.exe'),(Join-Path $ff.FullName 'bin\ffprobe.exe') -Destination $ToolsDir
} finally {
    $resolved = (Resolve-Path -LiteralPath $temp).Path
    if ($resolved -eq $temp -and (Split-Path $resolved -Leaf) -match '^bili-tools-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
