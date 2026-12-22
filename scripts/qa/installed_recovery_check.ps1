<#
 Autosave and crash recovery in the INSTALLED application, with the real keyboard, real dialogs and a real forced end.
 Route: autosave every minute -> type in Writer and in Sheets (nothing saved) -> wait until both have a recovery copy on
 disk -> end the application's own process tree by force (a simulated crash; no other process is touched) -> start it
 again -> Home reports unsaved work -> Recovery lists both -> Recover the Writer one: a tab "Recovered ..." opens with
 the text, unsaved -> Save it under a name and read the file from disk -> Remove the Sheets copy after the question.
 Synthetic content only. The product's own settings file is changed (autosave every 1 minute) and put back at the end.
   -App  the installed exe   -Out  folder for the saved file   -Evidence  folder for screenshots and metrics   -Tag  run name
#>
param(
    [Parameter(Mandatory)][string]$App, [Parameter(Mandatory)][string]$Out, [Parameter(Mandatory)][string]$Evidence,
    [Parameter(Mandatory)][string]$Tag, [int]$Dy = 40
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'uia_common.ps1')
$Out = Join-Path $Out $Tag   # one folder per run, so a run is judged by its own files only
New-Item -ItemType Directory -Force $Out, $Evidence | Out-Null
$script:failures = 0; $metrics = [ordered]@{}
function Check($name, $ok, $detail = '') { if (-not $ok) { $script:failures++ }; "{0} {1} {2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $name, $detail }
$btn = [System.Windows.Automation.ControlType]::Button; $link = [System.Windows.Automation.ControlType]::Hyperlink
$text = [System.Windows.Automation.ControlType]::Text
$dataDir = Join-Path $env:LOCALAPPDATA 'InnovativeOfficeAI'
$settingsFile = Join-Path $dataDir 'settings.json'
$store = Join-Path $dataDir 'editor-profiles-autosave'
$hindi = -join [char[]](0x0928,0x092E,0x0938,0x094D,0x0924,0x0947,0x0020,0x0926,0x0941,0x0928,0x093F,0x092F,0x093E)

Add-Type -Namespace Diag -Name Win -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool IsWindowVisible(System.IntPtr h);
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern System.IntPtr GetParent(System.IntPtr h);
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool GetWindowRect(System.IntPtr h, out RECT r);
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern int GetWindowThreadProcessId(System.IntPtr h, out int pid);
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, System.IntPtr p);
public delegate bool EnumProc(System.IntPtr h, System.IntPtr p);
[System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
'@
# Where the editors' windows are and whether they are shown: what a blank editing area needs to be explained.
function Get-EditorWindows {
    $ids = @(Get-Process soffice.bin -EA SilentlyContinue | ForEach-Object { $_.Id })
    $found = New-Object System.Collections.ArrayList
    $cb = [Diag.Win+EnumProc]{ param($h, $p)
        $pid2 = 0; [void][Diag.Win]::GetWindowThreadProcessId($h, [ref]$pid2)
        if ($ids -contains $pid2) { $r = New-Object Diag.Win+RECT; [void][Diag.Win]::GetWindowRect($h, [ref]$r)
            [void]$found.Add(("pid {0} hwnd {1} visible {2} parent {3} rect {4},{5} {6}x{7}" -f $pid2, $h, [Diag.Win]::IsWindowVisible($h), [Diag.Win]::GetParent($h), $r.L, $r.T, ($r.R - $r.L), ($r.B - $r.T))) }
        return $true }
    [void][Diag.Win]::EnumWindows($cb, [IntPtr]::Zero)
    $found
}
# Visible top-level windows from the front to the back, so that "the editor is there but something is in front of it"
# can be told apart from "the editor is not painting".
Add-Type -Namespace Diag -Name Zo -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern int GetWindowTextW(System.IntPtr h, System.Text.StringBuilder s, int n);
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern int GetClassNameW(System.IntPtr h, System.Text.StringBuilder s, int n);
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern System.IntPtr GetWindow(System.IntPtr h, int c);
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern System.IntPtr GetDesktopWindow();
'@
function Get-ZOrder {
    $lines = New-Object System.Collections.ArrayList
    $h = [Diag.Zo]::GetWindow([Diag.Zo]::GetDesktopWindow(), 5)   # GW_CHILD: the front-most top-level window
    $guard = 0
    while ($h -ne [IntPtr]::Zero -and $guard++ -lt 400 -and $lines.Count -lt 14) {
        if ([Diag.Win]::IsWindowVisible($h)) {
            $r = New-Object Diag.Win+RECT; [void][Diag.Win]::GetWindowRect($h, [ref]$r)
            if (($r.R - $r.L) -ge 50 -and ($r.B - $r.T) -ge 50) {
                $t = New-Object System.Text.StringBuilder 80; $c = New-Object System.Text.StringBuilder 60
                [void][Diag.Zo]::GetWindowTextW($h, $t, 80); [void][Diag.Zo]::GetClassNameW($h, $c, 60)
                $pid2 = 0; [void][Diag.Win]::GetWindowThreadProcessId($h, [ref]$pid2)
                [void]$lines.Add(("hwnd {0} pid {1} owner {2} class {3} title '{4}' rect {5},{6} {7}x{8}" -f $h, $pid2, [Diag.Zo]::GetWindow($h, 4), $c, $t, $r.L, $r.T, ($r.R - $r.L), ($r.B - $r.T)))
            }
        }
        $h = [Diag.Zo]::GetWindow($h, 2)                       # GW_HWNDNEXT: the next one back
    }
    $lines
}
function Get-Snapshots { @(Get-ChildItem $store -Recurse -Filter meta.json -EA SilentlyContinue) }
function Start-App {
    Start-Process -FilePath $App
    $p = Wait-Until { Get-Process InnovativeOfficeAI -EA SilentlyContinue | Select-Object -First 1 } 'the application process' 60
    $script:w = Get-AppWindow $p.Id 90
    Set-WindowMaximized $script:w; [UiaWin]::SetForegroundWindow([IntPtr]$script:w.Current.NativeWindowHandle) | Out-Null
    $script:r = $script:w.Current.BoundingRectangle
    $script:proc = $p
}
function Show-App { [UiaWin]::SetForegroundWindow([IntPtr]$script:w.Current.NativeWindowHandle) | Out-Null }
function Click-At($x, $y) { [Kbd]::Click([int]($script:r.X + $x), [int]($script:r.Y + $y)) }
# The sidebar link must really have taken us to that kind's own page: Home offers all three "New ... document" tiles
# (its create-first flow opens a Save dialog), the kind's page offers only its own.
function Go-To($section) {
    $other = @{ Writer = 'New Sheets document'; Sheets = 'New Writer document'; Slides = 'New Writer document' }[$section]
    for ($try = 0; $try -lt 6; $try++) {
        Show-App; Invoke-Control $script:w $section $link; Start-Sleep 3
        $own = Find-Control $script:w "New $section document" $btn
        if ($own -and -not (Find-Control $script:w $other $btn)) { return }
        Start-Sleep 2
    }
    throw "could not open the $section page (still on another page)"
}
# The kind's own toolbar button, so that the editor of THIS document is ready, not an older one that is still shown.
$readyButton = @{ Writer = 'Table 3 ' + [char]0x00D7 + ' 3'; Sheets = 'Sort A' + [char]0x2013 + 'Z'; Slides = 'New slide' }
function Wait-EditorReady($section) {
    $null = Wait-Until { Show-App; $b = Find-Control $script:w $readyButton[$section] $btn; if ($b -and $b.Current.IsEnabled) { $b } } "$section ready" 240
    Start-Sleep 4
}
function Type-Until-Dirty([scriptblock]$Type, [int]$Snapshots) {
    # Typing goes to whatever has the keyboard. A document that really changed gets its first recovery copy within
    # seconds, so the copy is the evidence that the typing arrived; if none appears the typing is repeated.
    for ($try = 0; $try -lt 3; $try++) {
        & $Type
        $deadline = (Get-Date).AddSeconds(25)
        while ((Get-Date) -lt $deadline) { if ((Get-Snapshots).Count -ge $Snapshots) { return }; Start-Sleep 1 }
    }
    throw "no recovery copy appeared after typing ($((Get-Snapshots).Count) snapshots, wanted $Snapshots)"
}
function Page-Has($name) { $null -ne (Find-Control $script:w $name $text) }
function Page-Text { ($script:w.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition) | ForEach-Object { $_.Current.Name } | Where-Object { $_ }) -join ' | ' }

