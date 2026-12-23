# The remaining PDF Studio operations (rotate, extract/reorder pages, split, extract pictures, pictures to PDF, compress) in the INSTALLED window. Drives an installed Innovative Office AI
# from outside with Windows UI Automation: real window, real Windows file dialogs, no hooks inside the program. The
# outputs are read afterwards by scripts\qa\pdf_ops_verify.py with other libraries. Developer tool; never packaged.
#
#   python scripts\qa\modules_fixtures.py <folder>
#   powershell -ExecutionPolicy Bypass -File scripts\qa\installed_pdf_ops_check.ps1 -Exe <installed exe> -Work <folder>
param(
    [Parameter(Mandatory)][string]$Exe,
    [Parameter(Mandatory)][string]$Work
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


$inputs = 'one.pdf', 'two.pdf', 'pictures.pdf', 'scan.png', 'hindi.png'
$before = @{}
foreach ($name in $inputs) { $before[$name] = (Get-FileHash (Join-Path $Work $name)).Hash }
$env:IOAI_DATA_DIR = Join-Path $Work 'data'
New-Item -ItemType Directory -Force (Join-Path $Work 'profile\Documents') | Out-Null
$env:USERPROFILE = Join-Path $Work 'profile'
$out = Join-Path $Work 'out-ops'
New-Item -ItemType Directory -Force $out | Out-Null
Get-ChildItem -LiteralPath $out -File | Remove-Item -Force
function Pick-Task($name) {
    (Wait-For { Find-Named $script:window $name $radio } "the '$name' task").GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
    Start-Sleep -Milliseconds 600
    # A new task keeps the file chosen for the last one; start each from an empty list.
    foreach ($leftover in 'one.pdf', 'two.pdf', 'pictures.pdf', 'scan.png', 'hindi.png') {
        while (Find-Named $script:window "Remove $leftover" ([System.Windows.Automation.ControlType]::Button)) { Invoke-Named "Remove $leftover"; Start-Sleep -Milliseconds 400 }
    }
}
function Set-Number($name, $value) {
    # A number box is a spin button, not a text box: find it by its label whatever its control type.
    $box = Wait-For {
        foreach ($e in $script:window.FindAll($tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($ae::NameProperty, $name)))) {
            if ($e.Current.ControlType -in ([System.Windows.Automation.ControlType]::Spinner), ([System.Windows.Automation.ControlType]::Edit)) { return $e }
        }
    } "the '$name' box"
    $range = $null
    if ($box.TryGetCurrentPattern([System.Windows.Automation.RangeValuePattern]::Pattern, [ref]$range)) { $range.SetValue([double]$value) }
    else { $box.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue([string]$value) }
}
function Run-Task($task, $pickerButton, $files, $action, $target, $setup = $null) {
    Pick-Task $task
    foreach ($f in $files) {
        Invoke-Named $pickerButton; Complete-Dialog (Join-Path $Work $f)
        Wait-For { Find-Named $script:window "Remove $f" ([System.Windows.Automation.ControlType]::Button) } "chosen $f" 60 | Out-Null
        Start-Sleep -Milliseconds 400
    }
    if ($setup) { & $setup }
    Invoke-Named $action
    Complete-Dialog $target
    Wait-For { Test-Path -LiteralPath $target } (Split-Path $target -Leaf) 180 | Out-Null
    Write-Check ("saved_" + (Split-Path $target -Leaf)) $true $task
    Start-Sleep -Milliseconds 800
}
try {
    Start-App
    Write-Check 'window_opens' $true $script:window.Current.Name
    Go-Page 'PDF Studio' @('Extract text')

    # Rotate page 2 of a three page file by 90 degrees clockwise.
    Run-Task 'Rotate pages' 'Choose a PDF file' @('one.pdf') 'Rotate' (Join-Path $out 'rotated.pdf') { Set-Edit 'Pages' '2' }
    # Keep pages 3 and 1, in that order.
    Run-Task 'Extract or reorder pages' 'Choose a PDF file' @('one.pdf') 'Save pages' (Join-Path $out 'reordered.pdf') { Set-Edit 'Pages' '3, 1' }
    # Split into parts of one page each.
    Run-Task 'Split' 'Choose a PDF file' @('one.pdf') 'Split' (Join-Path $out 'parts.zip') { Set-Number 'Pages in each part' 1 }
    # Pictures inside a PDF.
    Run-Task 'Extract pictures' 'Choose a PDF file' @('pictures.pdf') 'Extract pictures' (Join-Path $out 'pictures.zip')
    # One page for each picture, in the order listed.
    Run-Task 'Pictures to PDF' 'Add a picture' @('scan.png', 'hindi.png') 'Make PDF' (Join-Path $out 'from-pictures.pdf')
    # Compress with picture quality reduced.
    Run-Task 'Compress' 'Choose a PDF file' @('pictures.pdf') 'Compress' (Join-Path $out 'compressed.pdf') {
        $box = Wait-For { Find-Named $script:window 'Also reduce picture quality (smaller, but pictures lose detail)' ([System.Windows.Automation.ControlType]::CheckBox) } 'the quality box'
        $box.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Toggle()
    }
    $note = Wait-Text '(smaller|smaller copy|not smaller|saved)' 'compress result note' 60
    Write-Check 'compress_result_text_shown' $true $note
    Save-Shot 'pdfops-compress'

    # Look at the rotated result inside the window.
    Pick-Task 'Rotate pages'
    Invoke-Named 'Choose a PDF file'; Complete-Dialog (Join-Path $out 'rotated.pdf')
    Wait-For { Find-Named $script:window 'Go to page 3' ([System.Windows.Automation.ControlType]::Button) } 'rotated thumbnails' 90 | Out-Null
    Write-Check 'rotated_pdf_viewed_in_window' $true 'three thumbnails'
    Save-Shot 'pdfops-rotated'

    foreach ($name in $before.Keys) {
        Write-Check "original_unchanged_$name" ((Get-FileHash (Join-Path $Work $name)).Hash -eq $before[$name])
    }
} catch {
    Write-Check 'run_completed' $false $_.Exception.Message
    if ($script:window) { Save-Shot 'pdfops-failure' }
} finally {
    if ($script:window) { Stop-App }
    $left = @(Get-ChildItem -LiteralPath (Join-Path $Work 'data\tmp') -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^(job|pdf|ocr|translate|probe|assistant)-' })
    Write-Check 'no_working_folders_left' ($left.Count -eq 0) ($left.Name -join ', ')
}
if ($script:failures) { exit 1 }
