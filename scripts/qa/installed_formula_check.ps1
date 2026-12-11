# Formula builder in the INSTALLED window. Drives an INSTALLED Innovative Office AI from outside with Windows UI Automation: real window, real Windows file
# dialogs, no hooks inside the program. Developer tool; never packaged.
#
#   powershell -ExecutionPolicy Bypass -File scripts\qa\installed_app_check.ps1 -Exe <installed exe> -Work <folder>
#
# <folder> must hold one.pdf, two.pdf and scan.png (made by the caller) and receives data\ and the outputs.
param(
    [Parameter(Mandatory)][string]$Exe,
    [Parameter(Mandatory)][string]$Work,
    [switch]$Dump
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


$env:IOAI_DATA_DIR = Join-Path $Work 'data'
New-Item -ItemType Directory -Force (Join-Path $Work 'profile\Documents') | Out-Null
$env:USERPROFILE = Join-Path $Work 'profile'
function Dump-Tree {
    $all = $script:window.FindAll($tree::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($e in $all) { if ($e.Current.Name) { "{0} | {1}" -f $e.Current.ControlType.ProgrammaticName, $e.Current.Name } }
}
function Set-Combo($name, $text) {
    $e = Wait-For { Find-Named $script:window $name ([System.Windows.Automation.ControlType]::ComboBox) } "combo $name"
    $e.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Expand()
    Start-Sleep -Milliseconds 400
    $item = Wait-For { Find-Named $script:window $text ([System.Windows.Automation.ControlType]::ListItem) } "item $text" 10
    $item.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
    Start-Sleep -Milliseconds 300
}
function Find-Field($name) {
    # Text boxes and number boxes (spinners) are found by their label, whatever their control type.
    foreach ($type in @([System.Windows.Automation.ControlType]::Edit, [System.Windows.Automation.ControlType]::Spinner)) {
        $found = Find-Named $script:window $name $type
        if ($found) { return $found }
    }
}
function Set-Edit($name, $text) {
    $e = Wait-For { Find-Field $name } "edit $name"
    $pattern = $null
    if ($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) { $pattern.SetValue($text) }
    else { $e.GetCurrentPattern([System.Windows.Automation.RangeValuePattern]::Pattern).SetValue([double]$text) }
}
$process = Start-Process -FilePath $Exe -PassThru
try {
    $script:window = Wait-For {
        $ae::RootElement.FindFirst($tree::Children,
            (New-Object System.Windows.Automation.AndCondition(
                (New-Object System.Windows.Automation.PropertyCondition($ae::ProcessIdProperty, $process.Id)),
                (New-Object System.Windows.Automation.PropertyCondition(
                    $ae::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window)))))
    } 'the application window'
    Write-Check 'window_opens' $true $script:window.Current.Name
    Invoke-Named 'AI Assistant' ([System.Windows.Automation.ControlType]::Hyperlink)
    Start-Sleep -Seconds 2
    if ($Dump -and $env:DUMP_EARLY) { Dump-Tree; return }
    # With the assistant add-on the builder sits behind the Formula choice; without it, it is shown on its own.
    $radio = Find-Named $script:window 'Formula' ([System.Windows.Automation.ControlType]::RadioButton)
    if ($radio) { $radio.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select(); Start-Sleep -Seconds 1 }
    $summary = Wait-For { $script:window.FindFirst($tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($ae::NameProperty, 'Build a formula exactly (no AI)'))) } 'the builder'
    try { $summary.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() } catch { $summary.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Expand() }
    Start-Sleep -Seconds 1
    if ($Dump) { Dump-Tree; return }
    function Has-Text($text) { [bool](Wait-For { $script:window.FindFirst($tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($ae::NameProperty, $text))) } "text '$text'" 15) }
    function Page-Text {
        $all = $script:window.FindAll($tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($ae::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)))
        (@($all | ForEach-Object { $_.Current.Name }) -join ' ') -replace '\s+', ' '
    }
    function Has-Result($pattern) { [bool](Wait-For { if ((Page-Text) -match $pattern) { $true } } "result $pattern" 15) }
    $sample = "Paper`t1200`tPending`nInk`t800`tPaid`nChairs`t5400`tPending`nTea`t300`tPaid`nFiles`t1500`tPaid"
    $areas = $script:window.FindAll($tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($ae::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)))
    Set-Edit 'of column' 'C'
    Set-Edit 'from row' '2'
    Set-Edit 'to row' '6'
    # Case 1: COUNTA of column C, rows 2 to 6, comma separator.
    Set-Combo 'Calculate' 'Count filled cells'
    $box = $areas | Where-Object { $_.Current.Name -like 'Sample rows*' } | Select-Object -First 1
    $box.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($sample)
    Invoke-Named 'Build formula'
    Write-Check 'counta_formula' (Has-Text '=COUNTA(C2:C6)')
    Write-Check 'counta_result' (Has-Result 'On your 5 sample rows it gives 5 \.')
    # Case 2: share of the total where the status is Pending, semicolon separator.
    Set-Edit 'of column' 'B'
    Set-Combo 'Calculate' 'Share of the total'
    Set-Combo 'Argument separator' 'Semicolon (decimal-comma settings)'
    Invoke-Named 'Add a condition'
    Set-Edit 'Only where column' 'C'
    $value = Wait-For { $script:window.FindFirst($tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($ae::NameProperty, 'Value 1'))) } 'the value box'
    $value.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue('Pending')
    Invoke-Named 'Build formula'
    Write-Check 'share_formula_semicolon' (Has-Text '=SUMIF(C2:C6;"Pending";B2:B6)/SUM(B2:B6)')
    Write-Check 'share_result' (Has-Result 'On your 5 sample rows it gives 0\.71739\d* \.') ((Page-Text) -replace '^.*(On your 5 sample rows it gives [^.]*\.\d+ ?\.).*$', '$1')
    Save-Shot 'installed-formula'
    Write-Output "failures: $script:failures"
}
finally {
    if (-not $process.HasExited) { $process.CloseMainWindow() | Out-Null; Start-Sleep 2; if (-not $process.HasExited) { $process.Kill() } }
}
