<#
 The INSTALLED application with Writer, Sheets and Slides open together as tabs. A person's route, with the real keyboard
 and the real dialogs: type in Writer (not saved), go to Sheets (not saved), go to Slides (not saved), switch around,
 save each, Save all, the close question and Cancel, Close all. The saved files are then read from disk. Synthetic
 content only; nothing is mocked and no security gate is changed.
   -App       the application exe (or a shortcut)     -Out  folder for the saved files    -Evidence  folder for screenshots/metrics
   -Tag       names this run                           -KeepOpen leave the application open at the end
   -Dy        extra pixels the tab bar adds above the editing area (click positions)
 Prints PASS/FAIL lines; writes <Evidence>\multidoc-<Tag>.json. Exit 0 only when every check passed.
#>
param(
    [Parameter(Mandatory)][string]$App, [Parameter(Mandatory)][string]$Out, [Parameter(Mandatory)][string]$Evidence,
    [Parameter(Mandatory)][string]$Tag, [switch]$KeepOpen, [int]$Dy = 40
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'uia_common.ps1')
New-Item -ItemType Directory -Force $Out, $Evidence | Out-Null
$script:failures = 0; $metrics = [ordered]@{}
function Check($name, $ok, $detail = '') { if (-not $ok) { $script:failures++ }; "{0} {1} {2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $name, $detail }
$btn = [System.Windows.Automation.ControlType]::Button; $link = [System.Windows.Automation.ControlType]::Hyperlink
$tabType = [System.Windows.Automation.ControlType]::TabItem
$group = 'Innovative Office AI - engine network isolation'
# Product memory: the application process and everything it started (its own WebView2 processes and the editors), never
# another program's. Working set and private bytes in MB, split by role, plus CPU seconds used so far.
function Get-Tree {
    $app = Get-Process InnovativeOfficeAI -EA SilentlyContinue | Select-Object -First 1
    $all = @(Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, Name, WorkingSetSize, PrivatePageCount, UserModeTime, KernelModeTime)
    $keep = @{}; if ($app) { $keep[[uint32]$app.Id] = $true }
    do { $added = $false; foreach ($q in $all) { if (-not $keep.ContainsKey([uint32]$q.ProcessId) -and $keep.ContainsKey([uint32]$q.ParentProcessId)) { $keep[[uint32]$q.ProcessId] = $true; $added = $true } } } while ($added)
    $mine = @($all | Where-Object { $keep.ContainsKey([uint32]$_.ProcessId) })
    $role = { param($q) if ($q.Name -eq 'soffice.bin' -or $q.Name -eq 'soffice.exe') { 'editor' } elseif ($q.Name -eq 'msedgewebview2.exe') { 'webview' } else { 'app' } }
    $r = [ordered]@{}
    foreach ($g in 'app', 'webview', 'editor') {
        $set = @($mine | Where-Object { (& $role $_) -eq $g })
        $r["${g}_ws_mb"] = [int](($set | Measure-Object WorkingSetSize -Sum).Sum / 1MB)
        $r["${g}_private_mb"] = [int](($set | Measure-Object PrivatePageCount -Sum).Sum / 1MB)
        $r["${g}_procs"] = $set.Count
    }
    $r.total_ws_mb = $r.app_ws_mb + $r.webview_ws_mb + $r.editor_ws_mb
    $r.total_private_mb = $r.app_private_mb + $r.webview_private_mb + $r.editor_private_mb
    $r.cpu_seconds = [math]::Round((($mine | Measure-Object -Property UserModeTime -Sum).Sum + ($mine | Measure-Object -Property KernelModeTime -Sum).Sum) / 1e7, 1)
    $r.free_mb = [int]((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)
    [pscustomobject]$r
}
function Get-AppMB { (Get-Tree).total_ws_mb }
# CPU of the product tree over a quiet interval, as a share of ONE core.
function Get-CpuPercent([int]$Seconds = 6) { $a = (Get-Tree).cpu_seconds; Start-Sleep $Seconds; $b = (Get-Tree).cpu_seconds; [math]::Round(($b - $a) / $Seconds * 100, 1) }
function Get-EditorCount { @(Get-Process soffice.bin -ErrorAction SilentlyContinue).Count }

Check "rules_present_before_launch_$Tag" ((Get-NetFirewallRule -DisplayGroup $group -EA SilentlyContinue | Measure-Object).Count -eq 64) '64 expected'
if (Get-Process InnovativeOfficeAI -EA SilentlyContinue) { throw 'The application is already running: close it first.' }
$clock = [Diagnostics.Stopwatch]::StartNew()
Start-Process -FilePath $App
$process = Wait-Until { Get-Process InnovativeOfficeAI -EA SilentlyContinue | Select-Object -First 1 } 'the application process' 60
$w = Get-AppWindow $process.Id 90
$metrics.window_seconds = [math]::Round($clock.Elapsed.TotalSeconds, 1)
Set-WindowMaximized $w; [UiaWin]::SetForegroundWindow([IntPtr]$w.Current.NativeWindowHandle) | Out-Null
$r = $w.Current.BoundingRectangle
# Another program (this very session's editor, for one) can come in front while the editors start; the test brings the
# application back so that the keyboard it sends goes to it.
function Show-App { [UiaWin]::SetForegroundWindow([IntPtr]$w.Current.NativeWindowHandle) | Out-Null }
function Click-At($x, $y) { [Kbd]::Click([int]($r.X + $x), [int]($r.Y + $y)) }
Start-Sleep 5; $metrics.idle = Get-Tree; $metrics.idle_cpu_percent = Get-CpuPercent

function Get-Tabs { @($w.FindAll($script:tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($script:ae::ControlTypeProperty, $tabType)))) }
function Select-Tab([int]$index) {
    $tab = (Get-Tabs)[$index]
    $pattern = $null
    if ($tab.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pattern)) { $pattern.Select() }
    else { $b = $tab.Current.BoundingRectangle; [Kbd]::Click([int]($b.X + $b.Width / 2), [int]($b.Y + $b.Height / 2)) }
    Start-Sleep 2
}
function Selected-Index { $i = 0; foreach ($t in Get-Tabs) { $p = $null; if ($t.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$p) -and $p.Current.IsSelected) { return $i }; $i++ }; -1 }
function Unsaved-Marks { @($w.FindAll($script:tree::Descendants, (New-Object System.Windows.Automation.PropertyCondition($script:ae::NameProperty, 'Has unsaved changes')))).Count }
# The toolbar belongs to the SHOWN document and is enabled only when that document's editor is ready. So "ready" is a
# button that only this kind has (Sort for Sheets, New slide for Slides, Table for Writer) and that is enabled. Save alone
# is not enough: the document that was shown before keeps it enabled while the new one is still starting, and typing too
# early goes to the page (Tab and Enter press its buttons).
$readyButton = @{ Writer = 'Table 3 ' + [char]0x00D7 + ' 3'; Sheets = 'Sort A' + [char]0x2013 + 'Z'; Slides = 'New slide' }
function Wait-EditorReady($section) {
    $null = Wait-Until { Show-App; $b = Find-Control $w $readyButton[$section] $btn; if ($b -and $b.Current.IsEnabled) { $b } } "$section ready" 240
    Start-Sleep 4
}
# The sidebar link must really have taken us to that kind's own page: the Home page offers all three "New ... document"
# tiles (its old create-first flow opens a Save dialog), the kind's page offers only its own.
function Go-To($section) {
    $other = @{ Writer = 'New Sheets document'; Sheets = 'New Writer document'; Slides = 'New Writer document' }[$section]
    for ($try = 0; $try -lt 6; $try++) {
        Show-App; Invoke-Control $w $section $link; Start-Sleep 3
        $own = Find-Control $w "New $section document" $btn
        if ($own -and -not (Find-Control $w $other $btn)) { return }
        Start-Sleep 2
    }
    throw "could not open the $section page (still on another page)"
}
Add-Type -TypeDefinition @"
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public static class WinDump {
    delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr p, EnumProc cb, IntPtr l);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr l);
    [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr h, uint cmd);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] static extern IntPtr GetParent(IntPtr h);
    struct RECT { public int L, T, R, B; }
    // Editor windows are top-level windows of the editor processes, placed above the application window.
    public static string[] Top(uint[] pids, IntPtr shell) {
        var rows = new List<string>(); int z = 0; var set = new HashSet<uint>(pids);
        EnumWindows((h, l) => { z++; uint pid; GetWindowThreadProcessId(h, out pid);
            if (set.Contains(pid) || h == shell) { var c = new StringBuilder(80); GetClassName(h, c, 80); RECT r; GetWindowRect(h, out r);
                rows.Add(string.Format("z={0}|{1}|{2}|visible={3}|{4},{5},{6}|{7}|pid={8}|{9}", z, h.ToInt64(), c, IsWindowVisible(h), r.L, r.T, r.R - r.L, r.B - r.T, pid, h == shell ? "SHELL" : "editor-process")); }
            return true; }, IntPtr.Zero);
        rows.Add("foreground=" + GetForegroundWindow().ToInt64());
        return rows.ToArray();
    }
    public static string[] Children(IntPtr root) {
        var rows = new List<string>();
        EnumChildWindows(root, (h, l) => {
            var c = new StringBuilder(80); GetClassName(h, c, 80); RECT r; GetWindowRect(h, out r); uint pid; GetWindowThreadProcessId(h, out pid);
            rows.Add(string.Format("{0}|{1}|visible={2}|{3},{4},{5},{6}|pid={7}|parent={8}", h.ToInt64(), c, IsWindowVisible(h), r.L, r.T, r.R - r.L, r.B - r.T, pid, GetParent(h).ToInt64()));
            return true; }, IntPtr.Zero);
        return rows.ToArray();
    }
}
"@
# A healthy editing area has many colours (text, grid lines, page); a blank one is a single flat colour.
function Area-Colours {
    $r = $w.Current.BoundingRectangle
    $b = New-Object System.Drawing.Bitmap([int]$r.Width, [int]$r.Height); $g = [System.Drawing.Graphics]::FromImage($b)
    $g.CopyFromScreen([int]$r.X, [int]$r.Y, 0, 0, $b.Size); $g.Dispose()
    $seen = @{}
    for ($x = 340; $x -lt [math]::Min(1880, $b.Width - 20); $x += 37) { for ($y = 380; $y -lt [math]::Min(920, $b.Height - 80); $y += 23) { $seen[$b.GetPixel($x, $y).ToArgb()] = $true } }
    $b.Dispose(); $seen.Count
}
function Top-Windows {
    $app = Get-Process InnovativeOfficeAI -EA SilentlyContinue | Select-Object -First 1
    $all = @(Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, Name)
    $keep = @{}; if ($app) { $keep[[uint32]$app.Id] = $true }
    do { $added = $false; foreach ($q in $all) { if (-not $keep.ContainsKey([uint32]$q.ProcessId) -and $keep.ContainsKey([uint32]$q.ParentProcessId)) { $keep[[uint32]$q.ProcessId] = $true; $added = $true } } } while ($added)
    $pids = [uint32[]]@($all | Where-Object { $keep.ContainsKey([uint32]$_.ProcessId) -and $_.Name -like 'soffice*' } | ForEach-Object { $_.ProcessId })
    [WinDump]::Top($pids, [IntPtr]$w.Current.NativeWindowHandle)
}
function Check-Not-Blank($section) {
    $n = Area-Colours
    if ($n -gt 3) { return }
    $dump = @(); $dump += "colours_at_ready=$n"
    $dump += Top-Windows
    Save-ScreenShot $w (Join-Path $Evidence "blank-$section-$Tag.png")
    Start-Sleep 10
    $dump += "colours_10s_later=$(Area-Colours)"
    $dump += Top-Windows
    $dump | Set-Content -Encoding UTF8 (Join-Path $Evidence "blank-$section-$Tag.txt")
    throw "the $section editing area is blank ($n colour(s)) 4 s after ready; windows dumped to blank-$section-$Tag.txt"
}
function Open-Another($section, $button) {
    Go-To $section
    $before = (Get-Tabs).Count
    Invoke-Control $w $button $btn 120
    $asked = [Diagnostics.Stopwatch]::StartNew()
    Start-Sleep 2; Wait-EditorReady $section
    $script:tabSeconds = [math]::Round($asked.Elapsed.TotalSeconds, 1)
    Check-Not-Blank $section
}
function Alert-Shown { $null = $null; $null -ne (Find-Control $w 'The request failed.' ([System.Windows.Automation.ControlType]::Text)) }
$hindi = -join [char[]](0x0928,0x092E,0x0938,0x094D,0x0924,0x0947,0x0020,0x0926,0x0941,0x0928,0x093F,0x092F,0x093E)

