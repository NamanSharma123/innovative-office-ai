<#
 Reads the build identity the RUNNING installed application shows on its Settings screen and compares it with the
 commit the installer package was built from. Needs the application to be open. Prints PASS/FAIL; exit 0 only on PASS.
   -Commit  the expected source commit (7 or more hex digits)
#>
param([Parameter(Mandatory)][string]$Commit)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'uia_common.ps1')
$process = Get-Process InnovativeOfficeAI | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
if (-not $process) { throw 'The application is not open.' }
$w = Get-AppWindow $process.Id
$link = [System.Windows.Automation.ControlType]::Hyperlink
Invoke-Control $w 'Settings' $link; Start-Sleep 3
$texts = $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition) |
    ForEach-Object { $_.Current.Name } | Where-Object { $_ }
$line = $texts | Where-Object { $_ -match '^[0-9a-f]{7}(, built|\s\+)' } | Select-Object -First 1
$ok = [bool]$line -and $line.StartsWith($Commit.Substring(0, 7)) -and $line -notmatch 'uncommitted'
"{0} build_identity_in_settings shown='{1}' expected='{2}'" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $line, $Commit
exit $(if ($ok) { 0 } else { 1 })
