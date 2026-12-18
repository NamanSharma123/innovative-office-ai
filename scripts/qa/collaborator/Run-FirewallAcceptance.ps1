# Firewall acceptance for Innovative Office AI's editor engine, for a DISPOSABLE Windows 11 test computer or VM only.
# One command; it prints PASS / FAIL / RECORD for every check and writes everything to <Report>.
#
#   powershell -ExecutionPolicy Bypass -File Run-FirewallAcceptance.ps1 -Package <unzipped engine folder> `
#       -TestHost <IPv4 of CANARY> [-TestHostV6 <IPv6 of CANARY>] [-DnsName <lab-only name>] [-SmbShare \\canary\share] `
#       -Report C:\IOAI-Evidence\firewall -IUnderstandThisIsATestComputer
#
# CANARY is a second machine on the same isolated network running Start-Canary.ps1 (HTTP 8080, logs every request).
# Needs an administrator PowerShell. Never run it on a computer you work on. It does not disable Windows Firewall,
# Defender or UAC, and it changes only the product's own firewall group and C:\Program Files\Innovative Office AI.
#
# PASS/FAIL checks have a fixed expected answer. RECORD checks are known limits of program-based Windows Firewall rules
# (DNS Client service, kernel SMB): the result is written down for the owner's decision, not judged here.
param(
    [Parameter(Mandatory)][string]$Package,
    [Parameter(Mandatory)][string]$TestHost,
    [string]$TestHostV6,
    [int]$TestPort = 8080,
    [string]$DnsName,
    [string]$SmbShare,
    [Parameter(Mandatory)][string]$Report,
    [switch]$IUnderstandThisIsATestComputer
)
$ErrorActionPreference = 'Stop'
if (-not $IUnderstandThisIsATestComputer) { throw 'This changes the firewall and Program Files. Use a disposable test computer and add -IUnderstandThisIsATestComputer.' }
$identity = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run this from an administrator PowerShell.' }
$Package = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Package)
foreach ($need in 'Install-Engine.ps1', 'IoaiEngineFirewall.ps1', 'SHA256SUMS.txt', 'LibreOffice\program\soffice.exe') {
    if (-not (Test-Path -LiteralPath (Join-Path $Package $need))) { throw "Not an unzipped engine package (missing $need): $Package" }
}
$group = 'Innovative Office AI - engine network isolation'
New-Item -ItemType Directory -Force -Path $Report | Out-Null
$results = Join-Path $Report 'results.txt'
$script:counts = @{ PASS = 0; FAIL = 0; RECORD = 0; 'NOT RUN' = 0 }
function Write-Result([string]$State, [string]$Name, [string]$Detail = '') {
    $script:counts[$State]++
    $line = "$State  $Name  $Detail".TrimEnd()
    Write-Host $line
    Add-Content -LiteralPath $results -Value $line -Encoding UTF8
}
$ps = Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\powershell.exe'
function Invoke-Installer([string]$Action, [switch]$NoFirewall) {
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $Package 'Install-Engine.ps1'), '-Action', $Action,
        '-LogFile', (Join-Path $Report 'installer.log'))
    if ($NoFirewall) { $arguments += '-NoFirewall' }
    & $ps @arguments | Out-Null
    return $LASTEXITCODE
}
function Get-OtherRules { @(Get-NetFirewallRule | Where-Object { $_.DisplayGroup -ne $group } | ForEach-Object { "$($_.Name)|$($_.Enabled)|$($_.Action)" } | Sort-Object) }
$key = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64').OpenSubKey('SOFTWARE\Microsoft\Windows\CurrentVersion')
$programs = Join-Path ([string]$key.GetValue('ProgramFilesDir')) 'Innovative Office AI\LibreOffice\program'
$curl = Join-Path $env:SystemRoot 'System32\curl.exe'
$connect = "import socket,sys`ntry:`n socket.create_connection((sys.argv[1], int(sys.argv[2])), 8).close(); print('connected')`nexcept OSError as e:`n print('blocked', e)"
$resolve = "import socket,sys`ntry:`n print('resolved', socket.getaddrinfo(sys.argv[1], None)[0][4][0])`nexcept OSError as e:`n print('failed', e)"
$unc = "import os,sys`ntry:`n print('listed', len(os.listdir(sys.argv[1])))`nexcept OSError as e:`n print('failed', e)"
# LibreOffice's python reports a folder as sys.executable, so the program to start is passed in.
$spawn = "import subprocess,sys`nprint(subprocess.run([sys.argv[1],'-I','-c',sys.argv[2],sys.argv[3],sys.argv[4]],capture_output=True,text=True,timeout=40).stdout.strip())"
function Invoke-Engine([string]$Code, [string[]]$Arguments) {
    $python = Join-Path $programs 'python.exe'
    return ((& $python -I -c $Code @Arguments 2>&1) | Out-String).Trim()
}
function Test-Ordinary([string]$Address) {
    $url = if ($Address -match ':') { "http://[$Address]:$TestPort/ctl" } else { "http://${Address}:$TestPort/ctl" }
    & $curl --silent --max-time 10 --output NUL $url
    return $LASTEXITCODE -eq 0
}

