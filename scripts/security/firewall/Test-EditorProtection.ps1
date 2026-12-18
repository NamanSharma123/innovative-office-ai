# Acceptance run of the editor component and its firewall rules, for a TEST computer or VM with a snapshot taken first.
# Never run this on a computer you work on. Needs an administrator PowerShell.
#
#   powershell -ExecutionPolicy Bypass -File Test-EditorProtection.ps1 -Package <unzipped engine pack> `
#       -TestHost <address of a web server on ANOTHER machine> -TestPort 80 -Report <new folder> -IUnderstandThisIsATestComputer
#
# It installs the editor component, checks that its programs cannot connect out while an ordinary program can, captures
# packets while they try, breaks and repairs the rules, removes everything and compares the other firewall rules before
# and after. It does not open documents: the linked-content capture is in docs/testing/external-content-capture.md.
# Results are PASS, FAIL or NOT RUN in <Report>\results.txt, with the capture beside it.
param(
    [Parameter(Mandatory)][string]$Package,
    [Parameter(Mandatory)][string]$TestHost,
    [ValidateRange(1,65535)][int]$TestPort = 8080,
    [Parameter(Mandatory)][string]$Report,
    [switch]$IUnderstandThisIsATestComputer
)
$ErrorActionPreference = 'Stop'
if (-not $IUnderstandThisIsATestComputer) { throw 'This changes the firewall and Program Files. Use a test computer and add -IUnderstandThisIsATestComputer.' }
$identity = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run this from an administrator PowerShell.' }
$group = 'Innovative Office AI - engine network isolation'
$address = [Net.IPAddress]::Parse($TestHost)
if ([Net.IPAddress]::IsLoopback($address) -or $address.IsIPv4MappedToIPv6 -or
    $address.ToString() -in '::','0.0.0.0') { throw 'Supply the isolated Canary IP address.' }
$TestHost = $address.ToString()
$authority = if ($address.AddressFamily -eq 'InterNetworkV6') { "[$TestHost]" } else { $TestHost }
if (-not [IO.Path]::IsPathRooted($Report)) { throw 'Use a new absolute report directory.' }
New-Item -ItemType Directory -Path $Report | Out-Null
$ps = Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\powershell.exe'
& $ps -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot '..\..\qa\vm\Test-VmReadiness.ps1') -Report $Report
if ($LASTEXITCODE -ne 0) { throw 'VM readiness failed. No installation attempted.' }
$results = Join-Path $Report 'results.txt'
$script:failed = 0

