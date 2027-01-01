# Installs the UNSIGNED internal alpha for the current user. No administrator rights, file associations or services;
# no registry changes except with -Register. Without -EditorProtection no firewall rule is added and there is no prompt.
#   -Target     folder to install into (must not exist, unless -Upgrade)
#   -Upgrade    replace an installed copy in -Target; the old copy is restored if anything fails, and also when an
#               earlier upgrade was interrupted
#   -Source     the unpacked package to install (default: the folder of this script)
#   -Provision  JSON with default settings for this installation (theme, retention_hours, low_disk_gb)
#   -NoShortcut no Start menu entry
#   -DesktopShortcut  also a shortcut on this user's desktop
#   -Register   list the program in Windows Settings, Apps, for this user, so that it can be removed there
#   -LogFile    append what happened to this file
#   -EditorProtection  also add the firewall rules that keep LibreOffice off the network (needed to create documents).
#                      Windows asks for administrator permission unless this PowerShell is already elevated.
# Exit code 0 on success, 1 on any failure, 3 if the program was installed but editor protection was not.
param(
    [string]$Target = (Join-Path $env:LOCALAPPDATA 'Programs\InnovativeOfficeAI-alpha'),
    [switch]$NoShortcut,
    [switch]$DesktopShortcut,
    [switch]$Register,
    [switch]$Upgrade,
    [string]$Provision,
    [string]$LogFile,
    [switch]$EditorProtection,
    [string]$Source = $PSScriptRoot
)
$ErrorActionPreference = 'Stop'
$preview = Test-Path -LiteralPath (Join-Path $Source 'app\Start-Office.cmd')
if ($preview) {
    if ($EditorProtection) { throw 'The desktop preview does not ship the Office engine.' }
    if (-not $PSBoundParameters.ContainsKey('Target')) {
        $Target = Join-Path $env:LOCALAPPDATA 'Programs\InnovativeOfficeAI-Preview'
    }
}

function Write-Log([string]$Text) {
    Write-Output $Text
    if ($LogFile) { Add-Content -LiteralPath $LogFile -Value "$(Get-Date -Format o) $Text" -Encoding UTF8 }
}
trap { Write-Log "FAILED: $_"; break }

# Full paths, because .NET calls and PowerShell resolve relative ones differently.
$Target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Target).TrimEnd('\')
$Source = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Source)
if ($Target -match '^[A-Za-z]:$') { throw 'Choose a folder, not a whole drive.' }
$marker = '.ioai-installed'
$markerText = 'Innovative Office AI internal alpha'
# What a package puts into the installed folder. Nothing else is ever deleted.
$owned = @('app', 'third_party_licenses', 'sbom.cdx.json', 'VERSION.txt', 'SHA256SUMS.txt', 'README-ALPHA.txt',
    'Install.ps1', 'Uninstall.ps1', 'Set-EditorProtection.ps1', 'Install-Translation.ps1', 'Install-Assistant.ps1', $marker)