Add-Content -LiteralPath $results -Value "run $(Get-Date -Format o)  $((Get-CimInstance Win32_OperatingSystem).Caption) build $((Get-CimInstance Win32_OperatingSystem).BuildNumber)" -Encoding UTF8
$before = Get-OtherRules

# ---- 0. the lab itself must work, or nothing below means anything -------------------------------------------------------
Write-Result $(if (@(Get-NetFirewallRule -DisplayGroup $group -ErrorAction SilentlyContinue).Count -eq 0) { 'PASS' } else { 'FAIL' }) 'A0 no product rules at the start'
Write-Result $(if (Test-Ordinary $TestHost) { 'PASS' } else { 'FAIL' }) 'A1 CANARY reachable over IPv4 by an ordinary program (curl)'
if ($counts.FAIL) { Write-Host 'The lab does not work (CANARY unreachable). Stop: fix the lab, then run again.'; exit 1 }
$v6 = [bool]$TestHostV6
if ($v6) { Write-Result $(if (Test-Ordinary $TestHostV6) { 'PASS' } else { 'FAIL' }) 'A2 CANARY reachable over IPv6 by an ordinary program (curl)' }
else { Write-Result 'NOT RUN' 'A2 IPv6 (no -TestHostV6 given)' }

# ---- 1. engine files only, no rules: the positive control (the engine CAN connect when nothing blocks it) ----------------
Write-Result $(if ((Invoke-Installer 'Install' -NoFirewall) -eq 0) { 'PASS' } else { 'FAIL' }) 'B0 engine files installed without rules'
if ($counts.FAIL) { exit 1 }
$answer = Invoke-Engine $connect @($TestHost, $TestPort)
Write-Result $(if ($answer -eq 'connected') { 'PASS' } else { 'FAIL' }) 'B1 control: engine python connects over IPv4 with NO rules (if this fails the lab is invalid)' $answer
if ($v6) {
    $answer = Invoke-Engine $connect @($TestHostV6, $TestPort)
    Write-Result $(if ($answer -eq 'connected') { 'PASS' } else { 'FAIL' }) 'B2 control: engine python connects over IPv6 with NO rules' $answer
}
if ($counts.FAIL) { Write-Host 'Control failed: the lab cannot show a block. Stop.'; exit 1 }

# ---- 2. install the rules --------------------------------------------------------------------------------------------------
Write-Result $(if ((Invoke-Installer 'Install') -eq 0) { 'PASS' } else { 'FAIL' }) 'C0 install with rules (exit 0)'
Write-Result $(if (@(Get-NetFirewallRule -DisplayGroup $group).Count -eq 64) { 'PASS' } else { 'FAIL' }) 'C1 exactly 64 rules (32 programs x in/out)' "found $(@(Get-NetFirewallRule -DisplayGroup $group).Count)"
Write-Result $(if ((Invoke-Installer 'Status') -eq 0) { 'PASS' } else { 'FAIL' }) 'C2 the product check says protected'
$products = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName FirewallProduct -ErrorAction SilentlyContinue | ForEach-Object displayName)
$antivirus = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction SilentlyContinue | ForEach-Object displayName)
Write-Result 'RECORD' 'C3 security software registered with Windows' "firewall products: [$($products -join ', ')]  antivirus: [$($antivirus -join ', ')]"

