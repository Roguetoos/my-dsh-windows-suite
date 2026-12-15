# Capture one screen to a PNG and report what was written.
# Component: screenshot. Invoked by lib/powershell.js — stdout must stay pure JSON.
param(
    [Parameter(Mandatory = $true)][string]$Out,
    [int]$Monitor = 0
)

$ErrorActionPreference = 'Stop'

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$screens = [System.Windows.Forms.Screen]::AllScreens
if ($Monitor -lt 0 -or $Monitor -ge $screens.Count) {
    throw "monitor index $Monitor out of range (0..$($screens.Count - 1))"
}

$bounds = $screens[$Monitor].Bounds

$directory = Split-Path -Parent $Out
if ($directory -and -not (Test-Path -LiteralPath $directory)) {
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
}

$bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
try {
    $graphics.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
    $bitmap.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
}
finally {
    $graphics.Dispose()
    $bitmap.Dispose()
}

$info = Get-Item -LiteralPath $Out
[pscustomobject]@{
    path    = $info.FullName
    bytes   = $info.Length
    width   = $bounds.Width
    height  = $bounds.Height
    monitor = $Monitor
    screens = $screens.Count
} | ConvertTo-Json -Compress
