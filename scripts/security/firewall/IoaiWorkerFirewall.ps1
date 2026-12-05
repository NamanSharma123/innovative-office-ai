<#
.SYNOPSIS
  Plans, installs, checks or removes block rules for the PDF and text-recognition worker programs.

.DESCRIPTION
  PREPARED FOR THE APPROVED ISOLATED TEST VM. Do not run Install or Remove anywhere else without the owner's approval.

  In a packaged build the PDF worker is InnovativeOfficeAI.exe itself and recognition adds the bundled tesseract.exe.
  Each gets one outbound and one inbound BLOCK rule, all profiles, any protocol. Nothing else is changed. Windows
  Firewall does not filter loopback, so the application's own page-to-service traffic is unaffected.

  Plan and Status are read-only. Install and Remove need administrator rights and -Apply.
  Exit codes: 0 success; 10 not elevated; 11 program missing; 12 rules incomplete; 13 -Apply missing.

.EXAMPLE
  powershell -File IoaiWorkerFirewall.ps1 -Action Plan -AppDir "C:\Test\InnovativeOfficeAI\app"
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][ValidateSet('Plan', 'Status', 'Install', 'Remove')][string]$Action,
    [Parameter(Mandatory = $true)][string]$AppDir,
    [switch]$Apply
)
$ErrorActionPreference = 'Stop'
$group = 'Innovative Office AI - parser workers'

$programs = @()
foreach ($relative in @('InnovativeOfficeAI.exe', '_internal\tesseract\tesseract.exe')) {
    $path = Join-Path $AppDir $relative
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { Write-Output "missing: $relative"; exit 11 }
    $programs += (Resolve-Path -LiteralPath $path).ProviderPath
}
$wanted = foreach ($program in $programs) {
    foreach ($direction in 'Outbound', 'Inbound') {
        [pscustomobject]@{ Name = "IOAI worker $direction $(Split-Path $program -Leaf)"; Direction = $direction; Program = $program }
    }
}

if ($Action -eq 'Plan') {
    $wanted | ForEach-Object { Write-Output "BLOCK $($_.Direction) $($_.Program)" }
    exit 0
}
if ($Action -eq 'Install' -or $Action -eq 'Remove') {
    if (-not $Apply) { Write-Output 'Refused: -Apply is required to change firewall rules.'; exit 13 }
    $identity = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        Write-Output 'Administrator rights are required.'; exit 10
    }
    Get-NetFirewallRule -Group $group -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    if ($Action -eq 'Remove') { Write-Output 'Removed.'; exit 0 }
    foreach ($rule in $wanted) {
        New-NetFirewallRule -DisplayName $rule.Name -Group $group -Direction $rule.Direction -Action Block `
            -Program $rule.Program -Profile Any -Protocol Any -Enabled True | Out-Null
    }
}

$present = @(Get-NetFirewallRule -Group $group -ErrorAction SilentlyContinue |
    Where-Object { $_.Enabled -eq 'True' -and $_.Action -eq 'Block' } |
    ForEach-Object { "$($_.Direction)|$(($_ | Get-NetFirewallApplicationFilter).Program)" })
$missing = @($wanted | Where-Object { $present -notcontains "$($_.Direction)|$($_.Program)" })
Write-Output "rules present: $($wanted.Count - $missing.Count) of $($wanted.Count)"
if ($missing.Count) { exit 12 }
exit 0
