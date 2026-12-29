# Measured start-up, module navigation and process-tree memory/CPU of the INSTALLED application (developer tool, never packaged).
# Driven with Windows UI Automation. Time runs from the click until the page's own control exists, polled every 50 ms, so a
# figure holds at most that much waiting of this script. Warm figures need Rounds >= 2; with few rounds p95/p99 are the maximum.
#   powershell -ExecutionPolicy Bypass -File scripts\qa\installed_perf_check.ps1 -Exe <installed exe> -Work <folder> -Rounds 8
param(
    [Parameter(Mandatory)][string]$Exe,
    [Parameter(Mandatory)][string]$Work,
    [int]$Rounds = 8
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Drawing, System.Windows.Forms
Add-Type @'
using System; using System.Runtime.InteropServices;
public static class Win {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint flags);
  [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "SendMessageW")]
  public static extern IntPtr SetText(IntPtr h, int message, IntPtr w, string text);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, int message, IntPtr w, IntPtr l);
  delegate bool Child(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr parent, Child each, IntPtr l);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr h, System.Text.StringBuilder name, int size);
  [DllImport("user32.dll")] static extern IntPtr GetParent(IntPtr h);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  static string ClassOf(IntPtr h) { var name = new System.Text.StringBuilder(256); GetClassName(h, name, 256); return name.ToString(); }
  // The edit part of the only visible combo box that holds one: the "File name" box of the Open and Save dialogs.
  public static IntPtr FileNameBox(IntPtr dialog) {
    IntPtr found = IntPtr.Zero;
    EnumChildWindows(dialog, (h, l) => {
      if (ClassOf(h) == "Edit" && IsWindowVisible(h) && ClassOf(GetParent(h)) == "ComboBox") { found = h; return false; }
      return true;
    }, IntPtr.Zero);
    return found;
  }
}
'@
[Win]::SetProcessDPIAware() | Out-Null
$script:failures = 0
$ae = [System.Windows.Automation.AutomationElement]
$tree = [System.Windows.Automation.TreeScope]

function Write-Check($name, $passed, $detail = '') {
    if (-not $passed) { $script:failures++ }
    Write-Output ("{0} {1} {2}" -f $(if ($passed) { 'PASS' } else { 'FAIL' }), $name, $detail)
}
function Wait-For([scriptblock]$probe, $what, $seconds = 60) {
    $end = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $end) {
        $found = & $probe
        if ($found) { return $found }
        Start-Sleep -Milliseconds 250
    }
    throw "timed out waiting for $what"
}
function Find-Named($root, $name, $type) {
    $conditions = New-Object System.Windows.Automation.AndCondition(
        (New-Object System.Windows.Automation.PropertyCondition($ae::NameProperty, $name)),
        (New-Object System.Windows.Automation.PropertyCondition($ae::ControlTypeProperty, $type)))
    $root.FindFirst($tree::Descendants, $conditions)
}
function Invoke-Named($name, $type = [System.Windows.Automation.ControlType]::Button) {
    $element = Wait-For { $e = Find-Named $script:window $name $type; if ($e -and $e.Current.IsEnabled) { $e } } "'$name'"
    $element.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}
