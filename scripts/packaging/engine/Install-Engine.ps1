# Installs or removes the product's OWN copy of LibreOffice and the firewall rules that keep it off the network.
# Needs an administrator. It touches only "Program Files\Innovative Office AI" and the product's firewall rule group:
# a LibreOffice you installed yourself, and Microsoft Office, are not changed.
#   -Action     Install (default), Remove, or Status (read-only, no administrator needed)
#   -NoFirewall install the files only; the application then refuses to start the editor until the rules exist
#   -LogFile    append what happened to this file
#   -Root       another folder to hold the copy, for testing the package; the application only uses the default.
#               With -NoFirewall this needs no administrator.
# Exit code 0 success; 1 failure; 3 files installed but the firewall rules were not; 10 not an administrator.
param(
    [ValidateSet('Install', 'Remove', 'Status')][string]$Action = 'Install',
    [switch]$NoFirewall,
    [string]$LogFile,
    [string]$Root
)
$ErrorActionPreference = 'Stop'

function Write-Log([string]$Text) {
    Write-Output $Text
    if ($LogFile) { Add-Content -LiteralPath $LogFile -Value "$(Get-Date -Format o) $Text" -Encoding UTF8 }
}
trap { Write-Log "FAILED: $_"; exit 1 }

# The machine registry, not the ProgramFiles variable, which the current user controls.
$key = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64').OpenSubKey('SOFTWARE\Microsoft\Windows\CurrentVersion')
$programFiles = [string]$key.GetValue('ProgramFilesDir')
$home_ = if ($Root) { $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root) }
    else { Join-Path $programFiles 'Innovative Office AI' }
$engine = Join-Path $home_ 'LibreOffice'
$firewall = Join-Path $PSScriptRoot 'IoaiEngineFirewall.ps1'
# Filled in when the package is built.
$firewallHash = '__FIREWALL_SHA256__'
$powershell = Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\powershell.exe'

if ($Action -eq 'Status') {
    $present = Test-Path -LiteralPath (Join-Path $engine 'program\soffice.bin')
    Write-Log "editor component installed: $present ($engine)"
    if ($present) {
        # Run only the checked bytes. Reopening the package path would allow a swap after verification.
        $bytes = [IO.File]::ReadAllBytes($firewall)
        $sha = [Security.Cryptography.SHA256]::Create()
        try { $actual = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '') } finally { $sha.Dispose() }
        if ($actual -ne $firewallHash) { throw 'Unexpected firewall script' }
        $body = [Text.Encoding]::UTF8.GetString($bytes)
        $body = $body.Substring($body.IndexOf('#>') + 2)
        $env:IOAI_STATUS_PROGRAM = Join-Path $engine 'program'
        $command = '$env:PSModulePath = [Environment]::SystemDirectory + "\WindowsPowerShell\v1.0\Modules"' +
            [Environment]::NewLine + '& { ' + $body + [Environment]::NewLine +
            '} -Action Status -ProgramDir $env:IOAI_STATUS_PROGRAM'
        $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
        & $powershell -NoProfile -NonInteractive -EncodedCommand $encoded
        exit $LASTEXITCODE
    }
    exit 1
}

