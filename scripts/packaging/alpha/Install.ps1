# Installs the UNSIGNED internal alpha for the current user. No administrator rights; no registry changes,
# file associations, services or firewall rules. -Target chooses the folder (it must not exist yet).
param(
    [string]$Target = (Join-Path $env:LOCALAPPDATA 'Programs\InnovativeOfficeAI-alpha'),
    [switch]$NoShortcut
)
$ErrorActionPreference = 'Stop'
$source = $PSScriptRoot
if (Test-Path -LiteralPath $Target) { throw "The target already exists. Uninstall first or choose another: $Target" }
# Every listed file must be present and unchanged before anything is copied.
foreach ($line in Get-Content -LiteralPath (Join-Path $source 'SHA256SUMS.txt') -Encoding UTF8) {
    $hash, $relative = $line -split '  ', 2
    $actual = (Get-FileHash -LiteralPath (Join-Path $source $relative) -Algorithm SHA256).Hash
    if ($actual -ne $hash) { throw "Checksum mismatch, nothing was installed: $relative" }
}
New-Item -ItemType Directory -Path $Target | Out-Null
Copy-Item -Path (Join-Path $source '*') -Destination $Target -Recurse
Set-Content -LiteralPath (Join-Path $Target '.ioai-installed') -Value 'Innovative Office AI internal alpha' -Encoding UTF8
if (-not $NoShortcut) {
    $link = Join-Path ([Environment]::GetFolderPath('Programs')) 'Innovative Office AI (alpha).lnk'
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
    $shortcut.TargetPath = Join-Path $Target 'app\InnovativeOfficeAI.exe'
    $shortcut.WorkingDirectory = Join-Path $Target 'app'
    $shortcut.Save()
}
Write-Output "Installed to $Target"
