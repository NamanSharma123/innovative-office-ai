# PDF Studio, Document OCR, Secure Locker (vault) and Translator in the INSTALLED window. Drives an installed Innovative Office AI
# from outside with Windows UI Automation: real window, real Windows file dialogs, no hooks inside the program. The
# outputs are read afterwards by scripts\qa\modules_verify.py with other libraries. Developer tool; never packaged.
#
#   python scripts\qa\modules_fixtures.py <folder>
#   powershell -ExecutionPolicy Bypass -File scripts\qa\installed_modules_check.ps1 -Exe <installed exe> -Work <folder>
param(
    [Parameter(Mandatory)][string]$Exe,
    [Parameter(Mandatory)][string]$Work,
    # Skip the drafting and stop steps: drafting needs the Standard model (about 2.5 GB free); asking needs only Lite.
    [switch]$LiteOnly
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

$inputs = 'one.pdf', 'two.pdf', 'scan.png', 'hindi.png', 'scan3.pdf', 'vault-sample.docx', 'vault-big.txt'
$before = @{}
foreach ($name in $inputs) { $before[$name] = (Get-FileHash (Join-Path $Work $name)).Hash }
$env:IOAI_DATA_DIR = Join-Path $Work 'data'
New-Item -ItemType Directory -Force (Join-Path $Work 'profile\Documents') | Out-Null
$env:USERPROFILE = Join-Path $Work 'profile'
$out = Join-Path $Work 'out'
New-Item -ItemType Directory -Force $out | Out-Null
Get-ChildItem -LiteralPath $out -File | Remove-Item -Force
try {
    Start-App
    Write-Check 'window_opens' $true $script:window.Current.Name

    # ---- PDF Studio: view (thumbnails, zoom, find), merge, read the result in the same window
    Go-Page 'PDF Studio' @('Extract text')
    (Wait-For { Find-Named $script:window 'Extract text' $radio } 'task list').GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
    Invoke-Named 'Choose a PDF file'
    Complete-Dialog (Join-Path $Work 'one.pdf')
    Wait-For { Find-Named $script:window 'Go to page 3' ([System.Windows.Automation.ControlType]::Button) } 'page thumbnails' 90 | Out-Null
    Write-Check 'pdf_thumbnails_shown' $true 'three page buttons'
    Invoke-Named 'Zoom in'
    Start-Sleep -Milliseconds 800
    Invoke-Named 'Zoom in'
    Wait-For { $b = Find-Named $script:window 'Zoom in' ([System.Windows.Automation.ControlType]::Button); if ($b -and -not $b.Current.IsEnabled) { $b } } 'the largest zoom' 60 | Out-Null
    Write-Check 'pdf_zoom_reaches_its_largest_size' $true 'Zoom in is off at 200%'
    Invoke-Named 'Zoom out'
    Invoke-Named 'Zoom out'
    Invoke-Named 'Zoom out'
    Set-Edit 'Find words in this file' 'invoice'
    Invoke-Named 'Find'
    $found = Wait-Text 'Found 3 times' 'search result' 60
    Write-Check 'pdf_search_counts_words' $true $found
    Save-Shot 'modules-pdf-viewer'
    $texts = Join-Path $out 'one.txt'
    Invoke-Named 'Extract text'
    Complete-Dialog $texts
    Wait-For { Test-Path -LiteralPath $texts } 'one.txt' 90 | Out-Null
    Write-Check 'pdf_text_saved' $true

    (Wait-For { Find-Named $script:window 'Merge PDF files' $radio } 'task list').GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
    Start-Sleep -Milliseconds 500
    # Switching to Merge keeps the file chosen for the last task; start this task from an empty list.
    while (Find-Named $script:window 'Remove one.pdf' ([System.Windows.Automation.ControlType]::Button)) { Invoke-Named 'Remove one.pdf'; Start-Sleep -Milliseconds 500 }
    Invoke-Named 'Add a PDF file'; Complete-Dialog (Join-Path $Work 'one.pdf')
    Wait-For { Find-Named $script:window 'Remove one.pdf' ([System.Windows.Automation.ControlType]::Button) } 'first file' | Out-Null
    Invoke-Named 'Add a PDF file'; Complete-Dialog (Join-Path $Work 'two.pdf')
    Wait-For { Find-Named $script:window 'Remove two.pdf' ([System.Windows.Automation.ControlType]::Button) } 'second file' | Out-Null
    $merged = Join-Path $out 'merged.pdf'
    Invoke-Named 'Merge'
    Complete-Dialog $merged
    Wait-For { Test-Path -LiteralPath $merged } 'merged.pdf' 120 | Out-Null
    Invoke-Named 'View the result here'
    Wait-Text 'Result: merged.pdf' 'the result heading' 60 | Out-Null
    Wait-For { Find-Named $script:window 'Go to page 5' ([System.Windows.Automation.ControlType]::Button) } 'result thumbnails' 90 | Out-Null
    Write-Check 'pdf_result_viewed_in_window' $true 'five pages of merged.pdf'
    Save-Shot 'modules-pdf-result'

    # ---- Document OCR: English and Hindi pictures, then chosen pages of a scanned PDF
    Go-Page 'Document OCR' @('Choose a picture')
    Invoke-Named 'Choose a picture'; Complete-Dialog (Join-Path $Work 'scan.png')
    Invoke-Named 'Read text'
    Wait-For { Edit-Named 'Recognised text' } 'recognised text' 120 | Out-Null
    $english = Join-Path $out 'scan.txt'
    Invoke-Named 'Save as text file'; Complete-Dialog $english
    Wait-For { Test-Path -LiteralPath $english } 'scan.txt' | Out-Null
    Invoke-Named 'Choose a picture'; Complete-Dialog (Join-Path $Work 'hindi.png')
    Invoke-Named 'Read text'
    Start-Sleep -Seconds 3
    Wait-For { $t = Get-Edit 'Recognised text'; if ($t -match '\p{IsDevanagari}') { $t } } 'Hindi text' 120 | Out-Null
    $hindi = Join-Path $out 'hindi.docx'
    Invoke-Named 'Save as Word'; Complete-Dialog $hindi
    Wait-For { Test-Path -LiteralPath $hindi } 'hindi.docx' | Out-Null
    Save-Shot 'modules-ocr'
    Invoke-Named 'Choose a scanned PDF'; Complete-Dialog (Join-Path $Work 'scan3.pdf')
    Set-Edit 'Pages to read' '3, 1'
    Invoke-Named 'Read text'
    Start-Sleep -Seconds 3
    Wait-For { $t = Get-Edit 'Recognised text'; if ($t -match 'charlie') { $t } } 'pages 3 and 1' 180 | Out-Null
    $pages = Join-Path $out 'pages.txt'
    Invoke-Named 'Save as text file'; Complete-Dialog $pages
    Wait-For { Test-Path -LiteralPath $pages } 'pages.txt' | Out-Null
    Write-Check 'ocr_outputs_saved' $true

    # ---- Secure Locker vault: create, add, lock, wrong password, unlock, save a copy, close the program, come back
    Go-Page 'Secure Locker' @('Create locker', 'Unlock', 'Add a file')
    Wait-For { Find-Named $script:window 'Create locker' ([System.Windows.Automation.ControlType]::Button) } 'the create form' | Out-Null
    $password = 'Synthetic lock phrase 2026'
    Set-Edit 'Password' $password
    Set-Edit 'Password again' $password
    Invoke-Named 'Create locker'
    Wait-For { Find-Named $script:window 'Add a file' ([System.Windows.Automation.ControlType]::Button) } 'the open locker' | Out-Null
    Invoke-Named 'Add a file'; Complete-Dialog (Join-Path $Work 'vault-sample.docx')
    Wait-For { Find-Named $script:window 'Save a copy of vault-sample.docx' ([System.Windows.Automation.ControlType]::Button) } 'the stored file' | Out-Null
    Invoke-Named 'Add a file'; Complete-Dialog (Join-Path $Work 'vault-big.txt')
    Wait-For { Find-Named $script:window 'Save a copy of vault-big.txt' ([System.Windows.Automation.ControlType]::Button) } 'the second stored file' | Out-Null
    Save-Shot 'modules-locker-open'
    Invoke-Named 'Lock now'
    Wait-For { Find-Named $script:window 'Unlock' ([System.Windows.Automation.ControlType]::Button) } 'the locked locker' | Out-Null
    Write-Check 'locker_locks_and_lists_nothing' (-not (Has-Name 'Save a copy of vault-sample.docx'))
    Set-Edit 'Password' 'not the password at all'
    Invoke-Named 'Unlock'
    Wait-Text '^The password is wrong\.$' 'the wrong password message' 120 | Out-Null
    Write-Check 'locker_wrong_password_refused' (-not (Has-Name 'Add a file'))
    Stop-App
    $vaultDir = Join-Path $Work 'data\locker-vault'
    Write-Check 'locker_files_on_disk' ((Get-ChildItem -LiteralPath $vaultDir -Recurse -File).Count -eq 4) ((Get-ChildItem -LiteralPath $vaultDir -Recurse -File).Name -join ', ')

    Start-App
    Go-Page 'Secure Locker' @('Create locker', 'Unlock', 'Add a file')
    Wait-For { Find-Named $script:window 'Unlock' ([System.Windows.Automation.ControlType]::Button) } 'the locker after a restart' | Out-Null
    Write-Check 'locker_is_locked_after_restart' (-not (Has-Name 'Add a file'))
    Set-Edit 'Password' $password
    Invoke-Named 'Unlock'
    Wait-For { Find-Named $script:window 'Save a copy of vault-sample.docx' ([System.Windows.Automation.ControlType]::Button) } 'the files after unlocking' 120 | Out-Null
    Write-Check 'locker_persists_across_restart' $true
    Invoke-Named 'Save a copy of vault-sample.docx'; Complete-Dialog (Join-Path $out 'vault-sample.docx')
    Wait-For { Test-Path -LiteralPath (Join-Path $out 'vault-sample.docx') } 'the exported copy' 120 | Out-Null
    Invoke-Named 'Save a copy of vault-big.txt'; Complete-Dialog (Join-Path $out 'vault-big.txt')
    Wait-For { Test-Path -LiteralPath (Join-Path $out 'vault-big.txt') } 'the second exported copy' 120 | Out-Null
    Invoke-Named 'Check vault-big.txt'
    Wait-Text 'vault-big.txt is intact\.' 'the check result' 120 | Out-Null
    Write-Check 'locker_check_reports_intact' $true
    Invoke-Named 'Remove vault-big.txt'
    Invoke-Named 'Remove vault-big.txt permanently'
    Wait-For { -not (Has-Name 'Save a copy of vault-big.txt') } 'the removed file to leave the list' | Out-Null
    Write-Check 'locker_remove_needs_confirmation_and_removes' $true
    Save-Shot 'modules-locker-after-restart'

    # ---- Translator (only when the optional add-on is installed beside this program)
    if (Test-Path -LiteralPath (Join-Path (Split-Path $Exe) '_internal\translation-models')) {
        Go-Page 'Translator' @('English text')
        Set-Edit 'English text' 'The office is closed on Sunday.'
        Invoke-Named 'Translate'
        $hi = Wait-For { $v = Get-Edit 'Hindi translation'; if ($v) { $v } } 'the Hindi translation' 180
        Write-Check 'translation_en_hi_shown' ($hi -match '\p{IsDevanagari}') $hi
        Invoke-Named 'Swap languages'
        Invoke-Named 'Translate'
        $en = Wait-For { $v = Get-Edit 'English translation'; if ($v) { $v } } 'the English translation' 180
        Write-Check 'translation_hi_en_shown' ($en -match '[A-Za-z]{3}') $en
        $doc = Join-Path $out 'translation.docx'
        Invoke-Named 'Save as Word'; Complete-Dialog $doc
        Wait-For { Test-Path -LiteralPath $doc } 'translation.docx' | Out-Null
        Save-Shot 'modules-translator'
    } else { Write-Output 'NOT RUN translator: the add-on is not installed beside this program' }

    foreach ($name in $before.Keys) {
        Write-Check "original_unchanged_$name" ((Get-FileHash (Join-Path $Work $name)).Hash -eq $before[$name])
    }
} catch {
    Write-Check 'run_completed' $false $_.Exception.Message
    if ($script:window) { Save-Shot 'modules-failure' }
} finally {
    if ($script:window) { Stop-App }
    $left = @(Get-ChildItem -LiteralPath (Join-Path $Work 'data\tmp') -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^(job|pdf|ocr|translate|probe|assistant)-' })
    Write-Check 'no_working_folders_left' ($left.Count -eq 0) ($left.Name -join ', ')
}
if ($script:failures) { exit 1 }
