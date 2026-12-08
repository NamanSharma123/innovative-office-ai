# Second half of installed_update_check.py (run that, not this). Developer tool; never packaged.
param([Parameter(Mandatory)][string]$Work)
$ErrorActionPreference = 'Stop'
# The window-driving helpers are the ones of the installed-program check.
$shared = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'installed_app_check.ps1')
$start = $shared.IndexOf('Add-Type -AssemblyName')
Invoke-Expression $shared.Substring($start, $shared.IndexOf('$before = @{}') - $start)

$target = Join-Path $Work 'installed'
$package = (Get-ChildItem -LiteralPath (Join-Path $Work 'unzipped') -Directory | Select-Object -First 1).FullName
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $package 'Install.ps1') -Target $target -NoShortcut
Write-Check 'installed' ($LASTEXITCODE -eq 0)
# A file the new copy does not have: it is gone only if the program folder was really replaced.
$old = Join-Path $target 'app\old-copy.txt'
Set-Content -LiteralPath $old -Value 'before the update' -Encoding UTF8
$env:IOAI_DATA_DIR = Join-Path $Work 'data'
New-Item -ItemType Directory -Force (Join-Path $Work 'profile\Documents') | Out-Null
$profileBefore = $env:USERPROFILE
$env:USERPROFILE = Join-Path $Work 'profile'
$exe = Join-Path $target 'app\InnovativeOfficeAI.exe'
$process = Start-Process -FilePath $exe -PassThru
try {
    $script:window = Wait-For {
        $ae::RootElement.FindFirst($tree::Children,
            (New-Object System.Windows.Automation.AndCondition(
                (New-Object System.Windows.Automation.PropertyCondition($ae::ProcessIdProperty, $process.Id)),
                (New-Object System.Windows.Automation.PropertyCondition(
                    $ae::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window)))))
    } 'the application window'
    Invoke-Named 'Settings' ([System.Windows.Automation.ControlType]::Hyperlink)
    Invoke-Named 'Import update'
    Complete-Dialog (Join-Path $Work 'update\test.ioaimanifest')
    Invoke-Named 'Install when I close the application'
    Wait-For {
        $script:window.FindAll($tree::Descendants, [System.Windows.Automation.Condition]::TrueCondition) |
            Where-Object { $_.Current.Name -like 'Ready. Close the application*' }
    } 'the confirmation' 300 | Out-Null
    Write-Check 'update_scheduled_in_window' $true
    Save-Shot 'update-ready'
    Write-Check 'nothing_replaced_while_open' (Test-Path -LiteralPath $old)
} catch {
    Write-Check 'run_completed' $false $_.Exception.Message
    if ($script:window) { Save-Shot 'update-failure' }
} finally {
    if ($script:window) {
        $script:window.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
    }
    if (-not $process.WaitForExit(30000)) { $process.Kill(); Write-Check 'closed_cleanly' $false 'had to be ended' }
}
$env:USERPROFILE = $profileBefore
$log = Join-Path $Work 'data\offline\update.log'
try {
    Wait-For { (Test-Path -LiteralPath $log) -and (Get-Content -LiteralPath $log -Raw) -match 'Installed to|FAILED' } 'the installer' 300 | Out-Null
    $said = Get-Content -LiteralPath $log -Raw
    Write-Check 'installer_finished' ($said -match 'Installed to' -and $said -notmatch 'FAILED') $said.Trim()
    Write-Check 'program_replaced' (-not (Test-Path -LiteralPath $old))
    Write-Check 'old_copy_cleared' (-not (Test-Path -LiteralPath "$target.previous"))
    Wait-For { -not (Test-Path -LiteralPath (Join-Path $Work 'data\offline\updates\unpacked')) } 'cleanup' 120 | Out-Null
    Write-Check 'unpacked_files_removed' $true
    $again = Start-Process -FilePath $exe -PassThru
    Wait-For { $again.Refresh(); $again.MainWindowTitle -eq 'Innovative Office AI' } 'the updated program' 120 | Out-Null
    Write-Check 'updated_program_starts' $true
    $again.CloseMainWindow() | Out-Null
    if (-not $again.WaitForExit(30000)) { $again.Kill() }
} catch {
    Write-Check 'after_close' $false $_.Exception.Message
}
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $target 'Uninstall.ps1') | Out-Null
Write-Check 'uninstalled' (-not (Test-Path -LiteralPath (Join-Path $target 'app')))
if ($script:failures) { exit 1 }
