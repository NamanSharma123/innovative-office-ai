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
    [int]$TestPort = 80,
    [Parameter(Mandatory)][string]$Report,
    [switch]$IUnderstandThisIsATestComputer
)
$ErrorActionPreference = 'Stop'
if (-not $IUnderstandThisIsATestComputer) { throw 'This changes the firewall and Program Files. Use a test computer and add -IUnderstandThisIsATestComputer.' }
$identity = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run this from an administrator PowerShell.' }
$group = 'Innovative Office AI - engine network isolation'
New-Item -ItemType Directory -Force -Path $Report | Out-Null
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
$connect = "import socket,sys`ntry:`n socket.create_connection((sys.argv[1], int(sys.argv[2])), 8).close(); print('connected')`nexcept OSError as e:`n print('blocked', e)"
$curl = Join-Path $env:SystemRoot 'System32\curl.exe'
function Test-Ordinary { & $curl --silent --max-time 10 --output NUL "http://${TestHost}:$TestPort/"; return $LASTEXITCODE -eq 0 }
function Test-Engine([string]$Python) { $out = & $Python -I -c $connect $TestHost $TestPort 2>&1 | Out-String; return $out.Trim() }

Add-Content -LiteralPath $results -Value "run $(Get-Date -Format o) on $((Get-CimInstance Win32_OperatingSystem).Caption)" -Encoding UTF8
$before = Get-OtherRules
Write-Result 'no_product_rules_at_start' $(if (@(Get-NetFirewallRule -DisplayGroup $group -ErrorAction SilentlyContinue).Count -eq 0) { 'PASS' } else { 'FAIL' })
if (-not (Test-Ordinary)) { Write-Result 'test_server_reachable' 'FAIL' 'nothing can be concluded without it'; exit 1 }
Write-Result 'test_server_reachable' 'PASS'

Write-Result 'install' $(if ((Invoke-Installer 'Install') -eq 0) { 'PASS' } else { 'FAIL' })
Write-Result 'status_protected' $(if ((Invoke-Installer 'Status') -eq 0) { 'PASS' } else { 'FAIL' })

$pythons = @((Join-Path $programs 'python.exe')) + @(Get-ChildItem -LiteralPath $programs -Recurse -Filter python.exe |
    Where-Object DirectoryName -ne $programs | ForEach-Object FullName)
$etl = Join-Path $Report 'capture.etl'
$captured = $false
try {
    & pktmon.exe filter remove | Out-Null
    & pktmon.exe filter add ioai -i $TestHost | Out-Null
    & pktmon.exe start --capture --file-name $etl | Out-Null
    $captured = $LASTEXITCODE -eq 0
} catch { }
foreach ($python in $pythons) {
    $answer = Test-Engine $python
    Write-Result "engine_program_blocked $($python.Substring($programs.Length + 1))" $(if ($answer -like 'blocked*') { 'PASS' } else { 'FAIL' }) $answer
}
# soffice.bin itself, the process that handles documents: convert a page that links a picture on the test server.
$page = Join-Path $Report 'linked-picture.html'
Set-Content -LiteralPath $page -Value "<html><body><img src=`"http://${TestHost}:$TestPort/ioai-soffice-probe.png`"></body></html>" -Encoding UTF8
$profileUrl = ([Uri](Join-Path $Report 'probe-profile')).AbsoluteUri
$soffice = Start-Process -FilePath (Join-Path $programs 'soffice.bin') -PassThru -Wait:$false -ArgumentList `
    "-env:UserInstallation=$profileUrl", '--headless', '--norestore', '--convert-to', 'pdf', '--outdir', "`"$Report`"", "`"$page`""
if (-not $soffice.WaitForExit(120000)) { $soffice.Kill() }
Write-Result 'soffice_bin_linked_picture' 'NOT RUN' 'judge from the capture and the server log: no request for ioai-soffice-probe.png may arrive'
if ($captured) {
    & pktmon.exe stop | Out-Null
    & pktmon.exe etl2txt $etl --out (Join-Path $Report 'capture.txt') | Out-Null
    & pktmon.exe filter remove | Out-Null
    Write-Result 'packet_capture_written' 'PASS' 'read capture.txt: no packet may leave for the test server'
} else {
    Write-Result 'packet_capture_written' 'NOT RUN' 'pktmon could not start'
}
Write-Result 'ordinary_program_still_connects' $(if (Test-Ordinary) { 'PASS' } else { 'FAIL' })

# Break one rule: the check must notice, and installing again must repair it.
Get-NetFirewallRule -DisplayGroup $group | Where-Object Direction -eq 'Outbound' | Select-Object -First 1 | Remove-NetFirewallRule
Write-Result 'missing_rule_is_noticed' $(if ((Invoke-Installer 'Status') -ne 0) { 'PASS' } else { 'FAIL' })
Write-Result 'repair' $(if ((Invoke-Installer 'Install') -eq 0 -and (Invoke-Installer 'Status') -eq 0) { 'PASS' } else { 'FAIL' })

Write-Result 'remove' $(if ((Invoke-Installer 'Remove') -eq 0) { 'PASS' } else { 'FAIL' })
$left = @(Get-NetFirewallRule -DisplayGroup $group -ErrorAction SilentlyContinue).Count
Write-Result 'nothing_left' $(if ($left -eq 0 -and -not (Test-Path -LiteralPath (Split-Path $programs))) { 'PASS' } else { 'FAIL' }) "rules left: $left"
$difference = @(Compare-Object -ReferenceObject $before -DifferenceObject (Get-OtherRules))
Write-Result 'other_firewall_rules_unchanged' $(if ($difference.Count -eq 0) { 'PASS' } else { 'FAIL' }) "differences: $($difference.Count) (Windows itself may change rules; inspect any)"
Write-Result 'browser_git_editor_and_windows_update_still_work' 'NOT RUN' 'check by hand and record here'
Write-Result 'editor_window_opens_saves_and_reopens' 'NOT RUN' 'check by hand in the application, with synthetic documents'
if ($script:failed) { exit 1 }