if (Get-Process InnovativeOfficeAI -EA SilentlyContinue) { throw 'The application is already running: close it first.' }
$original = if (Test-Path $settingsFile) { Get-Content $settingsFile -Raw } else { $null }
$existingBefore = (Get-Snapshots).Count
$metrics.recovery_items_before = $existingBefore
try {
    $settings = if ($original) { $original | ConvertFrom-Json } else { [pscustomobject]@{} }
    $settings | Add-Member -NotePropertyName autosave_minutes -NotePropertyValue 1 -Force
    if (-not $settings.theme) { $settings | Add-Member -NotePropertyName theme -NotePropertyValue 'system' -Force }
    if (-not $settings.retention_hours) { $settings | Add-Member -NotePropertyName retention_hours -NotePropertyValue 24 -Force }
    if (-not $settings.low_disk_gb) { $settings | Add-Member -NotePropertyName low_disk_gb -NotePropertyValue 2 -Force }
    $settings | ConvertTo-Json | Set-Content $settingsFile -Encoding utf8

    # ---- session 1: two documents with unsaved work
    Start-App
    Go-To 'Writer'; Invoke-Control $script:w 'New Writer document' $btn 120; Start-Sleep 2; Wait-EditorReady 'Writer'
    Type-Until-Dirty { Show-App; Click-At 1080 (659 + $Dy); Start-Sleep 1; Send-Chord '^{HOME}'
        Send-Text "Recovery writer $Tag. "; Send-Text $hindi; Send-Chord '{ENTER}'; Send-Text 'This text was never saved.' } ($existingBefore + 1)
    Go-To 'Sheets'; Invoke-Control $script:w 'New Sheets document' $btn 120; Start-Sleep 2; Wait-EditorReady 'Sheets'
    Type-Until-Dirty { Show-App; Click-At 415 (421 + $Dy); Start-Sleep 1; Send-Chord '^{HOME}'
        Send-Text 'Item'; Send-Chord '{TAB}'; Send-Text 'Amount'; Send-Chord '{ENTER}'; Send-Chord '{HOME}'
        Send-Text 'Rent'; Send-Chord '{TAB}'; Send-Text '1200'; Send-Chord '{ENTER}'; Send-Chord '{HOME}'
        Send-Text 'Total'; Send-Chord '{TAB}'; Send-Text '=SUM(B2:B2)'; Send-Chord '{ENTER}' } ($existingBefore + 2)
    Save-ScreenShot $script:w (Join-Path $Evidence "recovery-typed-$Tag.png")
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $typedAt = (Get-Date).ToUniversalTime().AddSeconds(-1)
    $null = Wait-Until { (Get-Snapshots).Count -ge ($existingBefore + 2) } 'recovery copies of both documents' 200
    # A crash loses at most the work since the last copy; the test crashes only once every copy is newer than the typing.
    $null = Wait-Until {
        @(Get-Snapshots | Where-Object { [datetime]::Parse((Get-Content $_.FullName -Raw | ConvertFrom-Json).saved_at).ToUniversalTime() -lt $typedAt }).Count -eq 0
    } 'a recovery copy newer than the typing, for both documents' 150
    $metrics.seconds_until_both_snapshots = [math]::Round($clock.Elapsed.TotalSeconds, 1)
    Check "both_documents_have_a_recovery_copy_$Tag" ((Get-Snapshots).Count -ge ($existingBefore + 2)) "$((Get-Snapshots).Count) snapshots after $($metrics.seconds_until_both_snapshots) s"
    Check "no_user_file_written_$Tag" (-not (Get-ChildItem $Out -EA SilentlyContinue)) 'nothing was saved by autosave'
    Save-ScreenShot $script:w (Join-Path $Evidence "recovery-before-crash-$Tag.png")

    # ---- the crash: only this application's own process tree is ended, by force
    $mainId = $script:proc.Id
    & taskkill.exe /PID $mainId /T /F | Out-Null
    Start-Sleep 5
    Check "application_really_ended_$Tag" (-not (Get-Process -Id $mainId -EA SilentlyContinue)) "pid $mainId"
    Check "snapshots_survive_the_crash_$Tag" ((Get-Snapshots).Count -ge ($existingBefore + 2))

    # ---- session 2: the person comes back
    Start-App
    Start-Sleep 6
    $homeText = Page-Text
    Check "home_reports_unsaved_work_$Tag" ($homeText -match 'had unsaved work when the application last ended') ''
    Save-ScreenShot $script:w (Join-Path $Evidence "recovery-home-$Tag.png")
    Invoke-Control $script:w 'Recovery' $link; Start-Sleep 4
    $recText = Page-Text
    Check "recovery_lists_both_documents_$Tag" (($recText -match 'Writer . kept') -and ($recText -match 'Sheets . kept')) ''
    Save-ScreenShot $script:w (Join-Path $Evidence "recovery-list-$Tag.png")
    Check "recover_links_name_the_kind_$Tag" ($null -ne (Find-Control $script:w 'Recover Untitled (Writer)' $link) -and $null -ne (Find-Control $script:w 'Recover Untitled (Sheets)' $link)) ''
    $writerLink = Find-Control $script:w 'Recover Untitled (Writer)' $link
    $clock = [Diagnostics.Stopwatch]::StartNew()
    Invoke-Control $script:w 'Recover Untitled (Writer)' $link; Start-Sleep 3
    Wait-EditorReady 'Writer'; $metrics.recover_ready_seconds = [math]::Round($clock.Elapsed.TotalSeconds, 1)
    Start-Sleep 4
    $tabText = Page-Text
    Check "recovered_tab_is_titled_recovered_$Tag" ($tabText -match 'Recovered ') ''
    Save-ScreenShot $script:w (Join-Path $Evidence "recovery-recovered-tab-$Tag.png")

    # Saving asks for a name (it is untitled): a file is written only where the person says
    Invoke-Control $script:w 'Save'; Complete-FileDialog $script:w (Join-Path $Out "recovered-writer-$Tag.docx")
    $null = Wait-Until { Test-Path (Join-Path $Out "recovered-writer-$Tag.docx") } 'the recovered file' 60; Start-Sleep 5
    Save-ScreenShot $script:w (Join-Path $Evidence "recovery-saved-$Tag.png")
    $metrics.snapshots_after_save = (Get-Snapshots).Count
    Check "saved_document_no_longer_listed_as_unsaved_$Tag" ((Get-Snapshots).Count -le ($existingBefore + 1)) "$((Get-Snapshots).Count) snapshots left (the Sheets copy only)"
    Invoke-Control $script:w 'Recovery' $link; Start-Sleep 4
    $left = Page-Text
    Check "only_sheets_copy_still_listed_$Tag" (($left -match 'Sheets . kept') -and -not ($left -match 'Writer . kept')) ''
    Invoke-Control $script:w 'Remove recovery copy of Untitled (Sheets)' $btn; Start-Sleep 2
    Check "remove_asks_first_$Tag" ($null -ne (Find-Control $script:w 'Keep' $btn) -and (Get-Snapshots).Count -ge ($existingBefore + 1))
    Invoke-Control $script:w 'Remove' $btn; Start-Sleep 4
    Check "removed_copy_is_gone_$Tag" ((Get-Snapshots).Count -eq $existingBefore) "$((Get-Snapshots).Count) snapshots"
    Save-ScreenShot $script:w (Join-Path $Evidence "recovery-after-remove-$Tag.png")
} catch {
    Check "recovery_$Tag" $false $_.Exception.Message
    try { (Get-EditorWindows) + '--- z-order, front first ---' + (Get-ZOrder) | Set-Content (Join-Path $Evidence "editor-windows-at-failure-$Tag.txt") } catch { }
    try { Save-ScreenShot $script:w (Join-Path $Evidence "recovery-failure-$Tag.png") } catch { }
}