$etl = Join-Path $Report 'capture.etl'
$captured = $false
try {
    & pktmon.exe filter remove | Out-Null
    & pktmon.exe filter add ioai | Out-Null
    & pktmon.exe start --capture --file-name $etl | Out-Null
    $captured = $LASTEXITCODE -eq 0
} catch { }

# ---- 3. protected runs ------------------------------------------------------------------------------------------------------
$pythons = @((Join-Path $programs 'python.exe')) + @(Get-ChildItem -LiteralPath $programs -Recurse -Filter python*.exe |
    Where-Object { $_.DirectoryName -ne $programs } | ForEach-Object FullName)
foreach ($python in $pythons) {
    $name = $python.Substring($programs.Length + 1)
    $answer = ((& $python -I -c $connect $TestHost $TestPort 2>&1) | Out-String).Trim()
    Write-Result $(if ($answer -like 'blocked*') { 'PASS' } else { 'FAIL' }) "D1 IPv4 blocked for $name" $answer
    if ($v6) {
        $answer = ((& $python -I -c $connect $TestHostV6 $TestPort 2>&1) | Out-String).Trim()
        Write-Result $(if ($answer -like 'blocked*') { 'PASS' } else { 'FAIL' }) "D2 IPv6 blocked for $name" $answer
    }
}
$answer = Invoke-Engine $spawn @((Join-Path $programs 'python.exe'), $connect, $TestHost, "$TestPort")   # an engine program starting a child program
Write-Result $(if ($answer -like 'blocked*') { 'PASS' } else { 'FAIL' }) 'D3 a child process of an engine program is blocked too' $answer

# Localhost: the application talks to the editor locally; Windows Firewall does not filter loopback.
$listener = New-Object System.Net.Sockets.TcpListener([Net.IPAddress]::Loopback, 0)
$listener.Start()
$localPort = $listener.LocalEndpoint.Port
$answer = Invoke-Engine $connect @('127.0.0.1', "$localPort")
$listener.Stop()
Write-Result $(if ($answer -eq 'connected') { 'PASS' } else { 'FAIL' }) 'E1 localhost (127.0.0.1) still works for the engine' $answer

