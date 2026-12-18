<#
.SYNOPSIS
  Plans, installs, verifies or removes the Innovative Office AI network-isolation firewall rules for LibreOffice.

.DESCRIPTION
  PREPARED FOR APPROVAL. Nothing here has been run with -Apply by the development assistant. Installing rules is a
  system-level change and needs the owner's explicit approval, and a test VM first (docs/testing/firewall-network-isolation.md).

  For each program in the given LibreOffice program folder and below (every .exe and .bin) it creates two
  program-specific
  rules: outbound BLOCK and inbound BLOCK, on all profiles, any protocol (TCP, UDP, IPv4, IPv6). It changes nothing
  else: no other program, no port rule, no profile setting, no default policy. Every rule belongs to one display
  group, and Remove deletes only rules of that group.

  Actions
    Status   read-only; works without administrator rights; prints what the product's own check would see
    Plan     read-only; prints the rules that Install would create
    Install  needs administrator and -Apply; replaces this group's rules, then verifies them
    Remove   needs administrator and -Apply; deletes this group's rules (uninstall)

  Exit codes: 0 success; 10 not elevated; 11 invalid program folder; 12 verification failed; 13 -Apply missing;
  14 a firewall command failed (Install undoes what it created in that run).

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
    # Subfolders too: LibreOffice's own Python interpreter is one level down.
    $entries = @(Get-ChildItem -LiteralPath $item.FullName -Recurse -Force)
    if ($entries | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }) { return $null }
    return @($entries | Where-Object { -not $_.PSIsContainer -and $_.Extension -in '.exe', '.bin' } |
        Sort-Object Name | ForEach-Object { $_.FullName })
}

function Get-GroupRules {
    return @(Get-NetFirewallRule -DisplayGroup $DisplayGroup -ErrorAction SilentlyContinue)
}

function Show-Status([string[]]$Programs) {
    # The EFFECTIVE policy (local rules merged with Group Policy), as the product's own check reads it.
    $rules = @(Get-NetFirewallRule -DisplayGroup $DisplayGroup -PolicyStore ActiveStore -ErrorAction SilentlyContinue)
    $byPath = @{}
    foreach ($rule in $rules) {
        if ($rule.Direction -ne 'Outbound') { continue }
        $app = $rule | Get-NetFirewallApplicationFilter
        if ($app.Program -and -not $app.Package) { $byPath[$app.Program] += @($rule) }
    }
    $covered = 0
    foreach ($program in $Programs) {
        $match = @($byPath[$program] | Where-Object {
            if ($null -eq $_) { return $false }
            $security = $_ | Get-NetFirewallSecurityFilter
            $service = $_ | Get-NetFirewallServiceFilter
            $interface = $_ | Get-NetFirewallInterfaceTypeFilter
            $alias = $_ | Get-NetFirewallInterfaceFilter
            $address = $_ | Get-NetFirewallAddressFilter
            $port = $_ | Get-NetFirewallPortFilter
            $_.Enabled -eq 'True' -and "$($_.PrimaryStatus)" -eq 'OK' -and $_.Direction -eq 'Outbound' -and $_.Action -eq 'Block' `
                -and "$($_.Profile)" -in 'Any','Domain, Private, Public','All','0x7fffffff' `
                -and "$($_.PolicyStoreSourceType)" -in 'Local','PersistentStore','1' `
                -and "$($security.Authentication)" -in 'NotRequired','' -and "$($security.LocalUser)" -in 'Any','' `
                -and "$($security.RemoteUser)" -in 'Any','' -and "$($security.RemoteMachine)" -in 'Any','' `
                -and "$($service.Service)" -eq 'Any' -and "$($interface.InterfaceType)" -eq 'Any' `
                -and "$($alias.InterfaceAlias)" -eq 'Any' `
                -and "$($address.LocalAddress)" -eq 'Any' -and "$($port.LocalPort)" -eq 'Any' `
                -and "$($address.RemoteAddress)" -eq 'Any' -and "$($port.Protocol)" -eq 'Any' -and "$($port.RemotePort)" -eq 'Any'
        })
        if ($match.Count -gt 0) { $covered++ } else { Write-Host "NOT COVERED: $program" }
    }
    $effective = @(Get-NetFirewallProfile -PolicyStore ActiveStore)
    $profiles = $effective | ForEach-Object { "$($_.Name)=$($_.Enabled)" }
    Write-Host "rules in group: $($rules.Count); programs covered: $covered of $($Programs.Count); profiles: $($profiles -join ', ')"
    $others = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName FirewallProduct |
        Where-Object { ([int]$_.productState -band 0x1000) -ne 0 })
    if ($others.Count -or (($effective.Name | Sort-Object) -join ',') -ne 'Domain,Private,Public') { return $false }
    $profilesOn = @($effective | Where-Object { $_.Enabled -ne 'True' }).Count -eq 0
    if (-not $profilesOn) { Write-Host 'A firewall profile is switched off.' }
    $localOk = @($effective | Where-Object { "$($_.AllowLocalFirewallRules)" -notin 'True','NotConfigured' }).Count -eq 0
    if (-not $localOk) { Write-Host 'Policy ignores local firewall rules.' }
    return [bool]($covered -eq $Programs.Count -and $rules.Count -gt 0 -and $profilesOn -and $localOk)
}

$programs = Get-EngineProgram $ProgramDir
# Remove deletes this group's rules whatever happened to LibreOffice since they were made.
if ($Action -ne 'Remove' -and ($null -eq $programs -or $programs.Count -eq 0)) {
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

# Only rules of this group are ever removed. New rules are created BEFORE the old ones are removed, so a failure
# part-way leaves the earlier protection in place instead of none.
$previous = @(Get-GroupRules | ForEach-Object { $_.Name })
if ($Action -eq 'Remove') {
    try { Get-GroupRules | Remove-NetFirewallRule } catch { [Console]::Error.WriteLine("Removal failed: $($_.Exception.Message)"); exit 14 }
    Write-Host "Removed all rules of group '$DisplayGroup'."
    exit 0
}

$created = @()
try {
    foreach ($program in $programs) {
        $leaf = Split-Path -Leaf $program
        foreach ($direction in 'Outbound', 'Inbound') {
            $name = "IOAI-LO-$leaf-$direction-" + [guid]::NewGuid().ToString('N').Substring(0, 8)
            New-NetFirewallRule -Name $name `
                -DisplayName "Innovative Office AI: block $leaf ($($direction.ToLower()))" `
                -Group $DisplayGroup -Description 'Keeps LibreOffice offline (product requirement). Removed on uninstall.' `
                -Direction $direction -Action Block -Program $program -Profile Any -Enabled True | Out-Null
            $created += $name
        }
    }
} catch {
    # Undo only what this run created; rules that were there before stay.
    foreach ($name in $created) { Remove-NetFirewallRule -Name $name -ErrorAction SilentlyContinue }
    [Console]::Error.WriteLine("Installation failed and was undone: $($_.Exception.Message)")
    exit 14
}
foreach ($name in $previous) { Remove-NetFirewallRule -Name $name -ErrorAction SilentlyContinue }
if ((Show-Status $programs) -eq $true) { Write-Host 'Installed and verified (rule properties).'; exit 0 }
[Console]::Error.WriteLine('Rules were created but verification failed.')
exit 12
