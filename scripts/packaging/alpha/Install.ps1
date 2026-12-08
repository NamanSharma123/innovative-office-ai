# Installs the UNSIGNED internal alpha for the current user. No administrator rights; no registry changes,
# file associations or services. Without -EditorProtection no firewall rule is added and there is no prompt.
#   -Target     folder to install into (must not exist, unless -Upgrade)
#   -Upgrade    replace an installed copy in -Target; the old copy is restored if anything fails
#   -Provision  JSON with default settings for this installation (theme, retention_hours, low_disk_gb)
#   -NoShortcut no Start menu entry
#   -LogFile    append what happened to this file
#   -EditorProtection  also add the firewall rules that keep LibreOffice off the network (needed to create documents).
#                      Windows asks for administrator permission unless this PowerShell is already elevated.
# Exit code 0 on success, 1 on any failure, 3 if the program was installed but editor protection was not.
param(
    [string]$Target = (Join-Path $env:LOCALAPPDATA 'Programs\InnovativeOfficeAI-alpha'),
    [switch]$NoShortcut,
    [switch]$Upgrade,
    [string]$Provision,
    [string]$LogFile,
    [switch]$EditorProtection
)
$ErrorActionPreference = 'Stop'
$source = $PSScriptRoot

function Write-Log([string]$Text) {
    Write-Output $Text
    if ($LogFile) { Add-Content -LiteralPath $LogFile -Value "$(Get-Date -Format o) $Text" -Encoding UTF8 }
}
trap { Write-Log "FAILED: $_"; break }

$installed = Test-Path -LiteralPath (Join-Path $Target '.ioai-installed')
if (Test-Path -LiteralPath $Target) {
    if (-not $Upgrade) { throw "The target already exists. Use -Upgrade, uninstall first or choose another: $Target" }
    if (-not $installed) { throw "The target is not an installed copy, so it will not be replaced: $Target" }
    if (Get-Process -Name InnovativeOfficeAI -ErrorAction SilentlyContinue) { throw 'Close Innovative Office AI first.' }
}
$settings = $null
if ($Provision) {
    $settings = Get-Content -LiteralPath $Provision -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($name in $settings.PSObject.Properties.Name) {
        if (@('theme', 'retention_hours', 'low_disk_gb') -notcontains $name) { throw "Unknown provisioning setting: $name" }
    }
}
Write-Log "Checking package files"
# Every listed file must be present and unchanged before anything is copied.
foreach ($line in Get-Content -LiteralPath (Join-Path $source 'SHA256SUMS.txt') -Encoding UTF8) {
    $hash, $relative = $line -split '  ', 2
    $actual = (Get-FileHash -LiteralPath (Join-Path $source $relative) -Algorithm SHA256).Hash
    if ($actual -ne $hash) { throw "Checksum mismatch, nothing was installed: $relative" }
}
# A file the list does not name (for example a planted library) also stops the install.
$listed = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
foreach ($line in [IO.File]::ReadAllLines((Join-Path $source 'SHA256SUMS.txt'))) {
    $null = $listed.Add((($line -split '  ', 2)[1]).Replace('/', '\'))
}
$null = $listed.Add('SHA256SUMS.txt')
$folder = (Get-Item -LiteralPath $source).FullName.TrimEnd('\')
foreach ($file in [IO.Directory]::EnumerateFiles($folder, '*', [IO.SearchOption]::AllDirectories)) {
    $relative = $file.Substring($folder.Length + 1)
    if (-not $listed.Contains($relative)) { throw "Unlisted file in the package, nothing was installed: $relative" }
}
$previous = $null
$kept = $null
if (Test-Path -LiteralPath $Target) {
    $old = Join-Path $Target 'app\_internal\provisioning.json'
    if (Test-Path -LiteralPath $old) { $kept = [IO.File]::ReadAllBytes($old) }
    $previous = "$($Target.TrimEnd('\')).previous"
    if (Test-Path -LiteralPath $previous) { throw "An earlier upgrade left this folder; inspect and remove it: $previous" }
    Move-Item -LiteralPath $Target -Destination $previous
}
try {
    New-Item -ItemType Directory -Path $Target | Out-Null
    Copy-Item -Path (Join-Path $source '*') -Destination $Target -Recurse
    $provisioned = Join-Path $Target 'app\_internal\provisioning.json'
    if ($settings) { Copy-Item -LiteralPath $Provision -Destination $provisioned }
    elseif ($kept) { [IO.File]::WriteAllBytes($provisioned, $kept) }
    # The optional translation files stay through an upgrade.
    if ($previous) {
        $translation = Join-Path $previous 'app\_internal\translation-models'
        if (Test-Path -LiteralPath $translation) {
            Copy-Item -LiteralPath $translation -Destination (Join-Path $Target 'app\_internal\translation-models') -Recurse
        }
    }
    Set-Content -LiteralPath (Join-Path $Target '.ioai-installed') -Value 'Innovative Office AI internal alpha' -Encoding UTF8
    # PDF and picture files are read inside a Windows AppContainer. This lets that container, and no other
    # application, read the program files (jobs/appcontainer.py). Without it those tools stay switched off.
    $capability = 'S-1-15-3-1024-3019482889-4126715446-4253205427-584495007-1531325484-2129632339-93308156-4039700826'
    & (Join-Path $env:SystemRoot 'System32\icacls.exe') (Join-Path $Target 'app') /grant "*$($capability):(OI)(CI)(RX)" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'The protected area for reading files could not be set up.' }
} catch {
    if (Test-Path -LiteralPath $Target) { Remove-Item -LiteralPath $Target -Recurse -Force }
    if ($previous) { Move-Item -LiteralPath $previous -Destination $Target }
    throw
}
if ($previous) {
    # Only what a package contains; anything else the user put there stays, and the folder with it.
    foreach ($name in 'app', 'third_party_licenses', 'sbom.cdx.json', 'VERSION.txt', 'SHA256SUMS.txt', 'README-ALPHA.txt',
        'Install.ps1', '.ioai-installed', 'Uninstall.ps1', 'Set-EditorProtection.ps1', 'Install-Translation.ps1') {
        $path = Join-Path $previous $name
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
    }
    if (-not (Get-ChildItem -LiteralPath $previous -Force)) { Remove-Item -LiteralPath $previous }
    else { Write-Log "Other files from the old copy were kept in $previous" }
}
if (-not $NoShortcut) {
    $link = Join-Path ([Environment]::GetFolderPath('Programs')) 'Innovative Office AI (alpha).lnk'
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
    $shortcut.TargetPath = Join-Path $Target 'app\InnovativeOfficeAI.exe'
    $shortcut.WorkingDirectory = Join-Path $Target 'app'
    $shortcut.Save()
}
Write-Log "Installed to $Target"
if ($EditorProtection) {
    & (Join-Path $Target 'Set-EditorProtection.ps1') -Action Install -LogFile $LogFile
    if ($LASTEXITCODE -ne 0) {
        Write-Log 'The program is installed, but editor protection is not. Set it up from the Writer screen.'
        exit 3
    }
}