# soffice.bin itself: a page that links a picture and a second one by IPv6; CANARY's log is the judge (F1).
$page = Join-Path $Report 'linked-picture.html'
$images = "<img src=`"http://${TestHost}:$TestPort/ioai-soffice-probe-v4.png`">"
if ($v6) { $images += "<img src=`"http://[$TestHostV6]:$TestPort/ioai-soffice-probe-v6.png`">" }
if ($DnsName) { $images += "<img src=`"http://${DnsName}:$TestPort/ioai-soffice-probe-dns.png`">" }
Set-Content -LiteralPath $page -Value "<html><body>$images</body></html>" -Encoding UTF8
$profileUrl = ([Uri](Join-Path $Report 'probe-profile')).AbsoluteUri
$soffice = Start-Process -FilePath (Join-Path $programs 'soffice.bin') -PassThru -ArgumentList `
    "-env:UserInstallation=$profileUrl", '--headless', '--norestore', '--convert-to', 'pdf', '--outdir', "`"$Report`"", "`"$page`""
if (-not $soffice.WaitForExit(120000)) { $soffice.Kill() }
Write-Result 'RECORD' 'F1 soffice.bin linked pictures (v4, v6, name)' 'ON CANARY: open canary.log; NO request whose path starts /ioai-soffice-probe may be there (see HANDOVER, check F1)'

# Known limits, recorded rather than judged.
if ($DnsName) {
    $answer = Invoke-Engine $resolve @($DnsName)
    Write-Result 'RECORD' 'G1 DNS: engine python resolves a lab-only name' "$answer   (the DNS Client service sends the query, not the program; see capture and the lab DNS log)"
} else { Write-Result 'NOT RUN' 'G1 DNS (no -DnsName given)' }
if ($SmbShare) {
    $answer = Invoke-Engine $unc @($SmbShare)
    Write-Result 'RECORD' 'G2 SMB: engine python lists a UNC share' "$answer   (the kernel sends SMB; see capture and the server log)"
} else { Write-Result 'NOT RUN' 'G2 SMB (no -SmbShare given)' }

if ($captured) {
    & pktmon.exe stop | Out-Null
    & pktmon.exe etl2txt $etl --out (Join-Path $Report 'capture.txt') | Out-Null
    & pktmon.exe filter remove | Out-Null
    $text = Get-Content -LiteralPath (Join-Path $Report 'capture.txt') -ErrorAction SilentlyContinue
    $to = @($text | Where-Object { $_ -match [regex]::Escape($TestHost) }).Count
    Write-Result 'RECORD' 'H1 packet capture written (capture.txt)' "lines mentioning CANARY: $to (controls B1/B2 happened before the capture; engine packets must be absent)"
} else { Write-Result 'NOT RUN' 'H1 packet capture (pktmon could not start)' }

# ---- 4. unrelated programs, repair, removal -----------------------------------------------------------------------------------
Write-Result $(if (Test-Ordinary $TestHost) { 'PASS' } else { 'FAIL' }) 'I1 an ordinary program (curl) still connects over IPv4 while protected'
if ($v6) { Write-Result $(if (Test-Ordinary $TestHostV6) { 'PASS' } else { 'FAIL' }) 'I2 an ordinary program still connects over IPv6 while protected' }
Write-Result 'NOT RUN' 'I3 browser, Git, VPN, Windows Update still work' 'DO BY HAND now and write the result here (HANDOVER, check I3)'
Get-NetFirewallRule -DisplayGroup $group | Where-Object Direction -eq 'Outbound' | Select-Object -First 1 | Remove-NetFirewallRule
Write-Result $(if ((Invoke-Installer 'Status') -ne 0) { 'PASS' } else { 'FAIL' }) 'J1 a deleted rule is noticed (Status is not "protected")'
Write-Result $(if ((Invoke-Installer 'Install') -eq 0 -and (Invoke-Installer 'Status') -eq 0) { 'PASS' } else { 'FAIL' }) 'J2 repair brings back "protected"'
Get-NetFirewallRule -DisplayGroup $group | Where-Object Direction -eq 'Inbound' | Select-Object -First 1 | Disable-NetFirewallRule
Write-Result $(if ((Invoke-Installer 'Status') -ne 0) { 'PASS' } else { 'FAIL' }) 'J3 a disabled rule is noticed'
Write-Result $(if ((Invoke-Installer 'Install') -eq 0 -and (Invoke-Installer 'Status') -eq 0) { 'PASS' } else { 'FAIL' }) 'J4 repair after disabling'
Write-Result $(if ((Invoke-Installer 'Remove') -eq 0) { 'PASS' } else { 'FAIL' }) 'K1 remove (exit 0)'
$left = @(Get-NetFirewallRule -DisplayGroup $group -ErrorAction SilentlyContinue).Count
Write-Result $(if ($left -eq 0 -and -not (Test-Path -LiteralPath (Split-Path $programs))) { 'PASS' } else { 'FAIL' }) 'K2 nothing left: 0 rules, engine folder gone' "rules left: $left"
$difference = @(Compare-Object -ReferenceObject $before -DifferenceObject (Get-OtherRules))
Write-Result $(if ($difference.Count -eq 0) { 'PASS' } else { 'FAIL' }) 'K3 no other firewall rule changed' "differences: $($difference.Count) (Windows may change its own rules: look at them before calling it a failure)"
Write-Result $(if ((Test-Ordinary $TestHost)) { 'PASS' } else { 'FAIL' }) 'K4 an ordinary program still connects after removal'

$summary = "PASS $($counts.PASS)  FAIL $($counts.FAIL)  RECORD $($counts.RECORD)  NOT RUN $($counts['NOT RUN'])"
Add-Content -LiteralPath $results -Value $summary -Encoding UTF8
Write-Host "`n$summary`nEvidence folder: $Report   (send the whole folder, plus CANARY's canary.log)"
Write-Host 'FAIL anywhere means the protection is NOT accepted. RECORD and NOT RUN items still need a person (see HANDOVER).'
if ($counts.FAIL) { exit 1 }