try {
    # ---- three documents, none saved
    $clockW = [Diagnostics.Stopwatch]::StartNew()
    Go-To 'Writer'
    Invoke-Control $w 'New Writer document' $btn 120
    Start-Sleep 2; Wait-EditorReady 'Writer'; $metrics.writer_ready_seconds = [math]::Round($clockW.Elapsed.TotalSeconds, 1)
    Show-App; Click-At 1080 (659 + $Dy); Start-Sleep 1
    Send-Text "Multi writer $Tag. "; Send-Text $hindi; Send-Chord '{ENTER}'; Send-Text 'Writer stays unsaved while other documents open.'
    Save-ScreenShot $w (Join-Path $Evidence "step-writer-typed-$Tag.png"); Start-Sleep 4; $metrics.one_document = Get-Tree; $metrics.one_document_cpu_percent = Get-CpuPercent 4; $metrics.editors_1 = Get-EditorCount

    $t = [Diagnostics.Stopwatch]::StartNew(); Open-Another 'Sheets' 'New Sheets document'; $metrics.sheets_ready_seconds = [math]::Round($t.Elapsed.TotalSeconds, 1)
    Show-App; Save-ScreenShot $w (Join-Path $Evidence "step-sheets-before-click-$Tag.png"); Check "sheets_tab_present_$Tag" ((Get-Tabs).Count -eq 2) "$((Get-Tabs).Count) tabs before typing"
    Click-At 415 (421 + $Dy); Start-Sleep 1; Send-Chord '^{HOME}'
    Send-Text 'Item'; Send-Chord '{TAB}'; Send-Text 'Amount'; Send-Chord '{ENTER}'; Send-Chord '{HOME}'
    foreach ($row in @(@('Rent', 1200), @('Food', 850), @('Travel', 325.5))) { Send-Text $row[0]; Send-Chord '{TAB}'; Send-Text ([string]$row[1]); Send-Chord '{ENTER}'; Send-Chord '{HOME}' }
    Send-Text 'Total'; Send-Chord '{TAB}'; Send-Text '=SUM(B2:B4)'; Send-Chord '{ENTER}'
    Save-ScreenShot $w (Join-Path $Evidence "step-sheets-typed-$Tag.png"); Start-Sleep 4; $metrics.two_documents = Get-Tree; $metrics.editors_2 = Get-EditorCount

    $t = [Diagnostics.Stopwatch]::StartNew(); Open-Another 'Slides' 'New Slides document'; $metrics.slides_ready_seconds = [math]::Round($t.Elapsed.TotalSeconds, 1); $metrics.slides_tab_seconds = $script:tabSeconds
    Start-Sleep 3; Show-App; Start-Sleep 1
    Click-At 1000 (455 + $Dy); Start-Sleep 2; Send-Text "Multi slides $Tag"; Send-Chord '{ESC}'; Send-Chord '{ESC}'; Start-Sleep 2
    Click-At 1000 (660 + $Dy); Start-Sleep 2; Send-Text 'Slides stay unsaved too'; Send-Chord '{ESC}'; Send-Chord '{ESC}'; Start-Sleep 2
    Save-ScreenShot $w (Join-Path $Evidence "step-slides-typed-$Tag.png"); Start-Sleep 4; $metrics.three_documents = Get-Tree; $metrics.three_documents_cpu_percent = Get-CpuPercent 4; $metrics.editors_3 = Get-EditorCount

    $tabs = Get-Tabs
    Check "three_tabs_$Tag" ($tabs.Count -eq 3) "$($tabs.Count) tabs"
    Check "three_separate_editors_$Tag" ($metrics.editors_3 -ge 3) "$($metrics.editors_3) editor processes"
    Check "no_failed_request_banner_$Tag" (-not (Alert-Shown))
    Save-ScreenShot $w (Join-Path $Evidence "multidoc-three-tabs-$Tag.png")
    # Documents out of view give their physical memory back after a while (nothing is closed or saved): measure it.
    Start-Sleep 45; $metrics.three_documents_after_idle = Get-Tree
    # Working set well below the committed (private) bytes means the idle documents' pages were given back; without it the two are close.
    $ws = $metrics.three_documents_after_idle.editor_ws_mb; $priv = $metrics.three_documents_after_idle.editor_private_mb
    Check "hidden_documents_gave_memory_back_$Tag" ($ws -lt $priv * 0.85) "three editors: $ws MB in memory of $priv MB committed (app tree $($metrics.three_documents_after_idle.total_ws_mb) MB)"

    # ---- switch around: nothing is saved, nothing closes
    $switch = @()
    foreach ($i in 0, 2, 1, 0, 1, 2, 0) {
        $t = [Diagnostics.Stopwatch]::StartNew(); Select-Tab $i
        $switch += [math]::Round($t.Elapsed.TotalSeconds - 2, 2)   # minus the fixed 2 s wait inside Select-Tab
        Check "switch_to_$($i)_$Tag" ((Selected-Index) -eq $i) "selected $(Selected-Index)"
    }
    $metrics.switch_seconds_each = $switch
    Check "switching_closed_nothing_$Tag" ((Get-Tabs).Count -eq 3 -and (Get-EditorCount) -ge 3)
    Select-Tab 0; Save-ScreenShot $w (Join-Path $Evidence "multidoc-writer-shown-$Tag.png")
    Select-Tab 1; Save-ScreenShot $w (Join-Path $Evidence "multidoc-sheets-shown-$Tag.png")
    Select-Tab 2; Save-ScreenShot $w (Join-Path $Evidence "multidoc-slides-shown-$Tag.png")

    # ---- save each document on its own: Writer by itself, then Sheets and Slides with Save all
    Select-Tab 0
    Invoke-Control $w 'Save as'; Complete-FileDialog $w (Join-Path $Out "multi-writer-$Tag.docx")
    $null = Wait-Until { Test-Path (Join-Path $Out "multi-writer-$Tag.docx") } 'writer file' 60; Start-Sleep 4
    Invoke-Control $w 'Save all'
    Complete-FileDialog $w (Join-Path $Out "multi-sheets-$Tag.xlsx")
    $null = Wait-Until { Test-Path (Join-Path $Out "multi-sheets-$Tag.xlsx") } 'sheets file' 60; Start-Sleep 4
    Complete-FileDialog $w (Join-Path $Out "multi-slides-$Tag.pptx")
    $null = Wait-Until { Test-Path (Join-Path $Out "multi-slides-$Tag.pptx") } 'slides file' 60; Start-Sleep 5
    Save-ScreenShot $w (Join-Path $Evidence "multidoc-all-saved-$Tag.png")

    # ---- the close question, Cancel, then discard of one document only
    Select-Tab 0; Click-At 1080 (659 + $Dy); Start-Sleep 1; Send-Chord '^{END}'; Send-Text ' EXTRA'; Start-Sleep 3
    Invoke-Control $w "Close multi-writer-$Tag.docx"; Start-Sleep 2
    $dialog = Find-Control $w 'Keep editing' $btn
    Check "close_asks_first_$Tag" ($null -ne $dialog -and (Get-Tabs).Count -eq 3)
    Invoke-Control $w 'Keep editing'; Start-Sleep 2
    Check "cancel_keeps_everything_$Tag" ((Get-Tabs).Count -eq 3 -and (Get-EditorCount) -ge 3)
    Invoke-Control $w "Close multi-writer-$Tag.docx"; Start-Sleep 2
    Invoke-Control $w 'Close without saving'; Start-Sleep 5
    Check "discard_closed_only_writer_$Tag" ((Get-Tabs).Count -eq 2 -and (Get-EditorCount) -eq 2) "$((Get-Tabs).Count) tabs, $(Get-EditorCount) editors"
    $metrics.after_close = Get-Tree
    Invoke-Control $w 'Close all'; Start-Sleep 8
    Check "close_all_closed_clean_documents_$Tag" ((Get-EditorCount) -eq 0) "$(Get-EditorCount) editors left"
} catch {
    Check "multidoc_$Tag" $false $_.Exception.Message
    try { Save-ScreenShot $w (Join-Path $Evidence "multidoc-failure-$Tag.png") } catch { }
}

