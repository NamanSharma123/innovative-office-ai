# Drives an INSTALLED Innovative Office AI from outside with Windows UI Automation: real window, real Windows file
# dialogs, no hooks inside the program. Developer tool; never packaged.
#
#   powershell -ExecutionPolicy Bypass -File scripts\qa\installed_app_check.ps1 -Exe <installed exe> -Work <folder>
#
# <folder> must hold one.pdf, two.pdf and scan.png (made by the caller) and receives data\ and the outputs.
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

$before = @{}
foreach ($name in 'one.pdf', 'two.pdf', 'scan.png') { $before[$name] = (Get-FileHash (Join-Path $Work $name)).Hash }
$env:IOAI_DATA_DIR = Join-Path $Work 'data'
# The dialogs start in the profile's Documents folder. Point that inside the work folder, so that nothing this script
# does can write into the real user's files.
New-Item -ItemType Directory -Force (Join-Path $Work 'profile\Documents') | Out-Null
$env:USERPROFILE = Join-Path $Work 'profile'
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
    Invoke-Named 'PDF Studio' ([System.Windows.Automation.ControlType]::Hyperlink)

    # PDF: merge two files chosen in the real dialog, saved through the real dialog.
    Invoke-Named 'Add a PDF file'
    Complete-Dialog (Join-Path $Work 'one.pdf')
    Wait-For { Find-Named $script:window 'Remove one.pdf' ([System.Windows.Automation.ControlType]::Button) } 'first file' | Out-Null
    Invoke-Named 'Add a PDF file'
    Complete-Dialog (Join-Path $Work 'two.pdf')
    Wait-For { Find-Named $script:window 'Remove two.pdf' ([System.Windows.Automation.ControlType]::Button) } 'second file' | Out-Null
    $merged = Join-Path $Work 'merged.pdf'
    Invoke-Named 'Merge'
    Complete-Dialog $merged
    Wait-For { Test-Path -LiteralPath $merged } 'merged.pdf' 120 | Out-Null
    Write-Check 'pdf_merge_saved' $true "$((Get-Item $merged).Length) bytes"
    Start-Sleep -Seconds 2
    Save-Shot 'installed-pdf'

    # Recognition: picture chosen in the real dialog, text saved through the real dialog.
    Invoke-Named 'Document OCR' ([System.Windows.Automation.ControlType]::Hyperlink)
    Invoke-Named 'Choose a picture'
    Complete-Dialog (Join-Path $Work 'scan.png')
    Invoke-Named 'Read text'
    $text = Join-Path $Work 'scan.txt'
    Invoke-Named 'Save as text file'
    Complete-Dialog $text
    Wait-For { Test-Path -LiteralPath $text } 'scan.txt' | Out-Null
    $read = Get-Content -LiteralPath $text -Raw -Encoding UTF8
    Write-Check 'ocr_text_saved' ($read -match 'Installed check 4821') $read.Trim()
    Save-Shot 'installed-ocr'

    # Translation: only when the optional add-on is installed beside this program.
    if (Test-Path -LiteralPath (Join-Path (Split-Path $Exe) '_internal\translation-models')) {
        $edit = [System.Windows.Automation.ControlType]::Edit
        $value = [System.Windows.Automation.ValuePattern]::Pattern
        Invoke-Named 'Translator' ([System.Windows.Automation.ControlType]::Hyperlink)
        $source = Wait-For { Find-Named $script:window 'English text' $edit } 'the English box'
        $source.GetCurrentPattern($value).SetValue('The office is closed on Sunday.')
        Invoke-Named 'Translate'
        $hindi = Wait-For {
            $box = Find-Named $script:window 'Hindi translation' $edit
            if ($box) { $found = $box.GetCurrentPattern($value).Current.Value; if ($found) { $found } }
        } 'the Hindi translation' 120
        Write-Check 'translation_shown' ($hindi -match '\p{IsDevanagari}') $hindi
        Save-Shot 'installed-translator'
    } else {
        Write-Output 'NOT RUN translation: the add-on is not installed'
    }

    # Writing assistant: only when the optional add-on is installed beside this program.
    if (Test-Path -LiteralPath (Join-Path (Split-Path $Exe) '_internal\assistant-models')) {
        $edit = [System.Windows.Automation.ControlType]::Edit
        $button = [System.Windows.Automation.ControlType]::Button
        $value = [System.Windows.Automation.ValuePattern]::Pattern
        Invoke-Named 'AI Assistant' ([System.Windows.Automation.ControlType]::Hyperlink)
        if (-not $LiteOnly) {
        $box = Wait-For { Find-Named $script:window 'What should be written, for whom, and with which details?' $edit } 'the request box' 180
        $box.GetCurrentPattern($value).SetValue('A notice to all staff: the office is closed on 26 January 2027 for Republic Day.')
        $started = Get-Date
        Invoke-Named 'Send'
        Wait-For { Find-Named $script:window 'Save as Word' $button } 'the finished answer' 300 | Out-Null
        $seconds = [int]((Get-Date) - $started).TotalSeconds
        Save-Shot 'installed-assistant-draft'
        $answer = Join-Path $Work 'answer.docx'
        Invoke-Named 'Save as Word'
        Complete-Dialog $answer
        Wait-For { Test-Path -LiteralPath $answer } 'answer.docx' | Out-Null
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [IO.Compression.ZipFile]::OpenRead($answer)
        $reader = New-Object IO.StreamReader($zip.GetEntry('word/document.xml').Open(), [Text.Encoding]::UTF8)
        $words = ($reader.ReadToEnd() -replace '<[^>]+>', ' ') -replace '\s+', ' '
        $reader.Dispose(); $zip.Dispose()
        Write-Check 'assistant_draft_saved' ($words -match '26 January') "$seconds s: $words"

        } else { Write-Output 'NOT RUN assistant_draft_saved: -LiteOnly (Standard model does not fit in the memory available)' }

        # A question about a document chosen in the real dialog.
        $note = Join-Path $Work 'order.txt'
        Set-Content -LiteralPath $note -Encoding UTF8 -Value 'Office order. Each section must submit its stock register to the Store Officer by 28 December 2026.'
        $noteHash = (Get-FileHash -LiteralPath $note).Hash
        Invoke-Named 'New conversation'
        $radio = Wait-For { Find-Named $script:window 'Ask a document' ([System.Windows.Automation.ControlType]::RadioButton) } 'the task choice'
        $radio.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
        Invoke-Named 'Attach a document'
        Complete-Dialog $note
        Wait-For { Find-Named $script:window 'Remove the attached document' $button } 'the attached document' 120 | Out-Null
        # With a document attached, the box's accessible name also carries the attachment line; match on the prompt.
        $box = Wait-For {
            foreach ($e in $script:window.FindAll($tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($ae::ControlTypeProperty, $edit)))) {
                if ($e.Current.Name -like '*Your question about the attached document*') { return $e }
            }
        } 'the question box'
        $box.GetCurrentPattern($value).SetValue('By what date must each section submit its stock register?')
        Invoke-Named 'Send'
        $reply = Wait-For {
            foreach ($e in $script:window.FindAll($tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition(
                    $ae::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)))) {
                if ($e.Current.Name -match '28 December' -and $e.Current.Name -notmatch 'Office order' -and
                    (Find-Named $script:window 'Save as Word' $button)) { return $e.Current.Name }
            }
        } 'the answer about the document' 300
        Write-Check 'assistant_answers_from_document' $true $reply
        Write-Check 'assistant_document_unchanged' ((Get-FileHash -LiteralPath $note).Hash -eq $noteHash)
        Save-Shot 'installed-assistant-ask'

        if (-not $LiteOnly) {
        # Stop a long answer part way, and check that the model program ends.
        Invoke-Named 'New conversation'
        $radio = Wait-For { Find-Named $script:window 'Draft' ([System.Windows.Automation.ControlType]::RadioButton) } 'the task choice'
        $radio.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
        $box = Wait-For { Find-Named $script:window 'What should be written, for whom, and with which details?' $edit } 'the request box'
        $box.GetCurrentPattern($value).SetValue('A long and detailed report on keeping office files in order.')
        Invoke-Named 'Send'
        Wait-For { Get-Process -Name llama-completion -ErrorAction SilentlyContinue } 'the model program' 120 | Out-Null
        Start-Sleep -Seconds 12
        Invoke-Named 'Stop'
        Start-Sleep -Seconds 3
        Write-Check 'assistant_stop_ends_the_model' (-not (Get-Process -Name llama-completion -ErrorAction SilentlyContinue))
        Wait-For { Find-Named $script:window 'Send' $button } 'the send button' | Out-Null
        Save-Shot 'installed-assistant-stopped'
        } else { Write-Output 'NOT RUN assistant_stop_ends_the_model: -LiteOnly' }
    } else {
        Write-Output 'NOT RUN assistant: the add-on is not installed'
    }

    # Editor: the packaged program uses only the product's own copy of LibreOffice and reads the real firewall state.
    # Nothing is clicked, so nothing is elevated.
    Invoke-Named 'Writer' ([System.Windows.Automation.ControlType]::Hyperlink)
    $files = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion').ProgramFilesDir
    if (Test-Path -LiteralPath (Join-Path $files 'Innovative Office AI\LibreOffice\program\soffice.exe')) {
        $state = Wait-For {
            foreach ($name in 'Set up protection', 'Repair protection', 'Remove protection') {
                if (Find-Named $script:window $name ([System.Windows.Automation.ControlType]::Button)) { return $name }
            }
        } 'the editor protection panel' 120
        Write-Check 'protection_panel_shown' $true "offers '$state'"
    } else {
        Wait-For { Find-Named $script:window 'Needs the editor component, which is not installed.' ([System.Windows.Automation.ControlType]::Text) } 'the missing editor message' 120 | Out-Null
        Write-Check 'missing_editor_component_reported' $true
        Write-Output 'NOT RUN protection_panel_shown: the editor component is not installed on this computer'
    }
    Save-Shot 'installed-writer'

    foreach ($name in $before.Keys) {
        Write-Check "original_unchanged_$name" ((Get-FileHash (Join-Path $Work $name)).Hash -eq $before[$name])
    }
} catch {
    Write-Check 'run_completed' $false $_.Exception.Message
    if ($script:window) { Save-Shot 'installed-failure' }
} finally {
    if ($script:window) {
        $script:window.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
    }
    if (-not $process.WaitForExit(30000)) { $process.Kill(); Write-Check 'closed_cleanly' $false 'had to be ended' }
    else { Write-Check 'closed_cleanly' $true }
    $left = @(Get-ChildItem -LiteralPath (Join-Path $Work 'data\tmp') -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^(job|pdf|ocr|translate|probe|assistant)-' })
    Write-Check 'no_working_folders_left' ($left.Count -eq 0) ($left.Name -join ', ')
}
if ($script:failures) { exit 1 }