# The Windows dialog that the last click opened: type the full path and confirm.
function Complete-Dialog($path) {
    $dialog = Wait-For {
        $script:window.FindFirst($tree::Descendants,
            (New-Object System.Windows.Automation.PropertyCondition($ae::ClassNameProperty, '#32770')))
    } 'the file dialog'
    $handle = [IntPtr]$dialog.Current.NativeWindowHandle
    $box = Wait-For { $found = [Win]::FileNameBox($handle); if ($found -ne [IntPtr]::Zero) { $found } } 'the file name box'
    Start-Sleep -Milliseconds 300
    # Select everything and replace it: unlike WM_SETTEXT this tells the Save dialog that the name changed.
    [Win]::PostMessage($box, 0x00B1, [IntPtr]0, [IntPtr](-1)) | Out-Null   # EM_SETSEL
    [Win]::SetText($box, 0x00C2, [IntPtr]1, $path) | Out-Null   # EM_REPLACESEL
    Start-Sleep -Milliseconds 300
    [Win]::PostMessage($handle, 0x0111, [IntPtr]1, [IntPtr]::Zero) | Out-Null   # WM_COMMAND, IDOK
}
function Save-Shot($name) {
    # The window draws itself (PrintWindow): a screen copy would also take notifications and other programs' windows.
    Start-Sleep -Milliseconds 500
    $r = $script:window.Current.BoundingRectangle
    $bitmap = New-Object System.Drawing.Bitmap([int]$r.Width, [int]$r.Height)
    $g = [System.Drawing.Graphics]::FromImage($bitmap)
    $dc = $g.GetHdc()
    [Win]::PrintWindow([IntPtr]$script:window.Current.NativeWindowHandle, $dc, 2) | Out-Null   # PW_RENDERFULLCONTENT
    $g.ReleaseHdc($dc)
    $bitmap.Save((Join-Path $Work "$name.png"), [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bitmap.Dispose()
}
function Edit-Named($name) {
    # The exact accessible name, or one that starts with it (a label may carry a hint after its text).
    Wait-For {
        $exact = Find-Named $script:window $name ([System.Windows.Automation.ControlType]::Edit)
        if ($exact) { return $exact }
        foreach ($e in $script:window.FindAll($tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition(
                $ae::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)))) {
            if ($e.Current.Name -like "$name*") { return $e }
        }
    } "the '$name' box"
}
function Set-Edit($name, $value) {
    (Edit-Named $name).GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($value)
}
function Get-Edit($name) { (Edit-Named $name).GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value }
function Has-Name($name, $type = [System.Windows.Automation.ControlType]::Button) { [bool](Find-Named $script:window $name $type) }
function Status-Text {
    $found = $script:window.FindFirst($tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($ae::LocalizedControlTypeProperty, 'status')))
    $found
}
function Wait-Text($pattern, $what, $seconds = 60) {
    Wait-For {
        foreach ($e in $script:window.FindAll($tree::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) {
            if ($e.Current.Name -match $pattern) { return $e.Current.Name }
        }
    } $what $seconds
}
function Start-App {
    $script:process = Start-Process -FilePath $Exe -PassThru
    $script:window = Wait-For {
        $ae::RootElement.FindFirst($tree::Children,
            (New-Object System.Windows.Automation.AndCondition(
                (New-Object System.Windows.Automation.PropertyCondition($ae::ProcessIdProperty, $script:process.Id)),
                (New-Object System.Windows.Automation.PropertyCondition($ae::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window)))))
    } 'the application window'
}
function Stop-App {
    if ($script:window) { $script:window.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close() }
    if (-not $script:process.WaitForExit(30000)) { $script:process.Kill(); Write-Check 'closed_cleanly' $false 'had to be ended' }
    else { Write-Check 'closed_cleanly' $true }
    $script:window = $null
}
$link = [System.Windows.Automation.ControlType]::Hyperlink
$radio = [System.Windows.Automation.ControlType]::RadioButton
function Go-Page($linkName, [string[]]$expected) {
    # The first click right after a cold start can be lost: click again until the page itself is there.
    for ($try = 0; $try -lt 8; $try++) {
        Invoke-Named $linkName $link
        Start-Sleep -Seconds 3
        foreach ($name in $expected) {
            foreach ($type in ([System.Windows.Automation.ControlType]::Button), $radio, ([System.Windows.Automation.ControlType]::Edit)) {
                if (Find-Named $script:window $name $type) { return }
            }
        }
    }
    throw "could not open the $linkName page"
}


$env:IOAI_DATA_DIR = Join-Path $Work 'data'
New-Item -ItemType Directory -Force (Join-Path $Work 'profile\Documents') | Out-Null
$env:USERPROFILE = Join-Path $Work 'profile'
$report = [ordered]@{}
function Percentile($values, $p) {
    $sorted = @($values | Sort-Object)
    if ($sorted.Count -eq 0) { return $null }
    $index = [math]::Min($sorted.Count - 1, [math]::Ceiling($p / 100 * $sorted.Count) - 1)
    [math]::Round($sorted[[math]::Max(0, $index)], 0)
}
function Summary($values) {
    [ordered]@{ n = @($values).Count; p50_ms = (Percentile $values 50); p95_ms = (Percentile $values 95); p99_ms = (Percentile $values 99); max_ms = (Percentile $values 100) }
}
function Tree-Ids($rootId) {
    $all = Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId
    $ids = [System.Collections.Generic.HashSet[int]]::new(); [void]$ids.Add([int]$rootId)
    do { $before = $ids.Count; foreach ($p in $all) { if ($ids.Contains([int]$p.ParentProcessId)) { [void]$ids.Add([int]$p.ProcessId) } } } while ($ids.Count -ne $before)
    $ids
}
function Tree-Sample($rootId) {
    $private = 0; $cpu = [timespan]::Zero; $count = 0
    foreach ($id in (Tree-Ids $rootId)) {
        $p = Get-Process -Id $id -ErrorAction SilentlyContinue
        if ($p) { $private += $p.PrivateMemorySize64; $cpu += $p.TotalProcessorTime; $count++ }
    }
    [pscustomobject]@{ private_mb = [math]::Round($private / 1MB); cpu_s = $cpu.TotalSeconds; processes = $count }
}
function Timed-Wait([scriptblock]$probe, $seconds = 60) {
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    while ($watch.Elapsed.TotalSeconds -lt $seconds) {
        if (& $probe) { return $watch.Elapsed.TotalMilliseconds }
        Start-Sleep -Milliseconds 50
    }
    throw 'timed out'
}
$button = [System.Windows.Automation.ControlType]::Button
$edit = [System.Windows.Automation.ControlType]::Edit
$pages = [ordered]@{
    'PDF Studio'    = { Find-Named $script:window 'Extract text' $radio }
    'Document OCR'  = { Find-Named $script:window 'Choose a picture' $button }
    'Translator'    = { Find-Named $script:window 'English text' $edit }
    'Secure Locker' = { (Find-Named $script:window 'Create locker' $button) -or (Find-Named $script:window 'Unlock' $button) -or (Find-Named $script:window 'Add a file' $button) }
}
try {
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    Start-App
    $windowMs = $watch.Elapsed.TotalMilliseconds
    $readyMs = $windowMs + (Timed-Wait { Find-Named $script:window 'PDF Studio' $link } 90)
    Write-Check 'startup_measured' $true ("window {0:n0} ms, sidebar ready {1:n0} ms" -f $windowMs, $readyMs)
    $report.startup_window_ms = [math]::Round($windowMs); $report.startup_ready_ms = [math]::Round($readyMs)
    Start-Sleep -Seconds 5
    $idle = Tree-Sample $script:process.Id
    $report.idle_after_start = $idle
    Write-Check 'idle_tree_measured' $true ("{0} MB private in {1} processes" -f $idle.private_mb, $idle.processes)

    $cpuStart = Tree-Sample $script:process.Id; $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $times = @{}; foreach ($name in $pages.Keys) { $times[$name] = @() }
    $peak = $idle.private_mb
    # The first visit of each page loads it; the rounds after it are the warm figure. Both are kept.
    $first = [ordered]@{}
    for ($round = 0; $round -lt $Rounds; $round++) {
        foreach ($name in $pages.Keys) {
            Invoke-Named $name $link
            $ms = Timed-Wait $pages[$name] 90
            if ($round -eq 0) { $first[$name] = [math]::Round($ms) } else { $times[$name] += $ms }
        }
        $now = Tree-Sample $script:process.Id
        if ($now.private_mb -gt $peak) { $peak = $now.private_mb }
    }
    $cpuEnd = Tree-Sample $script:process.Id
    $report.navigation_first_visit_ms = $first
    $report.navigation_warm = [ordered]@{}
    foreach ($name in $pages.Keys) {
        $report.navigation_warm[$name] = Summary $times[$name]
        Write-Check "navigation_$name" $true (($report.navigation_warm[$name] | ConvertTo-Json -Compress))
    }
    $report.tree_peak_private_mb = $peak
    $report.tree_cpu_percent_of_one_core_while_navigating = [math]::Round(($cpuEnd.cpu_s - $cpuStart.cpu_s) / $clock.Elapsed.TotalSeconds * 100, 1)
    Write-Check 'tree_measured' $true ("peak {0} MB private, about {1}% of one core while navigating" -f $peak, $report.tree_cpu_percent_of_one_core_while_navigating)
    Start-Sleep -Seconds 20
    $settled = Tree-Sample $script:process.Id
    $report.idle_after_navigation = $settled
    Write-Check 'idle_after_navigation' $true ("{0} MB private, {1} processes" -f $settled.private_mb, $settled.processes)
    $os = Get-CimInstance Win32_OperatingSystem
    $report.machine = [ordered]@{ total_mb = [math]::Round($os.TotalVisibleMemorySize / 1KB); free_mb_at_end = [math]::Round($os.FreePhysicalMemory / 1KB) }
    $report | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 (Join-Path $Work 'perf.json')
} catch {
    Write-Check 'run_completed' $false $_.Exception.Message
    if ($script:window) { Save-Shot 'perf-failure' }
} finally {
    if ($script:window) { Stop-App }
}
if ($script:failures) { exit 1 }
