# READ-ONLY preflight for the collaborator's test computer or VM. Changes nothing: no firewall rule, no setting, no install.
#
#   powershell -ExecutionPolicy Bypass -File Test-VmReadiness.ps1 -Report C:\IOAI-Evidence
#
# Writes <Report>\readiness.json and readiness.txt and prints READY or NOT READY with every reason. The acceptance
# procedure (docs/testing/collaborator-vm-package.md) must not start on a computer that is NOT READY.
# Run it on the test machine itself. It is safe to run anywhere, but only a disposable Windows 11 x64 VM, restored from a
# snapshot, is a valid place for the acceptance run.
param([Parameter(Mandatory)][string]$Report)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $Report | Out-Null
$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem
$disk = Get-PSDrive -Name ($env:SystemDrive.TrimEnd(':'))
$identity = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
$admin = $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$ramGb = [math]::Round($cs.TotalPhysicalMemory / 1GB, 1)
$model = "$($cs.Manufacturer) $($cs.Model)"
$virtual = $model -match 'Virtual|VMware|KVM|QEMU|Hyper-V|Xen|Parallels|VirtualBox'
$build = [int]$os.BuildNumber
$freeGb = [math]::Round($disk.Free / 1GB, 1)
$profiles = Get-NetFirewallProfile -PolicyStore ActiveStore | Select-Object Name, Enabled
$pktmon = [bool](Get-Command pktmon.exe -ErrorAction SilentlyContinue)
$libre = Test-Path -LiteralPath (Join-Path $env:ProgramFiles 'LibreOffice\program\soffice.exe')
$product = Test-Path -LiteralPath (Join-Path $env:ProgramFiles 'Innovative Office AI\LibreOffice\program\soffice.exe')
$personal = @(Get-ChildItem -LiteralPath $env:USERPROFILE\Documents -File -ErrorAction SilentlyContinue).Count
$adapters = @(Get-NetAdapter | Where-Object Status -eq 'Up' | Select-Object Name, InterfaceDescription)
$routes = @(Get-NetRoute -PolicyStore ActiveStore | Where-Object DestinationPrefix -in '0.0.0.0/0', '::/0')

$reasons = New-Object System.Collections.Generic.List[string]
if ($build -lt 22000) { $reasons.Add("Windows build $build is older than Windows 11 (22000).") }
if (-not $os.OSArchitecture.StartsWith('64')) { $reasons.Add('Not a 64-bit Windows.') }
if (-not $virtual) { $reasons.Add("This does not look like a virtual machine ($model). Use a disposable VM or a computer you can reinstall.") }
if ($ramGb -lt 8) { $reasons.Add("Only $ramGb GB of memory: give the VM at least 8 GB (12 GB or more recommended).") }
if ($freeGb -lt 40) { $reasons.Add("Only $freeGb GB free on the system drive: at least 40 GB are needed (packages, captures).") }
if (-not $admin) { $reasons.Add('Not an administrator PowerShell (the firewall steps need one).') }
if (-not $pktmon) { $reasons.Add('pktmon.exe is missing (it is part of Windows 11): the inside-the-VM capture cannot run.') }
if ($personal -gt 0) { $reasons.Add("$personal files in Documents: use a clean profile with no personal files.") }
if ($adapters.Count -ne 1) { $reasons.Add('Connect exactly one adapter to the isolated lab switch.') }
if ((($profiles.Name | Sort-Object) -join ',') -ne 'Domain,Private,Public' -or
    @($profiles | Where-Object { "$($_.Enabled)" -ne 'True' }).Count) {
    $reasons.Add('All three firewall profiles must be present and enabled.')
}
if ($routes.Count -gt 0) { $reasons.Add('A default route exists: the network must be isolated (no route to the Internet or a company LAN).') }
if ($libre) { $reasons.Add('A LibreOffice is already installed in Program Files: start from the clean snapshot.') }
if ($product) { $reasons.Add('The product editor component is already installed: start from the clean snapshot.') }
$sufficientForAi = if ($ramGb -ge 16) { 'full (Standard and Lite checks)' } elseif ($ramGb -ge 8) { 'Lite checks only' } else { 'none' }

$result = [ordered]@{
    time_utc = (Get-Date).ToUniversalTime().ToString('o'); computer_model = $model; is_virtual = $virtual
    windows = "$($os.Caption) build $($os.BuildNumber)"; architecture = $os.OSArchitecture; memory_gb = $ramGb
    system_drive_free_gb = $freeGb; administrator = $admin; pktmon = $pktmon; libreoffice_present = $libre
    product_editor_present = $product; documents_files = $personal; default_routes = $routes.Count
    firewall_profiles = $profiles; adapters_up = $adapters; ai_checks_possible = $sufficientForAi
    ready = ($reasons.Count -eq 0); reasons = $reasons
}
$result | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $Report 'readiness.json') -Encoding UTF8
$lines = @(
    "READINESS $(if ($reasons.Count -eq 0) { 'READY' } else { 'NOT READY' })",
    "model: $model (virtual: $virtual); $($os.Caption) build $build; $ramGb GB memory; $freeGb GB free",
    "AI checks possible: $sufficientForAi"
) + @($reasons | ForEach-Object { "- $_" })
$lines | Set-Content -LiteralPath (Join-Path $Report 'readiness.txt') -Encoding UTF8
$lines | ForEach-Object { Write-Output $_ }
if ($reasons.Count -gt 0) { exit 1 }