if ($preview) { $markerText = 'Innovative Office AI desktop preview' }
function Test-Installed([string]$Folder) {
    $file = Join-Path $Folder $marker
    (Test-Path -LiteralPath $file) -and ((Get-Content -LiteralPath $file -Raw) -like "$markerText*")
}
# An old copy that is no longer wanted. The marker goes first, so a half-removed copy is never taken for a good one.
# Files that are not the package's stay. A failure here is reported but does not undo a finished installation.
function Remove-OldCopy([string]$Folder) {
    try {
        $file = Join-Path $Folder $marker
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file -Force }
        foreach ($name in $owned) {
            $path = Join-Path $Folder $name
            if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
        }
        if (-not (Get-ChildItem -LiteralPath $Folder -Force)) { Remove-Item -LiteralPath $Folder }
        else { Write-Log "Other files from the old copy were kept in $Folder" }
    } catch {
        Write-Log "Some files of the old copy could not be removed and were left in $Folder"
    }
}
# An upgrade cut short (power loss, ended process, failed rollback) leaves the old copy aside and an unfinished one
# without the marker, which is written last. Put the old copy back, but only over a folder holding nothing but ours.
$aside = "$Target.previous"
if ($Upgrade -and (Test-Installed $aside) -and -not (Test-Installed $Target)) {
    if (Test-Path -LiteralPath $Target) {
        $others = @(Get-ChildItem -LiteralPath $Target -Force | Where-Object { $owned -notcontains $_.Name })
        if ($others) { throw "An unfinished upgrade cannot be repaired automatically, because $Target holds other files." }
        Remove-Item -LiteralPath $Target -Recurse -Force
    }
    Move-Item -LiteralPath $aside -Destination $Target
    Write-Log 'An interrupted upgrade was found; the previous copy was restored.'
}
$installed = Test-Path -LiteralPath (Join-Path $Target '.ioai-installed')
if (Test-Path -LiteralPath $Target) {
    if (-not (Test-Installed $Target)) { throw 'Incompatible installation. Choose another target.' }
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
    # Left by an earlier upgrade: clear what is ours; whatever else is in it is moved out of the way, not deleted.
    if (Test-Path -LiteralPath $previous) {
        if (-not (Test-Installed $previous)) { throw 'Unrecognized previous copy. Choose another target.' }
        Remove-OldCopy $previous
        if (Test-Path -LiteralPath $previous) {
            Move-Item -LiteralPath $previous -Destination "$previous-$(Get-Date -Format yyyyMMddHHmmss)"
        }
    }
    Move-Item -LiteralPath $Target -Destination $previous
}
try {
    New-Item -ItemType Directory -Path $Target | Out-Null
    foreach ($item in Get-ChildItem -LiteralPath $source -Force) {
        Copy-Item -LiteralPath $item.FullName -Destination $Target -Recurse
    }
    $provisioned = Join-Path $Target 'app\_internal\provisioning.json'
    if ($settings) { Copy-Item -LiteralPath $Provision -Destination $provisioned }
    elseif ($kept) { [IO.File]::WriteAllBytes($provisioned, $kept) }
    # The optional translation files stay through an upgrade.
    if ($previous) {
        $translation = Join-Path $previous 'app\_internal\translation-models'
        $shipped = Join-Path $Target 'app\_internal\translation-models'
        # A package that brings these files itself replaces them; copying into that folder would nest a second one.
        if ((Test-Path -LiteralPath $translation) -and -not (Test-Path -LiteralPath $shipped)) {
            Copy-Item -LiteralPath $translation -Destination $shipped -Recurse
        }
    }
    # PDF and picture files are read inside a Windows AppContainer. This lets that container, and no other
    # application, read the program files (jobs/appcontainer.py). Without it those tools stay switched off.
    $capability = 'S-1-15-3-1024-3019482889-4126715446-4253205427-584495007-1531325484-2129632339-93308156-4039700826'
    & (Join-Path $env:SystemRoot 'System32\icacls.exe') (Join-Path $Target 'app') /grant "*$($capability):(OI)(CI)(RX)" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'The protected area for reading files could not be set up.' }
    Set-Content -LiteralPath (Join-Path $Target '.ioai-installed') -Value $markerText -Encoding UTF8
} catch {
    if (Test-Path -LiteralPath $Target) { Remove-Item -LiteralPath $Target -Recurse -Force }
    if ($previous) { Move-Item -LiteralPath $previous -Destination $Target }
    throw
}
# The optional writing assistant is large, so it is moved, and only once the new copy is complete.
if ($previous) {
    foreach ($name in 'assistant-models', 'assistant-models-lite') {
        $assistant = Join-Path $previous "app\_internal\$name"
        if (Test-Path -LiteralPath $assistant) {
            try { Move-Item -LiteralPath $assistant -Destination (Join-Path $Target "app\_internal\$name") }
            catch { Write-Log "The writing assistant ($name) could not be carried over. Add it again with Install-Assistant.ps1." }
        }
    }
    Remove-OldCopy $previous
}
$title = 'Innovative Office AI (alpha)'
if ($preview) { $title = 'Innovative Office AI (Preview)' }
function New-Link([string]$Folder) {
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $Folder "$title.lnk"))
    $shortcut.TargetPath = Join-Path $Target 'app\InnovativeOfficeAI.exe'
    $shortcut.WorkingDirectory = Join-Path $Target 'app'
    if ($preview) {
        $shortcut.Arguments = '--data-dir "' + (Join-Path $env:LOCALAPPDATA 'InnovativeOfficeAI-Preview') + '"'
    }
    $shortcut.Save()
}
if (-not $NoShortcut) { New-Link ([Environment]::GetFolderPath('Programs')) }
if ($DesktopShortcut) { New-Link ([Environment]::GetFolderPath('DesktopDirectory')) }
if ($Register) {
    $version = '0'
    $file = Join-Path $Target 'VERSION.txt'
    if (Test-Path -LiteralPath $file) { $version = (Get-Content -LiteralPath $file -Raw).Trim() }
    $bytes = (Get-ChildItem -LiteralPath $Target -Recurse -File -Force | Measure-Object -Property Length -Sum).Sum
    $powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $remove = "`"$powershell`" -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Target 'Uninstall.ps1')`""
    $key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$title"
    New-Item -Path $key -Force | Out-Null
    $texts = @{
        DisplayName = $title; DisplayVersion = $version; Publisher = 'Innovative AI Solutions'
        DisplayIcon = (Join-Path $Target 'app\InnovativeOfficeAI.exe'); InstallLocation = $Target
        UninstallString = $remove; QuietUninstallString = $remove
    }
    foreach ($name in $texts.Keys) { New-ItemProperty -Path $key -Name $name -Value $texts[$name] -Force | Out-Null }
    $numbers = @{ EstimatedSize = [int]($bytes / 1KB); NoModify = 1; NoRepair = 1 }
    foreach ($name in $numbers.Keys) {
        New-ItemProperty -Path $key -Name $name -Value $numbers[$name] -PropertyType DWord -Force | Out-Null
    }
}
Write-Log "Installed to $Target"
if ($EditorProtection) {
    & (Join-Path $Target 'Set-EditorProtection.ps1') -Action Install -LogFile $LogFile
    if ($LASTEXITCODE -ne 0) {
        Write-Log 'The program is installed, but editor protection is not. Set it up from the Writer screen.'
        exit 3
    }
}
