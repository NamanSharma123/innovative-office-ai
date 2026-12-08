# Installs (or repairs), removes or checks the firewall rules that keep LibreOffice off the network.
# Used by Install.ps1 and Uninstall.ps1; an administrator can also run it by itself.
#   -Action   Install | Remove | Status
#   -LogFile  append what happened to this file
# Install and Remove change Windows Firewall. If this PowerShell is not elevated, Windows asks for permission first.
# Exit code 0 on success; 1223 if permission was refused; otherwise the code of the firewall script.
param(
    [Parameter(Mandatory = $true)][ValidateSet('Install', 'Remove', 'Status')][string]$Action,
    [string]$LogFile
)
$ErrorActionPreference = 'Stop'
function Write-Log([string]$Text) {
    Write-Output $Text
    if ($LogFile) { Add-Content -LiteralPath $LogFile -Value "$(Get-Date -Format o) $Text" -Encoding UTF8 }
}

# The same places, in the same order, as the application looks (engine/detect.py): the machine registry, never a
# variable a user can change.
$machine = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
function Read-Machine([string]$Key, [string]$Name) {
    $opened = $machine.OpenSubKey($Key)
    if ($opened) { [string]$opened.GetValue($Name) }
}
$candidates = @(Read-Machine 'SOFTWARE\LibreOffice\UNO\InstallPath' '')
$files = Read-Machine 'SOFTWARE\Microsoft\Windows\CurrentVersion' 'ProgramFilesDir'
if ($files) { $candidates += Join-Path $files 'LibreOffice\program' }
$program = $candidates | Where-Object { $_ -and (Test-Path -LiteralPath (Join-Path $_ 'soffice.exe')) } |
    Select-Object -First 1
if (-not $program) {
    if ($Action -ne 'Remove') {
        Write-Log 'Editor protection: LibreOffice was not found. Nothing was changed.'
        exit 11
    }
    $program = [Environment]::SystemDirectory   # Remove ignores it
}
# The script is read here and handed to PowerShell in memory, so the elevated process opens no file of ours.
try {
    $body = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'app\_internal\security\IoaiEngineFirewall.ps1') -Raw -Encoding UTF8
    $body = $body.Substring($body.IndexOf('#>') + 2)
} catch {
    Write-Log "Editor protection: the setup file could not be read. Nothing was changed."
    exit 14
}
$quoted = [System.Management.Automation.Language.CodeGeneration]::EscapeSingleQuotedStringContent($program)
$apply = if ($Action -eq 'Status') { '' } else { '-Apply' }
$command = "`$env:PSModulePath = [Environment]::SystemDirectory + '\WindowsPowerShell\v1.0\Modules'`n" +
    "& { $body`n} -Action $Action -ProgramDir '$quoted' $apply`nexit `$LASTEXITCODE`n"
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
$shell = Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\powershell.exe'
$arguments = "-NoProfile -NonInteractive -EncodedCommand $encoded"

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
$elevated = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
try {
    if ($Action -eq 'Status' -or $elevated) {
        $process = Start-Process -FilePath $shell -ArgumentList $arguments -Wait -PassThru -NoNewWindow
    } else {
        $process = Start-Process -FilePath $shell -ArgumentList $arguments -Verb RunAs -Wait -PassThru -WindowStyle Hidden
    }
} catch {
    $cause = $_.Exception
    while ($cause.InnerException) { $cause = $cause.InnerException }
    $refused = $cause.NativeErrorCode -eq 1223 -or $_.Exception.Message -match 'canceled by the user'
    Write-Log "Editor protection: $(if ($refused) { 'permission was not given' } else { 'setup could not start' }) ($($_.Exception.Message))."
    exit $(if ($refused) { 1223 } else { 14 })
}
Write-Log "Editor protection: $Action finished with exit code $($process.ExitCode)"
exit $process.ExitCode
