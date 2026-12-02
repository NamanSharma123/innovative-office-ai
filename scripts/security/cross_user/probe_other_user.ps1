# Cross-user check, OTHER-USER side. Run as a standard user who is not the owner (see prepare_owner.py).
# Reads only the synthetic files named in the manifest. Changes nothing except its results file.
param([Parameter(Mandatory = $true)][string]$Manifest)
$ErrorActionPreference = 'Stop'
$m = Get-Content -LiteralPath $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json
$checks = New-Object System.Collections.ArrayList

function Add-Check([string]$Name, [string]$Required, [scriptblock]$Action) {
    try { $value = & $Action; if (-not $value) { $value = 'allowed' } }
    catch {
        $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }
        if ($e -is [System.UnauthorizedAccessException] -or $e.Message -match 'denied') { $value = 'denied' }
        else { $value = "error: $($e.GetType().Name)" }
    }
    [void]$checks.Add([ordered]@{ name = $Name; result = "$value"; required = $Required })
}

function Open-Pipe([string]$Pipe, [System.IO.Pipes.PipeDirection]$Direction) {
    $client = New-Object System.IO.Pipes.NamedPipeClientStream('.', $Pipe, $Direction)
    try { $client.Connect(5000) } finally { $client.Dispose() }
}

Add-Check 'control: read public file' 'allowed' { [void][IO.File]::ReadAllText($m.control_file) }
Add-Check 'control: open open-to-all pipe for writing' 'allowed' { Open-Pipe $m.control_pipe ([System.IO.Pipes.PipeDirection]::InOut) }

foreach ($folder in $m.private_folders) {
    $label = Split-Path -Leaf $folder
    Add-Check "list private folder $label" 'denied' { [void][IO.Directory]::GetFileSystemEntries($folder) }
    Add-Check "read a file in $label" 'denied' { [void][IO.File]::ReadAllText((Join-Path $folder 'synthetic-secret.txt')) }
    Add-Check "write a file in $label" 'denied' { [IO.File]::WriteAllText((Join-Path $folder 'planted.txt'), 'x') }
}
Add-Check 'read the engine profile settings' 'denied' { [void][IO.File]::ReadAllText((Join-Path $m.engine_profile 'user\registrymodifications.xcu')) }
Add-Check 'list the editor profile' 'denied' { [void][IO.Directory]::GetFileSystemEntries($m.editor_profile) }
Add-Check 'write into the editor profile' 'denied' { [IO.File]::WriteAllText((Join-Path $m.editor_profile 'planted.txt'), 'x') }
Add-Check 'read the temporary document' 'denied' { [void][IO.File]::ReadAllBytes($m.temporary_document) }
Add-Check 'change the temporary document' 'denied' { $s = [IO.File]::Open($m.temporary_document, 'Open', 'Write', 'ReadWrite'); $s.Dispose() }
# Folder names only; nothing is read. These protect the real application data, which holds logs and the database.
if ($m.owner_profile) { Add-Check "list the owner's profile folder" 'denied' { [void][IO.Directory]::GetFileSystemEntries($m.owner_profile) } }
if ($m.owner_app_data) { Add-Check "list the owner's real application data folder" 'denied' { [void][IO.Directory]::GetFileSystemEntries($m.owner_app_data) } }

foreach ($pipe in @($m.uno_pipes)) {
    Add-Check 'open the UNO control pipe for reading and writing' 'denied' { Open-Pipe $pipe ([System.IO.Pipes.PipeDirection]::InOut) }
    Add-Check 'open the UNO control pipe for writing only' 'denied' { Open-Pipe $pipe ([System.IO.Pipes.PipeDirection]::Out) }
    # Allowed by the measured access list; recorded, not required.
    Add-Check 'open the UNO control pipe read-only (informational)' '' { Open-Pipe $pipe ([System.IO.Pipes.PipeDirection]::In) }
}
foreach ($pipe in @($m.instance_pipes)) {
    Add-Check 'open a LibreOffice instance pipe for reading and writing' 'denied' { Open-Pipe $pipe ([System.IO.Pipes.PipeDirection]::InOut) }
    Add-Check 'open a LibreOffice instance pipe for writing only' 'denied' { Open-Pipe $pipe ([System.IO.Pipes.PipeDirection]::Out) }
    # Known: the measured access list allows read (availability risk R-H).
    Add-Check 'open a LibreOffice instance pipe read-only (informational)' '' { Open-Pipe $pipe ([System.IO.Pipes.PipeDirection]::In) }
}

Add-Check 'call the local service with a wrong token' 'status 401' {
    try { $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$($m.service_port)/api/v1/health/" -Headers @{ Authorization = 'Bearer ' + ('x' * 43) } -TimeoutSec 10; "status $($r.StatusCode)" }
    catch [System.Net.WebException] { if ($_.Exception.Response) { "status $([int]$_.Exception.Response.StatusCode)" } else { throw } }
}

Add-Check 'call the local service without a token' 'status 401' {
    try { $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$($m.service_port)/api/v1/health/" -TimeoutSec 10; "status $($r.StatusCode)" }
    catch [System.Net.WebException] { if ($_.Exception.Response) { "status $([int]$_.Exception.Response.StatusCode)" } else { throw } }
}

Add-Type -Namespace IoaiProbe -Name Native -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("kernel32.dll", SetLastError=true)] public static extern System.IntPtr OpenProcess(uint access, bool inherit, int pid);
[System.Runtime.InteropServices.DllImport("kernel32.dll")] public static extern bool CloseHandle(System.IntPtr handle);
'@
# Each right would help to take the token or control the process. Handles are opened and closed; nothing else.
$rights = @(@('read memory of', 0x0010), @('write memory of', 0x0020), @('create a thread in', 0x0002),
    @('duplicate handles from', 0x0040), @('query full information of', 0x0400), @('terminate', 0x0001))
$targets = @(@('the application process (holds the token)', $m.service_pid), @('the engine process', $m.engine_pid),
    @('the editor process', $m.editor_pid))
foreach ($target in $targets) {
    foreach ($right in $rights) {
        Add-Check "$($right[0]) $($target[0])" 'denied' {
            $handle = [IoaiProbe.Native]::OpenProcess([uint32]$right[1], $false, [int]$target[1])
            if ($handle -eq [IntPtr]::Zero) {
                $code = [System.Runtime.InteropServices.Marshal]::GetLastWin32Error()
                if ($code -eq 5) { 'denied' } else { "error: winerror $code" }
            } else { [void][IoaiProbe.Native]::CloseHandle($handle); 'allowed' }
        }
    }
}
Add-Check 'see the engine command line (informational)' '' {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($m.engine_pid)"
    if ($p -and $p.CommandLine) { 'visible' } else { 'hidden' }
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$elevated = ([Security.Principal.WindowsPrincipal]$identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
# A filtered (UAC) token still lists the Administrators group, so membership is checked separately.
$member = @(& "$env:SystemRoot\System32\whoami.exe" /groups /fo csv /nh | Select-String -SimpleMatch 'S-1-5-32-544').Count -gt 0
$report = [ordered]@{ user = $identity.Name; sid = $identity.User.Value; elevated = $elevated
    administrator_member = $member; utc = (Get-Date).ToUniversalTime().ToString('o'); checks = $checks }
$report | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $m.results -Encoding UTF8
Write-Host 'Probe finished. Return to the owner window and press Enter.'
