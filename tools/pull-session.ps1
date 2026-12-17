<#
    Copies recordings onto this PC.

    There are two routes, because the companion app changed where a night can
    live:

      -From Watch   straight off the watch over Wi-Fi debugging. No phone
                    involved, but the watch has to be paired to adb first.
      -From Phone   out of the phone's Downloads folder, where the companion
                    app puts anything it has pulled over Bluetooth. The phone
                    is usually already attached over USB, so this is the
                    shorter path.

    Usage:
        .\tools\pull-session.ps1 -From Phone              # list
        .\tools\pull-session.ps1 -From Phone -Latest      # pull newest
        .\tools\pull-session.ps1 -From Watch -Session 20261218-230145
#>
[CmdletBinding()]
param(
    [ValidateSet("Watch", "Phone")]
    [string]$From = "Phone",
    [string]$Serial,
    [string]$Session,
    [switch]$Latest,
    [string]$Destination = "$PSScriptRoot\..\data"
)

$ErrorActionPreference = "Stop"
$pkg = "ca.simplesecurity.pixelsleep"

$root = if ($From -eq "Watch") {
    "/sdcard/Android/data/$pkg/files/sessions"
} else {
    "/sdcard/Download/PixelSleep"
}

function Invoke-Adb {
    param([string[]]$AdbArgs)
    $full = @()
    if ($Serial) { $full += @("-s", $Serial) }
    $full += $AdbArgs
    & adb @full
}

$devices = (& adb devices) | Select-Object -Skip 1 |
    Where-Object { $_ -match "\sdevice$" }
if (-not $devices) {
    throw "No adb device attached."
}
if (-not $Serial -and $devices.Count -gt 1) {
    Write-Host "More than one device attached. Pass -Serial with one of:"
    $devices | ForEach-Object { Write-Host "  $_" }
    throw "Serial required. The watch and phone are both visible to adb."
}

$listing = Invoke-Adb @("shell", "ls", "-1", $root) 2>$null
$sessions = $listing | Where-Object { $_ -and $_ -notmatch "No such file" } | Sort-Object
if (-not $sessions) {
    if ($From -eq "Phone") {
        throw "Nothing under $root. Pull a night to the phone with the companion app first."
    }
    throw "Nothing under $root. Has a recording been made and stopped?"
}

if (-not $Session -and -not $Latest) {
    Write-Host "Sessions on the $($From.ToLower()):"
    foreach ($s in $sessions) {
        $size = (Invoke-Adb @("shell", "du", "-sh", "$root/$s")) -split "\s+" |
            Select-Object -First 1
        Write-Host ("  {0,-28} {1}" -f $s, $size)
    }
    Write-Host "`nPull one with -Session <name>, or the newest with -Latest."
    return
}

if ($Latest) { $Session = $sessions | Select-Object -Last 1 }
if ($sessions -notcontains $Session) { throw "No session named $Session on the $From." }

$null = New-Item -ItemType Directory -Force -Path $Destination
$target = Join-Path $Destination $Session
Write-Host "Pulling $Session into $target"
Invoke-Adb @("pull", "$root/$Session", $target)

$bytes = (Get-ChildItem $target -File -Recurse | Measure-Object -Property Length -Sum).Sum
Write-Host ("Pulled {0:N1} MB" -f ($bytes / 1MB))
Write-Host "`nAnalyse it with:"
Write-Host "  cd analysis"
Write-Host "  python analyze.py ..\data\$Session --out ..\reports"