# ---- The saved files, read from disk (not through the application)
$py = (Join-Path (Split-Path $PSScriptRoot -Parent | Split-Path -Parent) '.venv\Scripts\python.exe')
$checker = @'
import re, sys, zipfile, os
out, tag = sys.argv[1], sys.argv[2]
def p(name, ok, detail=""): print(("PASS " if ok else "FAIL ") + name + " " + detail)
hindi = "".join(chr(c) for c in (0x928, 0x92e, 0x938, 0x94d, 0x924, 0x947, 0x20, 0x926, 0x941, 0x928, 0x93f, 0x92f, 0x93e))
try:
    x = zipfile.ZipFile(os.path.join(out, f"multi-writer-{tag}.docx")).read("word/document.xml").decode()
    t = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", x))
    p(f"docx_kept_its_text_{tag}", f"Multi writer {tag}." in t and hindi in t and "Writer stays unsaved while other documents open." in t and "EXTRA" not in t, "English + Hindi, discarded edit absent")
except Exception as e: p(f"docx_kept_its_text_{tag}", False, str(e))
try:
    z = zipfile.ZipFile(os.path.join(out, f"multi-sheets-{tag}.xlsx")); sh = z.read("xl/worksheets/sheet1.xml").decode()
    f = re.findall(r"<f[^>]*>([^<]*)</f>", sh); v = re.findall(r"<f[^>]*>[^<]*</f><v>([^<]*)</v>", sh)
    p(f"xlsx_kept_its_formula_{tag}", f == ["SUM(B2:B4)"] and abs(float(v[0]) - 2375.5) < 1e-9, f"{f} -> {v}")