$identity = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
$unprivileged = $Root -and $NoFirewall -and -not $home_.StartsWith($programFiles, [StringComparison]::OrdinalIgnoreCase)
$elevated = $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
# With administrator rights, deletes in a folder others can change could be redirected through a link.
if ($Root -and $elevated) { Write-Log '-Root is for testing without administrator rights.'; exit 1 }
if (-not $unprivileged -and -not $elevated) {
    Write-Log 'Run this from an administrator PowerShell.'
    exit 10
}
foreach ($folder in $home_, $engine) {
    $item = Get-Item -LiteralPath $folder -Force -ErrorAction SilentlyContinue
    if ($item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Refused, this is a link: $folder" }
}
if (Get-Process -Name soffice.bin, soffice -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$engine\*" }) {
    throw 'Close the editor windows of Innovative Office AI first.'
}

# Run a checked copy of the firewall script from a folder only administrators can change.
function Get-CheckedFirewallScript {
    New-Item -ItemType Directory -Force -Path $home_ | Out-Null
    $copy = Join-Path $home_ 'IoaiEngineFirewall.ps1'
    Copy-Item -LiteralPath $firewall -Destination $copy -Force
    if ((Get-FileHash -LiteralPath $copy -Algorithm SHA256).Hash -ne $firewallHash) {
        Remove-Item -LiteralPath $copy -Force
        throw 'The firewall script is not the one this package was built with.'
    }
    return $copy
}

if ($Action -eq 'Remove') {
    $checked = Get-CheckedFirewallScript
    & $powershell -NoProfile -ExecutionPolicy Bypass -File $checked -Action Remove -ProgramDir (Join-Path $engine 'program') -Apply
    if ($LASTEXITCODE -ne 0) { throw 'The firewall rules could not be removed; nothing else was changed.' }
    if (Test-Path -LiteralPath $engine) { Remove-Item -LiteralPath $engine -Recurse -Force }
    Remove-Item -LiteralPath $checked -Force
    if ((Test-Path -LiteralPath $home_) -and -not (Get-ChildItem -LiteralPath $home_ -Force)) { Remove-Item -LiteralPath $home_ }
    Write-Log 'The editor component and its firewall rules were removed.'
    exit 0
}

# Copy first, then check the COPY: it is in a folder only administrators can change, so nothing can be swapped between
# the check and the use. The package itself is unsigned: obtain it from a trusted source.
$new = "$engine.new"
$old = "$engine.old"
foreach ($leftover in $new, $old) {
    if (Test-Path -LiteralPath $leftover) { Remove-Item -LiteralPath $leftover -Recurse -Force }
}
New-Item -ItemType Directory -Force -Path $new | Out-Null
try {
    Write-Log "Copying the editor component to $engine"
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'LibreOffice\program') -Destination $new -Recurse
    foreach ($folder in Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'LibreOffice') -Force | Where-Object Name -ne 'program') {
        Copy-Item -LiteralPath $folder.FullName -Destination $new -Recurse
    }
    $listed = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    $sha = [Security.Cryptography.SHA256]::Create()
    foreach ($line in [IO.File]::ReadAllLines((Join-Path $PSScriptRoot 'SHA256SUMS.txt'))) {
        $hash, $relative = $line -split '  ', 2
        if (-not $relative.StartsWith('LibreOffice/')) { continue }
        $relative = $relative.Substring(12).Replace('/', '\')
        $stream = [IO.File]::OpenRead((Join-Path $new $relative))
        try { $actual = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') } finally { $stream.Dispose() }
        if ($actual -ne $hash) { throw "Checksum mismatch, nothing was installed: $relative" }
        $null = $listed.Add($relative)
    }
    $prefix = (Get-Item -LiteralPath $new).FullName.TrimEnd('\')
    foreach ($file in [IO.Directory]::EnumerateFiles($prefix, '*', [IO.SearchOption]::AllDirectories)) {
        if (-not $listed.Contains($file.Substring($prefix.Length + 1))) { throw "Unlisted file, nothing was installed: $file" }
    }
    if (Test-Path -LiteralPath $engine) { Move-Item -LiteralPath $engine -Destination $old }
    try { Move-Item -LiteralPath $new -Destination $engine }
    catch {
        if (Test-Path -LiteralPath $old) { Move-Item -LiteralPath $old -Destination $engine }
        throw
    }
} finally {
    if (Test-Path -LiteralPath $new) { Remove-Item -LiteralPath $new -Recurse -Force }
}
if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force }
Write-Log "Installed $($listed.Count) files."
if ($NoFirewall) {
    Write-Log 'No firewall rules were added. The application will not start the editor until they are.'
    exit 0
}
$checked = Get-CheckedFirewallScript
& $powershell -NoProfile -ExecutionPolicy Bypass -File $checked -Action Install -ProgramDir (Join-Path $engine 'program') -Apply
if ($LASTEXITCODE -ne 0) {
    Write-Log 'The files are installed, but the firewall rules are not. The application will not start the editor.'
    exit 3
}
Write-Log 'Editor component installed and protected.'