# ---- the file the person saved, read from disk (not through the application)
$py = (Join-Path (Split-Path $PSScriptRoot -Parent | Split-Path -Parent) '.venv\Scripts\python.exe')
$checker = @'
import re, sys, zipfile, os
out, tag = sys.argv[1], sys.argv[2]
hindi = "".join(chr(c) for c in (0x928, 0x92e, 0x938, 0x94d, 0x924, 0x947, 0x20, 0x926, 0x941, 0x928, 0x93f, 0x92f, 0x93e))
try:
    x = zipfile.ZipFile(os.path.join(out, f"recovered-writer-{tag}.docx")).read("word/document.xml").decode()
    t = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", x))
    ok = f"Recovery writer {tag}." in t and hindi in t and "This text was never saved." in t
    print(("PASS " if ok else "FAIL ") + f"recovered_file_has_the_unsaved_text_{tag} English + Hindi + second paragraph")
except Exception as e:
    print(f"FAIL recovered_file_has_the_unsaved_text_{tag} {e}")
'@
$checkFile = Join-Path $Evidence 'check_recovered.py'
Set-Content $checkFile $checker -Encoding ascii
$lines = & $py -I $checkFile $Out $Tag
$lines
$script:failures += @($lines | Where-Object { $_ -like 'FAIL*' }).Count

# ---- the application this script started is closed: the normal way first, by force only if it does not end
if ($script:proc -and -not $script:proc.HasExited) {
    $null = $script:proc.CloseMainWindow(); Start-Sleep 15
    $still = Get-Process -Id $script:proc.Id -EA SilentlyContinue
    Check "application_closed_normally_$Tag" (-not $still) ''
    if ($still) { & taskkill.exe /PID $script:proc.Id /T /F | Out-Null }
}
# ---- leave things as found: the product settings go back, the application is closed by the person's own route
if ($null -ne $original) { Set-Content $settingsFile $original -Encoding utf8 -NoNewline } else { Remove-Item $settingsFile -EA SilentlyContinue }
$metrics | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $Evidence "recovery-$Tag.json")
"failures: $script:failures"
exit $(if ($script:failures -eq 0) { 0 } else { 1 })
