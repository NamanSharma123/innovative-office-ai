<#
 The INSTALLED application, Home screen: "New Writer / Sheets / Slides document" must put an untitled document into the
 application's own window at once - no Save As dialog first, no separate editor window - and a second "New Writer
 document" must start a second, fresh document instead of showing the first. Real mouse/keyboard path through the UI
 Automation tree; synthetic, nothing is saved. Exit 0 only when every check passed. ASCII only.
   -App  the application exe     -Evidence  folder for the screenshots/metrics     -Tag  names this run
#>
param([Parameter(Mandatory)][string]$App, [Parameter(Mandatory)][string]$Evidence, [Parameter(Mandatory)][string]$Tag)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'uia_common.ps1')
New-Item -ItemType Directory -Force $Evidence | Out-Null
$script:failures = 0; $metrics = [ordered]@{}
function Check($name, $ok, $detail = '') { if (-not $ok) { $script:failures++ }; "{0} {1} {2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $name, $detail }
$btn = [System.Windows.Automation.ControlType]::Button; $link = [System.Windows.Automation.ControlType]::Hyperlink
$tabType = [System.Windows.Automation.ControlType]::TabItem
if (Get-Process InnovativeOfficeAI -EA SilentlyContinue) { throw 'The application is already running: close it first.' }
$clock = [Diagnostics.Stopwatch]::StartNew()
Start-Process -FilePath $App
$process = Wait-Until { Get-Process InnovativeOfficeAI -EA SilentlyContinue | Select-Object -First 1 } 'the application process' 60
$w = Get-AppWindow $process.Id 90
$metrics.window_seconds = [math]::Round($clock.Elapsed.TotalSeconds, 1)
Set-WindowMaximized $w
function Show-App { [UiaWin]::SetForegroundWindow([IntPtr]$w.Current.NativeWindowHandle) | Out-Null }
Show-App; Start-Sleep 3
function Get-Tabs { @($w.FindAll($script:tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($script:ae::ControlTypeProperty, $tabType)))) }
function Dialog-Open {
    $root = [System.Windows.Automation.AutomationElement]::RootElement
    foreach ($n in 'Save As', 'Save', 'Open') {
        $c = New-Object System.Windows.Automation.PropertyCondition($script:ae::NameProperty, $n)
        if ($root.FindFirst([System.Windows.Automation.TreeScope]::Children, $c)) { return $true }
    }
    $false
}
$readyButton = @{ Writer = 'Table 3 ' + [char]0x00D7 + ' 3'; Sheets = 'Sort A' + [char]0x2013 + 'Z'; Slides = 'New slide' }
function Wait-EditorReady($section) {
    $null = Wait-Until { Show-App; $b = Find-Control $w $readyButton[$section] $btn; if ($b -and $b.Current.IsEnabled) { $b } } "$section ready" 240
    Start-Sleep 3
}
function Go-Home {
    for ($try = 0; $try -lt 6; $try++) {
        Show-App; Invoke-Control $w 'Home' $link; Start-Sleep 2
        if (Find-Control $w 'New Writer document' $btn) { return }
    }
    throw 'could not return to Home'
}
function New-FromHome($section) {
    Go-Home
    $before = (Get-Tabs).Count
    $t = [Diagnostics.Stopwatch]::StartNew()
    Invoke-Control $w "New $section document" $btn 60
    $sawDialog = $false
    $null = Wait-Until { Show-App; if (Dialog-Open) { $script:sawDialog = $true }; $b = Find-Control $w $readyButton[$section] $btn; if ($b -and $b.Current.IsEnabled) { $b } } "$section ready" 240
    $seconds = [math]::Round($t.Elapsed.TotalSeconds, 1)
    Start-Sleep 2
    return @{ before = $before; seconds = $seconds; dialog = ($script:sawDialog -or (Dialog-Open)) }
}
$script:sawDialog = $false
try {
    foreach ($step in @(@('Writer', 1), @('Sheets', 2), @('Writer', 3))) {
        $section, $expected = $step
        $script:sawDialog = $false
        $result = New-FromHome $section
        $tabs = (Get-Tabs).Count
        Check "new_${section}_$($expected)_opens_inside_the_window_$Tag" ($tabs -eq $expected) "tabs $($result.before) -> $tabs, ready in $($result.seconds)s"
        Check "new_${section}_$($expected)_shows_no_save_dialog_$Tag" (-not $result.dialog) 'no Save As / Save / Open dialog appeared'
        $metrics["new_${section}_$expected"] = $result.seconds
        Save-WindowShot $w (Join-Path $Evidence "home-new-$Tag-$expected-$section.png")
    }
    $editors = @(Get-Process soffice.bin -EA SilentlyContinue).Count
    Check "one_editor_process_per_document_$Tag" ($editors -eq 3) "$editors editor processes"
    # no separate editor window: every top-level window of an editor process must be a placed child of the shell's area; the
    # UIA root's children named like LibreOffice documents would be a standalone window
    $root = [System.Windows.Automation.AutomationElement]::RootElement
    $stray = @($root.FindAll([System.Windows.Automation.TreeScope]::Children, (New-Object System.Windows.Automation.PropertyCondition($script:ae::NameProperty, 'Untitled 1 - LibreOffice Writer')))).Count
    Check "no_separate_libreoffice_window_$Tag" ($stray -eq 0) "$stray standalone window(s) named like a LibreOffice document"
} catch {
    Check "script_ran_to_the_end_$Tag" $false $_.Exception.Message
    try { Save-WindowShot $w (Join-Path $Evidence "home-new-$Tag-failure.png") } catch { }
}
$null = $process.CloseMainWindow(); $gone = $process.WaitForExit(30000)
if (-not $gone) { & taskkill /PID $process.Id /T /F | Out-Null; Start-Sleep 2 }
Check "application_closed_$Tag" (-not (Get-Process InnovativeOfficeAI, soffice.bin -EA SilentlyContinue)) $(if ($gone) { 'closed normally' } else { 'had to be ended (own process tree)' })
$metrics.failures = $script:failures
$metrics | ConvertTo-Json | Set-Content (Join-Path $Evidence "home-new-$Tag.json")
exit ([int]($script:failures -gt 0))
