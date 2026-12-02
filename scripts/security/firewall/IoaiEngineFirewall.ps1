<#
.SYNOPSIS
  Plans, installs, verifies or removes the Innovative Office AI network-isolation firewall rules for LibreOffice.

.DESCRIPTION
  PREPARED FOR APPROVAL. Nothing here has been run with -Apply by the development assistant. Installing rules is a
  system-level change and needs the owner's explicit approval, and a test VM first (docs/testing/firewall-network-isolation.md).

  For each program in the given LibreOffice program folder (every .exe and .bin) it creates two program-specific
  rules: outbound BLOCK and inbound BLOCK, on all profiles, any protocol (TCP, UDP, IPv4, IPv6). It changes nothing
  else: no other program, no port rule, no profile setting, no default policy. Every rule belongs to one display
  group, and Remove deletes only rules of that group.

  Actions
    Status   read-only; works without administrator rights; prints what the product's own check would see
    Plan     read-only; prints the rules that Install would create
    Install  needs administrator and -Apply; replaces this group's rules, then verifies them
    Remove   needs administrator and -Apply; deletes this group's rules (uninstall)

  Exit codes: 0 success; 10 not elevated; 11 invalid program folder; 12 verification failed; 13 -Apply missing.

  Known limits (see docs/adr/0004-network-isolation.md): Windows Firewall does not filter loopback, so these rules do
  not touch localhost (the application's own traffic is unaffected); a program rule does not stop SMB (the kernel
  sends it) nor the DNS Client service's own lookups; a LibreOffice update that changes the folder needs the rules
  installed again for the new path.

.EXAMPLE
  powershell -File IoaiEngineFirewall.ps1 -Action Plan -ProgramDir "C:\Program Files\LibreOffice\program"
  powershell -File IoaiEngineFirewall.ps1 -Action Install -ProgramDir "C:\Program Files\LibreOffice\program" -Apply
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][ValidateSet('Status', 'Plan', 'Install', 'Remove')][string]$Action,
    [Parameter(Mandatory = $true)][string]$ProgramDir,
    [switch]$Apply
)
$ErrorActionPreference = 'Stop'
$DisplayGroup = 'Innovative Office AI - engine network isolation'

function Test-Elevated {
    $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-EngineProgram([string]$Folder) {
    if (-not [IO.Path]::IsPathRooted($Folder) -or $Folder.StartsWith('\\')) { return $null }
    $item = Get-Item -LiteralPath $Folder -ErrorAction SilentlyContinue
    if ($null -eq $item -or -not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $null }
    if (-not (Test-Path -LiteralPath (Join-Path $item.FullName 'soffice.exe'))) { return $null }
    return @(Get-ChildItem -LiteralPath $item.FullName -File |
        Where-Object { $_.Extension -in '.exe', '.bin' } | Sort-Object Name | ForEach-Object { $_.FullName })
}

function Get-GroupRules {
    return @(Get-NetFirewallRule -DisplayGroup $DisplayGroup -ErrorAction SilentlyContinue)
}

function Show-Status([string[]]$Programs) {
    $rules = Get-GroupRules
    $covered = 0
    foreach ($program in $Programs) {
        $match = @($rules | Where-Object {
            $filter = $_ | Get-NetFirewallApplicationFilter
            $filter.Program -ieq $program -and $_.Enabled -eq 'True' -and $_.Direction -eq 'Outbound' -and $_.Action -eq 'Block'
        })
        if ($match.Count -gt 0) { $covered++ } else { Write-Host "NOT COVERED: $program" }
    }
    $profiles = Get-NetFirewallProfile | ForEach-Object { "$($_.Name)=$($_.Enabled)" }
    Write-Host "rules in group: $($rules.Count); programs covered: $covered of $($Programs.Count); profiles: $($profiles -join ', ')"
    $profilesOn = @(Get-NetFirewallProfile | Where-Object { $_.Enabled -ne 'True' }).Count -eq 0
    if (-not $profilesOn) { Write-Host 'A firewall profile is switched off.' }
    return [bool]($covered -eq $Programs.Count -and $rules.Count -gt 0 -and $profilesOn)
}

$programs = Get-EngineProgram $ProgramDir
if ($null -eq $programs -or $programs.Count -eq 0) {
    [Console]::Error.WriteLine('ProgramDir must be an absolute, local, non-link folder that contains soffice.exe.')
    exit 11
}

if ($Action -eq 'Status') {
    if ((Show-Status $programs) -eq $true) { Write-Host 'STATE: protected (rules present; traffic blocking is proven only by a capture)'; exit 0 }
    Write-Host 'STATE: NOT PROTECTED'
    exit 12
}

if ($Action -eq 'Plan') {
    foreach ($program in $programs) {
        Write-Output "BLOCK outbound and inbound, all profiles, all protocols: $program"
    }
    Write-Output "$($programs.Count * 2) rules in group '$DisplayGroup'. Nothing was changed."
    exit 0
}

if (-not $Apply) { [Console]::Error.WriteLine("$Action changes the firewall. Add -Apply after the owner has approved it."); exit 13 }
if (-not (Test-Elevated)) { [Console]::Error.WriteLine('Run this from an elevated (administrator) PowerShell.'); exit 10 }

# Only rules of this group are ever removed.
Get-GroupRules | Remove-NetFirewallRule
if ($Action -eq 'Remove') {
    Write-Output "Removed all rules of group '$DisplayGroup'."
    exit 0
}

foreach ($program in $programs) {
    $leaf = Split-Path -Leaf $program
    foreach ($direction in 'Outbound', 'Inbound') {
        New-NetFirewallRule -Name ("IOAI-LO-$leaf-$direction-" + [guid]::NewGuid().ToString('N').Substring(0, 8)) `
            -DisplayName "Innovative Office AI: block $leaf ($($direction.ToLower()))" `
            -DisplayGroup $DisplayGroup -Description 'Keeps LibreOffice offline (product requirement). Removed on uninstall.' `
            -Direction $direction -Action Block -Program $program -Profile Any -Enabled True | Out-Null
    }
}
if ((Show-Status $programs) -eq $true) { Write-Host 'Installed and verified (rule properties).'; exit 0 }
[Console]::Error.WriteLine('Rules were created but verification failed.')
exit 12
