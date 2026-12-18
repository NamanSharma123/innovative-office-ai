# Innovative Office AI - one setup for the whole offline product (internal alpha, unsigned).
# Installs the application, the editor engine, offline translation and, if chosen, the offline writing assistant from
# ONE folder of verified files (the installation media). No download, no cloud. Everything is checked against
# MEDIA-MANIFEST.json (SHA-256) before anything is installed; a damaged or unlisted file stops the setup.
#
#   -Action   Plan (default, changes nothing) | Install | Repair | Status
#   -Edition  Core         application, editor engine, PDF and OCR (inside the application), offline translation
#             Recommended  Core + the Lite writing assistant
#             Full         Core + the Lite and the Standard writing assistants
#   -Target   where the application goes (default: %LOCALAPPDATA%\Programs\InnovativeOfficeAI-alpha); no administrator
#   -Media    the folder with the files (default: this script's folder)
#   -EditorProtection  also add the Windows Firewall rules that keep the editor off the network (needed to open
#             documents). Needs the owner's approval and a verified test first (ADR 0004); off by default.
#   -EngineRoot  testing only: install the engine copy into this folder WITHOUT administrator rights (the application
#             ignores it). Without it the engine goes to Program Files and Windows asks for administrator permission once.
#   -LogFile  append what happened to this file
# Your documents, settings and models are never deleted: an existing installation is upgraded in place
# (Install.ps1 -Upgrade keeps the data and restores the old copy if anything fails). Exit codes: 0 done, 1 failed,
# 2 nothing to do or Plan only, 3 installed but the engine or its protection is incomplete.
param(
    [ValidateSet('Plan', 'Install', 'Repair', 'Status')][string]$Action = 'Plan',
    [ValidateSet('Core', 'Recommended', 'Full')][string]$Edition = 'Recommended',
    [string]$Target = (Join-Path $env:LOCALAPPDATA 'Programs\InnovativeOfficeAI-alpha'),
    [string]$Media = $PSScriptRoot,
    [switch]$EditorProtection,
    [string]$EngineRoot,
    [string]$LogFile
)
$ErrorActionPreference = 'Stop'
$script:exit = 0
function Write-Log([string]$Text) {
    Write-Host $Text   # not Write-Output: functions that return a value must not return log lines with it
    if ($LogFile) { Add-Content -LiteralPath $LogFile -Value "$(Get-Date -Format o) $Text" -Encoding UTF8 }
}
trap { Write-Log "FAILED: $_"; exit 1 }
$full = { param($p) $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($p).TrimEnd('\') }
$Target = & $full $Target
$Media = & $full $Media
if ($Target -match '^[A-Za-z]:$') { throw 'Choose a folder, not a whole drive.' }
$powershell = Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\powershell.exe'

# ---- what the edition contains -------------------------------------------------------------------------------------
$wanted = switch ($Edition) {
    'Core' { 'app', 'engine', 'translation' }
    'Recommended' { 'app', 'engine', 'translation', 'assistant-lite' }
    'Full' { 'app', 'engine', 'translation', 'assistant-lite', 'assistant-standard' }
}
$manifestFile = Join-Path $Media 'MEDIA-MANIFEST.json'
if (-not (Test-Path -LiteralPath $manifestFile)) { throw "No MEDIA-MANIFEST.json in $Media. This is not complete installation media." }
$manifest = Get-Content -LiteralPath $manifestFile -Raw -Encoding UTF8 | ConvertFrom-Json
function Get-Entry([string]$Component) { $manifest.files | Where-Object { $_.component -eq $Component } | Select-Object -First 1 }

# ---- what is installed now -----------------------------------------------------------------------------------------
$files = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion').ProgramFilesDir
$engineHome = if ($EngineRoot) { & $full $EngineRoot } else { Join-Path $files 'Innovative Office AI' }
$engineExe = Join-Path $engineHome 'LibreOffice\program\soffice.exe'
$internal = Join-Path $Target 'app\_internal'
function Get-State {
    $state = [ordered]@{}
    $state['app'] = (Test-Path -LiteralPath (Join-Path $Target '.ioai-installed')) -and (Test-Path -LiteralPath (Join-Path $Target 'app\InnovativeOfficeAI.exe'))
    $state['engine'] = Test-Path -LiteralPath $engineExe
    $state['translation'] = Test-Path -LiteralPath (Join-Path $internal 'translation-models')
    $state['assistant-lite'] = Test-Path -LiteralPath (Join-Path $internal 'assistant-models-lite')
    $state['assistant-standard'] = Test-Path -LiteralPath (Join-Path $internal 'assistant-models')
    return $state
}
function Get-Protection {
    if (-not (Test-Path -LiteralPath $engineExe)) { return 'engine not installed' }
    $count = @(Get-NetFirewallRule -DisplayGroup 'Innovative Office AI - engine network isolation' -ErrorAction SilentlyContinue).Count
    if ($count -gt 0) { return "$count firewall rules present (verify with the product's own check)" }
    return 'NOT PROTECTED: no firewall rules (documents cannot be opened until protection is set up)'
}

# ---- preflight -----------------------------------------------------------------------------------------------------
function Test-Preflight {
    $problems = @()
    if (-not [Environment]::Is64BitOperatingSystem) { $problems += 'A 64-bit Windows is required.' }
    $webview = @('HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
        'HKCU:\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}') | Where-Object { Test-Path $_ }
    if (-not $webview) { $problems += 'Microsoft Edge WebView2 Runtime was not found (needed by the application window).' }
    if ($wanted -contains 'assistant-lite' -or $wanted -contains 'assistant-standard') {
        foreach ($dll in 'vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll') {
            if (-not (Test-Path -LiteralPath (Join-Path $env:SystemRoot "System32\$dll"))) { $problems += "Microsoft Visual C++ Redistributable (x64) is missing ($dll): needed by the writing assistant." }
        }
    }
    # Disk: unpacked size is about twice the zip; the staging folder and the install both need room.
    $need = 0
    foreach ($component in $wanted) { $entry = Get-Entry $component; if ($entry) { $need += [int64]$entry.bytes * 2 } }
    $targetDrive = (Split-Path -Qualifier $Target)
    $drive = Get-PSDrive -Name $targetDrive.TrimEnd(':') -ErrorAction SilentlyContinue
    if ($drive -and $drive.Free -lt $need) { $problems += "Not enough free space on ${targetDrive}: need about $([int]($need / 1MB)) MB, have $([int]($drive.Free / 1MB)) MB." }
    $engineDrive = Get-PSDrive -Name (Split-Path -Qualifier $engineHome).TrimEnd(':') -ErrorAction SilentlyContinue
    $engineEntry = Get-Entry 'engine'
    if ($engineDrive -and $engineEntry -and $engineDrive.Free -lt ([int64]$engineEntry.bytes * 2)) { $problems += "Not enough free space for the editor engine on $($engineDrive.Name):." }
    return $problems
}
function Test-Media {
    foreach ($component in $wanted) {
        $entry = Get-Entry $component
        if (-not $entry) { throw "The media manifest has no entry for '$component'." }
        $path = Join-Path $Media $entry.file
        if (-not (Test-Path -LiteralPath $path)) { throw "Missing file for '$component': $($entry.file)" }
        if ((Get-Item -LiteralPath $path).Length -ne [int64]$entry.bytes) { throw "$($entry.file) has the wrong size. Nothing was installed." }
        Write-Log "Checking $($entry.file) ..."
        if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $entry.sha256.ToUpperInvariant()) { throw "$($entry.file) is damaged or not the published file (SHA-256 differs). Nothing was installed." }
    }
}

$state = Get-State
Write-Log "Innovative Office AI setup: action $Action, edition $Edition"
Write-Log "Application folder: $Target"
Write-Log "Editor engine folder: $(Join-Path $engineHome 'LibreOffice')"
foreach ($component in 'app', 'engine', 'translation', 'assistant-lite', 'assistant-standard') {
    $mark = if ($wanted -contains $component) { 'in this edition' } else { 'not in this edition' }
    Write-Log ("  {0,-20} {1,-14} {2}" -f $component, $(if ($state[$component]) { 'installed' } else { 'missing' }), $mark)
}
Write-Log "  editor protection    $(Get-Protection)"
if ($Action -eq 'Status') { if (-not $state['engine'] -or -not $state['app']) { exit 3 }; exit 0 }

$problems = Test-Preflight
foreach ($problem in $problems) { Write-Log "PROBLEM: $problem" }
if ($problems) { Write-Log 'Setup cannot continue until these are fixed. Nothing was changed.'; exit 1 }
$todo = @($wanted | Where-Object { -not $state[$_] })
if ($Action -eq 'Install') { $todo = @($wanted) }   # Install also upgrades what is there
if ($Action -eq 'Plan') {
    Write-Log "Plan: would install or update: $($wanted -join ', ')  (missing now: $(@($wanted | Where-Object { -not $state[$_] }) -join ', '))"
    Write-Log 'Plan only: nothing was changed. Run again with -Action Install.'
    exit 2
}
if (-not $todo) { Write-Log 'Everything in this edition is already installed. Nothing to do.'; exit 2 }

Test-Media
$staging = "$Target.staging"
if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
New-Item -ItemType Directory -Force -Path $staging | Out-Null
function Expand-Component([string]$Component) {
    $entry = Get-Entry $Component
    $folder = Join-Path $staging $Component
    Write-Log "Unpacking $($entry.file) ..."
    Expand-Archive -LiteralPath (Join-Path $Media $entry.file) -DestinationPath $folder
    return $folder
}
function Find-Script([string]$Folder, [string]$Name) {
    $found = Get-ChildItem -LiteralPath $Folder -Filter $Name -Recurse -Depth 2 -File | Select-Object -First 1
    if (-not $found) { throw "$Name is not in the package for this component." }
    return $found.FullName
}
function Invoke-Step([string]$What, [string[]]$Arguments) {
    Write-Log "== $What"
    & $powershell -NoProfile -ExecutionPolicy Bypass @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)." }
}
try {
    if ($todo -contains 'app') {
        $folder = Expand-Component 'app'
        $install = Find-Script $folder 'Install.ps1'
        $arguments = @('-File', $install, '-Target', $Target, '-Source', (Split-Path $install))
        if ($state['app']) { $arguments += '-Upgrade' }
        if ($LogFile) { $arguments += @('-LogFile', $LogFile) }
        Invoke-Step 'Application' $arguments
    }
    foreach ($component in 'translation', 'assistant-lite', 'assistant-standard') {
        if ($todo -notcontains $component) { continue }
        if (-not (Test-Path -LiteralPath (Join-Path $Target '.ioai-installed'))) { throw "The application must be installed before '$component'." }
        if (Get-Process -Name InnovativeOfficeAI -ErrorAction SilentlyContinue) { throw 'Close Innovative Office AI first, then run setup again (nothing else was changed).' }
        $folder = Expand-Component $component
        $script = Find-Script $folder $(if ($component -eq 'translation') { 'Install-Translation.ps1' } else { 'Install-Assistant.ps1' })
        $arguments = @('-File', $script, '-Target', $Target)
        if ($LogFile) { $arguments += @('-LogFile', $LogFile) }
        Invoke-Step $component $arguments
    }
    if ($todo -contains 'engine') {
        $folder = Expand-Component 'engine'
        $install = Find-Script $folder 'Install-Engine.ps1'
        $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $install, '-Action', 'Install')
        if ($LogFile) { $arguments += @('-LogFile', $LogFile) }
        if ($EngineRoot) { $arguments += @('-Root', $engineHome, '-NoFirewall') }
        elseif (-not $EditorProtection) { $arguments += '-NoFirewall' }
        $identity = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
        if ($EngineRoot -or $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
            Invoke-Step 'Editor engine' $arguments
        } else {
            Write-Log '== Editor engine: Windows will now ask for administrator permission (only this step needs it).'
            $quoted = $arguments | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }
            $process = Start-Process -FilePath $powershell -ArgumentList $quoted -Verb RunAs -Wait -PassThru -WindowStyle Hidden
            if ($process.ExitCode -notin 0, 3) { throw "Editor engine step failed or permission was refused (exit code $($process.ExitCode))." }
            if ($process.ExitCode -eq 3) { $script:exit = 3 }
        }
    }
} finally {
    if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
}
$after = Get-State
$missing = @($wanted | Where-Object { -not $after[$_] })
foreach ($component in $wanted) { Write-Log ("  {0,-20} {1}" -f $component, $(if ($after[$component]) { 'installed' } else { 'MISSING' })) }
Write-Log "  editor protection    $(Get-Protection)"
if ($missing) { Write-Log "Setup finished but these are missing: $($missing -join ', '). Run again with -Action Repair."; exit 3 }
if ((Get-Protection) -like 'NOT PROTECTED*') { $script:exit = 3; Write-Log 'Installed. The editor stays closed until protection is set up (Writer > Set up protection, or -EditorProtection).' }
exit $script:exit