except Exception as e: p(f"xlsx_kept_its_formula_{tag}", False, str(e))
try:
    z = zipfile.ZipFile(os.path.join(out, f"multi-slides-{tag}.pptx")); s = sorted(n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
    texts = [re.findall(r"<a:t>([^<]*)</a:t>", z.read(n).decode()) for n in s]
    flat = " ".join(" ".join(x) for x in texts)
    p(f"pptx_kept_its_text_{tag}", f"Multi slides {tag}" in flat and "Slides stay unsaved too" in flat, f"{len(s)} slide(s)")
except Exception as e: p(f"pptx_kept_its_text_{tag}", False, str(e))
'@
$checkFile = Join-Path $Evidence "check-multidoc-$Tag.py"; Set-Content $checkFile $checker -Encoding UTF8
$env:PYTHONIOENCODING = 'utf-8'
$lines = & $py -I $checkFile $Out $Tag
$lines; $script:failures += @($lines | Where-Object { $_ -like 'FAIL*' }).Count

if (-not $KeepOpen) {
    $null = $process.CloseMainWindow(); $gone = $process.WaitForExit(30000)
    Start-Sleep 3
    Check "clean_shutdown_$Tag" ($gone -and -not (Get-Process InnovativeOfficeAI, soffice.bin, soffice -EA SilentlyContinue)) 'no application or editor process left'
    Check "rules_present_after_close_$Tag" ((Get-NetFirewallRule -DisplayGroup $group -EA SilentlyContinue | Measure-Object).Count -eq 64)
}
$metrics.failures = $script:failures
$metrics | ConvertTo-Json -Depth 5 | Set-Content (Join-Path $Evidence "multidoc-$Tag.json")
exit ([int]($script:failures -gt 0))