function Write-Result([string]$Name, [string]$State, [string]$Detail = '') {
    if ($State -eq 'FAIL') { $script:failed++ }
    $line = "$State $Name $Detail"
    Write-Output $line
    Add-Content -LiteralPath $results -Value $line -Encoding UTF8
}
function Get-OtherRules {
    @(Get-NetFirewallRule | Where-Object { $_.DisplayGroup -ne $group } | ForEach-Object { "$($_.Name)|$($_.Enabled)|$($_.Action)" } | Sort-Object)
}
function Invoke-Installer([string]$Action) {
    & (Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\powershell.exe') -NoProfile -ExecutionPolicy Bypass `
        -File (Join-Path $Package 'Install-Engine.ps1') -Action $Action `
        -LogFile (Join-Path $Report 'installer.log') | Out-Null
    return $LASTEXITCODE
}
# The same source of the Program Files folder as the installer.
$key = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64').OpenSubKey('SOFTWARE\Microsoft\Windows\CurrentVersion')
$programs = Join-Path ([string]$key.GetValue('ProgramFilesDir')) 'Innovative Office AI\LibreOffice\program'
$connect = @"
import socket,sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), 8).close()
except OSError as e:
    print('denied' if getattr(e, 'winerror', None) == 10013 else 'inconclusive')
else:
    print('connected')
"@
$curl = Join-Path ([Environment]::SystemDirectory) 'curl.exe'
function Test-Ordinary {
    & $curl --disable --noproxy '*' --silent --max-time 10 --output NUL "http://$($authority):$TestPort/"
    return $LASTEXITCODE -eq 0
}
function Test-Engine([string]$Python) {
    $out = & $Python -I -c $connect $TestHost $TestPort | Out-String
    if ($LASTEXITCODE -ne 0) { return 'probe_error' }
    return $out.Trim()
}

Add-Content -LiteralPath $results -Value "run $(Get-Date -Format o) on $((Get-CimInstance Win32_OperatingSystem).Caption)" -Encoding UTF8
$before = Get-OtherRules
$before | Set-Content -LiteralPath (Join-Path $Report 'other-before.txt')
if ((Get-NetFirewallRule | Where-Object DisplayGroup -eq $group) -or
    (Test-Path -LiteralPath (Split-Path (Split-Path $programs)))) {
    Write-Result 'clean_start' 'FAIL'
    exit 1
}
Write-Result 'clean_start' 'PASS'
if (-not (Test-Ordinary)) { Write-Result 'test_server_reachable' 'FAIL' 'nothing can be concluded without it'; exit 1 }
Write-Result 'test_server_reachable' 'PASS'

if ((Invoke-Installer 'Install') -ne 0) { Write-Result 'install' 'FAIL'; exit 1 }
Write-Result 'install' 'PASS'
if ((Invoke-Installer 'Status') -ne 0) { Write-Result 'status_protected' 'FAIL'; exit 1 }
Write-Result 'status_protected' 'PASS'
Get-NetFirewallRule -DisplayGroup $group -PolicyStore ActiveStore |
    Export-Clixml -LiteralPath (Join-Path $Report 'active-rules.xml')

$pythons = @((Join-Path $programs 'python.exe')) + @(Get-ChildItem -LiteralPath $programs -Recurse -Filter python.exe |
    Where-Object DirectoryName -ne $programs | ForEach-Object FullName)
$etl = Join-Path $Report 'capture.etl'
$pktmon = Join-Path ([Environment]::SystemDirectory) 'pktmon.exe'
# Do not clear existing filters. An independent switch capture and positive controls remain mandatory.
& $pktmon start --capture --pkt-size 0 --file-name $etl | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Result 'capture_start' 'FAIL'; exit 1 }
try {
    if (-not (Test-Ordinary)) { Write-Result 'control_during_capture' 'FAIL'; throw 'Control failed' }
    Write-Result 'control_during_capture' 'PASS'
    foreach ($python in $pythons) {
        $answer = Test-Engine $python
        $state = switch ($answer) {
            'denied' { 'PASS' }
            'inconclusive' { 'NOT RUN' }
            default { 'FAIL' }
        }
        Write-Result "engine_socket_denied $($python.Substring($programs.Length + 1))" $state $answer
    }
    # soffice.bin itself, the process that handles documents: convert a page that links a picture on the test server.
    $page = Join-Path $Report 'linked-picture.html'
    Set-Content -LiteralPath $page -Value "<html><body><img src=`"http://$($authority):$TestPort/ioai-soffice-probe.png`"></body></html>" -Encoding UTF8
    $profileUrl = ([Uri](Join-Path $Report 'probe-profile')).AbsoluteUri
    $soffice = Start-Process -FilePath (Join-Path $programs 'soffice.bin') -PassThru -Wait:$false -ArgumentList `
        "-env:UserInstallation=$profileUrl", '--headless', '--norestore', '--convert-to', 'pdf', '--outdir', "`"$Report`"", "`"$page`""
    if (-not $soffice.WaitForExit(120000)) {
        $soffice.Kill()
        Write-Result 'linked_picture_conversion' 'FAIL' 'timeout'
    } elseif ($soffice.ExitCode -ne 0 -or (Get-Item -LiteralPath (Join-Path $Report 'linked-picture.pdf') -ErrorAction SilentlyContinue).Length -le 0) {
        Write-Result 'linked_picture_conversion' 'FAIL'
    } else { Write-Result 'linked_picture_conversion' 'PASS' }
    Write-Result 'soffice_bin_linked_picture' 'NOT RUN' 'judge from the capture and the server log: no request for ioai-soffice-probe.png may arrive'
} finally {
    & $pktmon stop | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Result 'capture_stop' 'FAIL'; throw 'Check pktmon before snapshot restore' }
}
$pcap = Join-Path $Report 'capture.pcapng'
& $pktmon etl2pcap $etl --out $pcap | Out-Null
if ($LASTEXITCODE -ne 0 -or (Get-Item -LiteralPath $pcap -ErrorAction SilentlyContinue).Length -le 0) {
    Write-Result 'packet_capture_written' 'FAIL'
} else {
    Write-Result 'packet_capture_written' 'PASS' 'file only; review controls and traffic separately'
}
Write-Result 'packet_review_dns_smb_and_children' 'NOT RUN' 'requires switch capture and Canary correlation'
Write-Result 'ordinary_program_still_connects' $(if (Test-Ordinary) { 'PASS' } else { 'FAIL' })

# Break one rule: the check must notice, and installing again must repair it.
Get-NetFirewallRule -DisplayGroup $group | Where-Object Direction -eq 'Outbound' | Select-Object -First 1 | Remove-NetFirewallRule
Write-Result 'missing_rule_is_noticed' $(if ((Invoke-Installer 'Status') -eq 12) { 'PASS' } else { 'FAIL' })
Write-Result 'repair' $(if ((Invoke-Installer 'Install') -eq 0 -and (Invoke-Installer 'Status') -eq 0) { 'PASS' } else { 'FAIL' })

Write-Result 'remove' $(if ((Invoke-Installer 'Remove') -eq 0) { 'PASS' } else { 'FAIL' })
$left = @(Get-NetFirewallRule | Where-Object DisplayGroup -eq $group).Count
Write-Result 'nothing_left' $(if ($left -eq 0 -and -not (Test-Path -LiteralPath (Split-Path $programs))) { 'PASS' } else { 'FAIL' }) "rules left: $left"
$after = Get-OtherRules
$after | Set-Content -LiteralPath (Join-Path $Report 'other-after.txt')
$difference = @(Compare-Object -ReferenceObject $before -DifferenceObject $after)
Write-Result 'other_rule_names_enabled_actions_unchanged' $(if ($difference.Count -eq 0) { 'PASS' } else { 'FAIL' }) "differences: $($difference.Count) (Windows itself may change rules; inspect any)"
Write-Result 'browser_git_editor_and_windows_update_still_work' 'NOT RUN' 'check by hand and record here'
Write-Result 'editor_window_opens_saves_and_reopens' 'NOT RUN' 'check by hand in the application, with synthetic documents'
if ($script:failed) { exit 1 }

# Outstanding manual evidence must never look like completed acceptance.
exit 2
