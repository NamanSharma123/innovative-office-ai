<#
 The INSTALLED application: Home and Settings in each colour theme (Crystal White, Aurora Midnight, System), with the saved
 choice restored to what it was. Real window, screenshots of the real window. Nothing is written except the screenshots and
 the application's own theme setting (put back at the end). ASCII only.
   -App  the application exe     -Evidence  folder for the screenshots     -Tag  names this run
   -Restore  the theme to put back (light, dark or system); default: the one saved when the script starts
#>
param([Parameter(Mandatory)][string]$App, [Parameter(Mandatory)][string]$Evidence, [Parameter(Mandatory)][string]$Tag, [string]$Restore = '')
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'uia_common.ps1')
New-Item -ItemType Directory -Force $Evidence | Out-Null
$settings = Join-Path $env:LOCALAPPDATA 'InnovativeOfficeAI\settings.json'
$before = if ($Restore) { $Restore } else { (Get-Content $settings -Raw | ConvertFrom-Json).theme }
$script:failures = 0
function Check($name, $ok, $detail = '') { if (-not $ok) { $script:failures++ }; "{0} {1} {2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $name, $detail }
$link = [System.Windows.Automation.ControlType]::Hyperlink
$radio = [System.Windows.Automation.ControlType]::RadioButton
if (Get-Process InnovativeOfficeAI -EA SilentlyContinue) { throw 'The application is already running: close it first.' }
Start-Process -FilePath $App
$process = Wait-Until { Get-Process InnovativeOfficeAI -EA SilentlyContinue | Select-Object -First 1 } 'the application process' 60
$w = Get-AppWindow $process.Id 90
Set-WindowMaximized $w
function Show-App { [UiaWin]::SetForegroundWindow([IntPtr]$w.Current.NativeWindowHandle) | Out-Null }
try {
    Show-App; Start-Sleep 4
    $labels = [ordered]@{ light = 'Light'; dark = 'Dark'; system = 'Match Windows or system' }
    $labelOf = $labels
    foreach ($key in $labels.Keys) {
        Show-App; Invoke-Control $w 'Settings' $link; Start-Sleep 2
        $pick = Find-Control $w $labels[$key] $radio
        if (-not $pick) { Check "radio_$key" $false 'theme option not found'; continue }
        $p = $null; if ($pick.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$p)) { $p.Select() }
        Start-Sleep 2
        Save-WindowShot $w (Join-Path $Evidence "settings-$Tag-$key.png")
        Show-App; Invoke-Control $w 'Home' $link; Start-Sleep 3
        Save-WindowShot $w (Join-Path $Evidence "home-$Tag-$key.png")
        $saved = (Get-Content $settings -Raw | ConvertFrom-Json).theme
        Check "theme_$key`_is_saved_$Tag" ($saved -eq $key) "settings.json theme = $saved"
    }
} catch { Check "script_ran_to_the_end_$Tag" $false $_.Exception.Message }
# put the owner's own choice back (it was saved by the radio changes above)
try {
    Show-App; Invoke-Control $w 'Settings' $link; Start-Sleep 2
    $names = @{ light = 'Light'; dark = 'Dark'; system = 'Match Windows or system' }
    $pick = Find-Control $w $names[$before] $radio
    $p = $null; if ($pick -and $pick.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$p)) { $p.Select() }
    Start-Sleep 2
} catch { }
$null = $process.CloseMainWindow(); if (-not $process.WaitForExit(30000)) { & taskkill /PID $process.Id /T /F | Out-Null }
$after = (Get-Content $settings -Raw | ConvertFrom-Json).theme
Check "theme_choice_restored_$Tag" ($after -eq $before) "before=$before after=$after"
exit ([int]($script:failures -gt 0))
